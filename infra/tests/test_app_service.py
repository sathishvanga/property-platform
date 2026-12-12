import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template

from pp_infra.app_service import AppStack
from pp_infra.auth import AuthStack
from pp_infra.config import EnvConfig
from pp_infra.data import DataStack
from pp_infra.network import NetworkStack
from pp_infra.registry import RegistryStack


def build(cfg: EnvConfig, context: dict[str, object] | None = None) -> tuple[Template, Template]:
    app = cdk.App(context=context)
    env = cdk.Environment(account=cfg.account, region=cfg.region)
    net = NetworkStack(app, "Net", cfg=cfg, env=env)
    data = DataStack(app, "Data", cfg=cfg, vpc=net.vpc, env=env)
    auth = AuthStack(
        app,
        "Auth",
        name="pp-dev",
        domain_prefix="pp-dev-x",
        app_base_urls=["https://dev.example.com"],
        env=env,
    )
    reg = RegistryStack(app, "Reg", cfg=cfg, env=env)
    stack = AppStack(app, "App", cfg=cfg, vpc=net.vpc, data=data, auth=auth, repo=reg.repo, env=env)
    return Template.from_stack(stack), Template.from_stack(reg)


def test_registry(cfg: EnvConfig) -> None:
    _, reg = build(cfg)
    reg.has_resource_properties(
        "AWS::ECR::Repository",
        {
            "RepositoryName": "pp-dev-api",
            "ImageTagMutability": "IMMUTABLE",
            "ImageScanningConfiguration": {"ScanOnPush": True},
        },
    )


def test_service_and_task(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    t.has_resource_properties(
        "AWS::ECS::Service",
        {
            "DesiredCount": 1,
            "LaunchType": "FARGATE",
            "DeploymentConfiguration": Match.object_like(
                {
                    "DeploymentCircuitBreaker": {"Enable": True, "Rollback": True},
                    "MinimumHealthyPercent": 100,
                }
            ),
        },
    )
    t.has_resource_properties(
        "AWS::ECS::TaskDefinition",
        {
            "Family": "pp-dev-api",
            "Cpu": "512",
            "Memory": "1024",
            "RuntimePlatform": {"CpuArchitecture": "ARM64", "OperatingSystemFamily": "LINUX"},
            "ContainerDefinitions": [
                Match.object_like(
                    {
                        "Name": "api",
                        "PortMappings": [Match.object_like({"ContainerPort": 8000})],
                        "Environment": Match.array_with([{"Name": "PP_ENV", "Value": "dev"}]),
                        "Secrets": [Match.object_like({"Name": "PP_DATABASE_SECRET"})],
                    }
                )
            ],
        },
    )
    t.has_resource_properties(
        "AWS::ECS::TaskDefinition",
        {
            "Family": "pp-dev-api",
            "ContainerDefinitions": [
                Match.object_like(
                    {
                        "Environment": Match.array_with(
                            [{"Name": "PP_APP_BASE_URL", "Value": "https://dev.example.com"}]
                        )
                    }
                )
            ],
        },
    )
    t.has_resource_properties(
        "AWS::ECS::TaskDefinition",
        {
            "Family": "pp-dev-migrate",
            "ContainerDefinitions": [
                Match.object_like(
                    {
                        "Command": [
                            "sh",
                            "-c",
                            "alembic upgrade head && python -m app.cli set-app-user-password",
                        ],
                        "Secrets": Match.array_with(
                            [Match.object_like({"Name": "PP_MIGRATOR_DATABASE_SECRET"})]
                        ),
                    }
                )
            ],
        },
    )
    t.has_resource_properties(
        "AWS::ECS::TaskDefinition",
        {
            "Family": "pp-dev-migrate",
            "ContainerDefinitions": [
                Match.object_like(
                    {"Secrets": Match.array_with([Match.object_like({"Name": "PP_APP_USER_PASSWORD"})])}
                )
            ],
        },
    )


def test_image_tag_comes_from_ssm(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    params = t.to_json()["Parameters"]
    assert any(p.get("Default") == "/pp/dev/image-tag" for p in params.values())


def test_alb_only_from_cloudfront_with_origin_header(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    t.has_resource_properties(
        "AWS::EC2::SecurityGroupIngress", {"FromPort": 443, "SourcePrefixListId": Match.any_value()}
    )
    t.has_resource_properties(
        "AWS::ElasticLoadBalancingV2::Listener",
        {
            "Port": 443,
            "Protocol": "HTTPS",
            "DefaultActions": [
                Match.object_like(
                    {
                        "Type": "fixed-response",
                        "FixedResponseConfig": Match.object_like({"StatusCode": "403"}),
                    }
                )
            ],
        },
    )
    t.has_resource_properties(
        "AWS::ElasticLoadBalancingV2::ListenerRule",
        {
            "Conditions": [
                Match.object_like(
                    {
                        "Field": "http-header",
                        "HttpHeaderConfig": Match.object_like({"HttpHeaderName": "X-Origin-Verify"}),
                    }
                )
            ],
        },
    )
    t.has_resource_properties(
        "AWS::ElasticLoadBalancingV2::TargetGroup", {"Port": 8000, "HealthCheckPath": "/api/health/ready"}
    )


def test_database_and_redis_ingress_from_tasks(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    t.has_resource_properties("AWS::EC2::SecurityGroupIngress", {"FromPort": 5432, "ToPort": 5432})
    t.has_resource_properties("AWS::EC2::SecurityGroupIngress", {"FromPort": 6379, "ToPort": 6379})


def test_api_and_migrate_roles_can_create_cognito_users(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    policies = t.find_resources("AWS::IAM::Policy")
    invite = [
        p
        for p in policies.values()
        if any(
            s.get("Action") == ["cognito-idp:AdminCreateUser", "cognito-idp:AdminGetUser"]
            for s in p["Properties"]["PolicyDocument"]["Statement"]
        )
    ]
    assert len(invite) == 2


def test_api_trusted_proxy_hops_is_two(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    t.has_resource_properties(
        "AWS::ECS::TaskDefinition",
        {
            "Family": "pp-dev-api",
            "ContainerDefinitions": [
                Match.object_like(
                    {"Environment": Match.array_with([{"Name": "PP_TRUSTED_PROXY_HOPS", "Value": "2"}])}
                )
            ],
        },
    )


def test_ingress_only_from_api_and_migrate_groups(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    ingress = t.find_resources("AWS::EC2::SecurityGroupIngress")
    for port in (5432, 6379):
        rules = [r["Properties"] for r in ingress.values() if r["Properties"].get("FromPort") == port]
        assert len(rules) == 2
        assert all("SourceSecurityGroupId" in r and "CidrIp" not in r for r in rules)
        assert len({str(r["SourceSecurityGroupId"]) for r in rules}) == 2


def test_names_match_ci_role(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    t.has_resource_properties("AWS::Logs::LogGroup", {"LogGroupName": "/pp-dev/api"})
    roles = t.find_resources("AWS::IAM::Role")
    assert roles


def test_desired_count_defaults_to_one(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    t.has_resource_properties("AWS::ECS::Service", {"DesiredCount": 1})


@pytest.mark.parametrize("value", [0, "0"])
def test_desired_count_zero_for_first_install(cfg: EnvConfig, value: object) -> None:
    t, _ = build(cfg, {"apiDesiredCount": value})
    t.has_resource_properties("AWS::ECS::Service", {"DesiredCount": 0})


@pytest.mark.parametrize("value", [-1, "abc", "1.5"])
def test_desired_count_invalid_fails(cfg: EnvConfig, value: object) -> None:
    with pytest.raises(ValueError, match="apiDesiredCount"):
        build(cfg, {"apiDesiredCount": value})


def test_api_container_health_check_uses_live_endpoint(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    t.has_resource_properties(
        "AWS::ECS::TaskDefinition",
        {
            "Family": "pp-dev-api",
            "ContainerDefinitions": [
                Match.object_like(
                    {
                        "HealthCheck": Match.object_like(
                            {
                                "Command": [
                                    "CMD",
                                    "python",
                                    "-c",
                                    Match.string_like_regexp(r"urllib.*8000/api/health/live"),
                                ],
                                "Interval": 30,
                                "Retries": 3,
                                "StartPeriod": 60,
                                "Timeout": 5,
                            }
                        )
                    }
                )
            ],
        },
    )


def test_alb_egress_only_to_service_on_8000(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    sgs = t.find_resources(
        "AWS::EC2::SecurityGroup", {"Properties": {"GroupDescription": Match.string_like_regexp("^ALB")}}
    )
    assert len(sgs) == 1
    props = next(iter(sgs.values()))["Properties"]
    # the default allow-all rule must be gone (CDK renders it as 255.255.255.255/32 when disabled)
    assert all(r.get("CidrIp") != "0.0.0.0/0" for r in props.get("SecurityGroupEgress", []))
    egress = t.find_resources("AWS::EC2::SecurityGroupEgress")
    rules = [r["Properties"] for r in egress.values() if r["Properties"].get("FromPort") == 8000]
    assert len(rules) == 1 and "DestinationSecurityGroupId" in rules[0]
