import base64
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import boto3
import pytest
from botocore.stub import Stubber
from moto import mock_aws

from app.core.config import Settings
from app.core.media import MediaNotFound, MediaTooLarge, S3MediaStore, s3_client_kwargs

BUCKET = "unit-media"


@pytest.fixture
def store() -> Iterator[S3MediaStore]:
    with mock_aws():
        client = boto3.client("s3", region_name="eu-west-2")
        client.create_bucket(
            Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "eu-west-2"}
        )
        yield S3MediaStore(Settings(media_bucket=BUCKET), client=client)


def _policy(fields: dict[str, str]) -> dict[str, Any]:
    policy: dict[str, Any] = json.loads(base64.b64decode(fields["policy"]))
    return policy


async def test_put_get_copy_delete(store: S3MediaStore) -> None:
    await store.put("private/a/b.webp", b"data", "image/webp")
    assert await store.get("private/a/b.webp") == b"data"
    await store.copy("private/a/b.webp", "public/s/b.webp")
    assert await store.get("public/s/b.webp") == b"data"
    await store.delete("public/s/b.webp")
    with pytest.raises(MediaNotFound):
        await store.get("public/s/b.webp")
    await store.delete("never/existed")  # deleting a missing key is not an error


def test_presigned_post_limits_size_type_and_key(store: S3MediaStore) -> None:
    post = store.presign_post(
        "uploads/a/p",
        max_bytes=10_485_760,
        content_types=("image/jpeg", "image/png", "image/webp"),
    )
    assert post.fields["key"] == "uploads/a/p"
    conditions = _policy(post.fields)["conditions"]
    assert ["content-length-range", 1, 10_485_760] in conditions
    assert ["starts-with", "$Content-Type", "image/"] in conditions
    assert {"bucket": BUCKET} in conditions and {"key": "uploads/a/p"} in conditions


def test_single_content_type_is_matched_exactly(store: S3MediaStore) -> None:
    post = store.presign_post("uploads/a/q", max_bytes=10, content_types=("image/png",))
    assert ["eq", "$Content-Type", "image/png"] in _policy(post.fields)["conditions"]


def test_presigned_post_expires_in_five_minutes(store: S3MediaStore) -> None:
    post = store.presign_post("uploads/a/r", max_bytes=10, content_types=("image/png",))
    raw = str(_policy(post.fields)["expiration"]).split(".")[0].rstrip("Z")
    expires = datetime.fromisoformat(raw).replace(tzinfo=UTC)
    assert 240 <= (expires - datetime.now(UTC)).total_seconds() <= 301


def test_presigned_get(store: S3MediaStore) -> None:
    url = store.presign_get("private/a/b.webp")
    assert "private/a/b.webp" in url and "X-Amz-Expires=300" in url


async def test_ensure_bucket_creates_missing_bucket_once() -> None:
    with mock_aws():
        client = boto3.client("s3", region_name="eu-west-2")
        store = S3MediaStore(Settings(media_bucket="fresh-bucket"), client=client)
        await store.ensure_bucket()
        await store.ensure_bucket()
        assert [b["Name"] for b in client.list_buckets()["Buckets"]] == ["fresh-bucket"]


async def test_ensure_bucket_allows_browser_uploads_from_web_origin() -> None:
    with mock_aws():
        client = boto3.client("s3", region_name="eu-west-2")
        settings = Settings(media_bucket="cors-bucket", app_base_url="http://localhost:5173")
        await S3MediaStore(settings, client=client).ensure_bucket()
        rule = client.get_bucket_cors(Bucket="cors-bucket")["CORSRules"][0]
    assert rule["AllowedOrigins"] == ["http://localhost:5173"]
    assert set(rule["AllowedMethods"]) == {"POST", "GET"}


async def test_ensure_bucket_lets_anyone_read_public_photos_only() -> None:
    # Locally the browser loads listing photos straight from moto; in AWS CloudFront serves public/.
    with mock_aws():
        client = boto3.client("s3", region_name="eu-west-2")
        await S3MediaStore(Settings(media_bucket="pub-bucket"), client=client).ensure_bucket()
        policy = json.loads(client.get_bucket_policy(Bucket="pub-bucket")["Policy"])
    assert policy["Statement"] == [
        {
            "Sid": "PublicListingPhotos",
            "Effect": "Allow",
            "Principal": "*",
            "Action": "s3:GetObject",
            "Resource": "arn:aws:s3:::pub-bucket/public/*",
        }
    ]


async def test_access_denied_means_missing() -> None:
    # The app role has no s3:ListBucket, so S3 reports a missing key as 403 AccessDenied.
    client = boto3.client(
        "s3", region_name="eu-west-2", aws_access_key_id="x", aws_secret_access_key="x"
    )
    store = S3MediaStore(Settings(media_bucket=BUCKET), client=client)
    with Stubber(client) as stub:
        stub.add_client_error("get_object", service_error_code="AccessDenied", http_status_code=403)
        with pytest.raises(MediaNotFound):
            await store.get("uploads/a/missing")
        stub.add_client_error("get_object", service_error_code="SlowDown", http_status_code=503)
        with pytest.raises(Exception) as exc:
            await store.get("uploads/a/other")
        assert not isinstance(exc.value, MediaNotFound)


def test_aws_urls_are_regional_virtual_hosted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "x")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "x")
    client = boto3.client("s3", **s3_client_kwargs(Settings(media_bucket="pp-media")))
    store = S3MediaStore(Settings(media_bucket="pp-media"), client=client)
    assert store.presign_get("private/a.webp").startswith(
        "https://pp-media.s3.eu-west-2.amazonaws.com/private/a.webp?"
    )
    post = store.presign_post("uploads/a/p", max_bytes=10, content_types=("image/png",))
    assert post.url == "https://pp-media.s3.eu-west-2.amazonaws.com/"


def test_local_endpoint_uses_path_style() -> None:
    settings = Settings(media_bucket="pp-local-media", s3_endpoint_url="http://moto:5050")
    store = S3MediaStore(settings)
    assert store.presign_get("private/a.webp").startswith(
        "http://moto:5050/pp-local-media/private/a.webp?"
    )
    post = store.presign_post("uploads/a/p", max_bytes=10, content_types=("image/png",))
    assert post.url == "http://moto:5050/pp-local-media"


def test_presigned_get_pins_response_content_type(store: S3MediaStore) -> None:
    assert "response-content-type=image%2Fwebp" in store.presign_get("private/a/b/c/large.webp")
    assert "response-content-type=image%2Fwebp" in store.presign_get("public/s/p/thumb.webp")
    assert "response-content-type=application%2Foctet-stream" in store.presign_get("uploads/a/p")


async def test_get_refuses_objects_over_max_bytes(store: S3MediaStore) -> None:
    await store.put("uploads/a/big", b"x" * 100, "image/png")
    assert await store.get("uploads/a/big", max_bytes=100) == b"x" * 100
    with pytest.raises(MediaTooLarge):
        await store.get("uploads/a/big", max_bytes=99)


async def test_copy_of_a_missing_key_is_media_not_found(store: S3MediaStore) -> None:
    with pytest.raises(MediaNotFound):
        await store.copy("private/none.webp", "public/s/none.webp")
