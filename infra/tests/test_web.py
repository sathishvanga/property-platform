import json

import aws_cdk as cdk
from aws_cdk import aws_s3 as s3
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
    media = s3.Bucket(holder, "Media")
    web = WebStack(
        app,
        "Web",
        cfg=cfg,
        cert=edge.cert,
        origin_secret=secret,
        media_bucket=media,
        documents_bucket=s3.Bucket(holder, "Documents"),
        env=env,
        cross_region_references=True,
    )
    return Template.from_stack(web), Template.from_stack(edge)


def _distribution_config(web: Template) -> dict:
    (dist,) = web.find_resources("AWS::CloudFront::Distribution").values()
    return dist["Properties"]["DistributionConfig"]


def _behaviour(web: Template, path: str) -> dict:
    (behaviour,) = [b for b in _distribution_config(web)["CacheBehaviors"] if b["PathPattern"] == path]
    return behaviour


def _csp(web: Template) -> str:
    """The CSP with the imported bucket domain tokens rendered as <MEDIA> and <DOCUMENTS>."""
    (policy,) = web.find_resources("AWS::CloudFront::ResponseHeadersPolicy").values()
    value = policy["Properties"]["ResponseHeadersPolicyConfig"]["SecurityHeadersConfig"][
        "ContentSecurityPolicy"
    ]["ContentSecurityPolicy"]
    parts = value["Fn::Join"][1]
    return "".join(
        p if isinstance(p, str) else "<DOCUMENTS>" if "Documents" in json.dumps(p) else "<MEDIA>"
        for p in parts
    )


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
    # one OAC for the site bucket, one for the media bucket (/media/*)
    web.resource_count_is("AWS::CloudFront::OriginAccessControl", 2)


def test_distribution_routes_and_headers(cfg: EnvConfig) -> None:
    web, _ = build(cfg)
    web.has_resource_properties(
        "AWS::CloudFront::Distribution",
        {
            "DistributionConfig": Match.object_like(
                {
                    "Aliases": ["dev.example.com"],
                    "CacheBehaviors": Match.array_with(
                        [
                            Match.object_like(
                                {
                                    "PathPattern": "/api/*",
                                    "ViewerProtocolPolicy": "redirect-to-https",
                                    "AllowedMethods": Match.array_with(["POST", "DELETE"]),
                                }
                            )
                        ]
                    ),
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
                            "ContentSecurityPolicy": Match.object_like({"Override": True}),
                        }
                    ),
                }
            )
        },
    )
    web.resource_count_is("AWS::Route53::RecordSet", 2)
    web.resource_count_is("AWS::CloudFront::Function", 2)
    assert "CustomErrorResponses" not in str(web.to_json())


def test_api_forwards_everything_and_never_caches(cfg: EnvConfig) -> None:
    # Cookie (__Host-session), X-CSRF-Token, X-Membership-Id and X-Forwarded-For all reach the
    # origin: managed policy ALL_VIEWER_EXCEPT_HOST_HEADER forwards every viewer header and cookie;
    # CachingDisabled keeps responses out of the cache.
    web, _ = build(cfg)
    behaviour = _behaviour(web, "/api/*")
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
    holder = cdk.Stack(app, "Holder", env=env)
    secret = secretsmanager.Secret(holder, "S")
    web = WebStack(
        app,
        f"PpWeb-{cfg.env}",
        cfg=cfg,
        cert=edge.cert,
        origin_secret=secret,
        media_bucket=s3.Bucket(holder, "Media"),
        documents_bucket=s3.Bucket(holder, "Documents"),
        env=env,
        cross_region_references=True,
    )
    template = Template.from_stack(web)
    (bucket_id,) = template.find_resources("AWS::S3::Bucket").keys()
    assert f"{web.stack_name}-{bucket_id}".lower().startswith(f"ppweb-{cfg.env}-site")
    template.has_output("BucketName", {})
    template.has_output("DistributionId", {})


def test_media_behaviour_reads_public_prefix_through_oac(cfg: EnvConfig) -> None:
    web, _ = build(cfg)
    media = _behaviour(web, "/media/*")
    assert media["AllowedMethods"] == ["GET", "HEAD"]
    assert media["ViewerProtocolPolicy"] == "redirect-to-https"
    assert media["Compress"] is False
    (association,) = media["FunctionAssociations"]
    assert association["EventType"] == "viewer-request"
    (origin,) = [o for o in _distribution_config(web)["Origins"] if o["Id"] == media["TargetOriginId"]]
    assert origin["OriginPath"] == "/public"
    assert "OriginAccessControlId" in origin
    assert "Fn::ImportValue" in str(origin["DomainName"])
    web.resource_count_is("AWS::CloudFront::OriginAccessControl", 2)


def test_media_function_strips_media_prefix(cfg: EnvConfig) -> None:
    web, _ = build(cfg)
    functions = web.find_resources(
        "AWS::CloudFront::Function", {"Properties": {"Name": "pp-dev-media-rewrite"}}
    )
    (fn,) = functions.values()
    code = fn["Properties"]["FunctionCode"]
    assert "request.uri.replace(/^\\/media\\//, '/')" in code


def test_media_cache_is_short_and_ignores_viewer_input(cfg: EnvConfig) -> None:
    web, _ = build(cfg)
    web.has_resource_properties(
        "AWS::CloudFront::CachePolicy",
        {
            "CachePolicyConfig": Match.object_like(
                {
                    "Name": "pp-dev-media",
                    "DefaultTTL": 3600,
                    "MaxTTL": 3600,
                    "MinTTL": 0,
                    "ParametersInCacheKeyAndForwardedToOrigin": Match.object_like(
                        {
                            "CookiesConfig": {"CookieBehavior": "none"},
                            "HeadersConfig": {"HeaderBehavior": "none"},
                            "QueryStringsConfig": {"QueryStringBehavior": "none"},
                        }
                    ),
                }
            )
        },
    )


def test_web_stack_does_not_edit_media_bucket_policy(cfg: EnvConfig) -> None:
    # The bucket policy lives in PpData; a policy here would replace it or create a stack cycle.
    web, _ = build(cfg)
    policies = web.find_resources("AWS::S3::BucketPolicy")
    assert all("Site" in str(p["Properties"]["Bucket"]) for p in policies.values())


def test_csp_allows_media_bucket_for_uploads_and_previews_only(cfg: EnvConfig) -> None:
    csp = _csp(build(cfg)[0])
    directives = dict(d.strip().split(" ", 1) for d in csp.split(";"))
    assert directives["connect-src"] == "'self' https://<MEDIA> https://<DOCUMENTS>"
    assert directives["img-src"] == "'self' data: https://<MEDIA>"
    assert directives["default-src"] == "'self'"
    assert directives["frame-ancestors"] == "'none'"
    assert directives["form-action"] == "'self' https://*.amazoncognito.com"


def test_public_site_paths_are_cached_for_sixty_seconds(cfg: EnvConfig) -> None:
    web, _ = build(cfg)
    (policy,) = [
        p["Properties"]["CachePolicyConfig"]
        for p in web.find_resources("AWS::CloudFront::CachePolicy").values()
        if p["Properties"]["CachePolicyConfig"]["Name"] == "pp-dev-site"
    ]
    assert (policy["DefaultTTL"], policy["MinTTL"], policy["MaxTTL"]) == (60, 0, 60)
    key = policy["ParametersInCacheKeyAndForwardedToOrigin"]
    assert key["QueryStringsConfig"] == {"QueryStringBehavior": "all"}
    assert key["CookiesConfig"] == {"CookieBehavior": "none"}
    assert key["HeadersConfig"] == {"HeaderBehavior": "none"}
    for path in (
        "/to-rent*",
        "/property/*",
        "/sitemap.xml",
        "/robots.txt",
        "/site-assets/*",
        "/for-letting-agents",
        "/terms",
    ):
        behaviour = _behaviour(web, path)
        assert behaviour["TargetOriginId"] == _behaviour(web, "/api/*")["TargetOriginId"]
        assert behaviour["ViewerProtocolPolicy"] == "redirect-to-https"
        assert (
            "POST" in behaviour["AllowedMethods"]
            if path == "/property/*"
            else "POST" not in behaviour["AllowedMethods"]
        )
    # Every other path is unchanged: the app from S3, /api/* to the API, /media/* from the bucket.
    paths = [b["PathPattern"] for b in _distribution_config(web)["CacheBehaviors"]]
    assert sorted(paths) == sorted(
        [
            "/to-rent*",
            "/property/*",
            "/sitemap.xml",
            "/robots.txt",
            "/site-assets/*",
            "/for-letting-agents",
            "/terms",
            "/api/*",
            "/media/*",
        ]
    )


def test_public_site_gets_no_cookies_or_viewer_headers(cfg: EnvConfig) -> None:
    web, _ = build(cfg)
    web.has_resource_properties(
        "AWS::CloudFront::OriginRequestPolicy",
        {
            "OriginRequestPolicyConfig": {
                "Name": "pp-dev-site",
                "Comment": Match.any_value(),
                "CookiesConfig": {"CookieBehavior": "none"},
                "HeadersConfig": {"HeaderBehavior": "none"},
                "QueryStringsConfig": {"QueryStringBehavior": "all"},
            }
        },
    )
