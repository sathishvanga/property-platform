from typing import Any

import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from pp_infra.auth import AuthStack


def build(local_app_origin: str | None = None) -> Template:
    app = cdk.App()
    stack = AuthStack(
        app,
        "Auth",
        name="pp-dev",
        domain_prefix="pp-dev-111122223333",
        app_base_urls=["https://dev.example.com"],
        local_app_origin=local_app_origin,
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
            "AdminCreateUserConfig": Match.object_like({"AllowAdminCreateUserOnly": False}),
            "MfaConfiguration": "OFF",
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
            "CallbackURLs": ["https://dev.example.com/api/v1/auth/callback"],
            "LogoutURLs": ["https://dev.example.com/"],
            "PreventUserExistenceErrors": "ENABLED",
            "EnableTokenRevocation": True,
        },
    )


def test_mfa_is_off() -> None:
    pools = build().find_resources("AWS::Cognito::UserPool")
    assert len(pools) == 1
    props = next(iter(pools.values()))["Properties"]
    assert props["MfaConfiguration"] == "OFF"
    assert "EnabledMfas" not in props


def test_every_client_has_only_openid_email_profile_scopes() -> None:
    clients = _clients(build("http://localhost:5173"))
    assert len(clients) == 2
    for client in clients.values():
        scopes = client["AllowedOAuthScopes"]
        assert sorted(scopes) == ["email", "openid", "profile"]
        assert "aws.cognito.signin.user.admin" not in scopes


def test_hosted_domain() -> None:
    build().has_resource_properties("AWS::Cognito::UserPoolDomain", {"Domain": "pp-dev-111122223333"})


def test_hosted_ui_branding_attached_to_client_after_domain() -> None:
    template = build()
    resources = template.find_resources("AWS::Cognito::UserPoolUICustomizationAttachment")
    assert len(resources) == 1
    (attachment,) = resources.values()
    props = attachment["Properties"]
    web = next(k for k in template.find_resources("AWS::Cognito::UserPoolClient") if k.startswith("UsersWeb"))
    assert props["ClientId"] == {"Ref": web}
    for colour in ("#14243A", "#356AE6", "#2450C4"):
        assert colour in props["CSS"]
    assert ".submitButton-customizable:hover" in props["CSS"]
    domains = template.find_resources("AWS::Cognito::UserPoolDomain")
    assert domains
    assert set(domains) <= set(attachment["DependsOn"])


def test_client_write_attributes_are_email_and_name_only() -> None:
    # Cognito rejects a client that cannot write every REQUIRED attribute ("Invalid write
    # attributes specified while creating a client"), so email must be writable. A changed email
    # only takes effect after the new address is verified (keep_original, tested below).
    clients = build("http://localhost:5173").find_resources("AWS::Cognito::UserPoolClient")
    assert len(clients) == 2
    for client in clients.values():
        assert sorted(client["Properties"]["WriteAttributes"]) == ["email", "name"]


def test_every_required_attribute_is_writable_by_every_client() -> None:
    t = build("http://localhost:5173")
    (pool,) = t.find_resources("AWS::Cognito::UserPool").values()
    required = {a["Name"] for a in pool["Properties"].get("Schema", []) if a.get("Required")}
    assert "email" in required
    for client in t.find_resources("AWS::Cognito::UserPoolClient").values():
        assert required <= set(client["Properties"]["WriteAttributes"])


def test_email_change_requires_verification_before_update() -> None:
    build().has_resource_properties(
        "AWS::Cognito::UserPool",
        {
            "UserAttributeUpdateSettings": {"AttributesRequireVerificationBeforeUpdate": ["email"]},
            "AutoVerifiedAttributes": ["email"],
        },
    )


def test_hosted_ui_css_uses_only_documented_properties() -> None:
    css = next(iter(build().find_resources("AWS::Cognito::UserPoolUICustomizationAttachment").values()))[
        "Properties"
    ]["CSS"]
    for banned in ("font-family", "border-radius"):
        assert banned not in css
    for line in css.splitlines():
        if line.startswith((".inputField-customizable {", ".submitButton-customizable {")):
            assert "border-color" not in line


def test_self_sign_up_verifies_email_by_code() -> None:
    build().has_resource_properties(
        "AWS::Cognito::UserPool",
        {
            "AdminCreateUserConfig": Match.object_like({"AllowAdminCreateUserOnly": False}),
            "AutoVerifiedAttributes": ["email"],
            "VerificationMessageTemplate": Match.object_like(
                {
                    "DefaultEmailOption": "CONFIRM_WITH_CODE",
                    "EmailSubject": "Verify your email for Property Platform",
                    "EmailMessage": Match.string_like_regexp(r"\{####\}"),
                }
            ),
        },
    )


def test_invites_still_work_with_self_sign_up() -> None:
    build().has_resource_properties(
        "AWS::Cognito::UserPool",
        {
            "AdminCreateUserConfig": Match.object_like(
                {
                    "InviteMessageTemplate": Match.object_like(
                        {"EmailSubject": "You're invited to Property Platform"}
                    )
                }
            )
        },
    )


def _clients(t: Template) -> dict[str, dict[str, Any]]:
    return {k: v["Properties"] for k, v in t.find_resources("AWS::Cognito::UserPoolClient").items()}


def test_no_local_client_without_local_origin() -> None:
    t = build()
    assert len(_clients(t)) == 1
    assert not t.find_outputs("LocalClientId")


def test_local_client_mirrors_web_client_with_localhost_urls() -> None:
    t = build("http://localhost:5173")
    clients = _clients(t)
    assert len(clients) == 2
    web = next(p for k, p in clients.items() if k.startswith("UsersWeb"))
    local = next(p for k, p in clients.items() if k.startswith("UsersLocal"))
    assert local["ClientName"] == "pp-dev-local"
    assert local["CallbackURLs"] == ["http://localhost:5173/api/v1/auth/callback"]
    assert local["LogoutURLs"] == ["http://localhost:5173/"]
    # the deployed client keeps only its own URLs
    assert web["CallbackURLs"] == ["https://dev.example.com/api/v1/auth/callback"]
    assert web["LogoutURLs"] == ["https://dev.example.com/"]
    for key in (
        "GenerateSecret",
        "AllowedOAuthFlows",
        "AllowedOAuthScopes",
        "AllowedOAuthFlowsUserPoolClient",
        "ExplicitAuthFlows",
        "SupportedIdentityProviders",
        "PreventUserExistenceErrors",
        "EnableTokenRevocation",
        "AccessTokenValidity",
        "IdTokenValidity",
        "RefreshTokenValidity",
        "WriteAttributes",
    ):
        assert local[key] == web[key], key
    assert local["GenerateSecret"] is False
    assert len(t.find_resources("AWS::Cognito::UserPool")) == 1
    assert len(t.find_resources("AWS::Cognito::UserPoolDomain")) == 1
    t.has_output("LocalClientId", {})
    t.has_output("UserPoolId", {})
    t.has_output("DomainUrl", {})


def test_existing_logical_ids_are_stable() -> None:
    # Changing these would replace the deployed pool or client and lose every user.
    t = build("http://localhost:5173")
    assert "Users0A0EEA89" in t.find_resources("AWS::Cognito::UserPool")
    assert "UsersWebA39D1A70" in t.find_resources("AWS::Cognito::UserPoolClient")


def test_user_pool_has_deletion_protection_and_is_retained() -> None:
    t = build()
    t.has_resource_properties("AWS::Cognito::UserPool", {"DeletionProtection": "ACTIVE"})
    t.has_resource("AWS::Cognito::UserPool", {"DeletionPolicy": "Retain", "UpdateReplacePolicy": "Retain"})


def test_feature_plan_is_essentials_for_refresh_token_rotation() -> None:
    # Refresh token rotation is an Essentials feature; Plus is deliberately not enabled.
    build().has_resource_properties("AWS::Cognito::UserPool", {"UserPoolTier": "ESSENTIALS"})


def test_refresh_token_rotation_enabled_on_every_client() -> None:
    clients = _clients(build("http://localhost:5173"))
    assert len(clients) == 2
    for client in clients.values():
        assert client["RefreshTokenRotation"] == {"Feature": "ENABLED", "RetryGracePeriodSeconds": 10}
        # Rotation is incompatible with REFRESH_TOKEN_AUTH; the app refreshes via the token endpoint.
        assert client["ExplicitAuthFlows"] == ["ALLOW_USER_SRP_AUTH"]


def test_local_client_logical_id_is_stable() -> None:
    assert "UsersLocalEAF7DFDB" in build("http://localhost:5173").find_resources(
        "AWS::Cognito::UserPoolClient"
    )


def test_domain_is_pinned_to_the_classic_hosted_ui() -> None:
    # The CSS branding attachment only applies to the classic hosted UI (ManagedLoginVersion 1).
    build().has_resource_properties("AWS::Cognito::UserPoolDomain", {"ManagedLoginVersion": 1})
    assert "UsersDomainC6632324" in build().find_resources("AWS::Cognito::UserPoolDomain")
