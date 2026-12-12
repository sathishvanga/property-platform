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
