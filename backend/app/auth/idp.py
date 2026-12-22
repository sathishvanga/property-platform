import asyncio
from dataclasses import dataclass
from typing import Any, Protocol

import boto3
from botocore.exceptions import ClientError

from app.core.config import Settings


@dataclass(frozen=True)
class CreatedUser:
    sub: str
    existed: bool
    # What the provider holds for an already-existing user (invited values for a new one).
    email: str = ""
    email_verified: bool = True


class IdentityProvider(Protocol):
    async def create_user(
        self, email: str, full_name: str, *, send_invite: bool = True
    ) -> CreatedUser: ...
    async def resend_invite(self, email: str) -> None: ...
    async def disable_user(self, sub: str) -> None: ...


def _attr(attributes: list[dict[str, str]], name: str) -> str:
    return next((a["Value"] for a in attributes if a["Name"] == name), "")


def _sub(attributes: list[dict[str, str]]) -> str:
    return next(a["Value"] for a in attributes if a["Name"] == "sub")


class CognitoIdentityProvider:
    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self._pool = settings.cognito_user_pool_id
        self._client = client or boto3.client("cognito-idp", region_name=settings.cognito_region)

    async def _call(self, op: str, **kwargs: Any) -> dict[str, Any]:
        result: dict[str, Any] = await asyncio.to_thread(getattr(self._client, op), **kwargs)
        return result

    async def create_user(
        self, email: str, full_name: str, *, send_invite: bool = True
    ) -> CreatedUser:
        # Added without an invite (spec 12, D24): the identity exists, no email goes.
        delivery: dict[str, Any] = (
            {"DesiredDeliveryMediums": ["EMAIL"]} if send_invite else {"MessageAction": "SUPPRESS"}
        )
        try:
            r = await self._call(
                "admin_create_user",
                UserPoolId=self._pool,
                Username=email,
                UserAttributes=[
                    {"Name": "email", "Value": email},
                    {"Name": "email_verified", "Value": "true"},
                    {"Name": "name", "Value": full_name},
                ],
                **delivery,
            )
            return CreatedUser(sub=_sub(r["User"]["Attributes"]), existed=False, email=email)
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "UsernameExistsException":
                raise
        r = await self._call("admin_get_user", UserPoolId=self._pool, Username=email)
        attrs = r["UserAttributes"]
        return CreatedUser(
            sub=_sub(attrs),
            existed=True,
            email=_attr(attrs, "email"),
            email_verified=_attr(attrs, "email_verified").lower() == "true",
        )

    async def resend_invite(self, email: str) -> None:
        await self._call(
            "admin_create_user",
            UserPoolId=self._pool,
            Username=email,
            MessageAction="RESEND",
            DesiredDeliveryMediums=["EMAIL"],
        )

    async def disable_user(self, sub: str) -> None:
        # With email as the sign-in attribute, the Cognito username is the user's sub.
        await self._call("admin_disable_user", UserPoolId=self._pool, Username=sub)
