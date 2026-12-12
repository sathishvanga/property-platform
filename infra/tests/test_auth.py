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


def test_hosted_ui_branding_attached_to_client_after_domain() -> None:
    template = build()
    resources = template.find_resources("AWS::Cognito::UserPoolUICustomizationAttachment")
    assert len(resources) == 1
    (attachment,) = resources.values()
    props = attachment["Properties"]
    assert props["ClientId"] == {"Ref": next(iter(template.find_resources("AWS::Cognito::UserPoolClient")))}
    for colour in ("#14243A", "#356AE6", "#2450C4"):
        assert colour in props["CSS"]
    assert ".submitButton-customizable:hover" in props["CSS"]
    domains = template.find_resources("AWS::Cognito::UserPoolDomain")
    assert domains
    assert set(domains) <= set(attachment["DependsOn"])


def test_client_cannot_write_email_attributes() -> None:
    clients = build().find_resources("AWS::Cognito::UserPoolClient")
    write = next(iter(clients.values()))["Properties"]["WriteAttributes"]
    assert write == ["name"]
    assert "email" not in write and "email_verified" not in write
