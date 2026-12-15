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
        provider = iam.OpenIdConnectProvider(
            self, "GitHub", url=f"https://{GITHUB_OIDC}", client_ids=["sts.amazonaws.com"]
        )
        role = iam.Role(
            self,
            "Deploy",
            role_name=f"{p}-github-deploy",
            max_session_duration=cdk.Duration.hours(1),
            assumed_by=iam.WebIdentityPrincipal(
                provider.open_id_connect_provider_arn,
                conditions={
                    "StringEquals": {
                        f"{GITHUB_OIDC}:aud": "sts.amazonaws.com",
                        f"{GITHUB_OIDC}:sub": f"repo:{cfg.github_repo}:ref:refs/heads/main",
                    },
                },
            ),
        )

        def allow(actions: list[str], resources: list[str], conditions: dict[str, Any] | None = None) -> None:
            role.add_to_policy(
                iam.PolicyStatement(actions=actions, resources=resources, conditions=conditions)
            )

        allow(["sts:AssumeRole"], [f"arn:aws:iam::{acct}:role/cdk-hnb659fds-*-{acct}-*"])
        allow(["ecr:GetAuthorizationToken"], ["*"])
        allow(
            [
                "ecr:BatchCheckLayerAvailability",
                "ecr:InitiateLayerUpload",
                "ecr:UploadLayerPart",
                "ecr:CompleteLayerUpload",
                "ecr:PutImage",
                "ecr:BatchGetImage",
                "ecr:DescribeImages",
            ],
            [
                f"arn:aws:ecr:{region}:{acct}:repository/{p}-api",
                f"arn:aws:ecr:{region}:{acct}:repository/{p}-public-site",
            ],
        )
        allow(
            ["ssm:GetParameter", "ssm:PutParameter"],
            [
                f"arn:aws:ssm:{region}:{acct}:parameter{cfg.image_tag_param}",
                f"arn:aws:ssm:{region}:{acct}:parameter{cfg.site_image_tag_param}",
            ],
        )
        allow(
            [
                "ecs:DescribeTaskDefinition",
                "ecs:RegisterTaskDefinition",
                "ecs:DescribeServices",
                "ecs:DescribeTasks",
            ],
            ["*"],
        )
        allow(["ecs:RunTask"], [f"arn:aws:ecs:{region}:{acct}:task-definition/{p}-migrate:*"])
        allow(
            ["iam:PassRole"],
            [f"arn:aws:iam::{acct}:role/PpApp-{cfg.env}-*"],
            {"StringEquals": {"iam:PassedToService": "ecs-tasks.amazonaws.com"}},
        )
        allow(["cloudformation:DescribeStacks"], [f"arn:aws:cloudformation:*:{acct}:stack/Pp*-{cfg.env}/*"])
        own_account = {"StringEquals": {"s3:ResourceAccount": acct}}
        allow(["s3:ListBucket"], [f"arn:aws:s3:::ppweb-{cfg.env}-site*"], own_account)
        allow(["s3:PutObject", "s3:DeleteObject"], [f"arn:aws:s3:::ppweb-{cfg.env}-site*/*"], own_account)
        allow(
            ["cloudfront:CreateInvalidation", "cloudfront:GetInvalidation"],
            [f"arn:aws:cloudfront::{acct}:distribution/*"],
        )
        allow(["logs:GetLogEvents"], [f"arn:aws:logs:{region}:{acct}:log-group:/{p}/api:*"])
        cdk.CfnOutput(self, "DeployRoleArn", value=role.role_arn)
