from typing import Any

import aws_cdk as cdk
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_elasticache as elasticache
from aws_cdk import aws_guardduty as guardduty
from aws_cdk import aws_iam as iam
from aws_cdk import aws_rds as rds
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct

from pp_infra.config import EnvConfig

# Every key the app writes starts with one of these (backend app/listings/media_keys.py).
MEDIA_PREFIXES = ("uploads/", "private/", "public/")
# Agreement documents (backend app/agreements/files.py): browser uploads land in incoming/ and
# expire after a day; confirmed files live under agreements/, the prefix GuardDuty scans.
DOCUMENT_UPLOAD_PREFIX = "incoming/"
DOCUMENT_PREFIX = "agreements/"
# Message attachments (backend app/messages/attachments.py, messages spec D6) share the bucket and
# the incoming/ prefix; confirmed files live under messages/, which GuardDuty scans as well.
MESSAGE_PREFIX = "messages/"
# Issue and complaint evidence (backend app/evidence/files.py, spec 8a section 7) shares the bucket
# and the incoming/ prefix too; cleaned files and their thumbnails live under evidence/, also scanned.
EVIDENCE_PREFIX = "evidence/"
SCANNED_PREFIXES = (DOCUMENT_PREFIX, MESSAGE_PREFIX, EVIDENCE_PREFIX)


class DataStack(cdk.Stack):
    def __init__(
        self, scope: Construct, construct_id: str, *, cfg: EnvConfig, vpc: ec2.IVpc, **kwargs: Any
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        private = ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS)
        is_dev = cfg.env == "dev"

        self.db_sg = ec2.SecurityGroup(
            self,
            "DbSg",
            vpc=vpc,
            description="Postgres - app and migration tasks only",
            allow_all_outbound=False,
        )
        self.redis_sg = ec2.SecurityGroup(
            self, "RedisSg", vpc=vpc, description="Redis - app tasks only", allow_all_outbound=False
        )

        engine = rds.DatabaseInstanceEngine.postgres(version=rds.PostgresEngineVersion.VER_16_6)
        params = rds.ParameterGroup(self, "DbParams", engine=engine, parameters={"rds.force_ssl": "1"})
        self.db = rds.DatabaseInstance(
            self,
            "Db",
            engine=engine,
            instance_type=ec2.InstanceType.of(ec2.InstanceClass.BURSTABLE4_GRAVITON, ec2.InstanceSize.MICRO),
            vpc=vpc,
            vpc_subnets=private,
            security_groups=[self.db_sg],
            database_name="pp",
            # The RDS master login is app_migrator: RLS policies are written TO app_migrator and
            # the master (rds_superuser, CREATEROLE) can ALTER ROLE app_user ... PASSWORD.
            credentials=rds.Credentials.from_generated_secret(
                "app_migrator", secret_name=f"{cfg.prefix}/db/migrator"
            ),
            parameter_group=params,
            allocated_storage=20,
            max_allocated_storage=50,
            storage_type=rds.StorageType.GP3,
            storage_encrypted=True,
            multi_az=False,
            backup_retention=cdk.Duration.days(7),
            deletion_protection=False,
            removal_policy=cdk.RemovalPolicy.SNAPSHOT,
            cloudwatch_logs_exports=["postgresql"],
            publicly_accessible=False,
            iam_authentication=False,
            enable_performance_insights=False,
        )
        assert self.db.secret is not None
        self.db_migrator_secret = self.db.secret

        self.db_app_secret = secretsmanager.Secret(
            self,
            "AppUserSecret",
            secret_name=f"{cfg.prefix}/db/app-user",
            description="Runtime database login for app_user",
            generate_secret_string=secretsmanager.SecretStringGenerator(
                secret_string_template=cdk.Stack.of(self).to_json_string(
                    {
                        "username": "app_user",
                        "host": self.db.db_instance_endpoint_address,
                        "port": self.db.db_instance_endpoint_port,
                        "dbname": "pp",
                    }
                ),
                generate_string_key="password",
                exclude_punctuation=True,
                password_length=32,
            ),
        )

        subnets = elasticache.CfnSubnetGroup(
            self,
            "RedisSubnets",
            description="pp redis private subnets",
            subnet_ids=vpc.select_subnets(subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS).subnet_ids,
        )
        redis = elasticache.CfnReplicationGroup(
            self,
            "Redis",
            replication_group_description=f"{cfg.prefix} sessions",
            engine="redis",
            engine_version="7.1",
            cache_node_type="cache.t4g.micro",
            num_cache_clusters=1,
            automatic_failover_enabled=False,
            transit_encryption_enabled=True,
            at_rest_encryption_enabled=True,
            cache_subnet_group_name=subnets.ref,
            security_group_ids=[self.redis_sg.security_group_id],
        )
        self.redis_url = (
            f"rediss://{redis.attr_primary_end_point_address}:{redis.attr_primary_end_point_port}/0"
        )

        # --- Listing photos -----------------------------------------------------------------------
        # Private bucket. The browser uploads to uploads/ with a presigned POST; the API writes
        # private/ and public/. CloudFront (PpWeb) reads public/ only, through OAC.
        self.media_bucket = s3.Bucket(
            self,
            "Media",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            versioned=False,
            object_ownership=s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
            removal_policy=cdk.RemovalPolicy.DESTROY,
            auto_delete_objects=True,
            cors=[
                s3.CorsRule(
                    allowed_methods=[s3.HttpMethods.POST],
                    # Dev only: the laptop app (npm run dev) uploads photos straight to the bucket.
                    allowed_origins=[f"https://{cfg.web_host}", *([cfg.local_app_origin] if is_dev else [])],
                    allowed_headers=["*"],
                    max_age=3000,
                )
            ],
            lifecycle_rules=[
                s3.LifecycleRule(id="expire-uploads", prefix="uploads/", expiration=cdk.Duration.days(1)),
                s3.LifecycleRule(
                    id="abort-incomplete-multipart",
                    abort_incomplete_multipart_upload_after=cdk.Duration.days(1),
                ),
            ],
        )
        # Written here, not by the CloudFront origin in PpWeb: an OAC origin on a bucket from another
        # stack would put the distribution id into this stack's bucket policy (PpData -> PpWeb) while
        # PpWeb already reads the bucket (PpWeb -> PpData), a dependency cycle. The distribution id is
        # therefore matched by wildcard within this account; the grant covers public/* only, which
        # holds published listing photos that are public by design.
        self.media_bucket.add_to_resource_policy(
            iam.PolicyStatement(
                sid="CloudFrontReadsPublicPhotosOnly",
                principals=[iam.ServicePrincipal("cloudfront.amazonaws.com")],
                actions=["s3:GetObject"],
                resources=[self.media_bucket.arn_for_objects("public/*")],
                conditions={
                    "StringEquals": {"AWS:SourceAccount": self.account},
                    "ArnLike": {
                        "AWS:SourceArn": f"arn:{self.partition}:cloudfront::{self.account}:distribution/*"
                    },
                },
            )
        )
        cdk.CfnOutput(self, "MediaBucketName", value=self.media_bucket.bucket_name)

        # --- Agreement documents (agreements spec section 7) --------------------------------------
        # Separate from the media bucket and never behind CloudFront. Retained on stack deletion:
        # signed agreements have a legal retention period; only the daily job deletes them.
        self.documents_bucket = s3.Bucket(
            self,
            "Documents",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            versioned=False,
            object_ownership=s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
            removal_policy=cdk.RemovalPolicy.RETAIN,
            cors=[
                s3.CorsRule(
                    allowed_methods=[s3.HttpMethods.POST],
                    allowed_origins=[f"https://{cfg.web_host}", *([cfg.local_app_origin] if is_dev else [])],
                    allowed_headers=["*"],
                    max_age=3000,
                )
            ],
            lifecycle_rules=[
                s3.LifecycleRule(
                    id="expire-incoming", prefix=DOCUMENT_UPLOAD_PREFIX, expiration=cdk.Duration.days(1)
                ),
                s3.LifecycleRule(
                    id="abort-incomplete-multipart",
                    abort_incomplete_multipart_upload_after=cdk.Duration.days(1),
                ),
            ],
        )
        # GuardDuty Malware Protection for S3 scans each new object under agreements/, messages/ and evidence/
        # and writes its result to the GuardDutyMalwareScanStatus object tag, which the app reads. The
        # role follows the GuardDuty user guide's policy for a bucket with SSE-S3 (re-check it before
        # the first deploy: see the runbook).
        scan_role = iam.Role(
            self,
            "MalwareScanRole",
            description="GuardDuty Malware Protection - scan and tag agreement documents",
            # Only this account's GuardDuty may assume it (confused deputy protection).
            assumed_by=iam.ServicePrincipal(
                "malware-protection-plan.guardduty.amazonaws.com",
                conditions={"StringEquals": {"aws:SourceAccount": self.account}},
            ),
        )
        rule_arn = (
            f"arn:{self.partition}:events:{self.region}:{self.account}"
            ":rule/DO-NOT-DELETE-AmazonGuardDutyMalwareProtectionS3*"
        )
        scan_role.add_to_policy(
            iam.PolicyStatement(
                sid="AllowManagedRuleToSendS3EventsToGuardDuty",
                actions=["events:PutRule", "events:DeleteRule", "events:PutTargets", "events:RemoveTargets"],
                resources=[rule_arn],
                conditions={
                    "StringLike": {"events:ManagedBy": "malware-protection-plan.guardduty.amazonaws.com"}
                },
            )
        )
        scan_role.add_to_policy(
            iam.PolicyStatement(
                sid="AllowGuardDutyToMonitorEventBridgeManagedRule",
                actions=["events:DescribeRule", "events:ListTargetsByRule"],
                resources=[rule_arn],
            )
        )
        scan_role.add_to_policy(
            iam.PolicyStatement(
                sid="AllowPostScanTag",
                actions=[
                    "s3:PutObjectTagging",
                    "s3:GetObjectTagging",
                    "s3:PutObjectVersionTagging",
                    "s3:GetObjectVersionTagging",
                ],
                resources=[self.documents_bucket.arn_for_objects(f"{p}*") for p in SCANNED_PREFIXES],
            )
        )
        scan_role.add_to_policy(
            iam.PolicyStatement(
                sid="AllowEnableS3EventBridgeEvents",
                actions=["s3:PutBucketNotification", "s3:GetBucketNotification"],
                resources=[self.documents_bucket.bucket_arn],
            )
        )
        scan_role.add_to_policy(
            iam.PolicyStatement(
                sid="AllowPutValidationObject",
                actions=["s3:PutObject"],
                resources=[
                    self.documents_bucket.arn_for_objects("malware-protection-resource-validation-object")
                ],
            )
        )
        scan_role.add_to_policy(
            iam.PolicyStatement(
                sid="AllowCheckBucketOwnership",
                actions=["s3:ListBucket"],
                resources=[self.documents_bucket.bucket_arn],
            )
        )
        scan_role.add_to_policy(
            iam.PolicyStatement(
                sid="AllowMalwareScan",
                actions=["s3:GetObject", "s3:GetObjectVersion"],
                resources=[self.documents_bucket.arn_for_objects(f"{p}*") for p in SCANNED_PREFIXES],
            )
        )
        plan = guardduty.CfnMalwareProtectionPlan(
            self,
            "DocumentsMalwareProtection",
            role=scan_role.role_arn,
            protected_resource=guardduty.CfnMalwareProtectionPlan.CFNProtectedResourceProperty(
                s3_bucket=guardduty.CfnMalwareProtectionPlan.S3BucketProperty(
                    bucket_name=self.documents_bucket.bucket_name,
                    object_prefixes=list(SCANNED_PREFIXES),
                )
            ),
            actions=guardduty.CfnMalwareProtectionPlan.CFNActionsProperty(
                tagging=guardduty.CfnMalwareProtectionPlan.CFNTaggingProperty(status="ENABLED")
            ),
        )
        plan.node.add_dependency(scan_role)
        cdk.CfnOutput(self, "DocumentsBucketName", value=self.documents_bucket.bucket_name)
