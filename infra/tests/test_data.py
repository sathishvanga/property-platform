import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from pp_infra.config import EnvConfig
from pp_infra.data import DataStack
from pp_infra.network import NetworkStack


def build(cfg: EnvConfig) -> Template:
    app = cdk.App()
    env = cdk.Environment(account=cfg.account, region=cfg.region)
    net = NetworkStack(app, "Net", cfg=cfg, env=env)
    return Template.from_stack(DataStack(app, "Data", cfg=cfg, vpc=net.vpc, env=env))


def test_postgres_instance(cfg: EnvConfig) -> None:
    t = build(cfg)
    t.has_resource_properties(
        "AWS::RDS::DBInstance",
        {
            "Engine": "postgres",
            "EngineVersion": "16.6",
            "DBInstanceClass": "db.t4g.micro",
            "StorageEncrypted": True,
            "MultiAZ": False,
            "BackupRetentionPeriod": 7,
            "PubliclyAccessible": False,
            "DBName": "pp",
            "EnableCloudwatchLogsExports": ["postgresql"],
        },
    )
    t.has_resource("AWS::RDS::DBInstance", {"DeletionPolicy": "Snapshot"})
    t.has_resource_properties(
        "AWS::RDS::DBParameterGroup", {"Parameters": Match.object_like({"rds.force_ssl": "1"})}
    )


def test_secrets(cfg: EnvConfig) -> None:
    t = build(cfg)
    t.has_resource_properties(
        "AWS::SecretsManager::Secret",
        {
            "Name": "pp-dev/db/app-user",
            "GenerateSecretString": Match.object_like(
                {"GenerateStringKey": "password", "ExcludePunctuation": True}
            ),
        },
    )
    t.has_resource_properties("AWS::SecretsManager::Secret", {"Name": "pp-dev/db/migrator"})


def test_migrator_login_is_app_migrator(cfg: EnvConfig) -> None:
    # RLS policies are written TO app_migrator, so the RDS master login must carry that exact name.
    build(cfg).has_resource_properties(
        "AWS::SecretsManager::Secret",
        {
            "Name": "pp-dev/db/migrator",
            "GenerateSecretString": Match.object_like(
                {"SecretStringTemplate": '{"username":"app_migrator"}'}
            ),
        },
    )


def test_redis_encrypted(cfg: EnvConfig) -> None:
    build(cfg).has_resource_properties(
        "AWS::ElastiCache::ReplicationGroup",
        {
            "CacheNodeType": "cache.t4g.micro",
            "Engine": "redis",
            "NumCacheClusters": 1,
            "TransitEncryptionEnabled": True,
            "AtRestEncryptionEnabled": True,
        },
    )
