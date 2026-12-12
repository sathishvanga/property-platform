import aws_cdk as cdk

from pp_infra.config import load_env_config

app = cdk.App()
cfg = load_env_config()
cdk.Tags.of(app).add("project", "property-platform")
cdk.Tags.of(app).add("env", cfg.env)
app.synth()
