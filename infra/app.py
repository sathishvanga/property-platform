import aws_cdk as cdk

from pp_infra.app_service import PURGE_TASK_GROUP, AppStack
from pp_infra.auth import AuthStack
from pp_infra.cicd import CicdStack
from pp_infra.config import load_env_config
from pp_infra.data import DataStack
from pp_infra.monitoring import MonitoringStack
from pp_infra.network import NetworkStack
from pp_infra.registry import RegistryStack
from pp_infra.web import EdgeCertStack, WebStack

app = cdk.App()
cfg = load_env_config()
env = cdk.Environment(account=cfg.account, region=cfg.region)
cdk.Tags.of(app).add("project", "property-platform")
cdk.Tags.of(app).add("env", cfg.env)

network = NetworkStack(app, f"PpNetwork-{cfg.env}", cfg=cfg, env=env)
auth = AuthStack(
    app,
    f"PpAuth-{cfg.env}",
    name=cfg.prefix,
    domain_prefix=cfg.cognito_domain_prefix,
    app_base_urls=[f"https://{cfg.web_host}"],
    local_app_origin=cfg.local_app_origin if cfg.env == "dev" else None,
    env=env,
)
data = DataStack(app, f"PpData-{cfg.env}", cfg=cfg, vpc=network.vpc, env=env)
registry = RegistryStack(app, f"PpRegistry-{cfg.env}", cfg=cfg, env=env)
app_stack = AppStack(
    app,
    f"PpApp-{cfg.env}",
    cfg=cfg,
    vpc=network.vpc,
    data=data,
    auth=auth,
    repo=registry.repo,
    site_repo=registry.site_repo,
    env=env,
)
us_east = cdk.Environment(account=cfg.account, region="us-east-1")
edge = EdgeCertStack(app, f"PpEdgeCert-{cfg.env}", cfg=cfg, env=us_east, cross_region_references=True)
WebStack(
    app,
    f"PpWeb-{cfg.env}",
    cfg=cfg,
    cert=edge.cert,
    origin_secret=app_stack.origin_secret,
    media_bucket=data.media_bucket,
    documents_bucket=data.documents_bucket,
    env=env,
    cross_region_references=True,
)
MonitoringStack(
    app,
    f"PpMonitoring-{cfg.env}",
    cfg=cfg,
    alb=app_stack.alb,
    target_group=app_stack.target_group,
    service=app_stack.service,
    db=data.db,
    cluster=app_stack.cluster,
    jobs_schedule_group=app_stack.jobs_schedule_group_name,
    purge_task_group=PURGE_TASK_GROUP,
    env=env,
)
CicdStack(app, f"PpCicd-{cfg.env}", cfg=cfg, env=env)

app.synth()
