import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from pp_infra.cicd import CicdStack
from pp_infra.config import EnvConfig


def build(cfg: EnvConfig) -> Template:
    app = cdk.App()
    env = cdk.Environment(account=cfg.account, region=cfg.region)
    return Template.from_stack(CicdStack(app, "Cicd", cfg=cfg, env=env))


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
                           "Condition": {"StringEquals": {
                               "iam:PassedToService": "ecs-tasks.amazonaws.com"}}}),
    ])}})
