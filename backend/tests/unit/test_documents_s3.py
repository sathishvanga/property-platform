import base64
import json
from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qs, urlparse

import boto3
import pytest
from moto import mock_aws

from app.core.config import Settings
from app.core.documents import S3DocumentStore, attachment_header
from app.core.media import MediaNotFound, MediaTooLarge

BUCKET = "unit-documents"


@pytest.fixture
def store() -> Iterator[S3DocumentStore]:
    with mock_aws():
        client = boto3.client("s3", region_name="eu-west-2")
        client.create_bucket(
            Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "eu-west-2"}
        )
        yield S3DocumentStore(Settings(documents_bucket=BUCKET), client=client)


def _client(store: S3DocumentStore) -> Any:
    return store._client  # noqa: SLF001 - test access to the moto client


async def test_get_put_tags_and_delete(store: S3DocumentStore) -> None:
    _client(store).put_object(Bucket=BUCKET, Key="incoming/a/b/c", Body=b"%PDF-1.7")
    assert await store.get("incoming/a/b/c", max_bytes=100) == b"%PDF-1.7"
    with pytest.raises(MediaTooLarge):
        await store.get("incoming/a/b/c", max_bytes=3)
    await store.put("agreements/a/b/f", b"%PDF-1.7", content_type="application/pdf")
    head = _client(store).head_object(Bucket=BUCKET, Key="agreements/a/b/f")
    assert head["ContentType"] == "application/pdf" and head["ContentLength"] == 8
    assert await store.get("agreements/a/b/f", max_bytes=100) == b"%PDF-1.7"
    assert await store.tags("agreements/a/b/f") == {}
    _client(store).put_object_tagging(
        Bucket=BUCKET,
        Key="agreements/a/b/f",
        Tagging={"TagSet": [{"Key": "GuardDutyMalwareScanStatus", "Value": "NO_THREATS_FOUND"}]},
    )
    assert await store.tags("agreements/a/b/f") == {
        "GuardDutyMalwareScanStatus": "NO_THREATS_FOUND"
    }
    await store.delete("agreements/a/b/f")
    with pytest.raises(MediaNotFound):
        await store.get("agreements/a/b/f", max_bytes=100)


def test_presigned_post_limits_size_and_key_only(store: S3DocumentStore) -> None:
    post = store.presign_post("incoming/a/b/u", max_bytes=20_971_520)
    assert post.fields["key"] == "incoming/a/b/u"
    policy: dict[str, Any] = json.loads(base64.b64decode(post.fields["policy"]))
    assert ["content-length-range", 1, 20_971_520] in policy["conditions"]
    assert not any("Content-Type" in str(c) for c in policy["conditions"])


def test_presigned_get_is_an_attachment_with_the_safe_name(store: S3DocumentStore) -> None:
    url = store.presign_get(
        "agreements/a/b/f", filename="Tenancy agreement.pdf", content_type="application/pdf"
    )
    query = parse_qs(urlparse(url).query)
    assert query["response-content-type"] == ["application/pdf"]
    assert query["response-content-disposition"] == [
        'attachment; filename="Tenancy agreement.pdf"; ' "filename*=UTF-8''Tenancy%20agreement.pdf"
    ]
    assert query["X-Amz-Expires"] == ["300"]


def test_presigned_get_can_be_inline_for_thumbnails(store: S3DocumentStore) -> None:
    url = store.presign_get(
        "evidence/a/issue/f.thumb", filename="leak.webp", content_type="image/webp", inline=True
    )
    query = parse_qs(urlparse(url).query)
    assert query["response-content-type"] == ["image/webp"]
    assert query["response-content-disposition"] == [
        "inline; filename=\"leak.webp\"; filename*=UTF-8''leak.webp"
    ]


def test_attachment_header_replaces_quotes_and_non_ascii() -> None:
    assert attachment_header('a"b\\c\u00e9.pdf') == (
        "attachment; filename=\"a_b_c_.pdf\"; filename*=UTF-8''a%22b%5Cc%C3%A9.pdf"
    )


async def test_ensure_bucket_creates_a_private_bucket_with_cors() -> None:
    with mock_aws():
        client = boto3.client("s3", region_name="eu-west-2")
        store = S3DocumentStore(
            Settings(documents_bucket="new-docs", app_base_url="http://localhost:5173"),
            client=client,
        )
        await store.ensure_bucket()
        await store.ensure_bucket()  # idempotent
        rules = client.get_bucket_cors(Bucket="new-docs")["CORSRules"]
        assert rules[0]["AllowedOrigins"] == ["http://localhost:5173"]
        with pytest.raises(client.exceptions.ClientError):
            client.get_bucket_policy(Bucket="new-docs")
