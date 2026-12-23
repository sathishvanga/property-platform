from typing import Any

import aws_cdk as cdk
from aws_cdk import aws_cognito as cognito
from constructs import Construct

# How many days an invite can be used (spec 12, D18): the life of the temporary password this pool
# emails to a person who has never signed in. The app gives its own invites the same life, because
# pp_infra/app_service.py passes this number to the backend as PP_INVITE_VALID_DAYS, so the two
# clocks cannot differ. The backend accepts 1 to 30 (tests/test_backend_settings.py).
INVITE_VALID_DAYS = 7
# Brand tokens from frontend/tailwind.config.ts. Classes and properties are limited to those the
# "Customizing hosted UI (classic) branding" page lists per class (no font-family, no
# border-radius, no border-color on input/submit); undocumented ones fail the deploy.
HOSTED_UI_CSS = "\n".join(
    [
        ".background-customizable { background-color: #14243A; }",
        ".banner-customizable { background-color: #14243A; padding: 20px 20px 20px 20px; }",
        ".logo-customizable { max-width: 100%; max-height: 100%; }",
        ".label-customizable { color: #14243A; font-weight: 600; }",
        ".textDescription-customizable { color: #475467; font-size: 14px; }",
        ".inputField-customizable { color: #14243A; background-color: #FFFFFF;"
        " border: 1px solid #D5DBE5; }",
        ".inputField-customizable:focus { border-color: #356AE6; }",
        ".submitButton-customizable { color: #FFFFFF; background-color: #356AE6; font-weight: bold; }",
        ".submitButton-customizable:hover { color: #FFFFFF; background-color: #2450C4; }",
        ".idpButton-customizable { color: #14243A; background-color: #F1F5FE; border-color: #D5DBE5; }",
        ".errorMessage-customizable { color: #B42318; font-size: 14px; }",
        ".legalText-customizable { color: #5B6676; font-size: 12px; }",
    ]
)


class AuthStack(cdk.Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        name: str,
        domain_prefix: str,
        app_base_urls: list[str],
        local_app_origin: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        self.user_pool = cognito.UserPool(
            self,
            "Users",
            user_pool_name=f"{name}-users",
            sign_in_aliases=cognito.SignInAliases(email=True),
            sign_in_case_sensitive=False,
            # Applicants create their own accounts from the apply page (spec section 4); a self-signed-up
            # user gets no agency access until the backend grants a membership.
            self_sign_up_enabled=True,
            user_verification=cognito.UserVerificationConfig(
                email_subject="Verify your email for Property Platform",
                email_body="Your Property Platform verification code is {####}.",
                email_style=cognito.VerificationEmailStyle.CODE,
            ),
            auto_verify=cognito.AutoVerifiedAttrs(email=True),
            # A user who changes their own email (required attributes are writable by every
            # app client) keeps the old verified address until the new one is verified.
            keep_original=cognito.KeepOriginalAttrs(email=True),
            standard_attributes=cognito.StandardAttributes(
                email=cognito.StandardAttribute(required=True, mutable=True),
                fullname=cognito.StandardAttribute(required=False, mutable=True),
            ),
            mfa=cognito.Mfa.OFF,
            password_policy=cognito.PasswordPolicy(
                min_length=12,
                require_lowercase=True,
                require_uppercase=True,
                require_digits=True,
                require_symbols=True,
                temp_password_validity=cdk.Duration.days(INVITE_VALID_DAYS),
            ),
            account_recovery=cognito.AccountRecovery.EMAIL_ONLY,
            user_invitation=cognito.UserInvitationConfig(
                email_subject="You're invited to Property Platform",
                email_body=(
                    "You have been invited to Property Platform. Sign in with your email address "
                    "{username} and this temporary password: {####}. "
                    "You will be asked to choose a new password."
                ),
            ),
            # Essentials is the cheapest plan that supports refresh token rotation (Lite does not);
            # Plus is not needed. Set explicitly so a CDK default change cannot silently alter it.
            feature_plan=cognito.FeaturePlan.ESSENTIALS,
            # Blocks DeleteUserPool (console, CLI and stack deletion) until switched off on purpose.
            deletion_protection=True,
            removal_policy=cdk.RemovalPolicy.RETAIN,
        )
        domain = self.user_pool.add_domain(
            "Domain", cognito_domain=cognito.CognitoDomainOptions(domain_prefix=domain_prefix)
        )
        self.domain_url = domain.base_url()
        # The CSS branding below only applies to the classic hosted UI (ManagedLoginVersion 1; 2 is
        # managed login). aws-cdk-lib has no option for it, and the CloudFormation default when the
        # property is omitted is not documented, so pin it. In-place update (the domain name is
        # unchanged, so no replacement).
        cfn_domain = domain.node.default_child
        assert isinstance(cfn_domain, cognito.CfnUserPoolDomain)
        cfn_domain.managed_login_version = 1

        def add_client(client_id: str, suffix: str, base_urls: list[str]) -> cognito.UserPoolClient:
            client = self.user_pool.add_client(
                client_id,
                user_pool_client_name=f"{name}-{suffix}",
                generate_secret=False,
                auth_flows=cognito.AuthFlow(user_srp=True),
                o_auth=cognito.OAuthSettings(
                    flows=cognito.OAuthFlows(authorization_code_grant=True),
                    scopes=[
                        cognito.OAuthScope.OPENID,
                        cognito.OAuthScope.EMAIL,
                        cognito.OAuthScope.PROFILE,
                    ],
                    callback_urls=[f"{b}/api/v1/auth/callback" for b in base_urls],
                    logout_urls=[f"{b}/" for b in base_urls],
                ),
                # Narrows optional attributes only: required attributes (email) stay writable by
                # every app client, which is why keep_original is set on the pool.
                # Cognito requires every client to be able to write each REQUIRED attribute (email);
                # a changed email only takes effect once verified (keep_original on the pool).
                write_attributes=cognito.ClientAttributes().with_standard_attributes(
                    email=True, fullname=True
                ),
                supported_identity_providers=[cognito.UserPoolClientIdentityProvider.COGNITO],
                access_token_validity=cdk.Duration.minutes(60),
                id_token_validity=cdk.Duration.minutes(60),
                refresh_token_validity=cdk.Duration.hours(12),
                prevent_user_existence_errors=True,
                enable_token_revocation=True,
            )
            # aws-cdk-lib has no RefreshTokenRotation property yet, so use the L1 escape hatch.
            # Every refresh then returns a new refresh token and retires the old one. The 10 second
            # grace period (allowed 0-60) lets the old token survive a retried request, such as a
            # lost response, without leaving a stolen token usable for long.
            cfn_client = client.node.default_child
            assert isinstance(cfn_client, cognito.CfnUserPoolClient)
            cfn_client.add_property_override(
                "RefreshTokenRotation", {"Feature": "ENABLED", "RetryGracePeriodSeconds": 10}
            )
            # Rotation is incompatible with the REFRESH_TOKEN_AUTH flow that CDK adds by default.
            # The backend refreshes through the OAuth token endpoint, which still works.
            cfn_client.add_property_override("ExplicitAuthFlows", ["ALLOW_USER_SRP_AUTH"])
            return client

        self.client = add_client("Web", "web", app_base_urls)
        # Dev only: a second client on the same pool for the laptop app (the deployed client keeps
        # only its own URLs).
        self.local_client = add_client("Local", "local", [local_app_origin]) if local_app_origin else None
        branding = cognito.CfnUserPoolUICustomizationAttachment(
            self,
            "HostedUiBranding",
            user_pool_id=self.user_pool.user_pool_id,
            client_id=self.client.user_pool_client_id,
            css=HOSTED_UI_CSS,
        )
        branding.node.add_dependency(domain)
        cdk.CfnOutput(self, "UserPoolId", value=self.user_pool.user_pool_id)
        cdk.CfnOutput(self, "ClientId", value=self.client.user_pool_client_id)
        cdk.CfnOutput(self, "DomainUrl", value=self.domain_url)
        if self.local_client is not None:
            cdk.CfnOutput(self, "LocalClientId", value=self.local_client.user_pool_client_id)
