import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from pp_infra.auth import AuthStack


def build() -> Template:
    app = cdk.App()
    stack = AuthStack(
        app,
        "Auth",
        name="pp-dev",
        domain_prefix="pp-dev-111122223333",
        app_base_urls=["https://dev.example.com"],
        env=cdk.Environment(account="111122223333", region="eu-west-2"),
    )
    return Template.from_stack(stack)


def test_user_pool_policy() -> None:
    build().has_resource_properties(
        "AWS::Cognito::UserPool",
        {
            "UserPoolName": "pp-dev-users",
            "UsernameAttributes": ["email"],
            "UsernameConfiguration": {"CaseSensitive": False},
            "AdminCreateUserConfig": Match.object_like({"AllowAdminCreateUserOnly": True}),
            "MfaConfiguration": "OPTIONAL",
            "EnabledMfas": ["SOFTWARE_TOKEN_MFA"],
            "Policies": {
                "PasswordPolicy": Match.object_like(
                    {"MinimumLength": 12, "RequireSymbols": True, "TemporaryPasswordValidityDays": 7}
                )
            },
        },
    )


def test_client_is_public_pkce_code_flow() -> None:
    build().has_resource_properties(
        "AWS::Cognito::UserPoolClient",
        {
            "GenerateSecret": False,
            "AllowedOAuthFlows": ["code"],
            "AllowedOAuthScopes": Match.array_with(
                ["openid", "email", "profile", "aws.cognito.signin.user.admin"]
            ),
            "CallbackURLs": ["https://dev.example.com/api/v1/auth/callback"],
            "LogoutURLs": ["https://dev.example.com/"],
            "PreventUserExistenceErrors": "ENABLED",
            "EnableTokenRevocation": True,
        },
    )


def test_hosted_domain() -> None:
    build().has_resource_properties("AWS::Cognito::UserPoolDomain", {"Domain": "pp-dev-111122223333"})
