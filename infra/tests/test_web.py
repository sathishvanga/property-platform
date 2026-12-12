import aws_cdk as cdk
from aws_cdk import aws_secretsmanager as secretsmanager
from aws_cdk.assertions import Match, Template

from pp_infra.config import EnvConfig
from pp_infra.web import EdgeCertStack, WebStack


def build(cfg: EnvConfig) -> tuple[Template, Template]:
    app = cdk.App()
    edge = EdgeCertStack(
        app,
        "Edge",
        cfg=cfg,
        env=cdk.Environment(account=cfg.account, region="us-east-1"),
        cross_region_references=True,
    )
    env = cdk.Environment(account=cfg.account, region=cfg.region)
    holder = cdk.Stack(app, "Holder", env=env)
    secret = secretsmanager.Secret(holder, "S")
    web = WebStack(
        app, "Web", cfg=cfg, cert=edge.cert, origin_secret=secret, env=env, cross_region_references=True
    )
    return Template.from_stack(web), Template.from_stack(edge)


def test_edge_cert(cfg: EnvConfig) -> None:
    _, edge = build(cfg)
    edge.has_resource_properties("AWS::CertificateManager::Certificate", {"DomainName": "dev.example.com"})


def test_bucket_is_private(cfg: EnvConfig) -> None:
    web, _ = build(cfg)
    web.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "PublicAccessBlockConfiguration": {
                "BlockPublicAcls": True,
                "BlockPublicPolicy": True,
                "IgnorePublicAcls": True,
                "RestrictPublicBuckets": True,
            }
        },
    )
    web.resource_count_is("AWS::CloudFront::OriginAccessControl", 1)


def test_distribution_routes_and_headers(cfg: EnvConfig) -> None:
    web, _ = build(cfg)
    web.has_resource_properties(
        "AWS::CloudFront::Distribution",
        {
            "DistributionConfig": Match.object_like(
                {
                    "Aliases": ["dev.example.com"],
                    "CacheBehaviors": [
                        Match.object_like(
                            {
                                "PathPattern": "/api/*",
                                "ViewerProtocolPolicy": "redirect-to-https",
                                "AllowedMethods": Match.array_with(["POST", "DELETE"]),
                            }
                        )
                    ],
                    "DefaultCacheBehavior": Match.object_like(
                        {"FunctionAssociations": [Match.object_like({"EventType": "viewer-request"})]}
                    ),
                    "Origins": Match.array_with(
                        [
                            Match.object_like(
                                {
                                    "DomainName": "origin.dev.example.com",
                                    "OriginCustomHeaders": [
                                        Match.object_like({"HeaderName": "X-Origin-Verify"})
                                    ],
                                }
                            )
                        ]
                    ),
                }
            )
        },
    )
    web.has_resource_properties(
        "AWS::CloudFront::ResponseHeadersPolicy",
        {
            "ResponseHeadersPolicyConfig": Match.object_like(
                {
                    "Name": "pp-dev-security",
                    "SecurityHeadersConfig": Match.object_like(
                        {
                            "StrictTransportSecurity": Match.object_like(
                                {"AccessControlMaxAgeSec": 63072000, "Preload": True}
                            ),
                            "FrameOptions": {"FrameOption": "DENY", "Override": True},
                            "ContentSecurityPolicy": Match.object_like(
                                {"ContentSecurityPolicy": Match.string_like_regexp("frame-ancestors 'none'")}
                            ),
                        }
                    ),
                }
            )
        },
    )
    web.resource_count_is("AWS::Route53::RecordSet", 2)
    web.resource_count_is("AWS::CloudFront::Function", 1)
    assert "CustomErrorResponses" not in str(web.to_json())


def test_api_forwards_everything_and_never_caches(cfg: EnvConfig) -> None:
    # Cookie (__Host-session), X-CSRF-Token, X-Membership-Id and X-Forwarded-For all reach the
    # origin: managed policy ALL_VIEWER_EXCEPT_HOST_HEADER forwards every viewer header and cookie;
    # CachingDisabled keeps responses out of the cache.
    web, _ = build(cfg)
    api = web.find_resources("AWS::CloudFront::Distribution")
    behaviour = next(iter(api.values()))["Properties"]["DistributionConfig"]["CacheBehaviors"][0]
    assert behaviour["CachePolicyId"] == "4135ea2d-6df8-44a3-9df3-4b5a84be39ad"
    assert behaviour["OriginRequestPolicyId"] == "b689b0a8-53d0-40ab-baf2-68738e2966ac"


def test_names_match_ci_deploy_role(cfg: EnvConfig) -> None:
    # cicd.py grants s3 on arn:aws:s3:::ppweb-dev-site*; the auto-generated bucket name is
    # <stack>-<logical id>-<suffix> lowercased, so stack PpWeb-dev + logical id Site... must hold.
    app = cdk.App()
    edge = EdgeCertStack(
        app,
        f"PpEdgeCert-{cfg.env}",
        cfg=cfg,
        env=cdk.Environment(account=cfg.account, region="us-east-1"),
        cross_region_references=True,
    )
    env = cdk.Environment(account=cfg.account, region=cfg.region)
    secret = secretsmanager.Secret(cdk.Stack(app, "Holder", env=env), "S")
    web = WebStack(
        app,
        f"PpWeb-{cfg.env}",
        cfg=cfg,
        cert=edge.cert,
        origin_secret=secret,
        env=env,
        cross_region_references=True,
    )
    template = Template.from_stack(web)
    (bucket_id,) = template.find_resources("AWS::S3::Bucket").keys()
    assert f"{web.stack_name}-{bucket_id}".lower().startswith(f"ppweb-{cfg.env}-site")
    template.has_output("BucketName", {})
    template.has_output("DistributionId", {})
