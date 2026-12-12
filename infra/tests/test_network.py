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
    t.has_resource_properties(
        "AWS::EC2::VPC",
        {"EnableDnsHostnames": True, "Tags": Match.array_with([{"Key": "Name", "Value": "pp-dev-vpc"}])},
    )
