from typing import Any

import aws_cdk as cdk
from aws_cdk import aws_certificatemanager as acm
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_ecr as ecr
from aws_cdk import aws_ecs as ecs
from aws_cdk import aws_elasticloadbalancingv2 as elbv2
from aws_cdk import aws_iam as iam
from aws_cdk import aws_logs as logs
from aws_cdk import aws_route53 as route53
from aws_cdk import aws_route53_targets as targets
from aws_cdk import aws_secretsmanager as secretsmanager
from aws_cdk import aws_ssm as ssm
from aws_cdk import custom_resources as cr
from constructs import Construct

from pp_infra.auth import AuthStack
from pp_infra.config import EnvConfig
from pp_infra.data import DataStack

ORIGIN_HEADER = "X-Origin-Verify"


class AppStack(cdk.Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        cfg: EnvConfig,
        vpc: ec2.IVpc,
        data: DataStack,
        auth: AuthStack,
        repo: ecr.IRepository,
        **kwargs: Any,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        # First install: app_user is NOLOGIN until the migrate task runs, so the readiness check
        # cannot pass. Deploy with `-c apiDesiredCount=0`, run the migration, then deploy normally.
        raw_count = self.node.try_get_context("apiDesiredCount")
        try:
            desired_count = 1 if raw_count is None else int(str(raw_count))
        except ValueError:
            desired_count = -1
        if desired_count < 0:
            raise ValueError(f"apiDesiredCount must be an integer >= 0, got {raw_count!r}")
        private = ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS)
        zone = route53.HostedZone.from_hosted_zone_attributes(
            self, "Zone", hosted_zone_id=cfg.hosted_zone_id, zone_name=cfg.domain_name
        )

        self.origin_secret = secretsmanager.Secret(
            self,
            "OriginVerify",
            secret_name=f"{cfg.prefix}/origin-verify",
            description="Shared header value proving a request came through CloudFront",
            generate_secret_string=secretsmanager.SecretStringGenerator(
                exclude_punctuation=True, password_length=40
            ),
        )

        # --- Containers -------------------------------------------------------------------------
        self.cluster = ecs.Cluster(self, "Cluster", cluster_name=cfg.prefix, vpc=vpc)
        log_group = logs.LogGroup(
            self,
            "ApiLogs",
            log_group_name=f"/{cfg.prefix}/api",
            retention=logs.RetentionDays.ONE_MONTH,
            removal_policy=cdk.RemovalPolicy.DESTROY,
        )
        image_tag = ssm.StringParameter.value_for_string_parameter(self, cfg.image_tag_param)
        image = ecs.ContainerImage.from_ecr_repository(repo, tag=image_tag)
        common_env = {
            "PP_ENV": cfg.env,
            "PP_APP_BASE_URL": f"https://{cfg.web_host}",
            "PP_REDIS_URL": data.redis_url,
            "PP_TRUSTED_PROXY_HOPS": "2",  # CloudFront -> ALB -> ECS
            "PP_COGNITO_REGION": cfg.region,
            "PP_COGNITO_USER_POOL_ID": auth.user_pool.user_pool_id,
            "PP_COGNITO_CLIENT_ID": auth.client.user_pool_client_id,
            "PP_COGNITO_DOMAIN": auth.domain_url,
        }
        platform = ecs.RuntimePlatform(
            cpu_architecture=ecs.CpuArchitecture.ARM64,
            operating_system_family=ecs.OperatingSystemFamily.LINUX,
        )

        api_task = ecs.FargateTaskDefinition(
            self,
            "ApiTask",
            family=f"{cfg.prefix}-api",
            cpu=512,
            memory_limit_mib=1024,
            runtime_platform=platform,
        )
        api_task.add_container(
            "api",
            container_name="api",
            image=image,
            port_mappings=[ecs.PortMapping(container_port=8000)],
            environment=common_env,
            secrets={"PP_DATABASE_SECRET": ecs.Secret.from_secrets_manager(data.db_app_secret)},
            logging=ecs.LogDrivers.aws_logs(stream_prefix="api", log_group=log_group),
            # The slim image has no curl; liveness only (readiness needs the DB login, see desired count).
            health_check=ecs.HealthCheck(
                command=[
                    "CMD",
                    "python",
                    "-c",
                    "import urllib.request;"
                    " urllib.request.urlopen('http://127.0.0.1:8000/api/health/live', timeout=3)",
                ],
                interval=cdk.Duration.seconds(30),
                timeout=cdk.Duration.seconds(5),
                retries=3,
                start_period=cdk.Duration.seconds(60),
            ),
        )

        migrate_task = ecs.FargateTaskDefinition(
            self,
            "MigrateTask",
            family=f"{cfg.prefix}-migrate",
            cpu=256,
            memory_limit_mib=512,
            runtime_platform=platform,
        )
        migrate_task.add_container(
            "migrate",
            container_name="migrate",
            image=image,
            command=["sh", "-c", "alembic upgrade head && python -m app.cli set-app-user-password"],
            environment=common_env,
            secrets={
                "PP_MIGRATOR_DATABASE_SECRET": ecs.Secret.from_secrets_manager(data.db_migrator_secret),
                "PP_APP_USER_PASSWORD": ecs.Secret.from_secrets_manager(data.db_app_secret, "password"),
            },
            logging=ecs.LogDrivers.aws_logs(stream_prefix="migrate", log_group=log_group),
        )
        # API invites users; the migrate task runs `app.cli seed-agency` for the first admin.
        for task in (api_task, migrate_task):
            task.task_role.add_to_principal_policy(
                iam.PolicyStatement(
                    actions=["cognito-idp:AdminCreateUser", "cognito-idp:AdminGetUser"],
                    resources=[auth.user_pool.user_pool_arn],
                )
            )

        service_sg = ec2.SecurityGroup(self, "ServiceSg", vpc=vpc, description="API tasks")
        migrate_sg = ec2.SecurityGroup(self, "MigrateSg", vpc=vpc, description="Migration task")
        for name, sg in (("Service", service_sg), ("Migrate", migrate_sg)):
            ec2.CfnSecurityGroupIngress(
                self,
                f"DbFrom{name}",
                group_id=data.db_sg.security_group_id,
                source_security_group_id=sg.security_group_id,
                ip_protocol="tcp",
                from_port=5432,
                to_port=5432,
                description=f"Postgres from {name.lower()}",
            )
            ec2.CfnSecurityGroupIngress(
                self,
                f"RedisFrom{name}",
                group_id=data.redis_sg.security_group_id,
                source_security_group_id=sg.security_group_id,
                ip_protocol="tcp",
                from_port=6379,
                to_port=6379,
                description=f"Redis from {name.lower()}",
            )

        self.service = ecs.FargateService(
            self,
            "Service",
            service_name=f"{cfg.prefix}-api",
            cluster=self.cluster,
            task_definition=api_task,
            desired_count=desired_count,
            vpc_subnets=private,
            security_groups=[service_sg],
            assign_public_ip=False,
            circuit_breaker=ecs.DeploymentCircuitBreaker(enable=True, rollback=True),
            min_healthy_percent=100,
            max_healthy_percent=200,
            health_check_grace_period=cdk.Duration.seconds(60),
        )

        # --- Load balancer (CloudFront only) -------------------------------------------------------
        cf_prefix_list = cr.AwsCustomResource(
            self,
            "CloudFrontPrefixList",
            on_update=cr.AwsSdkCall(
                service="EC2",
                action="describeManagedPrefixLists",
                parameters={
                    "Filters": [
                        {
                            "Name": "prefix-list-name",
                            "Values": ["com.amazonaws.global.cloudfront.origin-facing"],
                        }
                    ]
                },
                physical_resource_id=cr.PhysicalResourceId.of("cloudfront-origin-facing"),
                output_paths=["PrefixLists.0.PrefixListId"],
            ),
            policy=cr.AwsCustomResourcePolicy.from_sdk_calls(
                resources=cr.AwsCustomResourcePolicy.ANY_RESOURCE
            ),
            install_latest_aws_sdk=False,
        )
        alb_sg = ec2.SecurityGroup(
            self,
            "AlbSg",
            vpc=vpc,
            description="ALB - CloudFront origin-facing only",
            allow_all_outbound=False,
        )
        alb_sg.add_egress_rule(service_sg, ec2.Port.tcp(8000), "API tasks only")
        ec2.CfnSecurityGroupIngress(
            self,
            "AlbFromCloudFront",
            group_id=alb_sg.security_group_id,
            source_prefix_list_id=cf_prefix_list.get_response_field("PrefixLists.0.PrefixListId"),
            ip_protocol="tcp",
            from_port=443,
            to_port=443,
            description="HTTPS from CloudFront",
        )
        service_sg.add_ingress_rule(alb_sg, ec2.Port.tcp(8000), "API from ALB")

        self.alb = elbv2.ApplicationLoadBalancer(
            self,
            "Alb",
            load_balancer_name=f"{cfg.prefix}-alb",
            vpc=vpc,
            internet_facing=True,
            security_group=alb_sg,
            drop_invalid_header_fields=True,
        )
        cert = acm.Certificate(
            self,
            "OriginCert",
            domain_name=cfg.origin_host,
            validation=acm.CertificateValidation.from_dns(zone),
        )
        listener = self.alb.add_listener(
            "Https",
            port=443,
            protocol=elbv2.ApplicationProtocol.HTTPS,
            certificates=[cert],
            ssl_policy=elbv2.SslPolicy.RECOMMENDED_TLS,
            open=False,
            default_action=elbv2.ListenerAction.fixed_response(
                403, content_type="text/plain", message_body="Forbidden"
            ),
        )
        self.target_group = elbv2.ApplicationTargetGroup(
            self,
            "ApiTargets",
            vpc=vpc,
            port=8000,
            protocol=elbv2.ApplicationProtocol.HTTP,
            target_type=elbv2.TargetType.IP,
            targets=[self.service],
            deregistration_delay=cdk.Duration.seconds(30),
            health_check=elbv2.HealthCheck(
                path="/api/health/ready", healthy_threshold_count=2, interval=cdk.Duration.seconds(15)
            ),
        )
        listener.add_action(
            "FromCloudFront",
            priority=10,
            conditions=[
                elbv2.ListenerCondition.http_header(
                    ORIGIN_HEADER, [self.origin_secret.secret_value.unsafe_unwrap()]
                )
            ],
            action=elbv2.ListenerAction.forward([self.target_group]),
        )
        route53.ARecord(
            self,
            "OriginRecord",
            zone=zone,
            record_name=cfg.origin_host,
            target=route53.RecordTarget.from_alias(targets.LoadBalancerTarget(self.alb)),
        )

        cdk.CfnOutput(self, "ClusterName", value=self.cluster.cluster_name)
        cdk.CfnOutput(self, "ServiceName", value=self.service.service_name)
        cdk.CfnOutput(self, "MigrateTaskFamily", value=f"{cfg.prefix}-migrate")
        cdk.CfnOutput(self, "MigrateSecurityGroupId", value=migrate_sg.security_group_id)
        cdk.CfnOutput(
            self,
            "PrivateSubnetIds",
            value=",".join(vpc.select_subnets(subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS).subnet_ids),
        )
