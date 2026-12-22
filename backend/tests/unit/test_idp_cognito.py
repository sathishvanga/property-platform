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


async def test_create_user_without_an_invite_sends_no_email(
    stubbed: tuple[CognitoIdentityProvider, Stubber],
) -> None:
    """Spec 12, D24: a landlord added without an invite gets an identity and no message. The
    stub refuses any other parameter, so `DesiredDeliveryMediums` is known to be absent."""
    idp, stub = stubbed
    stub.add_response(
        "admin_create_user",
        {"User": {"Username": "u", "Attributes": [{"Name": "sub", "Value": "sub-2"}]}},
        {
            "UserPoolId": "eu-west-2_pool",
            "Username": "a@b.test",
            "UserAttributes": ANY,
            "MessageAction": "SUPPRESS",
        },
    )
    with stub:
        created = await idp.create_user("a@b.test", "A B", send_invite=False)
    assert created.sub == "sub-2" and created.existed is False
    stub.assert_no_pending_responses()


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
