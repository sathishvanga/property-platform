from typing import Any

import aws_cdk as cdk
from aws_cdk import aws_cognito as cognito
from constructs import Construct

# Brand tokens from frontend/tailwind.config.ts. Only classes and plain properties that the
# classic Cognito hosted UI documents; anything else fails the deploy.
HOSTED_UI_CSS = "\n".join(
    [
        ".background-customizable { background-color: #14243A; }",
        ".banner-customizable { background-color: #14243A; padding: 20px; }",
        ".logo-customizable { max-width: 100%; max-height: 100%; }",
        ".label-customizable { color: #14243A; font-family: Inter, system-ui, sans-serif;"
        " font-weight: 600; }",
        ".textDescription-customizable { color: #475467; font-family: Inter, system-ui, sans-serif;"
        " font-size: 14px; }",
        ".inputField-customizable { color: #14243A; background-color: #FFFFFF;"
        " border-color: #D5DBE5; border-radius: 8px; font-family: Inter, system-ui, sans-serif; }",
        ".inputField-customizable:focus { border-color: #356AE6; }",
        ".submitButton-customizable { color: #FFFFFF; background-color: #356AE6;"
        " border-color: #356AE6; border-radius: 8px; font-family: Inter, system-ui, sans-serif;"
        " font-weight: 600; }",
        ".submitButton-customizable:hover { background-color: #2450C4; border-color: #2450C4; }",
        ".idpButton-customizable { color: #14243A; background-color: #F1F5FE;"
        " border-color: #D5DBE5; border-radius: 8px; }",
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
        **kwargs: Any,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        self.user_pool = cognito.UserPool(
            self,
            "Users",
            user_pool_name=f"{name}-users",
            sign_in_aliases=cognito.SignInAliases(email=True),
            sign_in_case_sensitive=False,
            self_sign_up_enabled=False,
            auto_verify=cognito.AutoVerifiedAttrs(email=True),
            standard_attributes=cognito.StandardAttributes(
                email=cognito.StandardAttribute(required=True, mutable=True),
                fullname=cognito.StandardAttribute(required=False, mutable=True),
            ),
            mfa=cognito.Mfa.OPTIONAL,
            mfa_second_factor=cognito.MfaSecondFactor(sms=False, otp=True),
            password_policy=cognito.PasswordPolicy(
                min_length=12,
                require_lowercase=True,
                require_uppercase=True,
                require_digits=True,
                require_symbols=True,
                temp_password_validity=cdk.Duration.days(7),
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
            removal_policy=cdk.RemovalPolicy.RETAIN,
        )
        domain = self.user_pool.add_domain(
            "Domain", cognito_domain=cognito.CognitoDomainOptions(domain_prefix=domain_prefix)
        )
        self.domain_url = domain.base_url()
        self.client = self.user_pool.add_client(
            "Web",
            user_pool_client_name=f"{name}-web",
            generate_secret=False,
            auth_flows=cognito.AuthFlow(user_srp=True),
            o_auth=cognito.OAuthSettings(
                flows=cognito.OAuthFlows(authorization_code_grant=True),
                scopes=[
                    cognito.OAuthScope.OPENID,
                    cognito.OAuthScope.EMAIL,
                    cognito.OAuthScope.PROFILE,
                    cognito.OAuthScope.COGNITO_ADMIN,
                ],
                callback_urls=[f"{b}/api/v1/auth/callback" for b in app_base_urls],
                logout_urls=[f"{b}/" for b in app_base_urls],
            ),
            # Users may edit only their display name. email and email_verified stay admin-only,
            # so a user cannot re-point their account at someone else's address.
            write_attributes=cognito.ClientAttributes().with_standard_attributes(fullname=True),
            supported_identity_providers=[cognito.UserPoolClientIdentityProvider.COGNITO],
            access_token_validity=cdk.Duration.minutes(60),
            id_token_validity=cdk.Duration.minutes(60),
            refresh_token_validity=cdk.Duration.hours(12),
            prevent_user_existence_errors=True,
            enable_token_revocation=True,
        )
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
