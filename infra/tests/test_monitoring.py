import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from pp_infra.app_service import AppStack
from pp_infra.auth import AuthStack
from pp_infra.config import EnvConfig
from pp_infra.data import DataStack
from pp_infra.monitoring import MonitoringStack
from pp_infra.network import NetworkStack
from pp_infra.registry import RegistryStack


def build(cfg: EnvConfig) -> Template:
    app = cdk.App()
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
    a = AppStack(app, "App", cfg=cfg, vpc=net.vpc, data=data, auth=auth, repo=reg.repo, env=env)
    mon = MonitoringStack(
        app, "Mon", cfg=cfg, alb=a.alb, target_group=a.target_group, service=a.service, db=data.db, env=env
    )
    return Template.from_stack(mon)


def test_topic_and_subscription(cfg: EnvConfig) -> None:
    t = build(cfg)
    t.has_resource_properties("AWS::SNS::Topic", {"TopicName": "pp-dev-alarms"})
    t.has_resource_properties(
        "AWS::SNS::Subscription", {"Protocol": "email", "Endpoint": "alerts@example.com"}
    )


def test_alarms(cfg: EnvConfig) -> None:
    t = build(cfg)
    t.resource_count_is("AWS::CloudWatch::Alarm", 6)
    t.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "AlarmName": "pp-dev-api-5xx",
            "MetricName": "HTTPCode_Target_5XX_Count",
            "Threshold": 5,
            "AlarmActions": [Match.any_value()],
            "OKActions": [Match.any_value()],
        },
    )
    t.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "AlarmName": "pp-dev-api-p95-latency",
            "ExtendedStatistic": "p95",
            "Threshold": 1,
            "EvaluationPeriods": 5,
            "DatapointsToAlarm": 3,
        },
    )
    t.has_resource_properties(
        "AWS::CloudWatch::Alarm", {"AlarmName": "pp-dev-api-no-tasks", "TreatMissingData": "breaching"}
    )
    t.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {"AlarmName": "pp-dev-db-storage", "MetricName": "FreeStorageSpace", "Threshold": 2 * 1024**3},
    )
