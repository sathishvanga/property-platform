from typing import Any

import aws_cdk as cdk
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_elasticache as elasticache
from aws_cdk import aws_rds as rds
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct

from pp_infra.config import EnvConfig


class DataStack(cdk.Stack):
    def __init__(
        self, scope: Construct, construct_id: str, *, cfg: EnvConfig, vpc: ec2.IVpc, **kwargs: Any
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        private = ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS)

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
