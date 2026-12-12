from typing import Any

import aws_cdk as cdk
from aws_cdk import aws_cloudwatch as cw
from aws_cdk import aws_cloudwatch_actions as cw_actions
from aws_cdk import aws_ecs as ecs
from aws_cdk import aws_elasticloadbalancingv2 as elbv2
from aws_cdk import aws_rds as rds
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subs
from constructs import Construct

from pp_infra.config import EnvConfig

M1 = cdk.Duration.minutes(1)
M5 = cdk.Duration.minutes(5)


class MonitoringStack(cdk.Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        cfg: EnvConfig,
        alb: elbv2.ApplicationLoadBalancer,
        target_group: elbv2.ApplicationTargetGroup,
        service: ecs.FargateService,
        db: rds.DatabaseInstance,
        **kwargs: Any,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        topic = sns.Topic(self, "Alarms", topic_name=f"{cfg.prefix}-alarms")
        topic.add_subscription(subs.EmailSubscription(cfg.alarm_email))
        action = cw_actions.SnsAction(topic)
        tg = elbv2.HttpCodeTarget

        def alarm(
            name: str,
            metric: cw.IMetric,
            threshold: float,
            *,
            periods: int = 1,
            to_alarm: int | None = None,
            op: cw.ComparisonOperator = cw.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
            missing: cw.TreatMissingData = cw.TreatMissingData.NOT_BREACHING,
        ) -> None:
            a = cw.Alarm(
                self,
                name,
                alarm_name=f"{cfg.prefix}-{name}",
                metric=metric,
                threshold=threshold,
                evaluation_periods=periods,
                datapoints_to_alarm=to_alarm,
                comparison_operator=op,
                treat_missing_data=missing,
            )
            a.add_alarm_action(action)
            a.add_ok_action(action)

        alarm("api-5xx", alb.metrics.http_code_target(tg.TARGET_5XX_COUNT, period=M5, statistic="Sum"), 5)
        alarm(
            "api-p95-latency",
            alb.metrics.target_response_time(period=M1, statistic="p95"),
            1,
            periods=5,
            to_alarm=3,
            op=cw.ComparisonOperator.GREATER_THAN_THRESHOLD,
        )
        alarm(
            "api-unhealthy",
            target_group.metrics.unhealthy_host_count(period=M1, statistic="Maximum"),
            1,
            periods=3,
        )
        alarm(
            "api-no-tasks",
            service.metric_cpu_utilization(period=M1, statistic="SampleCount"),
            1,
            periods=3,
            op=cw.ComparisonOperator.LESS_THAN_THRESHOLD,
            missing=cw.TreatMissingData.BREACHING,
        )
        alarm(
            "db-cpu",
            db.metric_cpu_utilization(period=M5, statistic="Average"),
            80,
            periods=3,
            op=cw.ComparisonOperator.GREATER_THAN_THRESHOLD,
        )
        alarm(
            "db-storage",
            db.metric_free_storage_space(period=M5, statistic="Minimum"),
            2 * 1024**3,
            op=cw.ComparisonOperator.LESS_THAN_THRESHOLD,
        )
