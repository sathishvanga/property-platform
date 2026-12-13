import dataclasses
from typing import Any

import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from pp_infra.config import EnvConfig
from pp_infra.data import DataStack
from pp_infra.network import NetworkStack


def build(cfg: EnvConfig) -> Template:
    return _build(cfg)[0]


def _build(cfg: EnvConfig) -> tuple[Template, Template]:
    app = cdk.App()
    env = cdk.Environment(account=cfg.account, region=cfg.region)
    net = NetworkStack(app, "Net", cfg=cfg, env=env)
    data = DataStack(app, "Data", cfg=cfg, vpc=net.vpc, env=env)
    return Template.from_stack(data), Template.from_stack(net)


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


def _media(t: Template) -> tuple[str, dict]:
    buckets = t.find_resources("AWS::S3::Bucket")
    assert len(buckets) == 1
    ((logical_id, bucket),) = buckets.items()
    return logical_id, bucket["Properties"]


def _media_policy_statements(t: Template) -> list[dict]:
    (policy,) = t.find_resources("AWS::S3::BucketPolicy").values()
    return policy["Properties"]["PolicyDocument"]["Statement"]


def test_media_bucket_is_private_and_encrypted(cfg: EnvConfig) -> None:
    t = build(cfg)
    _, props = _media(t)
    assert props["PublicAccessBlockConfiguration"] == {
        "BlockPublicAcls": True,
        "BlockPublicPolicy": True,
        "IgnorePublicAcls": True,
        "RestrictPublicBuckets": True,
    }
    assert props["BucketEncryption"] == {
        "ServerSideEncryptionConfiguration": [{"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]
    }
    assert props["OwnershipControls"] == {"Rules": [{"ObjectOwnership": "BucketOwnerEnforced"}]}
    assert "VersioningConfiguration" not in props
    t.has_output("MediaBucketName", {})


def test_media_bucket_enforces_ssl(cfg: EnvConfig) -> None:
    deny = [s for s in _media_policy_statements(build(cfg)) if s["Effect"] == "Deny"]
    assert len(deny) == 1
    assert deny[0]["Action"] == "s3:*"
    assert deny[0]["Condition"] == {"Bool": {"aws:SecureTransport": "false"}}


def test_media_uploads_expire_after_one_day(cfg: EnvConfig) -> None:
    _, props = _media(build(cfg))
    rules = {r["Id"]: r for r in props["LifecycleConfiguration"]["Rules"]}
    assert rules["expire-uploads"] == {
        "Id": "expire-uploads",
        "Prefix": "uploads/",
        "ExpirationInDays": 1,
        "Status": "Enabled",
    }
    assert rules["abort-incomplete-multipart"]["AbortIncompleteMultipartUpload"] == {"DaysAfterInitiation": 1}
    # nothing outside uploads/ ever expires
    assert [r for r in rules.values() if "ExpirationInDays" in r] == [rules["expire-uploads"]]


def test_media_cors_allows_post_from_web_origin_only(cfg: EnvConfig) -> None:
    _, props = _media(build(dataclasses.replace(cfg, env="stage")))
    assert props["CorsConfiguration"] == {
        "CorsRules": [
            {
                "AllowedMethods": ["POST"],
                "AllowedOrigins": ["https://stage.example.com"],
                "AllowedHeaders": ["*"],
                "MaxAge": 3000,
            }
        ]
    }


def test_cloudfront_reads_public_prefix_only(cfg: EnvConfig) -> None:
    t = build(cfg)
    logical_id, _ = _media(t)
    statements = _media_policy_statements(t)
    cloudfront = [s for s in statements if s.get("Principal") == {"Service": "cloudfront.amazonaws.com"}]
    assert len(cloudfront) == 1
    st = cloudfront[0]
    assert st["Effect"] == "Allow"
    assert st["Action"] == "s3:GetObject"
    assert st["Resource"] == {"Fn::Join": ["", [{"Fn::GetAtt": [logical_id, "Arn"]}, "/public/*"]]}
    assert st["Condition"]["StringEquals"] == {"AWS:SourceAccount": cfg.account}
    assert st["Condition"]["ArnLike"]["AWS:SourceArn"] == {
        "Fn::Join": ["", ["arn:", {"Ref": "AWS::Partition"}, f":cloudfront::{cfg.account}:distribution/*"]]
    }
    # No statement grants anyone (other than the auto-delete custom resource, on destroy) more.
    for s in statements:
        if s["Effect"] == "Allow" and s is not st:
            assert "CustomS3AutoDeleteObjects" in str(s["Principal"])


LAPTOP = ("203.0.113.7/32", "198.51.100.0/24")


def _subnet_group_subnet_ids(data: Template) -> list[Any]:
    (group,) = data.find_resources("AWS::RDS::DBSubnetGroup").values()
    ids: list[Any] = group["Properties"]["SubnetIds"]
    return ids


def _ingress_5432(t: Template) -> list[dict[str, Any]]:
    rules = [r["Properties"] for r in t.find_resources("AWS::EC2::SecurityGroupIngress").values()]
    for sg in t.find_resources("AWS::EC2::SecurityGroup").values():
        rules += sg["Properties"].get("SecurityGroupIngress", [])
    return [r for r in rules if r.get("FromPort") == 5432]


def _public_subnet_ids(net: Template) -> set[str]:
    return {
        k
        for k, r in net.find_resources("AWS::EC2::Subnet").items()
        if r["Properties"].get("MapPublicIpOnLaunch")
    }


def test_dev_without_cidrs_is_private_and_has_no_inbound_5432(cfg: EnvConfig) -> None:
    t = build(cfg)
    t.has_resource_properties("AWS::RDS::DBInstance", {"PubliclyAccessible": False})
    inline = [
        r
        for sg in t.find_resources("AWS::EC2::SecurityGroup").values()
        for r in sg["Properties"].get("SecurityGroupIngress", [])
    ]
    assert inline == []
    assert _ingress_5432(t) == []


def test_dev_db_subnet_group_uses_public_subnets_with_or_without_cidrs(cfg: EnvConfig) -> None:
    for c in (cfg, dataclasses.replace(cfg, db_allowed_cidrs=LAPTOP)):
        data, net = _build(c)
        ids = _subnet_group_subnet_ids(data)
        assert len(ids) == 2
        # cross-stack references: the exported names carry the logical id of a public subnet
        public = _public_subnet_ids(net)
        assert all(any(p in str(i) for p in public) for i in ids), (ids, public)


def test_dev_with_cidrs_is_public_with_exactly_those_ingress_rules(cfg: EnvConfig) -> None:
    t = build(dataclasses.replace(cfg, db_allowed_cidrs=LAPTOP))
    t.has_resource_properties(
        "AWS::RDS::DBInstance", {"PubliclyAccessible": True, "StorageEncrypted": True, "DBName": "pp"}
    )
    t.has_resource_properties(
        "AWS::RDS::DBParameterGroup", {"Parameters": Match.object_like({"rds.force_ssl": "1"})}
    )
    rules = _ingress_5432(t)
    assert sorted(r["CidrIp"] for r in rules) == sorted(LAPTOP)
    for r in rules:
        assert r["IpProtocol"] == "tcp"
        assert r["FromPort"] == r["ToPort"] == 5432
        assert r["Description"] == "laptop access (dev)"


def test_non_dev_env_is_private_and_unchanged(cfg: EnvConfig) -> None:
    prod = dataclasses.replace(cfg, env="prod")
    data, net = _build(prod)
    data.has_resource_properties("AWS::RDS::DBInstance", {"PubliclyAccessible": False})
    ids = _subnet_group_subnet_ids(data)
    public = _public_subnet_ids(net)
    assert not any(p in str(i) for i in ids for p in public)
    assert _ingress_5432(data) == []


def test_db_endpoint_output(cfg: EnvConfig) -> None:
    out = build(cfg).find_outputs("DbEndpoint")
    assert out
    value = str(out["DbEndpoint"]["Value"])
    assert "Endpoint.Address" in value and "Endpoint.Port" in value


def _cors(t: Template) -> list[dict[str, Any]]:
    rules: list[dict[str, Any]] = _media(t)[1]["CorsConfiguration"]["CorsRules"]
    return rules


def test_media_cors_has_local_origin_in_dev_only(cfg: EnvConfig) -> None:
    (rule,) = _cors(build(cfg))
    assert rule["AllowedOrigins"] == ["https://dev.example.com", "http://localhost:5173"]
    assert rule["AllowedMethods"] == ["POST"]
    (custom,) = _cors(build(dataclasses.replace(cfg, local_app_origin="http://127.0.0.1:3000")))
    assert custom["AllowedOrigins"][-1] == "http://127.0.0.1:3000"
    (prod,) = _cors(build(dataclasses.replace(cfg, env="prod")))
    assert prod["AllowedOrigins"] == ["https://prod.example.com"]
