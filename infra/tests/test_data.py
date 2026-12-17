import dataclasses
from typing import Any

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


def _bucket(t: Template, prefix: str) -> tuple[str, dict]:
    buckets = {k: v for k, v in t.find_resources("AWS::S3::Bucket").items() if k.startswith(prefix)}
    assert len(buckets) == 1
    ((logical_id, bucket),) = buckets.items()
    return logical_id, bucket["Properties"]


def _media(t: Template) -> tuple[str, dict]:
    return _bucket(t, "Media")


def _policy_statements(t: Template, prefix: str) -> list[dict]:
    logical_id, _ = _bucket(t, prefix)
    (policy,) = [
        p
        for p in t.find_resources("AWS::S3::BucketPolicy").values()
        if p["Properties"]["Bucket"] == {"Ref": logical_id}
    ]
    return policy["Properties"]["PolicyDocument"]["Statement"]


def _media_policy_statements(t: Template) -> list[dict]:
    return _policy_statements(t, "Media")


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


def test_rds_stays_private_in_every_env(cfg: EnvConfig) -> None:
    for c in (cfg, dataclasses.replace(cfg, env="prod")):
        t = build(c)
        t.has_resource_properties("AWS::RDS::DBInstance", {"PubliclyAccessible": False})
        assert not t.find_outputs("DbEndpoint")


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


def test_documents_bucket_is_private_encrypted_retained_and_not_public(cfg: EnvConfig) -> None:
    t = build(cfg)
    logical_id, props = _bucket(t, "Documents")
    assert props["PublicAccessBlockConfiguration"] == {
        "BlockPublicAcls": True,
        "BlockPublicPolicy": True,
        "IgnorePublicAcls": True,
        "RestrictPublicBuckets": True,
    }
    assert props["BucketEncryption"] == {
        "ServerSideEncryptionConfiguration": [{"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]
    }
    assert t.find_resources("AWS::S3::Bucket")[logical_id]["DeletionPolicy"] == "Retain"
    statements = _policy_statements(t, "Documents")
    # TLS only, and nothing else: no CloudFront or public read, and no auto-delete custom resource
    assert [(s["Effect"], s["Condition"]) for s in statements] == [
        ("Deny", {"Bool": {"aws:SecureTransport": "false"}})
    ]
    rules = {r["Id"]: r for r in props["LifecycleConfiguration"]["Rules"]}
    assert rules["expire-incoming"]["Prefix"] == "incoming/"
    assert rules["expire-incoming"]["ExpirationInDays"] == 1
    assert [r for r in rules.values() if "ExpirationInDays" in r] == [rules["expire-incoming"]]
    t.has_output("DocumentsBucketName", {})


def test_guardduty_scans_and_tags_the_agreements_messages_and_evidence_prefixes(cfg: EnvConfig) -> None:
    t = build(cfg)
    logical_id, _ = _bucket(t, "Documents")
    (plan,) = t.find_resources("AWS::GuardDuty::MalwareProtectionPlan").values()
    props = plan["Properties"]
    assert props["ProtectedResource"] == {
        "S3Bucket": {
            "BucketName": {"Ref": logical_id},
            "ObjectPrefixes": ["agreements/", "messages/", "evidence/"],
        }
    }
    assert props["Actions"] == {"Tagging": {"Status": "ENABLED"}}
    assert props["Role"]["Fn::GetAtt"][0].startswith("MalwareScanRole")
    t.has_resource_properties(
        "AWS::IAM::Role",
        {
            "AssumeRolePolicyDocument": {
                "Statement": [
                    Match.object_like(
                        {
                            "Principal": {"Service": "malware-protection-plan.guardduty.amazonaws.com"},
                            "Condition": {"StringEquals": {"aws:SourceAccount": cfg.account}},
                        }
                    )
                ]
            }
        },
    )
    (policy,) = [
        p
        for p in t.find_resources("AWS::IAM::Policy").values()
        if p["Properties"]["Roles"][0]["Ref"].startswith("MalwareScanRole")
    ]
    sids = {s["Sid"] for s in policy["Properties"]["PolicyDocument"]["Statement"]}
    assert {"AllowPostScanTag", "AllowMalwareScan", "AllowEnableS3EventBridgeEvents"} <= sids
    for s in policy["Properties"]["PolicyDocument"]["Statement"]:
        actions = [s["Action"]] if isinstance(s["Action"], str) else s["Action"]
        assert "s3:DeleteObject" not in actions
        if s["Sid"] in ("AllowPostScanTag", "AllowMalwareScan"):
            resources = sorted(r["Fn::Join"][1][1] for r in s["Resource"])
            assert resources == ["/agreements/*", "/evidence/*", "/messages/*"]
