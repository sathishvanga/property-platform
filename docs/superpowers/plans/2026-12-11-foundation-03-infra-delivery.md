# Foundation Plan 3 - Infrastructure and Delivery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `dev` environment on AWS (eu-west-2) defined in CDK (Python), deployed only by GitHub Actions through OIDC, with CI gates, a Playwright end-to-end test and an operator runbook.

**Architecture:** CDK app with one stack per concern (`PpNetwork-dev`, `PpData-dev`, `PpAuth-dev`, `PpRegistry-dev`, `PpApp-dev`, `PpEdgeCert-dev` in us-east-1, `PpWeb-dev`, `PpMonitoring-dev`, `PpCicd-dev`, plus `PpLocalDevAuth` for local development). CloudFront is the only public entry: `/*` from a private S3 bucket (OAC), `/api/*` to an HTTPS ALB that accepts only CloudFront (managed prefix list plus a secret origin header). The running image tag lives in SSM parameter `/pp/dev/image-tag`, written by the deploy workflow.

**Tech Stack:** AWS CDK v2 (Python 3.12, `aws-cdk-lib` 2.173.x), pytest with `aws_cdk.assertions`, GitHub Actions, Docker Buildx, Playwright 1.49.

**Spec:** `docs/superpowers/specs/2026-12-11-foundation-design.md` (sections 2, 5 and 6), with `2026-12-11-foundation-00-overview.md` Global Constraints.

## Global Constraints

See the overview file. Infra-specific:
- Region `eu-west-2`; the CloudFront certificate stack is in `us-east-1` (`cross_region_references=True`).
- Resource names and descriptions use hyphens, never em dashes. Names are prefixed `pp-dev-` (or `Pp...-dev` for stacks).
- No secret values in code, CDK context, `cdk.json` or GitHub. Operator inputs that are not secret (account id, domain, hosted zone, alarm email, GitHub repo) come from environment variables: locally from the operator's shell, in CI from GitHub **repository variables**.
- Dev sizing: 1 NAT gateway, RDS `db.t4g.micro` single-AZ with 7-day backups, ElastiCache `cache.t4g.micro` single node, 1 Fargate task (0.5 vCPU, 1 GiB, ARM64), log retention 30 days.
- Dev has `RemovalPolicy.SNAPSHOT` on RDS and `RETAIN` on nothing else; the web bucket is emptied on destroy.
- Run CDK commands from `infra/` with `npx cdk ...` after `npm ci` (CLI pinned to 2.173.4 in `infra/package.json`); `cdk.json` runs the app with `uv run python app.py`.

## Conventions for every task

- Infra tests use `aws_cdk.assertions.Template` and run with `uv run pytest -q` in `infra/`. They need no AWS credentials: tests build stacks with a fixed `EnvConfig`.
- Commit messages use Conventional Commits and end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` when written by an agent.
- Never run `cdk deploy` from a task. Deployment happens only in Task I12 (runbook, by the operator) and in the deploy workflow.

## Operator inputs (environment variables)

| Variable | Example | Used by |
|---|---|---|
| `PP_ENV` | `dev` | all stacks |
| `PP_AWS_ACCOUNT` | `111122223333` | all stacks |
| `PP_DOMAIN_NAME` | `example.com` | web host `dev.example.com`, origin host `origin.dev.example.com` |
| `PP_HOSTED_ZONE_ID` | `Z0123456789ABC` | Route 53 records, certificates |
| `PP_ALARM_EMAIL` | `alerts@example.com` | SNS alarm subscription |
| `PP_GITHUB_REPO` | `owner/property-platform` | OIDC trust |

---

### Task I1: CDK app skeleton and environment config

**Depends on:** nothing. **Parallel group:** wave 1.

**Files:**
- Create: `infra/pyproject.toml`, `infra/package.json`, `infra/cdk.json`, `infra/app.py`, `infra/pp_infra/__init__.py`, `infra/pp_infra/config.py`, `infra/tests/__init__.py`, `infra/tests/conftest.py`, `infra/tests/test_config.py`, `infra/.gitignore`

**Interfaces:**
- Produces:
  - `EnvConfig` (frozen dataclass): `env: str`, `account: str`, `region: str = "eu-west-2"`, `domain_name: str`, `hosted_zone_id: str`, `alarm_email: str`, `github_repo: str`; properties `web_host -> f"{env}.{domain_name}"`, `origin_host -> f"origin.{env}.{domain_name}"`, `prefix -> f"pp-{env}"`, `image_tag_param -> f"/pp/{env}/image-tag"`, `cognito_domain_prefix -> f"pp-{env}-{account}"`.
  - `load_env_config(environ: Mapping[str, str] = os.environ) -> EnvConfig` - raises `ValueError` naming every missing variable; validates `PP_AWS_ACCOUNT` is 12 digits and `PP_GITHUB_REPO` is `owner/name`.
  - Test fixture `cfg` (an `EnvConfig` with example values) in `infra/tests/conftest.py`.
  - `app.py` builds no stacks yet; later tasks add them.

- [ ] **Step 1: Create the project files**

`infra/pyproject.toml`:
```toml
[project]
name = "pp-infra"
version = "0.1.0"
requires-python = ">=3.12,<3.13"
dependencies = [
  "aws-cdk-lib==2.173.4",
  "constructs==10.4.2",
]

[dependency-groups]
dev = [
  "pytest==8.3.4",
  "ruff==0.8.4",
  "mypy==1.13.0",
]

[tool.ruff]
line-length = 110
target-version = "py312"

[tool.ruff.lint]
select = ["E", "F", "I", "UP", "B", "SIM"]

[tool.mypy]
strict = true
ignore_missing_imports = true
```

`infra/package.json`:
```json
{
  "private": true,
  "scripts": { "cdk": "cdk" },
  "devDependencies": { "aws-cdk": "2.173.4" }
}
```

`infra/cdk.json`:
```json
{
  "app": "uv run python app.py",
  "context": {
    "@aws-cdk/aws-iam:minimizePolicies": true,
    "@aws-cdk/core:target-partitions": ["aws"]
  }
}
```

`infra/.gitignore`:
```
cdk.out/
node_modules/
.venv/
cdk.context.json
```

`infra/pp_infra/__init__.py` and `infra/tests/__init__.py`: empty.

- [ ] **Step 2: Write the failing tests**

`infra/tests/conftest.py`:
```python
import pytest

from pp_infra.config import EnvConfig


@pytest.fixture
def cfg() -> EnvConfig:
    return EnvConfig(
        env="dev",
        account="111122223333",
        domain_name="example.com",
        hosted_zone_id="Z0123456789ABC",
        alarm_email="alerts@example.com",
        github_repo="owner/property-platform",
    )
```

`infra/tests/test_config.py`:
```python
import pytest

from pp_infra.config import EnvConfig, load_env_config

GOOD = {
    "PP_ENV": "dev",
    "PP_AWS_ACCOUNT": "111122223333",
    "PP_DOMAIN_NAME": "example.com",
    "PP_HOSTED_ZONE_ID": "Z0123456789ABC",
    "PP_ALARM_EMAIL": "alerts@example.com",
    "PP_GITHUB_REPO": "owner/property-platform",
}


def test_loads_and_derives_names() -> None:
    cfg = load_env_config(GOOD)
    assert cfg == EnvConfig("dev", "111122223333", "eu-west-2", "example.com", "Z0123456789ABC",
                            "alerts@example.com", "owner/property-platform")
    assert cfg.web_host == "dev.example.com"
    assert cfg.origin_host == "origin.dev.example.com"
    assert cfg.prefix == "pp-dev"
    assert cfg.image_tag_param == "/pp/dev/image-tag"
    assert cfg.cognito_domain_prefix == "pp-dev-111122223333"


def test_missing_variables_are_all_named() -> None:
    with pytest.raises(ValueError, match="PP_DOMAIN_NAME.*PP_ALARM_EMAIL"):
        load_env_config({k: v for k, v in GOOD.items() if k not in ("PP_DOMAIN_NAME", "PP_ALARM_EMAIL")})


@pytest.mark.parametrize(("key", "value"), [("PP_AWS_ACCOUNT", "1234"), ("PP_GITHUB_REPO", "no-slash")])
def test_invalid_values(key: str, value: str) -> None:
    with pytest.raises(ValueError, match=key):
        load_env_config({**GOOD, key: value})
```

- [ ] **Step 3: Run tests to verify they fail**

Run (in `infra/`): `uv sync && uv run pytest -q`
Expected: FAIL - `ModuleNotFoundError: No module named 'pp_infra.config'`.

- [ ] **Step 4: Implement**

`infra/pp_infra/config.py`:
```python
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

REQUIRED = {
    "PP_ENV": "env",
    "PP_AWS_ACCOUNT": "account",
    "PP_DOMAIN_NAME": "domain_name",
    "PP_HOSTED_ZONE_ID": "hosted_zone_id",
    "PP_ALARM_EMAIL": "alarm_email",
    "PP_GITHUB_REPO": "github_repo",
}


@dataclass(frozen=True)
class EnvConfig:
    env: str
    account: str
    region: str = "eu-west-2"
    domain_name: str = ""
    hosted_zone_id: str = ""
    alarm_email: str = ""
    github_repo: str = ""

    @property
    def web_host(self) -> str:
        return f"{self.env}.{self.domain_name}"

    @property
    def origin_host(self) -> str:
        return f"origin.{self.env}.{self.domain_name}"

    @property
    def prefix(self) -> str:
        return f"pp-{self.env}"

    @property
    def image_tag_param(self) -> str:
        return f"/pp/{self.env}/image-tag"

    @property
    def cognito_domain_prefix(self) -> str:
        return f"pp-{self.env}-{self.account}"


def load_env_config(environ: Mapping[str, str] = os.environ) -> EnvConfig:
    missing = [k for k in REQUIRED if not environ.get(k)]
    if missing:
        raise ValueError(f"missing environment variables: {', '.join(missing)}")
    if not re.fullmatch(r"\d{12}", environ["PP_AWS_ACCOUNT"]):
        raise ValueError("PP_AWS_ACCOUNT must be a 12-digit AWS account id")
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", environ["PP_GITHUB_REPO"]):
        raise ValueError("PP_GITHUB_REPO must look like owner/name")
    return EnvConfig(**{field: environ[key] for key, field in REQUIRED.items()})
```

`infra/app.py`:
```python
import aws_cdk as cdk

from pp_infra.config import load_env_config

app = cdk.App()
cfg = load_env_config()
cdk.Tags.of(app).add("project", "property-platform")
cdk.Tags.of(app).add("env", cfg.env)
app.synth()
```

- [ ] **Step 5: Run tests, lint, type-check**

Run: `uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra`
Expected: 4 passed; no lint or type errors.

- [ ] **Step 6: Commit**

```bash
git add infra
git commit -m "feat(infra): CDK app skeleton and environment config"
```

---

### Task I2: Network stack

**Depends on:** I1. **Parallel group:** wave 2.

**Files:**
- Create: `infra/pp_infra/network.py`, `infra/tests/test_network.py`
- Modify: `infra/app.py`

**Interfaces:**
- Consumes: `EnvConfig` (I1).
- Produces: `NetworkStack(scope, id, *, cfg: EnvConfig, **kwargs)` with attribute `vpc: ec2.Vpc` - 2 AZs, public subnets (`/24`) and private-with-egress subnets (`/22`), 1 NAT gateway, VPC flow logs to CloudWatch (rejects only, 30 days), S3 and ECR gateway/interface endpoints are **not** added in dev (cost).

- [ ] **Step 1: Write the failing test**

`infra/tests/test_network.py`:
```python
import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from pp_infra.config import EnvConfig
from pp_infra.network import NetworkStack


def test_vpc_shape(cfg: EnvConfig) -> None:
    app = cdk.App()
    stack = NetworkStack(app, "Net", cfg=cfg, env=cdk.Environment(account=cfg.account, region=cfg.region))
    t = Template.from_stack(stack)
    t.resource_count_is("AWS::EC2::NatGateway", 1)
    t.resource_count_is("AWS::EC2::Subnet", 4)
    t.has_resource_properties("AWS::EC2::FlowLog", {"TrafficType": "REJECT"})
    t.has_resource_properties("AWS::Logs::LogGroup", {"RetentionInDays": 30})
    t.has_resource_properties("AWS::EC2::VPC", {"EnableDnsHostnames": True, "Tags": Match.array_with(
        [{"Key": "Name", "Value": "pp-dev-vpc"}])})
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_network.py -q`
Expected: FAIL - `ModuleNotFoundError: No module named 'pp_infra.network'`.

- [ ] **Step 3: Implement**

`infra/pp_infra/network.py`:
```python
from typing import Any

import aws_cdk as cdk
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_logs as logs
from constructs import Construct

from pp_infra.config import EnvConfig


class NetworkStack(cdk.Stack):
    def __init__(self, scope: Construct, construct_id: str, *, cfg: EnvConfig, **kwargs: Any) -> None:
        super().__init__(scope, construct_id, **kwargs)
        self.vpc = ec2.Vpc(
            self,
            "Vpc",
            vpc_name=f"{cfg.prefix}-vpc",
            max_azs=2,
            nat_gateways=1,
            subnet_configuration=[
                ec2.SubnetConfiguration(name="public", subnet_type=ec2.SubnetType.PUBLIC, cidr_mask=24),
                ec2.SubnetConfiguration(
                    name="private", subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS, cidr_mask=22
                ),
            ],
        )
        flow_logs = logs.LogGroup(
            self, "FlowLogs", retention=logs.RetentionDays.ONE_MONTH, removal_policy=cdk.RemovalPolicy.DESTROY
        )
        self.vpc.add_flow_log(
            "RejectedTraffic",
            destination=ec2.FlowLogDestination.to_cloud_watch_logs(flow_logs),
            traffic_type=ec2.FlowLogTrafficType.REJECT,
        )
```

`infra/app.py` (full replacement):
```python
import aws_cdk as cdk

from pp_infra.config import load_env_config
from pp_infra.network import NetworkStack

app = cdk.App()
cfg = load_env_config()
env = cdk.Environment(account=cfg.account, region=cfg.region)
cdk.Tags.of(app).add("project", "property-platform")
cdk.Tags.of(app).add("env", cfg.env)

network = NetworkStack(app, f"PpNetwork-{cfg.env}", cfg=cfg, env=env)

app.synth()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest -q && uv run ruff check . && uv run mypy pp_infra`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add infra
git commit -m "feat(infra): network stack with two-AZ VPC and one NAT gateway"
```

---

### Task I3: Data stack (RDS, Redis, secrets) and backend secret wiring

**Depends on:** I2, B17. **Parallel group:** wave 13.

**Files:**
- Create: `infra/pp_infra/data.py`, `infra/tests/test_data.py`, `backend/tests/unit/test_config_secrets.py`
- Modify: `infra/app.py`, `backend/app/core/config.py`

**Interfaces:**
- Consumes: `NetworkStack.vpc` (I2).
- Produces:
  - `DataStack(scope, id, *, cfg, vpc, **kwargs)` attributes:
    - `db: rds.DatabaseInstance` - Postgres 16.6, `db.t4g.micro`, 20 GiB gp3 (max 50), encrypted, single-AZ, backups 7 days, deletion protection off in dev, removal `SNAPSHOT`, private subnets, IAM auth off, `rds.force_ssl=1` parameter, Performance Insights off, CloudWatch log export `postgresql`, database name `pp`, master username `app_migrator` with a generated secret `pp-dev/db/migrator`.
    - `db_migrator_secret: secretsmanager.ISecret` (RDS-generated JSON: `username`, `password`, `host`, `port`, `dbname`).
    - `db_app_secret: secretsmanager.Secret` named `pp-dev/db/app-user`, JSON `{"username": "app_user", "host", "port", "dbname": "pp", "password": <generated 32 chars, no punctuation>}`.
    - `redis_url: str` - `rediss://<primary endpoint>:6379/0` (transit encryption on, at-rest encryption on, `cache.t4g.micro`, 1 node, engine 7.1).
    - `db_sg`, `redis_sg: ec2.SecurityGroup` - no ingress yet; `AppStack` (I5) adds ingress from the service and migration task security group.
  - Backend: `Settings` accepts `PP_DATABASE_SECRET` and `PP_MIGRATOR_DATABASE_SECRET` (JSON strings as injected by ECS). When set, they build `database_url` / `migrator_database_url` as `postgresql+asyncpg://<user>:<url-quoted password>@<host>:<port>/<dbname>?ssl=require`.

- [ ] **Step 1: Write the failing backend test**

`backend/tests/unit/test_config_secrets.py`:
```python
import json

from app.core.config import Settings


def test_database_urls_built_from_secret_json() -> None:
    app_secret = {"username": "app_user", "password": "p@ss/word", "host": "db.internal", "port": 5432, "dbname": "pp"}
    mig_secret = {**app_secret, "username": "app_migrator", "password": "m1"}
    s = Settings(
        database_secret=json.dumps(app_secret),
        migrator_database_secret=json.dumps(mig_secret),
    )
    assert s.database_url == "postgresql+asyncpg://app_user:p%40ss%2Fword@db.internal:5432/pp?ssl=require"
    assert s.migrator_database_url == "postgresql+asyncpg://app_migrator:m1@db.internal:5432/pp?ssl=require"


def test_plain_urls_still_work_without_secrets() -> None:
    s = Settings(database_url="postgresql+asyncpg://a:b@h:5432/d")
    assert s.database_url == "postgresql+asyncpg://a:b@h:5432/d"
```

- [ ] **Step 2: Run it to verify it fails**

Run (in `backend/`): `uv run pytest tests/unit/test_config_secrets.py -q`
Expected: FAIL - the URL is the default local URL (the `database_secret` field is ignored).

- [ ] **Step 3: Implement the backend change**

In `backend/app/core/config.py`, add `import json` and `from urllib.parse import quote` at the top, add two fields to `Settings` under `redis_url`:
```python
    database_secret: str = ""
    migrator_database_secret: str = ""
```
and add this validator above `_require_cognito_outside_local`:
```python
    @model_validator(mode="after")
    def _urls_from_secrets(self) -> Self:
        def build(raw: str) -> str:
            s = json.loads(raw)
            password = quote(str(s["password"]), safe="")
            return f"postgresql+asyncpg://{s['username']}:{password}@{s['host']}:{s['port']}/{s['dbname']}?ssl=require"

        if self.database_secret:
            self.database_url = build(self.database_secret)
        if self.migrator_database_secret:
            self.migrator_database_url = build(self.migrator_database_secret)
        return self
```
Run: `uv run pytest -q`
Expected: all backend tests pass.

- [ ] **Step 4: Write the failing infra test**

`infra/tests/test_data.py`:
```python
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
    t.has_resource_properties("AWS::RDS::DBInstance", {
        "Engine": "postgres",
        "EngineVersion": "16.6",
        "DBInstanceClass": "db.t4g.micro",
        "StorageEncrypted": True,
        "MultiAZ": False,
        "BackupRetentionPeriod": 7,
        "PubliclyAccessible": False,
        "DBName": "pp",
        "EnableCloudwatchLogsExports": ["postgresql"],
    })
    t.has_resource("AWS::RDS::DBInstance", {"DeletionPolicy": "Snapshot"})
    t.has_resource_properties("AWS::RDS::DBParameterGroup", {"Parameters": Match.object_like({"rds.force_ssl": "1"})})


def test_secrets(cfg: EnvConfig) -> None:
    t = build(cfg)
    t.has_resource_properties("AWS::SecretsManager::Secret", {
        "Name": "pp-dev/db/app-user",
        "GenerateSecretString": Match.object_like({"GenerateStringKey": "password", "ExcludePunctuation": True}),
    })
    t.has_resource_properties("AWS::SecretsManager::Secret", {"Name": "pp-dev/db/migrator"})


def test_redis_encrypted(cfg: EnvConfig) -> None:
    build(cfg).has_resource_properties("AWS::ElastiCache::ReplicationGroup", {
        "CacheNodeType": "cache.t4g.micro",
        "Engine": "redis",
        "NumCacheClusters": 1,
        "TransitEncryptionEnabled": True,
        "AtRestEncryptionEnabled": True,
    })
```

- [ ] **Step 5: Run it to verify it fails**

Run (in `infra/`): `uv run pytest tests/test_data.py -q`
Expected: FAIL - `ModuleNotFoundError: No module named 'pp_infra.data'`.

- [ ] **Step 6: Implement the data stack**

`infra/pp_infra/data.py`:
```python
from typing import Any

import aws_cdk as cdk
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_elasticache as elasticache
from aws_cdk import aws_rds as rds
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct

from pp_infra.config import EnvConfig


class DataStack(cdk.Stack):
    def __init__(self, scope: Construct, construct_id: str, *, cfg: EnvConfig, vpc: ec2.IVpc, **kwargs: Any) -> None:
        super().__init__(scope, construct_id, **kwargs)
        private = ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS)

        self.db_sg = ec2.SecurityGroup(self, "DbSg", vpc=vpc, description="Postgres - app and migration tasks only",
                                       allow_all_outbound=False)
        self.redis_sg = ec2.SecurityGroup(self, "RedisSg", vpc=vpc, description="Redis - app tasks only",
                                          allow_all_outbound=False)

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
            credentials=rds.Credentials.from_generated_secret("app_migrator", secret_name=f"{cfg.prefix}/db/migrator"),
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
        )
        assert self.db.secret is not None
        self.db_migrator_secret = self.db.secret

        self.db_app_secret = secretsmanager.Secret(
            self,
            "AppUserSecret",
            secret_name=f"{cfg.prefix}/db/app-user",
            description="Runtime database login for app_user",
            generate_secret_string=secretsmanager.SecretStringGenerator(
                secret_string_template=cdk.Stack.of(self).to_json_string({
                    "username": "app_user",
                    "host": self.db.db_instance_endpoint_address,
                    "port": self.db.db_instance_endpoint_port,
                    "dbname": "pp",
                }),
                generate_string_key="password",
                exclude_punctuation=True,
                password_length=32,
            ),
        )

        subnets = elasticache.CfnSubnetGroup(
            self, "RedisSubnets", description="pp redis private subnets",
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
        self.redis_url = f"rediss://{redis.attr_primary_end_point_address}:{redis.attr_primary_end_point_port}/0"
```
The secret template uses `Stack.to_json_string`, not `json.dumps`, because the host and port are deploy-time tokens.

Add `from pp_infra.data import DataStack` to the imports in `infra/app.py` and, after the network stack:
```python
data = DataStack(app, f"PpData-{cfg.env}", cfg=cfg, vpc=network.vpc, env=env)
```

- [ ] **Step 7: Run tests, lint, type-check**

Run (in `infra/`): `uv run pytest -q && uv run ruff check . && uv run mypy pp_infra`
Expected: all pass.

- [ ] **Step 8: Commit**

```bash
git add infra backend
git commit -m "feat(infra): data stack with Postgres, Redis and database secrets"
```

---

### Task I4: Auth stack (Cognito) for dev and local development

**Depends on:** I1. **Parallel group:** wave 2.

**Files:**
- Create: `infra/pp_infra/auth.py`, `infra/tests/test_auth.py`
- Modify: `infra/app.py`

**Interfaces:**
- Consumes: `EnvConfig` (I1).
- Produces: `AuthStack(scope, id, *, name: str, domain_prefix: str, app_base_urls: list[str], **kwargs)` with attributes `user_pool: cognito.UserPool`, `client: cognito.UserPoolClient`, `domain_url: str` (`https://<prefix>.auth.<region>.amazoncognito.com`). Pool: sign-in by email (case-insensitive), self sign-up **off**, MFA `OPTIONAL` with TOTP only (no SMS), password policy min 12 with upper, lower, digit, symbol, temporary password valid 7 days, account recovery by email only, advanced security off in dev, invite email subject "You're invited to Property Platform" with body containing `{username}` and `{####}`, removal `RETAIN`. Client: no secret, auth code grant only, scopes `openid email profile aws.cognito.signin.user.admin`, callback `<base>/api/v1/auth/callback` and logout `<base>/` for each base URL, token validity access/id 60 min and refresh 12 h, `prevent_user_existence_errors`, token revocation on.
  - Stacks in `app.py`: `PpAuth-dev` (base `https://dev.<domain>`) and `PpLocalDevAuth` (base `http://localhost:5173`, prefix `pp-localdev-<account>`).

- [ ] **Step 1: Write the failing test**

`infra/tests/test_auth.py`:
```python
import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from pp_infra.auth import AuthStack


def build() -> Template:
    app = cdk.App()
    stack = AuthStack(app, "Auth", name="pp-dev", domain_prefix="pp-dev-111122223333",
                      app_base_urls=["https://dev.example.com"],
                      env=cdk.Environment(account="111122223333", region="eu-west-2"))
    return Template.from_stack(stack)


def test_user_pool_policy() -> None:
    build().has_resource_properties("AWS::Cognito::UserPool", {
        "UserPoolName": "pp-dev-users",
        "UsernameAttributes": ["email"],
        "UsernameConfiguration": {"CaseSensitive": False},
        "AdminCreateUserConfig": Match.object_like({"AllowAdminCreateUserOnly": True}),
        "MfaConfiguration": "OPTIONAL",
        "EnabledMfas": ["SOFTWARE_TOKEN_MFA"],
        "Policies": {"PasswordPolicy": Match.object_like({
            "MinimumLength": 12, "RequireSymbols": True, "TemporaryPasswordValidityDays": 7})},
    })


def test_client_is_public_pkce_code_flow() -> None:
    build().has_resource_properties("AWS::Cognito::UserPoolClient", {
        "GenerateSecret": False,
        "AllowedOAuthFlows": ["code"],
        "AllowedOAuthScopes": Match.array_with(["openid", "email", "profile", "aws.cognito.signin.user.admin"]),
        "CallbackURLs": ["https://dev.example.com/api/v1/auth/callback"],
        "LogoutURLs": ["https://dev.example.com/"],
        "PreventUserExistenceErrors": "ENABLED",
        "EnableTokenRevocation": True,
    })


def test_hosted_domain() -> None:
    build().has_resource_properties("AWS::Cognito::UserPoolDomain", {"Domain": "pp-dev-111122223333"})
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_auth.py -q`
Expected: FAIL - `ModuleNotFoundError: No module named 'pp_infra.auth'`.

- [ ] **Step 3: Implement**

`infra/pp_infra/auth.py`:
```python
from typing import Any

import aws_cdk as cdk
from aws_cdk import aws_cognito as cognito
from constructs import Construct


class AuthStack(cdk.Stack):
    def __init__(self, scope: Construct, construct_id: str, *, name: str, domain_prefix: str,
                 app_base_urls: list[str], **kwargs: Any) -> None:
        super().__init__(scope, construct_id, **kwargs)
        self.user_pool = cognito.UserPool(
            self,
            "Users",
            user_pool_name=f"{name}-users",
            sign_in_aliases=cognito.SignInAliases(email=True),
            sign_in_case_sensitive=False,
            self_sign_up_enabled=False,
            auto_verify=cognito.AutoVerifiedAttrs(email=True),
            standard_attributes=cognito.StandardAttributes(
                email=cognito.StandardAttribute(required=True, mutable=True),
                fullname=cognito.StandardAttribute(required=False, mutable=True),
            ),
            mfa=cognito.Mfa.OPTIONAL,
            mfa_second_factor=cognito.MfaSecondFactor(sms=False, otp=True),
            password_policy=cognito.PasswordPolicy(
                min_length=12, require_lowercase=True, require_uppercase=True, require_digits=True,
                require_symbols=True, temp_password_validity=cdk.Duration.days(7),
            ),
            account_recovery=cognito.AccountRecovery.EMAIL_ONLY,
            user_invitation=cognito.UserInvitationConfig(
                email_subject="You're invited to Property Platform",
                email_body=(
                    "You have been invited to Property Platform. Sign in with your email address "
                    "{username} and this temporary password: {####}. You will be asked to choose a new password."
                ),
            ),
            removal_policy=cdk.RemovalPolicy.RETAIN,
        )
        domain = self.user_pool.add_domain(
            "Domain", cognito_domain=cognito.CognitoDomainOptions(domain_prefix=domain_prefix)
        )
        self.domain_url = domain.base_url()
        self.client = self.user_pool.add_client(
            "Web",
            user_pool_client_name=f"{name}-web",
            generate_secret=False,
            auth_flows=cognito.AuthFlow(user_srp=True),
            o_auth=cognito.OAuthSettings(
                flows=cognito.OAuthFlows(authorization_code_grant=True),
                scopes=[cognito.OAuthScope.OPENID, cognito.OAuthScope.EMAIL, cognito.OAuthScope.PROFILE,
                        cognito.OAuthScope.COGNITO_ADMIN],
                callback_urls=[f"{b}/api/v1/auth/callback" for b in app_base_urls],
                logout_urls=[f"{b}/" for b in app_base_urls],
            ),
            supported_identity_providers=[cognito.UserPoolClientIdentityProvider.COGNITO],
            access_token_validity=cdk.Duration.minutes(60),
            id_token_validity=cdk.Duration.minutes(60),
            refresh_token_validity=cdk.Duration.hours(12),
            prevent_user_existence_errors=True,
            enable_token_revocation=True,
        )
        cdk.CfnOutput(self, "UserPoolId", value=self.user_pool.user_pool_id)
        cdk.CfnOutput(self, "ClientId", value=self.client.user_pool_client_id)
        cdk.CfnOutput(self, "DomainUrl", value=self.domain_url)
```

Add to `infra/app.py` (import at the top):
```python
auth = AuthStack(app, f"PpAuth-{cfg.env}", name=cfg.prefix, domain_prefix=cfg.cognito_domain_prefix,
                 app_base_urls=[f"https://{cfg.web_host}"], env=env)
AuthStack(app, "PpLocalDevAuth", name="pp-localdev", domain_prefix=f"pp-localdev-{cfg.account}",
          app_base_urls=["http://localhost:5173"], env=env)
```

- [ ] **Step 4: Run tests, lint, type-check**

Run: `uv run pytest -q && uv run ruff check . && uv run mypy pp_infra`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add infra
git commit -m "feat(infra): Cognito user pools for dev and local development"
```

---

### Task I5: Registry and App stacks (ECR, ECS Fargate, ALB, migration task)

**Depends on:** I3, I4. **Parallel group:** wave 14.

**Files:**
- Create: `infra/pp_infra/registry.py`, `infra/pp_infra/app_service.py`, `infra/tests/test_app_service.py`
- Modify: `infra/app.py`

**Interfaces:**
- Consumes: `NetworkStack.vpc` (I2); `DataStack.db_sg`, `.redis_sg`, `.db_app_secret`, `.db_migrator_secret`, `.redis_url` (I3); `AuthStack.user_pool`, `.client`, `.domain_url` (I4); backend image contract (B17): port 8000, `/api/health/ready`, `alembic upgrade head`, `python -m app.cli set-app-user-password`.
- Produces:
  - `RegistryStack(scope, id, *, cfg, **kwargs)` with `repo: ecr.Repository` named `pp-dev-api` (immutable tags, scan on push, keep the newest 30 images).
  - `AppStack(scope, id, *, cfg, vpc, data: DataStack, auth: AuthStack, repo: ecr.IRepository, **kwargs)` with attributes `alb: elbv2.ApplicationLoadBalancer`, `origin_secret: secretsmanager.Secret` (`pp-dev/origin-verify`), `service: ecs.FargateService`, `cluster: ecs.Cluster`, `target_group: elbv2.ApplicationTargetGroup`.
  - The running image tag is read at deploy time from SSM `/pp/dev/image-tag` (created and updated by the deploy workflow and the runbook, never by CDK).
  - CloudFormation outputs used by the deploy workflow: `ClusterName`, `ServiceName`, `MigrateTaskFamily`, `MigrateSecurityGroupId`, `PrivateSubnetIds` (comma separated).
  - The ALB accepts HTTPS only from the CloudFront origin-facing managed prefix list; requests without the right `X-Origin-Verify` header get a fixed 403.

- [ ] **Step 1: Write the failing test**

`infra/tests/test_app_service.py`:
```python
import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from pp_infra.app_service import AppStack
from pp_infra.auth import AuthStack
from pp_infra.config import EnvConfig
from pp_infra.data import DataStack
from pp_infra.network import NetworkStack
from pp_infra.registry import RegistryStack


def build(cfg: EnvConfig) -> tuple[Template, Template]:
    app = cdk.App()
    env = cdk.Environment(account=cfg.account, region=cfg.region)
    net = NetworkStack(app, "Net", cfg=cfg, env=env)
    data = DataStack(app, "Data", cfg=cfg, vpc=net.vpc, env=env)
    auth = AuthStack(app, "Auth", name="pp-dev", domain_prefix="pp-dev-x", app_base_urls=["https://dev.example.com"], env=env)
    reg = RegistryStack(app, "Reg", cfg=cfg, env=env)
    stack = AppStack(app, "App", cfg=cfg, vpc=net.vpc, data=data, auth=auth, repo=reg.repo, env=env)
    return Template.from_stack(stack), Template.from_stack(reg)


def test_registry(cfg: EnvConfig) -> None:
    _, reg = build(cfg)
    reg.has_resource_properties("AWS::ECR::Repository", {
        "RepositoryName": "pp-dev-api",
        "ImageTagMutability": "IMMUTABLE",
        "ImageScanningConfiguration": {"ScanOnPush": True},
    })


def test_service_and_task(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    t.has_resource_properties("AWS::ECS::Service", {
        "DesiredCount": 1,
        "LaunchType": "FARGATE",
        "DeploymentConfiguration": Match.object_like({
            "DeploymentCircuitBreaker": {"Enable": True, "Rollback": True},
            "MinimumHealthyPercent": 100,
        }),
    })
    t.has_resource_properties("AWS::ECS::TaskDefinition", {
        "Family": "pp-dev-api",
        "Cpu": "512",
        "Memory": "1024",
        "RuntimePlatform": {"CpuArchitecture": "ARM64", "OperatingSystemFamily": "LINUX"},
        "ContainerDefinitions": [Match.object_like({
            "Name": "api",
            "PortMappings": [Match.object_like({"ContainerPort": 8000})],
            "Environment": Match.array_with([{"Name": "PP_ENV", "Value": "dev"}]),
            "Secrets": [Match.object_like({"Name": "PP_DATABASE_SECRET"})],
        })],
    })
    t.has_resource_properties("AWS::ECS::TaskDefinition", {
        "Family": "pp-dev-api",
        "ContainerDefinitions": [Match.object_like({
            "Environment": Match.array_with([{"Name": "PP_APP_BASE_URL", "Value": "https://dev.example.com"}])})],
    })
    t.has_resource_properties("AWS::ECS::TaskDefinition", {
        "Family": "pp-dev-migrate",
        "ContainerDefinitions": [Match.object_like({
            "Command": ["sh", "-c", "alembic upgrade head && python -m app.cli set-app-user-password"],
            "Secrets": Match.array_with([Match.object_like({"Name": "PP_MIGRATOR_DATABASE_SECRET"})]),
        })],
    })
    t.has_resource_properties("AWS::ECS::TaskDefinition", {
        "Family": "pp-dev-migrate",
        "ContainerDefinitions": [Match.object_like({
            "Secrets": Match.array_with([Match.object_like({"Name": "PP_APP_USER_PASSWORD"})])})],
    })


def test_image_tag_comes_from_ssm(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    params = t.to_json()["Parameters"]
    assert any(p.get("Default") == "/pp/dev/image-tag" for p in params.values())


def test_alb_only_from_cloudfront_with_origin_header(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    t.has_resource_properties("AWS::EC2::SecurityGroupIngress", {"FromPort": 443, "SourcePrefixListId": Match.any_value()})
    t.has_resource_properties("AWS::ElasticLoadBalancingV2::Listener", {
        "Port": 443,
        "Protocol": "HTTPS",
        "DefaultActions": [Match.object_like({"Type": "fixed-response",
                                              "FixedResponseConfig": Match.object_like({"StatusCode": "403"})})],
    })
    t.has_resource_properties("AWS::ElasticLoadBalancingV2::ListenerRule", {
        "Conditions": [Match.object_like({"Field": "http-header",
                                          "HttpHeaderConfig": Match.object_like({"HttpHeaderName": "X-Origin-Verify"})})],
    })
    t.has_resource_properties("AWS::ElasticLoadBalancingV2::TargetGroup", {
        "Port": 8000, "HealthCheckPath": "/api/health/ready"})


def test_database_and_redis_ingress_from_tasks(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    t.has_resource_properties("AWS::EC2::SecurityGroupIngress", {"FromPort": 5432, "ToPort": 5432})
    t.has_resource_properties("AWS::EC2::SecurityGroupIngress", {"FromPort": 6379, "ToPort": 6379})


def test_api_and_migrate_roles_can_create_cognito_users(cfg: EnvConfig) -> None:
    t, _ = build(cfg)
    policies = t.find_resources("AWS::IAM::Policy")
    invite = [p for p in policies.values()
              if any(s.get("Action") == ["cognito-idp:AdminCreateUser", "cognito-idp:AdminGetUser"]
                     for s in p["Properties"]["PolicyDocument"]["Statement"])]
    assert len(invite) == 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_app_service.py -q`
Expected: FAIL - `ModuleNotFoundError: No module named 'pp_infra.app_service'`.

- [ ] **Step 3: Implement the registry**

`infra/pp_infra/registry.py`:
```python
from typing import Any

import aws_cdk as cdk
from aws_cdk import aws_ecr as ecr
from constructs import Construct

from pp_infra.config import EnvConfig


class RegistryStack(cdk.Stack):
    def __init__(self, scope: Construct, construct_id: str, *, cfg: EnvConfig, **kwargs: Any) -> None:
        super().__init__(scope, construct_id, **kwargs)
        self.repo = ecr.Repository(
            self,
            "Api",
            repository_name=f"{cfg.prefix}-api",
            image_tag_mutability=ecr.TagMutability.IMMUTABLE,
            image_scan_on_push=True,
            lifecycle_rules=[ecr.LifecycleRule(max_image_count=30)],
            removal_policy=cdk.RemovalPolicy.DESTROY,
            empty_on_delete=True,
        )
```

- [ ] **Step 4: Implement the app stack**

`infra/pp_infra/app_service.py`:
```python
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
    def __init__(self, scope: Construct, construct_id: str, *, cfg: EnvConfig, vpc: ec2.IVpc, data: DataStack,
                 auth: AuthStack, repo: ecr.IRepository, **kwargs: Any) -> None:
        super().__init__(scope, construct_id, **kwargs)
        private = ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS)
        zone = route53.HostedZone.from_hosted_zone_attributes(
            self, "Zone", hosted_zone_id=cfg.hosted_zone_id, zone_name=cfg.domain_name)

        self.origin_secret = secretsmanager.Secret(
            self, "OriginVerify", secret_name=f"{cfg.prefix}/origin-verify",
            description="Shared header value proving a request came through CloudFront",
            generate_secret_string=secretsmanager.SecretStringGenerator(exclude_punctuation=True, password_length=40),
        )

        # --- Containers -------------------------------------------------------------------------
        self.cluster = ecs.Cluster(self, "Cluster", cluster_name=cfg.prefix, vpc=vpc)
        log_group = logs.LogGroup(self, "ApiLogs", log_group_name=f"/{cfg.prefix}/api",
                                  retention=logs.RetentionDays.ONE_MONTH, removal_policy=cdk.RemovalPolicy.DESTROY)
        image_tag = ssm.StringParameter.value_for_string_parameter(self, cfg.image_tag_param)
        image = ecs.ContainerImage.from_ecr_repository(repo, tag=image_tag)
        common_env = {
            "PP_ENV": cfg.env,
            "PP_APP_BASE_URL": f"https://{cfg.web_host}",
            "PP_REDIS_URL": data.redis_url,
            "PP_COGNITO_REGION": cfg.region,
            "PP_COGNITO_USER_POOL_ID": auth.user_pool.user_pool_id,
            "PP_COGNITO_CLIENT_ID": auth.client.user_pool_client_id,
            "PP_COGNITO_DOMAIN": auth.domain_url,
        }
        platform = ecs.RuntimePlatform(cpu_architecture=ecs.CpuArchitecture.ARM64,
                                       operating_system_family=ecs.OperatingSystemFamily.LINUX)

        api_task = ecs.FargateTaskDefinition(self, "ApiTask", family=f"{cfg.prefix}-api", cpu=512,
                                             memory_limit_mib=1024, runtime_platform=platform)
        api_task.add_container(
            "api",
            container_name="api",
            image=image,
            port_mappings=[ecs.PortMapping(container_port=8000)],
            environment=common_env,
            secrets={"PP_DATABASE_SECRET": ecs.Secret.from_secrets_manager(data.db_app_secret)},
            logging=ecs.LogDrivers.aws_logs(stream_prefix="api", log_group=log_group),
        )

        migrate_task = ecs.FargateTaskDefinition(self, "MigrateTask", family=f"{cfg.prefix}-migrate", cpu=256,
                                                 memory_limit_mib=512, runtime_platform=platform)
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
            task.task_role.add_to_principal_policy(iam.PolicyStatement(
                actions=["cognito-idp:AdminCreateUser", "cognito-idp:AdminGetUser"],
                resources=[auth.user_pool.user_pool_arn],
            ))

        service_sg = ec2.SecurityGroup(self, "ServiceSg", vpc=vpc, description="API tasks")
        migrate_sg = ec2.SecurityGroup(self, "MigrateSg", vpc=vpc, description="Migration task")
        for name, sg in (("Service", service_sg), ("Migrate", migrate_sg)):
            ec2.CfnSecurityGroupIngress(self, f"DbFrom{name}", group_id=data.db_sg.security_group_id,
                                        source_security_group_id=sg.security_group_id, ip_protocol="tcp",
                                        from_port=5432, to_port=5432, description=f"Postgres from {name.lower()}")
        ec2.CfnSecurityGroupIngress(self, "RedisFromService", group_id=data.redis_sg.security_group_id,
                                    source_security_group_id=service_sg.security_group_id, ip_protocol="tcp",
                                    from_port=6379, to_port=6379, description="Redis from API tasks")

        self.service = ecs.FargateService(
            self, "Service", service_name=f"{cfg.prefix}-api", cluster=self.cluster, task_definition=api_task,
            desired_count=1, vpc_subnets=private, security_groups=[service_sg], assign_public_ip=False,
            circuit_breaker=ecs.DeploymentCircuitBreaker(enable=True, rollback=True),
            min_healthy_percent=100, max_healthy_percent=200,
            health_check_grace_period=cdk.Duration.seconds(60),
        )

        # --- Load balancer (CloudFront only) -------------------------------------------------------
        cf_prefix_list = cr.AwsCustomResource(
            self, "CloudFrontPrefixList",
            on_update=cr.AwsSdkCall(
                service="EC2", action="describeManagedPrefixLists",
                parameters={"Filters": [{"Name": "prefix-list-name",
                                         "Values": ["com.amazonaws.global.cloudfront.origin-facing"]}]},
                physical_resource_id=cr.PhysicalResourceId.of("cloudfront-origin-facing"),
                output_paths=["PrefixLists.0.PrefixListId"],
            ),
            policy=cr.AwsCustomResourcePolicy.from_sdk_calls(resources=cr.AwsCustomResourcePolicy.ANY_RESOURCE),
            install_latest_aws_sdk=False,
        )
        alb_sg = ec2.SecurityGroup(self, "AlbSg", vpc=vpc, description="ALB - CloudFront origin-facing only")
        ec2.CfnSecurityGroupIngress(self, "AlbFromCloudFront", group_id=alb_sg.security_group_id,
                                    source_prefix_list_id=cf_prefix_list.get_response_field("PrefixLists.0.PrefixListId"),
                                    ip_protocol="tcp", from_port=443, to_port=443, description="HTTPS from CloudFront")
        service_sg.add_ingress_rule(alb_sg, ec2.Port.tcp(8000), "API from ALB")

        self.alb = elbv2.ApplicationLoadBalancer(
            self, "Alb", load_balancer_name=f"{cfg.prefix}-alb", vpc=vpc, internet_facing=True,
            security_group=alb_sg, drop_invalid_header_fields=True,
        )
        cert = acm.Certificate(self, "OriginCert", domain_name=cfg.origin_host,
                               validation=acm.CertificateValidation.from_dns(zone))
        listener = self.alb.add_listener(
            "Https", port=443, protocol=elbv2.ApplicationProtocol.HTTPS, certificates=[cert],
            ssl_policy=elbv2.SslPolicy.RECOMMENDED_TLS, open=False,
            default_action=elbv2.ListenerAction.fixed_response(403, content_type="text/plain", message_body="Forbidden"),
        )
        self.target_group = elbv2.ApplicationTargetGroup(
            self, "ApiTargets", vpc=vpc, port=8000, protocol=elbv2.ApplicationProtocol.HTTP,
            target_type=elbv2.TargetType.IP, targets=[self.service],
            deregistration_delay=cdk.Duration.seconds(30),
            health_check=elbv2.HealthCheck(path="/api/health/ready", healthy_threshold_count=2,
                                           interval=cdk.Duration.seconds(15)),
        )
        listener.add_action(
            "FromCloudFront", priority=10,
            conditions=[elbv2.ListenerCondition.http_header(
                ORIGIN_HEADER, [self.origin_secret.secret_value.unsafe_unwrap()])],
            action=elbv2.ListenerAction.forward([self.target_group]),
        )
        route53.ARecord(self, "OriginRecord", zone=zone, record_name=cfg.origin_host,
                        target=route53.RecordTarget.from_alias(targets.LoadBalancerTarget(self.alb)))

        cdk.CfnOutput(self, "ClusterName", value=self.cluster.cluster_name)
        cdk.CfnOutput(self, "ServiceName", value=self.service.service_name)
        cdk.CfnOutput(self, "MigrateTaskFamily", value=f"{cfg.prefix}-migrate")
        cdk.CfnOutput(self, "MigrateSecurityGroupId", value=migrate_sg.security_group_id)
        cdk.CfnOutput(self, "PrivateSubnetIds",
                      value=",".join(vpc.select_subnets(subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS).subnet_ids))
```
`unsafe_unwrap()` puts a `{{resolve:secretsmanager:...}}` dynamic reference into the template, so the secret value is never written into the synthesized template or the repo. After the first deploy, I12 checks that requests reaching the ALB without the header get 403.

Add to `infra/app.py` (imports at the top):
```python
registry = RegistryStack(app, f"PpRegistry-{cfg.env}", cfg=cfg, env=env)
app_stack = AppStack(app, f"PpApp-{cfg.env}", cfg=cfg, vpc=network.vpc, data=data, auth=auth,
                     repo=registry.repo, env=env)
```

- [ ] **Step 5: Run tests, lint, type-check, synth**

Run: `uv run pytest -q && uv run ruff check . && uv run mypy pp_infra`
Run: `PP_ENV=dev PP_AWS_ACCOUNT=111122223333 PP_DOMAIN_NAME=example.com PP_HOSTED_ZONE_ID=Z0123456789ABC PP_ALARM_EMAIL=alerts@example.com PP_GITHUB_REPO=owner/property-platform npx cdk synth --quiet`
Expected: tests pass; synth succeeds with no errors (no AWS credentials needed: nothing uses `from_lookup`).

- [ ] **Step 6: Commit**

```bash
git add infra
git commit -m "feat(infra): ECR, ECS Fargate service, CloudFront-only ALB and migration task"
```

---

### Task I6: Edge certificate and Web stack (S3, CloudFront, DNS, security headers)

**Depends on:** I5. **Parallel group:** wave 15.

**Files:**
- Create: `infra/pp_infra/web.py`, `infra/tests/test_web.py`
- Modify: `infra/app.py`

**Interfaces:**
- Consumes: `AppStack.origin_secret` (I5), `EnvConfig.origin_host`, `EnvConfig.web_host`.
- Produces:
  - `EdgeCertStack(scope, id, *, cfg, **kwargs)` (deployed to `us-east-1`, `cross_region_references=True`) with `cert: acm.Certificate` for `cfg.web_host`.
  - `WebStack(scope, id, *, cfg, cert: acm.ICertificate, origin_secret: secretsmanager.ISecret, **kwargs)` (`cross_region_references=True`) with `bucket: s3.Bucket` (private, BlockPublicAccess all, SSE-S3, enforce SSL, versioned off, auto-delete on destroy) and `distribution: cloudfront.Distribution`.
    - Default behaviour `/*` -> S3 via OAC, `CACHING_OPTIMIZED`, redirect to HTTPS, compress, the response headers policy below.
    - SPA routing: a CloudFront Function `pp-dev-spa-rewrite` on the default behaviour's viewer request rewrites any path without a `.` to `/index.html`. (Distribution-wide 403/404 error pages are not used: they would also replace the API's problem JSON.)
    - Behaviour `/api/*` -> HTTPS origin `cfg.origin_host` with header `X-Origin-Verify`, `CACHING_DISABLED`, origin request policy `ALL_VIEWER_EXCEPT_HOST_HEADER`, all HTTP methods.
    - Response headers policy `pp-dev-security`: HSTS 2 years with subdomains and preload, `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, frame options DENY, CSP `default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self' https://*.amazoncognito.com`.
    - Route 53 A and AAAA alias records `cfg.web_host` -> distribution.
    - Outputs `BucketName`, `DistributionId`.

- [ ] **Step 1: Write the failing test**

`infra/tests/test_web.py`:
```python
import aws_cdk as cdk
from aws_cdk import aws_secretsmanager as secretsmanager
from aws_cdk.assertions import Match, Template

from pp_infra.config import EnvConfig
from pp_infra.web import EdgeCertStack, WebStack


def build(cfg: EnvConfig) -> tuple[Template, Template]:
    app = cdk.App()
    edge = EdgeCertStack(app, "Edge", cfg=cfg, env=cdk.Environment(account=cfg.account, region="us-east-1"),
                         cross_region_references=True)
    env = cdk.Environment(account=cfg.account, region=cfg.region)
    holder = cdk.Stack(app, "Holder", env=env)
    secret = secretsmanager.Secret(holder, "S")
    web = WebStack(app, "Web", cfg=cfg, cert=edge.cert, origin_secret=secret, env=env, cross_region_references=True)
    return Template.from_stack(web), Template.from_stack(edge)


def test_edge_cert(cfg: EnvConfig) -> None:
    _, edge = build(cfg)
    edge.has_resource_properties("AWS::CertificateManager::Certificate", {"DomainName": "dev.example.com"})


def test_bucket_is_private(cfg: EnvConfig) -> None:
    web, _ = build(cfg)
    web.has_resource_properties("AWS::S3::Bucket", {"PublicAccessBlockConfiguration": {
        "BlockPublicAcls": True, "BlockPublicPolicy": True, "IgnorePublicAcls": True, "RestrictPublicBuckets": True}})
    web.resource_count_is("AWS::CloudFront::OriginAccessControl", 1)


def test_distribution_routes_and_headers(cfg: EnvConfig) -> None:
    web, _ = build(cfg)
    web.has_resource_properties("AWS::CloudFront::Distribution", {"DistributionConfig": Match.object_like({
        "Aliases": ["dev.example.com"],
        "CacheBehaviors": [Match.object_like({"PathPattern": "/api/*", "ViewerProtocolPolicy": "redirect-to-https",
                                              "AllowedMethods": Match.array_with(["POST", "DELETE"])})],
        "DefaultCacheBehavior": Match.object_like({"FunctionAssociations": [Match.object_like({"EventType": "viewer-request"})]}),
        "Origins": Match.array_with([Match.object_like({
            "DomainName": "origin.dev.example.com",
            "OriginCustomHeaders": [Match.object_like({"HeaderName": "X-Origin-Verify"})]})]),
    })})
    web.has_resource_properties("AWS::CloudFront::ResponseHeadersPolicy", {"ResponseHeadersPolicyConfig": Match.object_like({
        "Name": "pp-dev-security",
        "SecurityHeadersConfig": Match.object_like({
            "StrictTransportSecurity": Match.object_like({"AccessControlMaxAgeSec": 63072000, "Preload": True}),
            "FrameOptions": {"FrameOption": "DENY", "Override": True},
            "ContentSecurityPolicy": Match.object_like({"ContentSecurityPolicy": Match.string_like_regexp("frame-ancestors 'none'")}),
        }),
    })})
    web.resource_count_is("AWS::Route53::RecordSet", 2)
    web.resource_count_is("AWS::CloudFront::Function", 1)
    assert "CustomErrorResponses" not in str(web.to_json())
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_web.py -q`
Expected: FAIL - `ModuleNotFoundError: No module named 'pp_infra.web'`.

- [ ] **Step 3: Implement**

`infra/pp_infra/web.py`:
```python
from typing import Any

import aws_cdk as cdk
from aws_cdk import aws_certificatemanager as acm
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudfront_origins as origins
from aws_cdk import aws_route53 as route53
from aws_cdk import aws_route53_targets as targets
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct

from pp_infra.config import EnvConfig

CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self'; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self' https://*.amazoncognito.com"
)


def _zone(scope: Construct, cfg: EnvConfig) -> route53.IHostedZone:
    return route53.HostedZone.from_hosted_zone_attributes(
        scope, "Zone", hosted_zone_id=cfg.hosted_zone_id, zone_name=cfg.domain_name)


class EdgeCertStack(cdk.Stack):
    def __init__(self, scope: Construct, construct_id: str, *, cfg: EnvConfig, **kwargs: Any) -> None:
        super().__init__(scope, construct_id, **kwargs)
        self.cert = acm.Certificate(self, "WebCert", domain_name=cfg.web_host,
                                    validation=acm.CertificateValidation.from_dns(_zone(self, cfg)))


class WebStack(cdk.Stack):
    def __init__(self, scope: Construct, construct_id: str, *, cfg: EnvConfig, cert: acm.ICertificate,
                 origin_secret: secretsmanager.ISecret, **kwargs: Any) -> None:
        super().__init__(scope, construct_id, **kwargs)
        self.bucket = s3.Bucket(
            self, "Site", block_public_access=s3.BlockPublicAccess.BLOCK_ALL, encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True, removal_policy=cdk.RemovalPolicy.DESTROY, auto_delete_objects=True,
        )
        headers = cloudfront.ResponseHeadersPolicy(
            self, "Security", response_headers_policy_name=f"{cfg.prefix}-security",
            security_headers_behavior=cloudfront.ResponseSecurityHeadersBehavior(
                strict_transport_security=cloudfront.ResponseHeadersStrictTransportSecurity(
                    access_control_max_age=cdk.Duration.days(730), include_subdomains=True, preload=True, override=True),
                content_type_options=cloudfront.ResponseHeadersContentTypeOptions(override=True),
                referrer_policy=cloudfront.ResponseHeadersReferrerPolicy(
                    referrer_policy=cloudfront.HeadersReferrerPolicy.STRICT_ORIGIN_WHEN_CROSS_ORIGIN, override=True),
                frame_options=cloudfront.ResponseHeadersFrameOptions(
                    frame_option=cloudfront.HeadersFrameOption.DENY, override=True),
                content_security_policy=cloudfront.ResponseHeadersContentSecurityPolicy(
                    content_security_policy=CSP, override=True),
            ),
        )
        spa_rewrite = cloudfront.Function(
            self, "SpaRewrite",
            function_name=f"{cfg.prefix}-spa-rewrite",
            runtime=cloudfront.FunctionRuntime.JS_2_0,
            code=cloudfront.FunctionCode.from_inline(
                "function handler(event) {\n"
                "  var uri = event.request.uri;\n"
                "  if (!uri.includes('.')) { event.request.uri = '/index.html'; }\n"
                "  return event.request;\n"
                "}"
            ),
        )
        api_origin = origins.HttpOrigin(
            cfg.origin_host, protocol_policy=cloudfront.OriginProtocolPolicy.HTTPS_ONLY,
            custom_headers={"X-Origin-Verify": origin_secret.secret_value.unsafe_unwrap()},
        )
        self.distribution = cloudfront.Distribution(
            self, "Cdn",
            comment=f"{cfg.prefix} web and api",
            domain_names=[cfg.web_host],
            certificate=cert,
            minimum_protocol_version=cloudfront.SecurityPolicyProtocol.TLS_V1_2_2021,
            price_class=cloudfront.PriceClass.PRICE_CLASS_100,
            default_root_object="index.html",
            default_behavior=cloudfront.BehaviorOptions(
                origin=origins.S3BucketOrigin.with_origin_access_control(self.bucket),
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                cache_policy=cloudfront.CachePolicy.CACHING_OPTIMIZED,
                response_headers_policy=headers,
                compress=True,
                function_associations=[cloudfront.FunctionAssociation(
                    function=spa_rewrite, event_type=cloudfront.FunctionEventType.VIEWER_REQUEST)],
            ),
            additional_behaviors={
                "/api/*": cloudfront.BehaviorOptions(
                    origin=api_origin,
                    viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                    allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL,
                    cache_policy=cloudfront.CachePolicy.CACHING_DISABLED,
                    origin_request_policy=cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
                    response_headers_policy=headers,
                ),
            },
        )
        zone = _zone(self, cfg)
        alias = route53.RecordTarget.from_alias(targets.CloudFrontTarget(self.distribution))
        route53.ARecord(self, "WebA", zone=zone, record_name=cfg.web_host, target=alias)
        route53.AaaaRecord(self, "WebAaaa", zone=zone, record_name=cfg.web_host, target=alias)
        cdk.CfnOutput(self, "BucketName", value=self.bucket.bucket_name)
        cdk.CfnOutput(self, "DistributionId", value=self.distribution.distribution_id)
```
Add to `infra/app.py` (imports at the top; `us_east = cdk.Environment(account=cfg.account, region="us-east-1")`):
```python
edge = EdgeCertStack(app, f"PpEdgeCert-{cfg.env}", cfg=cfg, env=us_east, cross_region_references=True)
web = WebStack(app, f"PpWeb-{cfg.env}", cfg=cfg, cert=edge.cert, origin_secret=app_stack.origin_secret,
               env=env, cross_region_references=True)
```

- [ ] **Step 4: Run tests, lint, type-check, synth**

Run: `uv run pytest -q && uv run ruff check . && uv run mypy pp_infra`
Run the same `npx cdk synth --quiet` command as I5.
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add infra
git commit -m "feat(infra): CloudFront web stack with private S3 origin and security headers"
```

---

### Task I7: Monitoring stack (alarms to email)

**Depends on:** I5. **Parallel group:** wave 15.

**Files:**
- Create: `infra/pp_infra/monitoring.py`, `infra/tests/test_monitoring.py`
- Modify: `infra/app.py`

**Interfaces:**
- Consumes: `AppStack.alb`, `.target_group`, `.service` (I5); `DataStack.db` (I3).
- Produces: `MonitoringStack(scope, id, *, cfg, alb, target_group, service, db, **kwargs)` with SNS topic `pp-dev-alarms` (email subscription to `cfg.alarm_email`) and alarms, each with alarm and OK actions on the topic and `TreatMissingData` `notBreaching` unless stated:

| Alarm | Metric | Threshold |
|---|---|---|
| `pp-dev-api-5xx` | ALB `HTTPCode_Target_5XX_Count` sum, 5 min | >= 5 in 1 period |
| `pp-dev-api-p95-latency` | ALB `TargetResponseTime` p95, 1 min | > 1 s in 3 of 5 periods |
| `pp-dev-api-unhealthy` | target group `UnHealthyHostCount` max, 1 min | >= 1 in 3 periods |
| `pp-dev-api-no-tasks` | ECS `RunningTaskCount` (Container Insights off, so use service `CPUUtilization` SampleCount), 1 min | < 1 in 3 periods, missing data **breaching** |
| `pp-dev-db-cpu` | RDS `CPUUtilization` avg, 5 min | > 80 % in 3 periods |
| `pp-dev-db-storage` | RDS `FreeStorageSpace` min, 5 min | < 2 GiB in 1 period |

- [ ] **Step 1: Write the failing test**

`infra/tests/test_monitoring.py`:
```python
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
    auth = AuthStack(app, "Auth", name="pp-dev", domain_prefix="pp-dev-x", app_base_urls=["https://dev.example.com"], env=env)
    reg = RegistryStack(app, "Reg", cfg=cfg, env=env)
    a = AppStack(app, "App", cfg=cfg, vpc=net.vpc, data=data, auth=auth, repo=reg.repo, env=env)
    mon = MonitoringStack(app, "Mon", cfg=cfg, alb=a.alb, target_group=a.target_group, service=a.service,
                          db=data.db, env=env)
    return Template.from_stack(mon)


def test_topic_and_subscription(cfg: EnvConfig) -> None:
    t = build(cfg)
    t.has_resource_properties("AWS::SNS::Topic", {"TopicName": "pp-dev-alarms"})
    t.has_resource_properties("AWS::SNS::Subscription", {"Protocol": "email", "Endpoint": "alerts@example.com"})


def test_alarms(cfg: EnvConfig) -> None:
    t = build(cfg)
    t.resource_count_is("AWS::CloudWatch::Alarm", 6)
    t.has_resource_properties("AWS::CloudWatch::Alarm", {
        "AlarmName": "pp-dev-api-5xx", "MetricName": "HTTPCode_Target_5XX_Count", "Threshold": 5,
        "AlarmActions": [Match.any_value()], "OKActions": [Match.any_value()]})
    t.has_resource_properties("AWS::CloudWatch::Alarm", {
        "AlarmName": "pp-dev-api-p95-latency", "ExtendedStatistic": "p95", "Threshold": 1,
        "EvaluationPeriods": 5, "DatapointsToAlarm": 3})
    t.has_resource_properties("AWS::CloudWatch::Alarm", {
        "AlarmName": "pp-dev-api-no-tasks", "TreatMissingData": "breaching"})
    t.has_resource_properties("AWS::CloudWatch::Alarm", {
        "AlarmName": "pp-dev-db-storage", "MetricName": "FreeStorageSpace", "Threshold": 2 * 1024**3})
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_monitoring.py -q`
Expected: FAIL - `ModuleNotFoundError: No module named 'pp_infra.monitoring'`.

- [ ] **Step 3: Implement**

`infra/pp_infra/monitoring.py`:
```python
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
    def __init__(self, scope: Construct, construct_id: str, *, cfg: EnvConfig,
                 alb: elbv2.ApplicationLoadBalancer, target_group: elbv2.ApplicationTargetGroup,
                 service: ecs.FargateService, db: rds.DatabaseInstance, **kwargs: Any) -> None:
        super().__init__(scope, construct_id, **kwargs)
        topic = sns.Topic(self, "Alarms", topic_name=f"{cfg.prefix}-alarms")
        topic.add_subscription(subs.EmailSubscription(cfg.alarm_email))
        action = cw_actions.SnsAction(topic)
        tg = elbv2.HttpCodeTarget

        def alarm(name: str, metric: cw.IMetric, threshold: float, *, periods: int = 1, to_alarm: int | None = None,
                  op: cw.ComparisonOperator = cw.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
                  missing: cw.TreatMissingData = cw.TreatMissingData.NOT_BREACHING) -> None:
            a = cw.Alarm(self, name, alarm_name=f"{cfg.prefix}-{name}", metric=metric, threshold=threshold,
                         evaluation_periods=periods, datapoints_to_alarm=to_alarm, comparison_operator=op,
                         treat_missing_data=missing)
            a.add_alarm_action(action)
            a.add_ok_action(action)

        alarm("api-5xx", alb.metrics.http_code_target(tg.TARGET_5XX_COUNT, period=M5, statistic="Sum"), 5)
        alarm("api-p95-latency", alb.metrics.target_response_time(period=M1, statistic="p95"), 1,
              periods=5, to_alarm=3, op=cw.ComparisonOperator.GREATER_THAN_THRESHOLD)
        alarm("api-unhealthy", target_group.metrics.unhealthy_host_count(period=M1, statistic="Maximum"), 1, periods=3)
        alarm("api-no-tasks", service.metric_cpu_utilization(period=M1, statistic="SampleCount"), 1, periods=3,
              op=cw.ComparisonOperator.LESS_THAN_THRESHOLD, missing=cw.TreatMissingData.BREACHING)
        alarm("db-cpu", db.metric_cpu_utilization(period=M5, statistic="Average"), 80, periods=3,
              op=cw.ComparisonOperator.GREATER_THAN_THRESHOLD)
        alarm("db-storage", db.metric_free_storage_space(period=M5, statistic="Minimum"), 2 * 1024**3,
              op=cw.ComparisonOperator.LESS_THAN_THRESHOLD)
```

Add to `infra/app.py` (import at the top):
```python
MonitoringStack(app, f"PpMonitoring-{cfg.env}", cfg=cfg, alb=app_stack.alb, target_group=app_stack.target_group,
                service=app_stack.service, db=data.db, env=env)
```

- [ ] **Step 4: Run tests, lint, type-check**

Run: `uv run pytest -q && uv run ruff check . && uv run mypy pp_infra`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add infra
git commit -m "feat(infra): CloudWatch alarms for API, tasks and database to email"
```

---

### Task I8: CI/CD stack (GitHub OIDC deploy role)

**Depends on:** I1. **Parallel group:** wave 2.

**Files:**
- Create: `infra/pp_infra/cicd.py`, `infra/tests/test_cicd.py`
- Modify: `infra/app.py`

**Interfaces:**
- Consumes: `EnvConfig` (I1).
- Produces: `CicdStack(scope, id, *, cfg, **kwargs)`:
  - GitHub OIDC provider `token.actions.githubusercontent.com` (audience `sts.amazonaws.com`). If the account already has one, the runbook (I12) says to delete it first or import it; dev accounts are new, so CDK creates it.
  - Role `pp-dev-github-deploy`, max session 1 h, trusted only when `aud = sts.amazonaws.com` and `sub = repo:<owner/name>:ref:refs/heads/main`.
  - Permissions (least privilege, all scoped to dev names):
    - `sts:AssumeRole` on `arn:aws:iam::<acct>:role/cdk-hnb659fds-*-<acct>-*` (CDK bootstrap roles in both regions; CDK does the deploy through them).
    - ECR push to `pp-dev-api` plus `ecr:GetAuthorizationToken` on `*`.
    - `ssm:GetParameter`, `ssm:PutParameter` on `/pp/dev/image-tag`.
    - `ecs:DescribeTaskDefinition`, `ecs:RegisterTaskDefinition`, `ecs:DescribeServices`, `ecs:DescribeTasks` on `*` (these actions do not support resource scoping); `ecs:RunTask` on `arn:aws:ecs:eu-west-2:<acct>:task-definition/pp-dev-migrate:*`.
    - `iam:PassRole` on `arn:aws:iam::<acct>:role/PpApp-dev-*` with condition `iam:PassedToService = ecs-tasks.amazonaws.com`.
    - `cloudformation:DescribeStacks` on `arn:aws:cloudformation:*:<acct>:stack/Pp*-dev/*`.
    - S3 `ListBucket` on `arn:aws:s3:::ppweb-dev-site*` and `PutObject`, `DeleteObject` on `arn:aws:s3:::ppweb-dev-site*/*`.
    - `cloudfront:CreateInvalidation`, `cloudfront:GetInvalidation` on `arn:aws:cloudfront::<acct>:distribution/*`.
    - `logs:GetLogEvents` on `arn:aws:logs:eu-west-2:<acct>:log-group:/pp-dev/api:*` (to print migration output).
  - Output `DeployRoleArn`.

- [ ] **Step 1: Write the failing test**

`infra/tests/test_cicd.py`:
```python
import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from pp_infra.cicd import CicdStack
from pp_infra.config import EnvConfig


def build(cfg: EnvConfig) -> Template:
    app = cdk.App()
    return Template.from_stack(CicdStack(app, "Cicd", cfg=cfg, env=cdk.Environment(account=cfg.account, region=cfg.region)))


def test_trust_is_main_branch_of_this_repo_only(cfg: EnvConfig) -> None:
    build(cfg).has_resource_properties("AWS::IAM::Role", {
        "RoleName": "pp-dev-github-deploy",
        "MaxSessionDuration": 3600,
        "AssumeRolePolicyDocument": {"Statement": [Match.object_like({
            "Action": "sts:AssumeRoleWithWebIdentity",
            "Condition": {"StringEquals": {
                "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
                "token.actions.githubusercontent.com:sub": "repo:owner/property-platform:ref:refs/heads/main",
            }},
        })]},
    })


def test_no_admin_or_wildcard_actions(cfg: EnvConfig) -> None:
    doc = str(build(cfg).to_json())
    assert "AdministratorAccess" not in doc
    assert "'Action': '*'" not in doc


def test_can_assume_cdk_roles_and_pass_only_app_roles(cfg: EnvConfig) -> None:
    t = build(cfg)
    t.has_resource_properties("AWS::IAM::Policy", {"PolicyDocument": {"Statement": Match.array_with([
        Match.object_like({"Action": "sts:AssumeRole",
                           "Resource": "arn:aws:iam::111122223333:role/cdk-hnb659fds-*-111122223333-*"}),
        Match.object_like({"Action": "iam:PassRole",
                           "Condition": {"StringEquals": {"iam:PassedToService": "ecs-tasks.amazonaws.com"}}}),
    ])}})
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_cicd.py -q`
Expected: FAIL - `ModuleNotFoundError: No module named 'pp_infra.cicd'`.

- [ ] **Step 3: Implement**

`infra/pp_infra/cicd.py`:
```python
from typing import Any

import aws_cdk as cdk
from aws_cdk import aws_iam as iam
from constructs import Construct

from pp_infra.config import EnvConfig

GITHUB_OIDC = "token.actions.githubusercontent.com"


class CicdStack(cdk.Stack):
    def __init__(self, scope: Construct, construct_id: str, *, cfg: EnvConfig, **kwargs: Any) -> None:
        super().__init__(scope, construct_id, **kwargs)
        acct, region, p = cfg.account, cfg.region, cfg.prefix
        provider = iam.OpenIdConnectProvider(self, "GitHub", url=f"https://{GITHUB_OIDC}",
                                             client_ids=["sts.amazonaws.com"])
        role = iam.Role(
            self, "Deploy", role_name=f"{p}-github-deploy", max_session_duration=cdk.Duration.hours(1),
            assumed_by=iam.WebIdentityPrincipal(provider.open_id_connect_provider_arn, conditions={
                "StringEquals": {
                    f"{GITHUB_OIDC}:aud": "sts.amazonaws.com",
                    f"{GITHUB_OIDC}:sub": f"repo:{cfg.github_repo}:ref:refs/heads/main",
                },
            }),
        )

        def allow(actions: list[str], resources: list[str], conditions: dict[str, Any] | None = None) -> None:
            role.add_to_policy(iam.PolicyStatement(actions=actions, resources=resources, conditions=conditions))

        allow(["sts:AssumeRole"], [f"arn:aws:iam::{acct}:role/cdk-hnb659fds-*-{acct}-*"])
        allow(["ecr:GetAuthorizationToken"], ["*"])
        allow(["ecr:BatchCheckLayerAvailability", "ecr:InitiateLayerUpload", "ecr:UploadLayerPart",
               "ecr:CompleteLayerUpload", "ecr:PutImage", "ecr:BatchGetImage", "ecr:DescribeImages"],
              [f"arn:aws:ecr:{region}:{acct}:repository/{p}-api"])
        allow(["ssm:GetParameter", "ssm:PutParameter"], [f"arn:aws:ssm:{region}:{acct}:parameter{cfg.image_tag_param}"])
        allow(["ecs:DescribeTaskDefinition", "ecs:RegisterTaskDefinition", "ecs:DescribeServices", "ecs:DescribeTasks"],
              ["*"])
        allow(["ecs:RunTask"], [f"arn:aws:ecs:{region}:{acct}:task-definition/{p}-migrate:*"])
        allow(["iam:PassRole"], [f"arn:aws:iam::{acct}:role/PpApp-{cfg.env}-*"],
              {"StringEquals": {"iam:PassedToService": "ecs-tasks.amazonaws.com"}})
        allow(["cloudformation:DescribeStacks"], [f"arn:aws:cloudformation:*:{acct}:stack/Pp*-{cfg.env}/*"])
        allow(["s3:ListBucket"], [f"arn:aws:s3:::ppweb-{cfg.env}-site*"])
        allow(["s3:PutObject", "s3:DeleteObject"], [f"arn:aws:s3:::ppweb-{cfg.env}-site*/*"])
        allow(["cloudfront:CreateInvalidation", "cloudfront:GetInvalidation"],
              [f"arn:aws:cloudfront::{acct}:distribution/*"])
        allow(["logs:GetLogEvents"], [f"arn:aws:logs:{region}:{acct}:log-group:/{p}/api:*"])
        cdk.CfnOutput(self, "DeployRoleArn", value=role.role_arn)
```

Add to `infra/app.py` (import at the top):
```python
CicdStack(app, f"PpCicd-{cfg.env}", cfg=cfg, env=env)
```

- [ ] **Step 4: Run tests, lint, type-check, synth**

Run: `uv run pytest -q && uv run ruff check . && uv run mypy pp_infra`
Run the I5 `npx cdk synth --quiet` command.
Expected: all pass. The web bucket has no fixed name, so CloudFormation names it from the stack and logical id (`ppweb-dev-site<suffix>`); that is what the S3 permissions match. I12 Step 6 confirms it after the first deploy.

- [ ] **Step 5: Commit**

```bash
git add infra
git commit -m "feat(infra): GitHub OIDC deploy role scoped to the dev stacks"
```

---

### Task I9: CI workflow (pull request gates)

**Depends on:** B17, F7, I8. **Parallel group:** wave 16.

**Files:**
- Create: `.github/workflows/ci.yml`, `.gitleaks.toml`

**Interfaces:**
- Consumes: backend commands (B17: ruff, mypy, pytest with `--cov-fail-under=85`; B15: `export-openapi`), frontend scripts (F1: `lint`, `typecheck`, `test`, `build`, `gen:api`), infra tests (I1-I8).
- Produces: workflow `CI` triggered on `pull_request` to `main` and as a reusable workflow (`workflow_call`, used by I10). Jobs `backend`, `frontend`, `infra`, `security`; every job must pass. Required status checks for branch protection (set in I12): `backend`, `frontend`, `infra`, `security`.

- [ ] **Step 1: Write the workflow**

`.github/workflows/ci.yml`:
```yaml
name: CI

on:
  pull_request:
    branches: [main]
  workflow_call:

permissions:
  contents: read

concurrency:
  group: ci-${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true

jobs:
  backend:
    runs-on: ubuntu-24.04
    defaults: { run: { working-directory: backend } }
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v4
        with: { version: "0.5.11", enable-cache: true }
      - run: uv sync --frozen
      - run: uv run ruff check .
      - run: uv run ruff format --check .
      - run: uv run mypy app
      - name: Tests with coverage gate (Postgres and Redis via testcontainers)
        run: uv run pytest --cov=app --cov-report=term-missing --cov-fail-under=85 -q
      - name: Dependency audit
        run: |
          uv export --frozen --no-dev --no-hashes --format requirements-txt > "$RUNNER_TEMP/requirements.txt"
          uvx pip-audit==2.7.3 --strict -r "$RUNNER_TEMP/requirements.txt"

  frontend:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with: { node-version: "20", cache: npm, cache-dependency-path: frontend/package-lock.json }
      - uses: astral-sh/setup-uv@v4
        with: { version: "0.5.11", enable-cache: true }
      - run: npm ci
        working-directory: frontend
      - name: OpenAPI client drift check
        run: |
          (cd backend && uv sync --frozen && uv run python -m app.cli export-openapi --out ../frontend/openapi.json)
          (cd frontend && npm run gen:api)
          git diff --exit-code -- frontend/openapi.json frontend/src/api/schema.d.ts
      - run: npm run lint
        working-directory: frontend
      - run: npm run typecheck
        working-directory: frontend
      - run: npm test
        working-directory: frontend
      - run: npm run build
        working-directory: frontend
      - run: npm audit --omit=dev --audit-level=high
        working-directory: frontend

  infra:
    runs-on: ubuntu-24.04
    defaults: { run: { working-directory: infra } }
    env:
      PP_ENV: dev
      PP_AWS_ACCOUNT: "111122223333"
      PP_DOMAIN_NAME: example.com
      PP_HOSTED_ZONE_ID: Z0123456789ABC
      PP_ALARM_EMAIL: alerts@example.com
      PP_GITHUB_REPO: ${{ github.repository }}
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v4
        with: { version: "0.5.11", enable-cache: true }
      - uses: actions/setup-node@v4
        with: { node-version: "20", cache: npm, cache-dependency-path: infra/package-lock.json }
      - run: uv sync --frozen
      - run: npm ci
      - run: uv run ruff check .
      - run: uv run mypy pp_infra
      - run: uv run pytest -q
      - name: Synth (placeholder account, no AWS access)
        run: npx cdk synth --quiet

  security:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }
      - name: Secret scan
        run: docker run --rm -v "$PWD:/repo" zricethezav/gitleaks:v8.21.2 detect --source /repo --config /repo/.gitleaks.toml --no-banner --redact
      - name: Build image
        run: docker build -t pp-api:ci backend
      - name: Image scan
        uses: aquasecurity/trivy-action@0.28.0
        with:
          image-ref: pp-api:ci
          severity: CRITICAL,HIGH
          ignore-unfixed: true
          exit-code: "1"
```

`.gitleaks.toml`:
```toml
[extend]
useDefault = true

[allowlist]
description = "Local-only development passwords used by docker compose and tests"
regexes = ['''app_migrator_local''', '''app_user_local_password''', '''app_user_test''']
paths = ['''frontend/package-lock\.json''', '''backend/uv\.lock''', '''infra/package-lock\.json''']
```

- [ ] **Step 2: Lock the infra npm dependencies**

Run (in `infra/`): `npm install` (creates `infra/package-lock.json` for `npm ci`).

- [ ] **Step 3: Validate the workflow locally**

Run (repo root): `docker run --rm -v "$PWD:/repo" -w /repo rhysd/actionlint:1.7.4 -color`
Expected: no findings.
Run the jobs' commands locally once (`backend`, `frontend`, `infra` sections) to confirm they pass before pushing.

- [ ] **Step 4: Commit**

```bash
git add .github/workflows/ci.yml .gitleaks.toml infra/package-lock.json
git commit -m "ci: pull request gates for backend, frontend, infra and security"
```

---

### Task I10: Deploy workflow (main -> dev)

**Depends on:** I9. **Parallel group:** wave 17.

**Files:**
- Create: `.github/workflows/deploy-dev.yml`, `scripts/run-migrations.sh`

**Interfaces:**
- Consumes: `CI` reusable workflow (I9); `PpApp-dev` outputs `ClusterName`, `ServiceName`, `MigrateTaskFamily`, `MigrateSecurityGroupId`, `PrivateSubnetIds` (I5); `PpWeb-dev` outputs `BucketName`, `DistributionId` (I6); `PpCicd-dev` role (I8); SSM `/pp/dev/image-tag`.
- Produces: on every push to `main` (and manual `workflow_dispatch`), in order:
  1. CI (all jobs).
  2. Build the ARM64 image once, tag = commit SHA, push to ECR `pp-dev-api` (immutable).
  3. Run migrations with the **new** image as a one-off Fargate task (`scripts/run-migrations.sh`); fail the deploy if the task exits non-zero.
  4. Write the SHA to `/pp/dev/image-tag`, then `cdk deploy 'Pp*-dev'` (ECS rolling deploy with circuit breaker and automatic rollback; CloudFormation waits for a steady state).
  5. Build the frontend, sync to S3 (hashed assets cached 1 year, `index.html` no-cache), invalidate `/index.html`.
  6. Smoke tests: `https://dev.<domain>/api/health/ready` returns 200 (retries for up to 2 minutes) and `https://origin.dev.<domain>/api/health/ready` returns 403 (ALB rejects requests that skip CloudFront).
- GitHub repository **variables** (not secrets) used: `PP_AWS_ACCOUNT`, `PP_DOMAIN_NAME`, `PP_HOSTED_ZONE_ID`, `PP_ALARM_EMAIL`, `PP_DEPLOY_ROLE_ARN`.
- Migrations must be backward compatible with the previous release (expand first, contract in a later release), because the old tasks keep serving while migrations run. This rule is written into the runbook (I12).

- [ ] **Step 1: Write the migration script**

`scripts/run-migrations.sh`:
```bash
#!/usr/bin/env bash
# Run Alembic migrations for one image tag as a one-off Fargate task.
# Usage: scripts/run-migrations.sh <image-uri>
set -euo pipefail

IMAGE="$1"
STACK="PpApp-${PP_ENV:?}"
out() { aws cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }

CLUSTER="$(out ClusterName)"
FAMILY="$(out MigrateTaskFamily)"
SG="$(out MigrateSecurityGroupId)"
SUBNETS="$(out PrivateSubnetIds)"

# New task definition revision = current one with the new image.
aws ecs describe-task-definition --task-definition "$FAMILY" --query taskDefinition --output json \
  | jq --arg img "$IMAGE" '.containerDefinitions[0].image = $img
      | del(.taskDefinitionArn, .revision, .status, .requiresAttributes, .compatibilities,
            .registeredAt, .registeredBy)' > "$RUNNER_TEMP/migrate-td.json"
TD_ARN="$(aws ecs register-task-definition --cli-input-json "file://$RUNNER_TEMP/migrate-td.json" \
  --query taskDefinition.taskDefinitionArn --output text)"

TASK_ARN="$(aws ecs run-task --cluster "$CLUSTER" --task-definition "$TD_ARN" --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[${SUBNETS}],securityGroups=[${SG}],assignPublicIp=DISABLED}" \
  --query 'tasks[0].taskArn' --output text)"
echo "Migration task: $TASK_ARN"

aws ecs wait tasks-stopped --cluster "$CLUSTER" --tasks "$TASK_ARN"

TASK_ID="${TASK_ARN##*/}"
aws logs get-log-events --log-group-name "/pp-${PP_ENV}/api" --log-stream-name "migrate/migrate/${TASK_ID}" \
  --query 'events[].message' --output text || echo "(no migration logs found)"

EXIT_CODE="$(aws ecs describe-tasks --cluster "$CLUSTER" --tasks "$TASK_ARN" \
  --query 'tasks[0].containers[0].exitCode' --output text)"
if [ "$EXIT_CODE" != "0" ]; then
  echo "Migration failed with exit code ${EXIT_CODE}" >&2
  exit 1
fi
echo "Migrations applied."
```
Run: `chmod +x scripts/run-migrations.sh`
(The `|| echo` only covers printing logs, which can legitimately be missing; the exit code check is what gates the deploy.)

- [ ] **Step 2: Write the workflow**

`.github/workflows/deploy-dev.yml`:
```yaml
name: Deploy dev

on:
  push:
    branches: [main]
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: deploy-dev
  cancel-in-progress: false

jobs:
  ci:
    uses: ./.github/workflows/ci.yml

  deploy:
    needs: ci
    runs-on: ubuntu-24.04
    timeout-minutes: 60
    permissions:
      contents: read
      id-token: write
    env:
      AWS_REGION: eu-west-2
      PP_ENV: dev
      PP_AWS_ACCOUNT: ${{ vars.PP_AWS_ACCOUNT }}
      PP_DOMAIN_NAME: ${{ vars.PP_DOMAIN_NAME }}
      PP_HOSTED_ZONE_ID: ${{ vars.PP_HOSTED_ZONE_ID }}
      PP_ALARM_EMAIL: ${{ vars.PP_ALARM_EMAIL }}
      PP_GITHUB_REPO: ${{ github.repository }}
      IMAGE_TAG: ${{ github.sha }}
    steps:
      - uses: actions/checkout@v4

      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ vars.PP_DEPLOY_ROLE_ARN }}
          aws-region: eu-west-2
          role-session-name: deploy-dev-${{ github.run_id }}

      - id: ecr
        uses: aws-actions/amazon-ecr-login@v2

      - uses: docker/setup-qemu-action@v3
      - uses: docker/setup-buildx-action@v3

      - name: Build and push image (linux/arm64, tag = commit SHA)
        run: |
          IMAGE="${{ steps.ecr.outputs.registry }}/pp-dev-api:${IMAGE_TAG}"
          docker buildx build --platform linux/arm64 -t "$IMAGE" --push backend
          echo "IMAGE=$IMAGE" >> "$GITHUB_ENV"

      - name: Run database migrations with the new image
        run: scripts/run-migrations.sh "$IMAGE"

      - name: Record image tag
        run: aws ssm put-parameter --name /pp/dev/image-tag --type String --value "$IMAGE_TAG" --overwrite

      - uses: astral-sh/setup-uv@v4
        with: { version: "0.5.11", enable-cache: true }
      - uses: actions/setup-node@v4
        with:
          node-version: "20"
          cache: npm
          cache-dependency-path: |
            infra/package-lock.json
            frontend/package-lock.json

      - name: CDK deploy (infra and ECS rolling deploy)
        working-directory: infra
        run: |
          uv sync --frozen
          npm ci
          npx cdk deploy 'Pp*-dev' --require-approval never --progress events

      - name: Build and publish the web app
        run: |
          out() { aws cloudformation describe-stacks --stack-name PpWeb-dev \
            --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
          BUCKET="$(out BucketName)"
          DIST="$(out DistributionId)"
          cd frontend
          npm ci
          npm run build
          aws s3 sync dist "s3://$BUCKET" --delete --exclude index.html \
            --cache-control "public,max-age=31536000,immutable"
          aws s3 cp dist/index.html "s3://$BUCKET/index.html" --cache-control "no-cache"
          aws cloudfront create-invalidation --distribution-id "$DIST" --paths /index.html

      - name: Smoke tests
        run: |
          for i in $(seq 1 24); do
            if curl -fsS "https://dev.${PP_DOMAIN_NAME}/api/health/ready"; then break; fi
            if [ "$i" = 24 ]; then echo "API not ready" >&2; exit 1; fi
            sleep 5
          done
          # The ALB only accepts CloudFront's IP ranges, so from a runner this either times out (000) or gets 403.
          code="$(curl -s -o /dev/null --max-time 10 -w '%{http_code}' "https://origin.dev.${PP_DOMAIN_NAME}/api/health/ready" || true)"
          case "$code" in 403|000) echo "origin protected ($code)";; *) echo "origin reachable without CloudFront (got $code)" >&2; exit 1;; esac
          test "$(curl -s -o /dev/null -w '%{http_code}' "https://dev.${PP_DOMAIN_NAME}/team")" = "200"
```
(`|| true` on the origin check is deliberate: curl exits non-zero on a timeout, and a timeout is the expected, passing result. It is not a skipped gate.)

- [ ] **Step 3: Validate**

Run (repo root): `docker run --rm -v "$PWD:/repo" -w /repo rhysd/actionlint:1.7.4 -color` and `shellcheck scripts/run-migrations.sh`
Expected: no findings.

- [ ] **Step 4: Commit**

```bash
git add .github/workflows/deploy-dev.yml scripts/run-migrations.sh
git commit -m "ci: deploy main to dev with migrations, ECS rollout, web publish and smoke tests"
```

---

### Task I11: Playwright end-to-end test against dev

**Depends on:** I10, F7. **Parallel group:** wave 18.

**Files:**
- Create: `e2e/package.json`, `e2e/tsconfig.json`, `e2e/playwright.config.ts`, `e2e/support/env.ts`, `e2e/support/cognito.ts`, `e2e/tests/foundation.spec.ts`, `e2e/.gitignore`

**Interfaces:**
- Consumes: the deployed dev app (I10); Cognito pool `PpAuth-dev` (I4); UI texts from F4-F7 ("Log in", "Team", "Invite", "Invite someone", "Send invitation", "Switch role", "Log out", "My tenancy", "My properties").
- Produces: `npm test` in `e2e/` runs the Definition-of-done journey against `E2E_BASE_URL`. It is run by the operator (I12) after deploys that touch sign-in or roles, **not** in the deploy pipeline, because it creates real Cognito users and Cognito sends real invitation emails.
- Environment (operator shell; never committed):

| Variable | Meaning |
|---|---|
| `E2E_BASE_URL` | `https://dev.<domain>` |
| `E2E_ADMIN_EMAIL`, `E2E_ADMIN_PASSWORD`, `E2E_ADMIN_TOTP_SECRET` | the seeded agency admin; the TOTP secret is the one shown on the MFA setup screen, saved in the operator's password manager |
| `E2E_INBOX` | a mailbox that supports plus addressing, e.g. `you@example.com`; test users become `you+e2e-<run>-tenant@example.com` |
| `E2E_USER_POOL_ID` | `PpAuth-dev` output `UserPoolId` |
| AWS credentials | the operator's dev-account session (`AWS_PROFILE`), allowed `cognito-idp:AdminSetUserPassword` and `AdminDeleteUser` |

- [ ] **Step 1: Create the project**

`e2e/package.json`:
```json
{
  "private": true,
  "type": "module",
  "scripts": { "test": "playwright test", "test:headed": "playwright test --headed" },
  "devDependencies": {
    "@aws-sdk/client-cognito-identity-provider": "3.712.0",
    "@playwright/test": "1.49.1",
    "@types/node": "20.17.10",
    "otplib": "12.0.1",
    "typescript": "5.6.3"
  }
}
```
Run (in `e2e/`): `npm install && npx playwright install chromium`

`e2e/tsconfig.json`:
```json
{
  "compilerOptions": {
    "target": "ES2022", "module": "ESNext", "moduleResolution": "Bundler",
    "strict": true, "skipLibCheck": true, "noEmit": true, "types": ["node"]
  },
  "include": ["**/*.ts"]
}
```

`e2e/.gitignore`:
```
node_modules/
test-results/
playwright-report/
```

`e2e/playwright.config.ts`:
```ts
import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  timeout: 120_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: process.env.E2E_BASE_URL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 900 } } },
  ],
});
```

- [ ] **Step 2: Write the support code**

`e2e/support/env.ts`:
```ts
function need(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`Missing environment variable ${name}`);
  return value;
}

export const env = {
  baseUrl: need("E2E_BASE_URL"),
  adminEmail: need("E2E_ADMIN_EMAIL"),
  adminPassword: need("E2E_ADMIN_PASSWORD"),
  adminTotpSecret: need("E2E_ADMIN_TOTP_SECRET"),
  inbox: need("E2E_INBOX"),
  userPoolId: need("E2E_USER_POOL_ID"),
};

const run = Date.now().toString(36);

export function testEmail(label: string): string {
  const [local, domain] = env.inbox.split("@");
  return `${local}+e2e-${run}-${label}@${domain}`;
}
```

`e2e/support/cognito.ts`:
```ts
import {
  AdminDeleteUserCommand,
  AdminSetUserPasswordCommand,
  CognitoIdentityProviderClient,
} from "@aws-sdk/client-cognito-identity-provider";
import { expect, type Page } from "@playwright/test";
import { authenticator } from "otplib";
import { env } from "./env";

const client = new CognitoIdentityProviderClient({ region: "eu-west-2" });

export const TEST_PASSWORD = `E2e-${Date.now()}-Aa1!`;

/** Skip the emailed temporary password: make the invited user's password permanent. */
export async function setPermanentPassword(email: string): Promise<void> {
  await client.send(new AdminSetUserPasswordCommand({
    UserPoolId: env.userPoolId, Username: email, Password: TEST_PASSWORD, Permanent: true,
  }));
}

export async function deleteCognitoUser(email: string): Promise<void> {
  await client.send(new AdminDeleteUserCommand({ UserPoolId: env.userPoolId, Username: email }))
    .catch((e: { name?: string }) => { if (e.name !== "UserNotFoundException") throw e; });
}

/**
 * Log in from the app's welcome screen through the Cognito hosted UI.
 * Selectors match the Cognito classic hosted UI (the default for domains created by AuthStack).
 * The classic UI renders the sign-in form twice (desktop and mobile); `visible=true` picks the shown one.
 */
export async function logIn(page: Page, email: string, password: string, totpSecret?: string): Promise<void> {
  await page.goto("/");
  await page.getByRole("button", { name: "Log in" }).click();
  await page.waitForURL(/amazoncognito\.com/);
  await page.locator('input[name="username"]:visible').fill(email);
  await page.locator('input[name="password"]:visible').fill(password);
  await page.locator('input[name="signInSubmitButton"]:visible').click();
  if (totpSecret) {
    const code = page.locator('input[name="totpCode"]:visible, input#totpCode:visible').first();
    await code.waitFor();
    await code.fill(authenticator.generate(totpSecret));
    await page.locator('button[type="submit"]:visible, input[type="submit"]:visible').first().click();
  }
  await page.waitForURL(new RegExp(`^${env.baseUrl.replace(/\./g, "\\.")}/`));
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
}

export async function logOut(page: Page): Promise<void> {
  await page.goto("/profile");
  await page.getByRole("button", { name: "Log out" }).click();
  await page.waitForURL(/\/$/);
  await expect(page.getByRole("button", { name: "Log in" })).toBeVisible();
}
```

- [ ] **Step 3: Write the journey test**

`e2e/tests/foundation.spec.ts`:
```ts
import { expect, test, type Browser, type Page } from "@playwright/test";
import { deleteCognitoUser, logIn, logOut, setPermanentPassword, TEST_PASSWORD } from "../support/cognito";
import { env, testEmail } from "../support/env";

test.describe.configure({ mode: "serial" });

const landlord = testEmail("landlord");
const tenant = testEmail("tenant");
let admin: Page;

async function newPage(browser: Browser): Promise<Page> {
  return (await browser.newContext()).newPage();
}

async function invite(page: Page, fullName: string, email: string, role: string): Promise<void> {
  await page.goto("/team");
  await page.getByRole("button", { name: "Invite" }).click();
  const dialog = page.getByRole("dialog", { name: "Invite someone" });
  await dialog.getByLabel("Full name").fill(fullName);
  await dialog.getByLabel("Email").fill(email);
  await dialog.getByLabel("Role").selectOption(role);
  await dialog.getByRole("button", { name: "Send invitation" }).click();
  await expect(page.getByRole("status")).toContainText(`Invitation sent to ${email}`);
}

test.beforeAll(async ({ browser }) => {
  admin = await newPage(browser);
});

test.afterAll(async () => {
  await deleteCognitoUser(landlord);
  await deleteCognitoUser(tenant);
});

test("agency admin logs in with MFA and sees the agency layout", async () => {
  await logIn(admin, env.adminEmail, env.adminPassword, env.adminTotpSecret);
  const nav = admin.getByRole("navigation", { name: "Main" });
  for (const item of ["Dashboard", "Properties", "Issues and complaints", "Team"]) {
    await expect(nav.getByRole("link", { name: item })).toBeVisible();
  }
});

test("admin invites a landlord and a tenant", async () => {
  await invite(admin, "E2E Landlord", landlord, "landlord");
  await invite(admin, "E2E Tenant", tenant, "tenant");
  await expect(admin.getByText(landlord)).toBeVisible();
  await expect(admin.getByText(tenant)).toBeVisible();
});

test("landlord logs in and sees the landlord layout", async ({ browser }) => {
  await setPermanentPassword(landlord);
  const page = await newPage(browser);
  await logIn(page, landlord, TEST_PASSWORD);
  const nav = page.getByRole("navigation", { name: "Main" });
  await expect(nav.getByRole("link", { name: "My properties" })).toBeVisible();
  await expect(nav.getByRole("link", { name: "Team" })).toHaveCount(0);
  await logOut(page);
});

test("tenant with a second membership switches roles, and removal takes effect", async ({ browser }) => {
  await setPermanentPassword(tenant);
  await invite(admin, "E2E Tenant", tenant, "landlord"); // same person, second membership

  const page = await newPage(browser);
  await logIn(page, tenant, TEST_PASSWORD);
  await page.goto("/profile");
  const switcher = page.getByRole("button", { name: /Landlord/ });
  await switcher.click();
  await expect(page.getByRole("status")).toContainText("Now viewing as Landlord");
  await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "My properties" })).toBeVisible();

  await page.goto("/profile");
  await page.getByRole("button", { name: /Tenant/ }).click();
  await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "My tenancy" })).toBeVisible();

  // Admin removes the landlord membership; the user's next request no longer offers it.
  await admin.goto("/team");
  const row = admin.getByRole("listitem").filter({ hasText: tenant }).filter({ hasText: "Landlord" });
  await row.getByRole("button", { name: /^Remove/ }).click();
  await admin.getByRole("dialog").getByRole("button", { name: "Remove" }).click();
  await expect(admin.getByRole("status")).toContainText("Removed");

  await page.goto("/profile");
  await expect(page.getByText("Switch role")).toHaveCount(0);
  await logOut(page);
});

test("admin removes the test users", async () => {
  await admin.goto("/team");
  for (const email of [landlord, tenant]) {
    const row = admin.getByRole("listitem").filter({ hasText: email }).first();
    if ((await row.count()) === 0) continue;
    await row.getByRole("button", { name: /^Remove/ }).click();
    await admin.getByRole("dialog").getByRole("button", { name: "Remove" }).click();
    await expect(admin.getByRole("status")).toContainText("Removed");
  }
  await logOut(admin);
});
```

- [ ] **Step 4: Type-check**

Run (in `e2e/`): `npx tsc -p .`
Expected: no errors.

- [ ] **Step 5: Run against dev (after the first deploy in I12)**

Run (in `e2e/`, with the variables above exported): `npm run test:headed`
Expected: 5 passed. If a hosted UI selector does not match (Cognito sometimes changes its classic page), fix the selector in `support/cognito.ts` only, and re-run.

- [ ] **Step 6: Commit**

```bash
git add e2e
git commit -m "test(e2e): Playwright journey for invite, login, roles, switching and removal"
```

---

### Task I12: Dev setup runbook and first deploy

**Depends on:** I10, I11, B15. **Parallel group:** wave 19 (operator-run; deploys are never done by an agent).

**Files:**
- Create: `docs/runbooks/dev-setup.md`

**Interfaces:**
- Consumes: every stack (I1-I8), workflows (I9, I10), CLI (B15), E2E (I11), local-dev runbook (B17).
- Produces: the operator procedure that takes an empty dev account to the spec's Definition of Done.

- [ ] **Step 1: Write the runbook**

`docs/runbooks/dev-setup.md`:
````markdown
# Dev environment: first-time setup and operations

Everything here runs from your own machine with an AWS session for the **dev account**.
After this one-time setup, every change reaches dev only through GitHub Actions (`Deploy dev`).

## 0. Prerequisites

- AWS Organization with a management account and a separate **dev** account; an AWS CLI profile for dev
  (e.g. IAM Identity Center): `export AWS_PROFILE=pp-dev AWS_REGION=eu-west-2`.
- A Route 53 public hosted zone for your domain **in the dev account** (or a delegated subdomain zone).
- A private GitHub repository for this code.
- Tools: Docker (with buildx), Node 20, `uv`, `jq`, AWS CLI v2.

## 1. Operator variables

```bash
export PP_ENV=dev
export PP_AWS_ACCOUNT=<12-digit dev account id>
export PP_DOMAIN_NAME=<your domain, e.g. example.com>
export PP_HOSTED_ZONE_ID=<hosted zone id>
export PP_ALARM_EMAIL=<where alarms go>
export PP_GITHUB_REPO=<owner/repo>
```

## 2. Bootstrap CDK (once per account and region)

```bash
cd infra && npm ci && uv sync --frozen
npx cdk bootstrap "aws://$PP_AWS_ACCOUNT/eu-west-2" "aws://$PP_AWS_ACCOUNT/us-east-1"
```

## 3. Deploy the foundation stacks (no app yet)

```bash
npx cdk deploy PpRegistry-dev PpCicd-dev PpNetwork-dev PpData-dev PpAuth-dev PpLocalDevAuth --require-approval broadening
```
Confirm the SNS email later (step 7) and note the outputs: `PpCicd-dev.DeployRoleArn`, `PpAuth-dev.UserPoolId`,
`PpLocalDevAuth.*` (for `backend/.env`, see `local-dev.md`).

## 4. Push the first image and record its tag

```bash
cd ..   # repo root
REGISTRY="$PP_AWS_ACCOUNT.dkr.ecr.eu-west-2.amazonaws.com"
TAG="$(git rev-parse HEAD)"
aws ecr get-login-password | docker login --username AWS --password-stdin "$REGISTRY"
docker buildx build --platform linux/arm64 -t "$REGISTRY/pp-dev-api:$TAG" --push backend
aws ssm put-parameter --name /pp/dev/image-tag --type String --value "$TAG"
```

## 5. Deploy the rest

```bash
cd infra && npx cdk deploy 'Pp*-dev' --require-approval broadening && cd ..
```
The API task starts against an empty database; `/api/health/ready` still passes (it only checks connectivity).

## 6. Run the first migration and check names

```bash
mkdir -p tmp && RUNNER_TEMP="$PWD/tmp" scripts/run-migrations.sh "$REGISTRY/pp-dev-api:$TAG"
aws cloudformation describe-stacks --stack-name PpWeb-dev --query "Stacks[0].Outputs" --output table
```
Check `BucketName` starts with `ppweb-dev-site` (the deploy role's S3 permissions rely on it).
Check the origin is protected: `curl -s -o /dev/null --max-time 10 -w '%{http_code}\n' https://origin.dev.$PP_DOMAIN_NAME/api/health/ready`
prints `403` or `000`, never `200`.

## 7. Seed the first agency admin

```bash
out() { aws cloudformation describe-stacks --stack-name PpApp-dev --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
aws ecs run-task --cluster "$(out ClusterName)" --task-definition pp-dev-migrate --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[$(out PrivateSubnetIds)],securityGroups=[$(out MigrateSecurityGroupId)],assignPublicIp=DISABLED}" \
  --overrides '{"containerOverrides":[{"name":"migrate","command":["python","-m","app.cli","seed-agency","--name","<Agency name>","--admin-email","<your email>","--admin-name","<Your name>"]}]}'
```
The migrate task is the only task with migrator database access, and its role may create Cognito users.
The command prints the new agency and membership ids as JSON in the `/pp-dev/api` log group.

Then:
- Confirm the SNS subscription email ("AWS Notification - Subscription Confirmation").
- Open `https://dev.<domain>`, log in with the emailed temporary password, choose a new password,
  set up two-factor sign-in (save the secret in your password manager - E2E needs it), log in again.

## 8. Connect GitHub

- Repository **variables** (Settings - Secrets and variables - Actions - Variables): `PP_AWS_ACCOUNT`,
  `PP_DOMAIN_NAME`, `PP_HOSTED_ZONE_ID`, `PP_ALARM_EMAIL`, `PP_DEPLOY_ROLE_ARN`. No repository secrets are needed.
- Branch protection on `main`: require a pull request, require status checks `backend`, `frontend`, `infra`,
  `security`, block force pushes.
- Merge a pull request: `Deploy dev` runs CI, migrations, CDK, web publish and smoke tests.

## 9. Verify the Definition of Done

1. `https://dev.<domain>` is live; the last deploy came from GitHub Actions.
2. E2E: `cd e2e && npm ci && npx playwright install chromium && npm run test:headed` with the variables from the E2E task.
3. Isolation matrix passes in CI (`backend` job, `tests/isolation`).
4. CloudWatch Logs Insights on `/pp-dev/api`:
   `fields @timestamp, request_id, status, duration_ms, path | sort @timestamp desc | limit 20` shows JSON fields, no emails in clear.
5. CloudWatch alarms `pp-dev-*` exist and are `OK`; RDS automated backups show a recent snapshot window.

## Rules

- **Migrations are expand-then-contract.** The old tasks keep serving while a migration runs, so a release may only
  add (tables, nullable columns, indexes). Removing or renaming happens in a later release after no code uses it.
- **Dev holds synthetic data only.** Never put real tenant or landlord personal data in dev.
- Secrets live in Secrets Manager only: `pp-dev/db/migrator`, `pp-dev/db/app-user`, `pp-dev/origin-verify`.
  Rotate the app user password by changing the secret value and running a deploy (the migration task re-applies it).

## Cost control (dev)

Roughly USD 90-130 per month, mostly NAT gateway, ALB and RDS. Out of hours:
```bash
aws ecs update-service --cluster pp-dev --service pp-dev-api --desired-count 0
aws rds stop-db-instance --db-instance-identifier "$(aws rds describe-db-instances --query "DBInstances[?DBName=='pp'].DBInstanceIdentifier" --output text)"
```
RDS restarts by itself after 7 days. The next deploy sets the service back to 1 task.

## Later: adding prod

Add a prod account, a `PP_ENV=prod` configuration with production sizing (Multi-AZ RDS, 2 tasks, deletion
protection, longer log retention), a `PpCicd-prod` role trusted for a GitHub `production` environment with required
reviewers, and a `deploy-prod.yml` job that promotes the **same image tag** already running in dev.
````

- [ ] **Step 2: Commit**

```bash
git add docs/runbooks/dev-setup.md
git commit -m "docs: dev environment first-time setup and operations runbook"
```

- [ ] **Step 3: Operator runs the runbook (human, not an agent)**

The operator follows `docs/runbooks/dev-setup.md` sections 0-9. The Foundation is done when every item in section 9 passes.
