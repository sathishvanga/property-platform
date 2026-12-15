import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from pp_infra.cicd import CicdStack
from pp_infra.config import EnvConfig


def build(cfg: EnvConfig) -> Template:
    app = cdk.App()
    env = cdk.Environment(account=cfg.account, region=cfg.region)
    return Template.from_stack(CicdStack(app, "Cicd", cfg=cfg, env=env))


def test_trust_is_main_branch_of_this_repo_only(cfg: EnvConfig) -> None:
    build(cfg).has_resource_properties(
        "AWS::IAM::Role",
        {
            "RoleName": "pp-dev-github-deploy",
            "MaxSessionDuration": 3600,
            "AssumeRolePolicyDocument": {
                "Statement": [
                    Match.object_like(
                        {
                            "Action": "sts:AssumeRoleWithWebIdentity",
                            "Condition": {
                                "StringEquals": {
                                    "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
                                    "token.actions.githubusercontent.com:sub": (
                                        "repo:owner/property-platform:ref:refs/heads/main"
                                    ),
                                }
                            },
                        }
                    )
                ]
            },
        },
    )


def _statements(cfg: EnvConfig) -> list[dict]:
    out: list[dict] = []
    for pol in build(cfg).find_resources("AWS::IAM::Policy").values():
        out.extend(pol["Properties"]["PolicyDocument"]["Statement"])
    return out


def test_no_admin_or_wildcard_actions(cfg: EnvConfig) -> None:
    assert "AdministratorAccess" not in str(build(cfg).to_json())
    for st in _statements(cfg):
        actions = [st["Action"]] if isinstance(st["Action"], str) else st["Action"]
        for action in actions:
            assert action != "*" and not action.endswith(":*"), action


def test_s3_scoped_to_site_bucket_and_own_account(cfg: EnvConfig) -> None:
    cond = {"StringEquals": {"s3:ResourceAccount": cfg.account}}
    t = build(cfg)
    t.has_resource_properties(
        "AWS::IAM::Policy",
        {
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Action": "s3:ListBucket",
                                "Resource": "arn:aws:s3:::ppweb-dev-site*",
                                "Condition": cond,
                            }
                        ),
                        Match.object_like(
                            {
                                "Action": ["s3:PutObject", "s3:DeleteObject"],
                                "Resource": "arn:aws:s3:::ppweb-dev-site*/*",
                                "Condition": cond,
                            }
                        ),
                    ]
                )
            }
        },
    )


def test_run_task_limited_to_migrate_definition(cfg: EnvConfig) -> None:
    build(cfg).has_resource_properties(
        "AWS::IAM::Policy",
        {
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Action": "ecs:RunTask",
                                "Resource": "arn:aws:ecs:eu-west-2:111122223333:"
                                "task-definition/pp-dev-migrate:*",
                            }
                        ),
                    ]
                )
            }
        },
    )


def test_can_assume_cdk_roles_and_pass_only_app_roles(cfg: EnvConfig) -> None:
    t = build(cfg)
    t.has_resource_properties(
        "AWS::IAM::Policy",
        {
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Action": "sts:AssumeRole",
                                "Resource": "arn:aws:iam::111122223333:role/cdk-hnb659fds-*-111122223333-*",
                            }
                        ),
                        Match.object_like(
                            {
                                "Action": "iam:PassRole",
                                "Condition": {
                                    "StringEquals": {"iam:PassedToService": "ecs-tasks.amazonaws.com"}
                                },
                            }
                        ),
                    ]
                )
            }
        },
    )


def test_deploy_role_has_no_media_or_scheduler_access(cfg: EnvConfig) -> None:
    # Photos are written only by the API task role; CloudFormation (through the CDK roles) creates
    # the bucket and the schedule, so the GitHub role itself needs nothing new.
    for st in _statements(cfg):
        rendered = str(st["Resource"])
        assert "ppdata" not in rendered.lower(), st
        actions = [st["Action"]] if isinstance(st["Action"], str) else st["Action"]
        assert not any(a.startswith("scheduler:") for a in actions), st


def test_can_push_the_public_site_image_and_record_its_tag(cfg: EnvConfig) -> None:
    t = build(cfg)
    statements = [
        s
        for p in t.find_resources("AWS::IAM::Policy").values()
        for s in p["Properties"]["PolicyDocument"]["Statement"]
    ]
    push = [s for s in statements if "ecr:PutImage" in s["Action"]]
    assert len(push) == 1
    assert push[0]["Resource"] == [
        "arn:aws:ecr:eu-west-2:111122223333:repository/pp-dev-api",
        "arn:aws:ecr:eu-west-2:111122223333:repository/pp-dev-public-site",
    ]
    tags = [s for s in statements if s["Action"] == ["ssm:GetParameter", "ssm:PutParameter"]]
    assert tags[0]["Resource"] == [
        "arn:aws:ssm:eu-west-2:111122223333:parameter/pp/dev/image-tag",
        "arn:aws:ssm:eu-west-2:111122223333:parameter/pp/dev/site-image-tag",
    ]
