"""Object storage for listing photos (S3; moto locally and in tests).

Keys are built only by `app.listings.media_keys` from server-generated ids.
boto3 is synchronous, so every call runs in a worker thread.
"""

import asyncio
import json
import os
from dataclasses import dataclass
from typing import Any, Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from fastapi import Request

from app.core.config import Settings
from app.core.errors import ServiceUnavailable


@dataclass(frozen=True)
class PresignedPost:
    url: str
    fields: dict[str, str]


class MediaTooLarge(Exception):
    """The stored object is larger than the caller allows; it was not read."""


class MediaNotFound(Exception):
    """The object does not exist (e.g. the browser never finished the upload).

    The app role has no s3:ListBucket, so S3 answers a missing key with 403 AccessDenied
    instead of 404 NoSuchKey; both mean "not there" to callers."""


MAX_GET_BYTES = 10 * 1024 * 1024  # same as the upload limit (images.MAX_UPLOAD_BYTES)
_MISSING_CODES = frozenset({"NoSuchKey", "404", "AccessDenied", "403"})


class MediaStore(Protocol):
    def presign_post(
        self, key: str, *, max_bytes: int, content_types: tuple[str, ...], expires: int = 300
    ) -> PresignedPost: ...
    def presign_get(self, key: str, *, expires: int = 300) -> str: ...
    async def get(self, key: str, *, max_bytes: int = MAX_GET_BYTES) -> bytes: ...
    async def put(
        self, key: str, data: bytes, content_type: str, *, cache_control: str | None = None
    ) -> None: ...
    async def copy(self, src: str, dst: str, *, cache_control: str | None = None) -> None: ...
    async def delete(self, key: str) -> None: ...


def _content_type_condition(content_types: tuple[str, ...]) -> list[str]:
    """S3 POST policies cannot express "one of": a single type is matched exactly, several
    types by their common prefix (e.g. "image/"). The real format is verified on processing."""
    if not content_types:
        raise ValueError("at least one content type is required")
    if len(content_types) == 1:
        return ["eq", "$Content-Type", content_types[0]]
    prefix = os.path.commonprefix(list(content_types))
    if not prefix:
        raise ValueError("content types share no common prefix")
    return ["starts-with", "$Content-Type", prefix]


def _response_type(key: str) -> str:
    return "image/webp" if key.startswith(("private/", "public/")) else "application/octet-stream"


def s3_client_kwargs(settings: Settings) -> dict[str, Any]:
    """In AWS: regional virtual-hosted URLs (https://<bucket>.s3.<region>.amazonaws.com), which
    the web CSP allows. With a local moto endpoint: path-style URLs (http://moto:5050/<bucket>)."""
    kwargs: dict[str, Any] = {"region_name": settings.cognito_region}
    if settings.s3_endpoint_url:
        # Local moto only (settings refuse an endpoint override outside env=local).
        kwargs.update(
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id="local",
            aws_secret_access_key="local",  # noqa: S106 - moto accepts any credentials
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )
    else:
        kwargs["config"] = Config(signature_version="s3v4", s3={"addressing_style": "virtual"})
    return kwargs


class S3MediaStore:
    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self._bucket = settings.media_bucket
        self._cors_origin = settings.app_base_url
        if client is None:
            client = boto3.client("s3", **s3_client_kwargs(settings))
        self._client: Any = client

    def presign_post(
        self, key: str, *, max_bytes: int, content_types: tuple[str, ...], expires: int = 300
    ) -> PresignedPost:
        result = self._client.generate_presigned_post(
            Bucket=self._bucket,
            Key=key,
            Fields=None,
            Conditions=[
                ["content-length-range", 1, max_bytes],
                _content_type_condition(content_types),
            ],
            ExpiresIn=expires,
        )
        return PresignedPost(url=str(result["url"]), fields=dict(result["fields"]))

    def presign_get(self, key: str, *, expires: int = 300) -> str:
        return str(
            self._client.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": self._bucket,
                    "Key": key,
                    # Never serve a stored Content-Type: processed output is always WebP and
                    # anything else (an unprocessed upload) is an opaque download.
                    "ResponseContentType": _response_type(key),
                },
                ExpiresIn=expires,
            )
        )

    async def get(self, key: str, *, max_bytes: int = MAX_GET_BYTES) -> bytes:
        def _read() -> bytes:
            try:
                obj = self._client.get_object(Bucket=self._bucket, Key=key)
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") in _MISSING_CODES:
                    raise MediaNotFound(key) from exc
                raise
            if int(obj.get("ContentLength", 0)) > max_bytes:
                obj["Body"].close()
                raise MediaTooLarge(key)
            data: bytes = obj["Body"].read()
            return data

        return await asyncio.to_thread(_read)

    async def put(
        self, key: str, data: bytes, content_type: str, *, cache_control: str | None = None
    ) -> None:
        extra: dict[str, Any] = {"CacheControl": cache_control} if cache_control else {}
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
            **extra,
        )

    async def copy(self, src: str, dst: str, *, cache_control: str | None = None) -> None:
        extra: dict[str, Any] = {}
        if cache_control:
            # S3 only changes metadata on copy with REPLACE, which also resets the content type.
            extra = {
                "MetadataDirective": "REPLACE",
                "CacheControl": cache_control,
                "ContentType": _response_type(dst),
            }

        def _copy() -> None:
            try:
                self._client.copy_object(
                    Bucket=self._bucket,
                    Key=dst,
                    CopySource={"Bucket": self._bucket, "Key": src},
                    **extra,
                )
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") in _MISSING_CODES:
                    raise MediaNotFound(src) from exc
                raise

        await asyncio.to_thread(_copy)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._client.delete_object, Bucket=self._bucket, Key=key)

    async def ensure_bucket(self) -> None:
        """Local development only: create the bucket in moto if it is missing, allow browser
        uploads and reads from the web origin (CORS), and let anyone read public/ (listing photos),
        which CloudFront serves in AWS. private/ stays readable only through signed URLs."""

        def _create() -> None:
            try:
                self._client.head_bucket(Bucket=self._bucket)
            except ClientError:
                self._client.create_bucket(
                    Bucket=self._bucket,
                    CreateBucketConfiguration={"LocationConstraint": self._client.meta.region_name},
                )
            self._client.put_bucket_cors(
                Bucket=self._bucket,
                CORSConfiguration={
                    "CORSRules": [
                        {
                            "AllowedOrigins": [self._cors_origin],
                            "AllowedMethods": ["POST", "GET"],
                            "AllowedHeaders": ["*"],
                            "MaxAgeSeconds": 3000,
                        }
                    ]
                },
            )
            self._client.put_bucket_policy(
                Bucket=self._bucket,
                Policy=json.dumps(
                    {
                        "Version": "2012-10-17",
                        "Statement": [
                            {
                                "Sid": "PublicListingPhotos",
                                "Effect": "Allow",
                                "Principal": "*",
                                "Action": "s3:GetObject",
                                "Resource": f"arn:aws:s3:::{self._bucket}/public/*",
                            }
                        ],
                    }
                ),
            )

        await asyncio.to_thread(_create)


def get_media(request: Request) -> MediaStore:
    """FastAPI dependency: the media store created at start-up (`create_app(..., media=...)`)."""
    if not request.app.state.settings.media_bucket:
        raise ServiceUnavailable("photo storage is not configured")
    media: MediaStore = request.app.state.media
    return media
