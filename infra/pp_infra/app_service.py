import json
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
from aws_cdk import aws_scheduler as scheduler
from aws_cdk import aws_secretsmanager as secretsmanager
from aws_cdk import aws_servicediscovery as servicediscovery
from aws_cdk import aws_ses as ses
from aws_cdk import aws_ssm as ssm
from aws_cdk import custom_resources as cr
from constructs import Construct

from pp_infra.auth import INVITE_VALID_DAYS, AuthStack
from pp_infra.config import EnvConfig
from pp_infra.data import DOCUMENT_UPLOAD_PREFIX, MEDIA_PREFIXES, SCANNED_PREFIXES, DataStack

ORIGIN_HEADER = "X-Origin-Verify"
APPLICATION_RETENTION_DAYS = 180
PURGE_COMMAND = ["python", "-m", "app.cli", "purge-applications"]
# ECS task group of the scheduled purge task; PpMonitoring matches stopped tasks on it.
PURGE_TASK_GROUP = "purge-applications"
# Transactional email (agreements spec section 6) is sent from this local part of the domain.
EMAIL_FROM_LOCAL_PART = "no-reply"
# Paths CloudFront and the load balancer send to the public site (spec 5a, section 9; spec 12,
# section 9.11). One listener rule per tuple: a rule allows at most five condition values in
# total, and the origin header is one of them. Priorities 5, 6, 7... stay below the API rule (10),
# so there can be at most five tuples. Every page the site serves must be matched here, or in AWS
# its path falls through to the app (tests/test_site_paths.py checks the site's routes).
# `/site-assets/*` is the site's own stylesheet, script, fonts and fixed photos (the files under
# `public-site/public/site-assets`): without it every page would arrive unstyled.
SITE_PATHS = (
    ("/to-rent*", "/property/*"),
    ("/sitemap.xml", "/robots.txt", "/site-assets/*"),
    ("/for-letting-agents", "/terms"),
)
SITE_PORT = 3000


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
        site_repo: ecr.IRepository,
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

        # Key for the salted hash of reporters' IP addresses (public "Report this listing").
        report_salt = secretsmanager.Secret(
            self,
            "ReportIpSalt",
            secret_name=f"{cfg.prefix}/report-ip-salt",
            description="Key for hashing the IP address of people who report a listing",
            generate_secret_string=secretsmanager.SecretStringGenerator(
                exclude_punctuation=True, password_length=48
            ),
        )

        # --- Containers -------------------------------------------------------------------------
        self.cluster = ecs.Cluster(self, "Cluster", cluster_name=cfg.prefix, vpc=vpc)
        # Private DNS so the public site reaches the API inside the VPC (api.<prefix>.internal).
        namespace = self.cluster.add_default_cloud_map_namespace(
            name=f"{cfg.prefix}.internal", vpc=vpc, use_for_service_connect=False
        )
        log_group = logs.LogGroup(
            self,
            "ApiLogs",
            log_group_name=f"/{cfg.prefix}/api",
            retention=logs.RetentionDays.ONE_MONTH,
            removal_policy=cdk.RemovalPolicy.DESTROY,
        )
        # Amazon SES: the domain identity, verified by DKIM records in the hosted zone. A new account
        # is in the SES sandbox until production access is granted (runbook).
        email_identity = ses.EmailIdentity(
            self,
            "EmailIdentity",
            identity=ses.Identity.public_hosted_zone(
                route53.PublicHostedZone.from_public_hosted_zone_attributes(
                    self, "EmailZone", hosted_zone_id=cfg.hosted_zone_id, zone_name=cfg.domain_name
                )
            ),
        )
        email_from = f"{EMAIL_FROM_LOCAL_PART}@{cfg.domain_name}"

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
            # Agency onboarding (spec 12). An invite lasts as long as the sign-in pool's temporary
            # password (D18): one constant sets both, so they cannot differ.
            "PP_INVITE_VALID_DAYS": str(INVITE_VALID_DAYS),
            "PP_TERMS_VERSION": cfg.terms_version,
        }
        # Left out while empty: the app then says "Contact support." with no address (D42).
        if cfg.support_email:
            common_env["PP_SUPPORT_EMAIL"] = cfg.support_email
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
            environment={
                **common_env,
                "PP_MEDIA_BUCKET": data.media_bucket.bucket_name,
                "PP_MEDIA_PUBLIC_BASE_URL": f"https://{cfg.web_host}/media",
                "PP_APPLICATION_RETENTION_DAYS": str(APPLICATION_RETENTION_DAYS),
                "PP_DOCUMENTS_BUCKET": data.documents_bucket.bucket_name,
                "PP_DOCUMENT_SCANNER": "guardduty",
                "PP_EMAIL_SENDER": "ses",
                "PP_EMAIL_FROM": email_from,
            },
            secrets={
                "PP_DATABASE_SECRET": ecs.Secret.from_secrets_manager(data.db_app_secret),
                "PP_REPORT_IP_SALT": ecs.Secret.from_secrets_manager(report_salt),
            },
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
                # The settings refuse to load outside local without it (CLI commands included).
                "PP_REPORT_IP_SALT": ecs.Secret.from_secrets_manager(report_salt),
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

        # Listing photos: object access on the three key prefixes only; no ListBucket, no bucket-level
        # actions. Erasure disables the Cognito user after commit.
        api_task.task_role.add_to_principal_policy(
            iam.PolicyStatement(
                sid="MediaObjects",
                actions=["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
                resources=[data.media_bucket.arn_for_objects(f"{prefix}*") for prefix in MEDIA_PREFIXES],
            )
        )
        # Agreement documents, message attachments and evidence: upload (presigned POST, signed by
        # this role) and read incoming/, put the checked bytes to and read agreements/, messages/ and
        # evidence/, read GuardDuty's tag. Never delete (jobs role only).
        api_task.task_role.add_to_principal_policy(
            iam.PolicyStatement(
                sid="DocumentObjects",
                actions=["s3:GetObject", "s3:PutObject"],
                resources=[
                    data.documents_bucket.arn_for_objects(f"{p}*")
                    for p in (DOCUMENT_UPLOAD_PREFIX, *SCANNED_PREFIXES)
                ],
            )
        )
        api_task.task_role.add_to_principal_policy(
            iam.PolicyStatement(
                sid="DocumentScanResult",
                actions=["s3:GetObjectTagging"],
                resources=[data.documents_bucket.arn_for_objects(f"{p}*") for p in SCANNED_PREFIXES],
            )
        )

        # Notification email: from the API, and from the jobs task for rent reminders (rent spec 6b).
        def send_email() -> iam.PolicyStatement:
            return iam.PolicyStatement(
                sid="SendEmail",
                actions=["ses:SendEmail"],
                resources=[
                    f"arn:{self.partition}:ses:{self.region}:{self.account}:identity/{email_identity.email_identity_name}"
                ],
                conditions={"StringEquals": {"ses:FromAddress": email_from}},
            )

        api_task.task_role.add_to_principal_policy(send_email())
        api_task.task_role.add_to_principal_policy(
            iam.PolicyStatement(
                sid="EraseDisablesUser",
                actions=["cognito-idp:AdminDisableUser"],
                resources=[auth.user_pool.user_pool_arn],
            )
        )

        service_sg = ec2.SecurityGroup(self, "ServiceSg", vpc=vpc, description="API tasks")
        migrate_sg = ec2.SecurityGroup(self, "MigrateSg", vpc=vpc, description="Migration task")

        jobs_sg = ec2.SecurityGroup(self, "JobsSg", vpc=vpc, description="Scheduled jobs - database only")
        ec2.CfnSecurityGroupIngress(
            self,
            "DbFromJobs",
            group_id=data.db_sg.security_group_id,
            source_security_group_id=jobs_sg.security_group_id,
            ip_protocol="tcp",
            from_port=5432,
            to_port=5432,
            description="Postgres from jobs",
        )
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
            cloud_map_options=ecs.CloudMapOptions(
                name="api",
                cloud_map_namespace=namespace,
                dns_record_type=servicediscovery.DnsRecordType.A,
                dns_ttl=cdk.Duration.seconds(10),
            ),
        )

        # --- Public marketplace site --------------------------------------------------------------
        # No database, no Redis, no secrets and no AWS permissions: it calls the API only.
        site_logs = logs.LogGroup(
            self,
            "SiteLogs",
            log_group_name=f"/{cfg.prefix}/site",
            retention=logs.RetentionDays.ONE_MONTH,
            removal_policy=cdk.RemovalPolicy.DESTROY,
        )
        site_tag = ssm.StringParameter.value_for_string_parameter(self, cfg.site_image_tag_param)
        site_task = ecs.FargateTaskDefinition(
            self,
            "SiteTask",
            family=f"{cfg.prefix}-public-site",
            cpu=256,
            memory_limit_mib=512,
            runtime_platform=platform,
        )
        site_task.add_container(
            "site",
            container_name="site",
            image=ecs.ContainerImage.from_ecr_repository(site_repo, tag=site_tag),
            port_mappings=[ecs.PortMapping(container_port=SITE_PORT)],
            environment={
                "MARKETPLACE_API_URL": f"http://api.{cfg.prefix}.internal:8000",
                "SITE_URL": f"https://{cfg.web_host}",
                "APP_URL": f"https://{cfg.web_host}",
            },
            logging=ecs.LogDrivers.aws_logs(stream_prefix="site", log_group=site_logs),
            health_check=ecs.HealthCheck(
                command=[
                    "CMD-SHELL",
                    f"wget -q -O /dev/null http://127.0.0.1:{SITE_PORT}/robots.txt || exit 1",
                ],
                interval=cdk.Duration.seconds(30),
                timeout=cdk.Duration.seconds(5),
                retries=3,
                start_period=cdk.Duration.seconds(30),
            ),
        )
        site_sg = ec2.SecurityGroup(self, "SiteSg", vpc=vpc, description="Public site tasks - API only")
        service_sg.add_ingress_rule(site_sg, ec2.Port.tcp(8000), "API from the public site")
        self.site_service = ecs.FargateService(
            self,
            "SiteService",
            service_name=f"{cfg.prefix}-public-site",
            cluster=self.cluster,
            task_definition=site_task,
            desired_count=desired_count,
            vpc_subnets=private,
            security_groups=[site_sg],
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
        alb_sg.add_egress_rule(site_sg, ec2.Port.tcp(SITE_PORT), "Public site tasks only")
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
        site_sg.add_ingress_rule(alb_sg, ec2.Port.tcp(SITE_PORT), "Public site from ALB")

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
        self.site_target_group = elbv2.ApplicationTargetGroup(
            self,
            "SiteTargets",
            vpc=vpc,
            port=SITE_PORT,
            protocol=elbv2.ApplicationProtocol.HTTP,
            target_type=elbv2.TargetType.IP,
            targets=[self.site_service],
            deregistration_delay=cdk.Duration.seconds(30),
            health_check=elbv2.HealthCheck(
                path="/robots.txt", healthy_threshold_count=2, interval=cdk.Duration.seconds(15)
            ),
        )
        origin_header = elbv2.ListenerCondition.http_header(
            ORIGIN_HEADER, [self.origin_secret.secret_value.unsafe_unwrap()]
        )
        # Before the API rule (priority 10), which matches every path from CloudFront.
        for n, paths in enumerate(SITE_PATHS):
            listener.add_action(
                f"SiteFromCloudFront{n + 1}",
                priority=5 + n,
                conditions=[origin_header, elbv2.ListenerCondition.path_patterns(list(paths))],
                action=elbv2.ListenerAction.forward([self.site_target_group]),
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

        # --- Scheduled jobs --------------------------------------------------------------------------
        # Daily retention purge (spec 5.6; agreements spec section 8): a task definition of its own,
        # because its role is the only one that may delete agreement documents and message attachments
        # (messages spec 10.3). Same image, settings
        # and secrets as the API, no web server and no health check. It also sends rent reminders, so
        # it has the email settings and the same SES permission as the API (rent spec 6b).
        jobs_task = ecs.FargateTaskDefinition(
            self,
            "JobsTask",
            family=f"{cfg.prefix}-jobs",
            cpu=256,
            memory_limit_mib=512,
            runtime_platform=platform,
        )
        jobs_task.add_container(
            "jobs",
            container_name="jobs",
            image=image,
            command=PURGE_COMMAND,
            environment={
                **common_env,
                "PP_APPLICATION_RETENTION_DAYS": str(APPLICATION_RETENTION_DAYS),
                "PP_DOCUMENTS_BUCKET": data.documents_bucket.bucket_name,
                # Rent reminders (rent spec 6b) are emailed by the daily job.
                "PP_EMAIL_SENDER": "ses",
                "PP_EMAIL_FROM": email_from,
            },
            secrets={
                "PP_DATABASE_SECRET": ecs.Secret.from_secrets_manager(data.db_app_secret),
                "PP_REPORT_IP_SALT": ecs.Secret.from_secrets_manager(report_salt),
            },
            logging=ecs.LogDrivers.aws_logs(stream_prefix="jobs", log_group=log_group),
        )
        jobs_task.task_role.add_to_principal_policy(
            iam.PolicyStatement(
                sid="PurgeAgreementDocuments",
                actions=["s3:DeleteObject"],
                resources=[data.documents_bucket.arn_for_objects(f"{p}*") for p in SCANNED_PREFIXES],
            )
        )
        jobs_task.task_role.add_to_principal_policy(send_email())
        self.jobs_schedule_group_name = f"{cfg.prefix}-jobs"
        jobs_group = scheduler.CfnScheduleGroup(self, "JobsGroup", name=self.jobs_schedule_group_name)
        schedule_role = iam.Role(
            self,
            "PurgeScheduleRole",
            description="EventBridge Scheduler - run the purge-applications jobs task",
            assumed_by=iam.ServicePrincipal(
                "scheduler.amazonaws.com",
                conditions={"StringEquals": {"aws:SourceAccount": self.account}},
            ),
        )
        schedule_role.add_to_policy(
            iam.PolicyStatement(
                actions=["ecs:RunTask"],
                resources=[
                    f"arn:{self.partition}:ecs:{self.region}:{self.account}:task-definition/{cfg.prefix}-jobs:*"
                ],
                conditions={"ArnEquals": {"ecs:cluster": self.cluster.cluster_arn}},
            )
        )
        assert jobs_task.execution_role is not None
        schedule_role.add_to_policy(
            iam.PolicyStatement(
                actions=["iam:PassRole"],
                resources=[jobs_task.task_role.role_arn, jobs_task.execution_role.role_arn],
                conditions={"StringEquals": {"iam:PassedToService": "ecs-tasks.amazonaws.com"}},
            )
        )
        purge = scheduler.CfnSchedule(
            self,
            "PurgeApplications",
            name=f"{cfg.prefix}-purge-applications",
            group_name=self.jobs_schedule_group_name,
            description="Daily erasure of personal data on expired rejected and withdrawn applications",
            schedule_expression="cron(0 3 * * ? *)",
            schedule_expression_timezone="Europe/London",
            flexible_time_window=scheduler.CfnSchedule.FlexibleTimeWindowProperty(mode="OFF"),
            state="ENABLED",
            target=scheduler.CfnSchedule.TargetProperty(
                arn=self.cluster.cluster_arn,
                role_arn=schedule_role.role_arn,
                input=json.dumps({"containerOverrides": [{"name": "jobs", "command": PURGE_COMMAND}]}),
                retry_policy=scheduler.CfnSchedule.RetryPolicyProperty(
                    maximum_retry_attempts=2, maximum_event_age_in_seconds=3600
                ),
                ecs_parameters=scheduler.CfnSchedule.EcsParametersProperty(
                    task_definition_arn=jobs_task.task_definition_arn,
                    launch_type="FARGATE",
                    platform_version="LATEST",
                    task_count=1,
                    group=PURGE_TASK_GROUP,
                    network_configuration=scheduler.CfnSchedule.NetworkConfigurationProperty(
                        awsvpc_configuration=scheduler.CfnSchedule.AwsVpcConfigurationProperty(
                            subnets=vpc.select_subnets(
                                subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS
                            ).subnet_ids,
                            security_groups=[jobs_sg.security_group_id],
                            assign_public_ip="DISABLED",
                        )
                    ),
                ),
            ),
        )
        purge.add_dependency(jobs_group)

        cdk.CfnOutput(self, "ClusterName", value=self.cluster.cluster_name)
        cdk.CfnOutput(self, "ServiceName", value=self.service.service_name)
        cdk.CfnOutput(self, "SiteServiceName", value=self.site_service.service_name)
        cdk.CfnOutput(self, "MigrateTaskFamily", value=f"{cfg.prefix}-migrate")
        cdk.CfnOutput(self, "MigrateSecurityGroupId", value=migrate_sg.security_group_id)

        cdk.CfnOutput(self, "ApiTaskFamily", value=f"{cfg.prefix}-api")
        cdk.CfnOutput(self, "JobsTaskFamily", value=f"{cfg.prefix}-jobs")
        cdk.CfnOutput(self, "JobsSecurityGroupId", value=jobs_sg.security_group_id)
        cdk.CfnOutput(self, "PurgeScheduleName", value=purge.name or "")
        cdk.CfnOutput(
            self,
            "PrivateSubnetIds",
            value=",".join(vpc.select_subnets(subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS).subnet_ids),
        )
