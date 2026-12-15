import json

import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from pp_infra.app_service import PURGE_TASK_GROUP, AppStack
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
    a = AppStack(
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
    mon = MonitoringStack(
        app,
        "Mon",
        cfg=cfg,
        alb=a.alb,
        target_group=a.target_group,
        service=a.service,
        db=data.db,
        cluster=a.cluster,
        jobs_schedule_group=a.jobs_schedule_group_name,
        purge_task_group=PURGE_TASK_GROUP,
        env=env,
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
    t.resource_count_is("AWS::CloudWatch::Alarm", 7)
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


def test_purge_schedule_dropped_alarm(cfg: EnvConfig) -> None:
    build(cfg).has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "AlarmName": "pp-dev-purge-schedule-dropped",
            "Namespace": "AWS/Scheduler",
            "MetricName": "InvocationDroppedCount",
            "Dimensions": [{"Name": "ScheduleGroup", "Value": "pp-dev-jobs"}],
            "Statistic": "Sum",
            "Threshold": 1,
            "ComparisonOperator": "GreaterThanOrEqualToThreshold",
            "TreatMissingData": "notBreaching",
            "AlarmActions": [Match.any_value()],
        },
    )


def test_failed_purge_task_notifies_alarm_topic(cfg: EnvConfig) -> None:
    t = build(cfg)
    (rule,) = t.find_resources(
        "AWS::Events::Rule", {"Properties": {"Name": "pp-dev-purge-task-failed"}}
    ).values()
    pattern = rule["Properties"]["EventPattern"]
    assert pattern["source"] == ["aws.ecs"]
    assert pattern["detail-type"] == ["ECS Task State Change"]
    detail = pattern["detail"]
    assert detail["group"] == ["purge-applications"]
    assert detail["lastStatus"] == ["STOPPED"]
    assert "Fn::ImportValue" in json.dumps(detail["clusterArn"])
    assert detail["$or"] == [
        {"stopCode": ["TaskFailedToStart"]},
        {"containers": {"exitCode": [{"anything-but": 0}]}},
    ]
    (target,) = rule["Properties"]["Targets"]
    (topic_id,) = t.find_resources("AWS::SNS::Topic").keys()
    assert target["Arn"] == {"Ref": topic_id}
    # ids only in the notification, never personal data
    template = json.dumps(target["InputTransformer"])
    assert "$.detail.taskArn" in template and "$.detail.stopCode" in template
    t.has_resource_properties(
        "AWS::SNS::TopicPolicy",
        {
            "PolicyDocument": {
                "Statement": [
                    Match.object_like(
                        {"Action": "sns:Publish", "Principal": {"Service": "events.amazonaws.com"}}
                    )
                ]
            }
        },
    )
