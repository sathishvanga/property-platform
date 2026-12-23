import json
from dataclasses import replace

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template

from pp_infra.app_service import PURGE_COMMAND, PURGE_TASK_GROUP, AppStack
from pp_infra.auth import INVITE_VALID_DAYS, AuthStack
from pp_infra.config import EnvConfig
from pp_infra.data import DataStack
from pp_infra.network import NetworkStack
from pp_infra.registry import RegistryStack


def stacks(
    cfg: EnvConfig, context: dict[str, object] | None = None
) -> tuple[AppStack, AuthStack, RegistryStack]:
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
    stack = AppStack(
        app,
        "App",
        cfg=cfg,
        vpc=net.vpc,
        data=data,
        auth=auth,
        repo=reg.repo,
        site_repo=reg.site_repo,
        env=env,
    )
    return stack, auth, reg


def build(cfg: EnvConfig, context: dict[str, object] | None = None) -> tuple[Template, Template]:
    stack, _, reg = stacks(cfg, context)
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
                        "Secrets": Match.array_with([Match.object_like({"Name": "PP_DATABASE_SECRET"})]),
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
    # Postgres: API, migrate and scheduled jobs. Redis: API and migrate only.
    for port, groups in ((5432, 3), (6379, 2)):
        rules = [r["Properties"] for r in ingress.values() if r["Properties"].get("FromPort") == port]
        assert len(rules) == groups
        assert all("SourceSecurityGroupId" in r and "CidrIp" not in r for r in rules)
        assert len({str(r["SourceSecurityGroupId"]) for r in rules}) == groups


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


def _api_env(t: Template) -> dict[str, object]:
    tds = t.find_resources("AWS::ECS::TaskDefinition", {"Properties": {"Family": "pp-dev-api"}})
    (td,) = tds.values()
    (container,) = td["Properties"]["ContainerDefinitions"]
    return {e["Name"]: e["Value"] for e in container["Environment"]}


def _role_statements(t: Template, role_logical_prefix: str) -> list[dict]:
    out: list[dict] = []
    for pol in t.find_resources("AWS::IAM::Policy").values():
        roles = pol["Properties"]["Roles"]
        if any(r["Ref"].startswith(role_logical_prefix) for r in roles):
            out.extend(pol["Properties"]["PolicyDocument"]["Statement"])
    return out


def test_api_media_and_retention_environment(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    env = _api_env(t)
    assert env["PP_MEDIA_PUBLIC_BASE_URL"] == "https://dev.example.com/media"
    assert env["PP_APPLICATION_RETENTION_DAYS"] == "180"
    assert "Fn::ImportValue" in json.dumps(env["PP_MEDIA_BUCKET"])
    # migrations never touch media
    (migrate,) = t.find_resources(
        "AWS::ECS::TaskDefinition", {"Properties": {"Family": "pp-dev-migrate"}}
    ).values()
    names = {e["Name"] for e in migrate["Properties"]["ContainerDefinitions"][0]["Environment"]}
    assert "PP_MEDIA_BUCKET" not in names


def test_api_role_s3_scoped_to_three_prefixes(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    statements = _role_statements(t, "ApiTaskTaskRole")
    s3_statements = [s for s in statements if s.get("Sid") == "MediaObjects"]
    assert len(s3_statements) == 1
    st = s3_statements[0]
    assert st["Action"] == ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    suffixes = sorted(r["Fn::Join"][1][1] for r in st["Resource"])
    assert suffixes == ["/private/*", "/public/*", "/uploads/*"]
    # no bucket-level or wildcard S3 actions anywhere in the template
    for pol in t.find_resources("AWS::IAM::Policy").values():
        for s in pol["Properties"]["PolicyDocument"]["Statement"]:
            actions = [s["Action"]] if isinstance(s["Action"], str) else s["Action"]
            assert not any(a in ("s3:*", "s3:ListBucket", "s3:PutBucketPolicy") for a in actions)


def test_only_api_role_can_disable_cognito_users(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    disable = [
        s for s in _role_statements(t, "ApiTaskTaskRole") if s["Action"] == "cognito-idp:AdminDisableUser"
    ]
    assert len(disable) == 1
    assert "Fn::ImportValue" in json.dumps(disable[0]["Resource"])
    assert "AdminDisableUser" not in json.dumps(_role_statements(t, "MigrateTaskTaskRole"))


def test_purge_command_is_the_backend_cli() -> None:
    assert PURGE_COMMAND == ["python", "-m", "app.cli", "purge-applications"]
    assert PURGE_TASK_GROUP == "purge-applications"


def test_purge_schedule_runs_the_jobs_task_daily_in_london(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    t.has_resource_properties("AWS::Scheduler::ScheduleGroup", {"Name": "pp-dev-jobs"})
    (schedule,) = t.find_resources("AWS::Scheduler::Schedule").values()
    props = schedule["Properties"]
    assert props["Name"] == "pp-dev-purge-applications"
    assert props["GroupName"] == "pp-dev-jobs"
    assert props["ScheduleExpression"] == "cron(0 3 * * ? *)"
    assert props["ScheduleExpressionTimezone"] == "Europe/London"
    assert props["FlexibleTimeWindow"] == {"Mode": "OFF"}
    assert props["State"] == "ENABLED"
    target = props["Target"]
    assert target["Arn"]["Fn::GetAtt"][0].startswith("Cluster")
    assert target["RoleArn"]["Fn::GetAtt"][0].startswith("PurgeScheduleRole")
    assert json.loads(target["Input"]) == {"containerOverrides": [{"name": "jobs", "command": PURGE_COMMAND}]}
    assert target["RetryPolicy"] == {"MaximumRetryAttempts": 2, "MaximumEventAgeInSeconds": 3600}
    ecs_params = target["EcsParameters"]
    assert ecs_params["LaunchType"] == "FARGATE"
    assert ecs_params["TaskCount"] == 1
    assert ecs_params["Group"] == PURGE_TASK_GROUP
    assert ecs_params["TaskDefinitionArn"]["Ref"].startswith("JobsTask")
    vpc = ecs_params["NetworkConfiguration"]["AwsvpcConfiguration"]
    assert vpc["AssignPublicIp"] == "DISABLED"
    (sg,) = vpc["SecurityGroups"]
    assert sg["Fn::GetAtt"][0].startswith("JobsSg")
    assert "DependsOn" in schedule and any(d.startswith("JobsGroup") for d in schedule["DependsOn"])


def test_schedule_role_can_only_run_the_jobs_task_and_pass_its_roles(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    t.has_resource_properties(
        "AWS::IAM::Role",
        {
            "AssumeRolePolicyDocument": {
                "Statement": [
                    Match.object_like(
                        {
                            "Principal": {"Service": "scheduler.amazonaws.com"},
                            "Condition": {"StringEquals": {"aws:SourceAccount": cfg.account}},
                        }
                    )
                ]
            }
        },
    )
    statements = _role_statements(t, "PurgeScheduleRole")
    assert sorted(json.dumps(s["Action"]) for s in statements) == ['"ecs:RunTask"', '"iam:PassRole"']
    run = next(s for s in statements if s["Action"] == "ecs:RunTask")
    assert "task-definition/pp-dev-jobs:*" in json.dumps(run["Resource"])
    assert "ecs:cluster" in run["Condition"]["ArnEquals"]
    pass_role = next(s for s in statements if s["Action"] == "iam:PassRole")
    assert pass_role["Condition"] == {"StringEquals": {"iam:PassedToService": "ecs-tasks.amazonaws.com"}}
    refs = sorted(r["Fn::GetAtt"][0] for r in pass_role["Resource"])
    assert len(refs) == 2
    assert refs[0].startswith("JobsTaskExecutionRole") and refs[1].startswith("JobsTaskTaskRole")


def test_jobs_security_group_reaches_database_only(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    (jobs_id,) = t.find_resources(
        "AWS::EC2::SecurityGroup", {"Properties": {"GroupDescription": "Scheduled jobs - database only"}}
    ).keys()
    ingress = t.find_resources("AWS::EC2::SecurityGroupIngress")
    from_jobs = [
        r["Properties"]
        for r in ingress.values()
        if jobs_id in json.dumps(r["Properties"].get("SourceSecurityGroupId", ""))
    ]
    assert [r["FromPort"] for r in from_jobs] == [5432]


# ---- Public marketplace site (sub-project 5a) ----


def _task(t: Template, family: str) -> dict:
    (td,) = t.find_resources("AWS::ECS::TaskDefinition", {"Properties": {"Family": family}}).values()
    return td["Properties"]


def test_site_repository_and_image_tag(cfg: EnvConfig) -> None:
    t, reg = build(cfg)
    reg.has_resource_properties(
        "AWS::ECR::Repository",
        {"RepositoryName": "pp-dev-public-site", "ImageTagMutability": "IMMUTABLE"},
    )
    params = t.to_json()["Parameters"]
    assert any(p.get("Default") == "/pp/dev/site-image-tag" for p in params.values())


def test_site_task_has_no_secrets_and_calls_the_api_inside_the_vpc(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    td = _task(t, "pp-dev-public-site")
    (container,) = td["ContainerDefinitions"]
    assert "Secrets" not in container
    assert container["PortMappings"] == [{"ContainerPort": 3000, "Protocol": "tcp"}]
    env = {e["Name"]: e["Value"] for e in container["Environment"]}
    assert env == {
        "MARKETPLACE_API_URL": "http://api.pp-dev.internal:8000",
        "SITE_URL": "https://dev.example.com",
        "APP_URL": "https://dev.example.com",
    }
    # The site's task role has no policy at all: no S3, Cognito, Secrets Manager or database.
    role_ref = td["TaskRoleArn"]["Fn::GetAtt"][0]
    attached = [
        p
        for p in t.find_resources("AWS::IAM::Policy").values()
        if any(r["Ref"] == role_ref for r in p["Properties"]["Roles"])
    ]
    assert attached == []


def test_site_reaches_the_api_only_never_the_database_or_redis(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    (site_sg,) = t.find_resources(
        "AWS::EC2::SecurityGroup", {"Properties": {"GroupDescription": "Public site tasks - API only"}}
    ).keys()
    ingress = [r["Properties"] for r in t.find_resources("AWS::EC2::SecurityGroupIngress").values()]
    from_site = [
        r for r in ingress if r.get("SourceSecurityGroupId", {}).get("Fn::GetAtt", [None])[0] == site_sg
    ]
    assert [(r["FromPort"], r["ToPort"]) for r in from_site] == [(8000, 8000)]
    to_site = [r for r in ingress if r.get("GroupId", {}).get("Fn::GetAtt", [None])[0] == site_sg]
    assert [(r["FromPort"], r["ToPort"]) for r in to_site] == [(3000, 3000)]


def test_api_registers_in_private_dns_for_the_site(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    t.has_resource_properties("AWS::ServiceDiscovery::PrivateDnsNamespace", {"Name": "pp-dev.internal"})
    t.has_resource_properties(
        "AWS::ServiceDiscovery::Service",
        {"Name": "api", "DnsConfig": Match.object_like({"DnsRecords": [{"TTL": 10, "Type": "A"}]})},
    )


def test_site_paths_go_to_the_site_before_the_api_rule(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    rules = [r["Properties"] for r in t.find_resources("AWS::ElasticLoadBalancingV2::ListenerRule").values()]
    by_priority = {r["Priority"]: r for r in rules}
    assert sorted(by_priority) == [5, 6, 7, 10]
    groups = t.find_resources("AWS::ElasticLoadBalancingV2::TargetGroup")

    def target_port(rule: dict) -> int:
        (action,) = rule["Actions"]
        assert action["Type"] == "forward"
        return int(groups[action["TargetGroupArn"]["Ref"]]["Properties"]["Port"])

    assert target_port(by_priority[10]) == 8000  # everything else from CloudFront: the API
    paths = []
    for priority in (5, 6, 7):
        assert target_port(by_priority[priority]) == 3000  # the public site
        conditions = by_priority[priority]["Conditions"]
        assert {c["Field"] for c in conditions} == {"http-header", "path-pattern"}
        values = [c for c in conditions if c["Field"] == "path-pattern"][0]["PathPatternConfig"]["Values"]
        assert len(values) + 1 <= 5  # the load balancer's limit on condition values per rule
        paths += values
    assert paths == [
        "/to-rent*",
        "/property/*",
        "/sitemap.xml",
        "/robots.txt",
        "/site-assets/*",
        "/for-letting-agents",
        "/terms",
    ]
    t.has_resource_properties(
        "AWS::ElasticLoadBalancingV2::TargetGroup", {"Port": 3000, "HealthCheckPath": "/robots.txt"}
    )


def test_api_and_migrate_get_the_report_salt_secret(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    t.has_resource_properties("AWS::SecretsManager::Secret", {"Name": "pp-dev/report-ip-salt"})
    for family in ("pp-dev-api", "pp-dev-migrate"):
        (container,) = _task(t, family)["ContainerDefinitions"]
        assert "PP_REPORT_IP_SALT" in {s["Name"] for s in container["Secrets"]}


# The documents bucket prefixes GuardDuty scans (pp_infra/data.py SCANNED_PREFIXES), as ARN suffixes.
SCANNED = ["/agreements/*", "/evidence/*", "/messages/*"]


def test_api_role_reads_and_writes_documents_but_never_deletes_them(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    statements = {s.get("Sid"): s for s in _role_statements(t, "ApiTaskTaskRole")}
    docs = statements["DocumentObjects"]
    assert docs["Action"] == ["s3:GetObject", "s3:PutObject"]
    assert sorted(r["Fn::Join"][1][1] for r in docs["Resource"]) == [
        "/agreements/*",
        "/evidence/*",
        "/incoming/*",
        "/messages/*",
    ]
    tags = statements["DocumentScanResult"]
    assert tags["Action"] == "s3:GetObjectTagging"
    assert sorted(r["Fn::Join"][1][1] for r in tags["Resource"]) == SCANNED
    for s in statements.values():
        if "Documents" in json.dumps(s["Resource"]):
            assert "s3:DeleteObject" not in json.dumps(s["Action"])
    env = _api_env(t)
    assert env["PP_DOCUMENT_SCANNER"] == "guardduty"
    assert env["PP_EMAIL_SENDER"] == "ses"
    assert env["PP_EMAIL_FROM"] == "no-reply@example.com"
    assert "Fn::ImportValue" in json.dumps(env["PP_DOCUMENTS_BUCKET"])


def test_only_the_jobs_role_deletes_documents_attachments_and_evidence(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    (delete,) = [
        s for s in _role_statements(t, "JobsTaskTaskRole") if s.get("Sid") == "PurgeAgreementDocuments"
    ]
    assert delete["Action"] == "s3:DeleteObject"
    assert sorted(r["Fn::Join"][1][1] for r in delete["Resource"]) == SCANNED
    (jobs,) = t.find_resources("AWS::ECS::TaskDefinition", {"Properties": {"Family": "pp-dev-jobs"}}).values()
    (container,) = jobs["Properties"]["ContainerDefinitions"]
    assert container["Name"] == "jobs" and container["Command"] == PURGE_COMMAND
    assert "HealthCheck" not in container
    env = {e["Name"]: e.get("Value") for e in container["Environment"]}
    assert {"PP_DOCUMENTS_BUCKET", "PP_APPLICATION_RETENTION_DAYS"} <= set(env)
    # Rent reminders are emailed by the daily job (rent spec 6b).
    assert env["PP_EMAIL_SENDER"] == "ses" and env["PP_EMAIL_FROM"] == "no-reply@example.com"
    assert {s["Name"] for s in container["Secrets"]} == {"PP_DATABASE_SECRET", "PP_REPORT_IP_SALT"}


def test_ses_domain_identity_and_send_permission(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    t.has_resource_properties("AWS::SES::EmailIdentity", {"EmailIdentity": "example.com"})
    for role in ("ApiTaskTaskRole", "JobsTaskTaskRole"):  # the jobs task sends rent reminders
        (send,) = [s for s in _role_statements(t, role) if s.get("Sid") == "SendEmail"]
        assert send["Action"] == "ses:SendEmail"
        assert send["Condition"] == {"StringEquals": {"ses:FromAddress": "no-reply@example.com"}}
        assert "EmailIdentity" in json.dumps(send["Resource"])
    assert "SendEmail" not in json.dumps(_role_statements(t, "MigrateTaskTaskRole"))
    # DKIM records for the identity are written to the hosted zone
    assert len(t.find_resources("AWS::Route53::RecordSet", {"Properties": {"Type": "CNAME"}})) >= 3


# ---- Agency onboarding, People and the operator console (sub-project 12) ----

# Every task that runs the backend image. They share one set of app-wide settings, so a command
# run by hand on any of them reads the same values as the API.
BACKEND_FAMILIES = ("pp-dev-api", "pp-dev-migrate", "pp-dev-jobs")
# Settings of sub-project 12 that stay at the backend's own defaults (runbook 22.6).
LEFT_AT_CODE_DEFAULTS = (
    "PP_INVITE_DAILY_CAP",
    "PP_INVITE_RESEND_GAP_MINUTES",
    "PP_RATE_LIMIT_AGENCY_CREATE_PER_MINUTE",
    "PP_RATE_LIMIT_ACCOUNT_LOOKUP_PER_MINUTE",
)


def _env(t: Template, family: str) -> dict[str, object]:
    (container,) = _task(t, family)["ContainerDefinitions"]
    return {e["Name"]: e["Value"] for e in container["Environment"]}


def test_invites_last_as_long_as_the_pools_temporary_password(cfg: EnvConfig) -> None:
    """Spec 12, D18: an invite and the temporary password emailed with it run out together. One
    constant sets both; if either side is ever written by hand, this fails."""
    app_stack, auth_stack, _ = stacks(cfg)
    (pool,) = Template.from_stack(auth_stack).find_resources("AWS::Cognito::UserPool").values()
    pool_days = pool["Properties"]["Policies"]["PasswordPolicy"]["TemporaryPasswordValidityDays"]
    assert pool_days == INVITE_VALID_DAYS
    t = Template.from_stack(app_stack)
    for family in BACKEND_FAMILIES:
        assert _env(t, family)["PP_INVITE_VALID_DAYS"] == str(pool_days), family


def test_backend_tasks_get_the_terms_version_and_no_support_address_by_default(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    for family in BACKEND_FAMILIES:
        env = _env(t, family)
        assert env["PP_TERMS_VERSION"] == "2026-12-draft", family
        # Not set until the owner gives an address: the app then says "Contact support." alone.
        assert "PP_SUPPORT_EMAIL" not in env, family
        for name in LEFT_AT_CODE_DEFAULTS:
            assert name not in env, (family, name)
    # The jobs task keeps the backend's default log level.
    assert "PP_LOG_LEVEL" not in _env(t, "pp-dev-jobs")


def test_support_address_and_terms_version_come_from_the_environment_config(cfg: EnvConfig) -> None:
    t, _ = build(replace(cfg, support_email="help@example.com", terms_version="2027-01"))
    for family in BACKEND_FAMILIES:
        env = _env(t, family)
        assert env["PP_SUPPORT_EMAIL"] == "help@example.com", family
        assert env["PP_TERMS_VERSION"] == "2027-01", family
    # The public site runs no backend code and gets none of it.
    assert set(_env(t, "pp-dev-public-site")) == {"MARKETPLACE_API_URL", "SITE_URL", "APP_URL"}
