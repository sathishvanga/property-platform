import boto3
import pytest
from botocore.stub import ANY, Stubber

from app.auth.idp import CognitoIdentityProvider
from app.core.config import Settings

SETTINGS = Settings(cognito_user_pool_id="eu-west-2_pool", cognito_client_id="c")


@pytest.fixture
def stubbed() -> tuple[CognitoIdentityProvider, Stubber]:
    client = boto3.client(
        "cognito-idp", region_name="eu-west-2", aws_access_key_id="x", aws_secret_access_key="x"
    )
    return CognitoIdentityProvider(SETTINGS, client=client), Stubber(client)


async def test_create_user_new(stubbed: tuple[CognitoIdentityProvider, Stubber]) -> None:
    idp, stub = stubbed
    stub.add_response(
        "admin_create_user",
        {"User": {"Username": "u", "Attributes": [{"Name": "sub", "Value": "sub-1"}]}},
        {
            "UserPoolId": "eu-west-2_pool",
            "Username": "a@b.test",
            "UserAttributes": ANY,
            "DesiredDeliveryMediums": ["EMAIL"],
        },
    )
    with stub:
        created = await idp.create_user("a@b.test", "A B")
    assert created.sub == "sub-1" and created.existed is False


async def test_create_user_existing_looks_up_sub(
    stubbed: tuple[CognitoIdentityProvider, Stubber],
) -> None:
    idp, stub = stubbed
    stub.add_client_error("admin_create_user", service_error_code="UsernameExistsException")
    stub.add_response(
        "admin_get_user",
        {"Username": "u", "UserAttributes": [{"Name": "sub", "Value": "sub-9"}]},
        {"UserPoolId": "eu-west-2_pool", "Username": "a@b.test"},
    )
    with stub:
        created = await idp.create_user("a@b.test", "A B")
    assert created.sub == "sub-9" and created.existed is True


async def test_totp_enabled_requires_preferred(
    stubbed: tuple[CognitoIdentityProvider, Stubber],
) -> None:
    idp, stub = stubbed
    stub.add_response(
        "get_user",
        {
            "Username": "u",
            "UserAttributes": [],
            "UserMFASettingList": ["SOFTWARE_TOKEN_MFA"],
            "PreferredMfaSetting": "SOFTWARE_TOKEN_MFA",
        },
        {"AccessToken": "tok"},
    )
    stub.add_response("get_user", {"Username": "u", "UserAttributes": []}, {"AccessToken": "tok"})
    with stub:
        assert await idp.totp_enabled("tok") is True
        assert await idp.totp_enabled("tok") is False


async def test_verify_totp_sets_preference(
    stubbed: tuple[CognitoIdentityProvider, Stubber],
) -> None:
    idp, stub = stubbed
    stub.add_response(
        "verify_software_token",
        {"Status": "SUCCESS"},
        {"AccessToken": "tok", "UserCode": "123456", "FriendlyDeviceName": ANY},
    )
    stub.add_response(
        "set_user_mfa_preference",
        {},
        {"AccessToken": "tok", "SoftwareTokenMfaSettings": {"Enabled": True, "PreferredMfa": True}},
    )
    stub.add_client_error("verify_software_token", service_error_code="CodeMismatchException")
    with stub:
        assert await idp.verify_totp("tok", "123456") is True
        assert await idp.verify_totp("tok", "000000") is False


async def test_disable_user_uses_sub_as_username(
    stubbed: tuple[CognitoIdentityProvider, Stubber],
) -> None:
    idp, stub = stubbed
    stub.add_response(
        "admin_disable_user", {}, {"UserPoolId": "eu-west-2_pool", "Username": "sub-42"}
    )
    with stub:
        await idp.disable_user("sub-42")
    stub.assert_no_pending_responses()
