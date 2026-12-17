"""Object storage for agreement documents (spec 4, section 7): a private S3 bucket of its own,
never behind CloudFront. Moto locally and in tests.

Keys are built only by `app.agreements.files` from server-generated ids. The app role can put
and get objects but not delete them; only the retention job deletes. boto3 is synchronous, so
every call runs in a worker thread.
"""

import asyncio
from typing import Any, Protocol
from urllib.parse import quote

import boto3
from botocore.exceptions import ClientError
from fastapi import Request

from app.core.config import Settings
from app.core.errors import ServiceUnavailable
from app.core.media import MediaNotFound, MediaTooLarge, PresignedPost, s3_client_kwargs

_MISSING_CODES = frozenset({"NoSuchKey", "404", "AccessDenied", "403"})


class DocumentStore(Protocol):
    def presign_post(self, key: str, *, max_bytes: int, expires: int = 300) -> PresignedPost: ...
    def presign_get(
        self,
        key: str,
        *,
        filename: str,
        content_type: str,
        expires: int = 300,
        inline: bool = False,
    ) -> str: ...
    async def get(self, key: str, *, max_bytes: int) -> bytes: ...
    async def put(self, key: str, data: bytes, *, content_type: str) -> None: ...
    async def tags(self, key: str) -> dict[str, str]: ...
    async def delete(self, key: str) -> None: ...


def attachment_header(filename: str, *, inline: bool = False) -> str:
    """Content-Disposition for a download: an attachment (or, for evidence thumbnails, inline),
    with an ASCII fallback name and the UTF-8 name (RFC 6266). The name is already sanitised
    for display."""
    fallback = "".join(
        c if c.isascii() and c.isprintable() and c not in '"\\' else "_" for c in filename
    )
    kind = "inline" if inline else "attachment"
    return f"{kind}; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename, safe='')}"


class S3DocumentStore:
    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self._bucket = settings.documents_bucket
        self._cors_origin = settings.app_base_url
        if client is None:
            client = boto3.client("s3", **s3_client_kwargs(settings))
        self._client: Any = client

    def presign_post(self, key: str, *, max_bytes: int, expires: int = 300) -> PresignedPost:
        # Any content type may be sent: the real format is sniffed from the bytes on confirm.
        result = self._client.generate_presigned_post(
            Bucket=self._bucket,
            Key=key,
            Fields=None,
            Conditions=[["content-length-range", 1, max_bytes]],
            ExpiresIn=expires,
        )
        return PresignedPost(url=str(result["url"]), fields=dict(result["fields"]))

    def presign_get(
        self,
        key: str,
        *,
        filename: str,
        content_type: str,
        expires: int = 300,
        inline: bool = False,
    ) -> str:
        return str(
            self._client.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": self._bucket,
                    "Key": key,
                    "ResponseContentType": content_type,
                    "ResponseContentDisposition": attachment_header(filename, inline=inline),
                },
                ExpiresIn=expires,
            )
        )

    async def get(self, key: str, *, max_bytes: int) -> bytes:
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

    async def put(self, key: str, data: bytes, *, content_type: str) -> None:
        """Write bytes the caller has already checked (never a server-side copy of an object
        that could have changed since it was read)."""
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )

    async def tags(self, key: str) -> dict[str, str]:
        def _tags() -> dict[str, str]:
            result = self._client.get_object_tagging(Bucket=self._bucket, Key=key)
            return {str(t["Key"]): str(t["Value"]) for t in result.get("TagSet", [])}

        return await asyncio.to_thread(_tags)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._client.delete_object, Bucket=self._bucket, Key=key)

    async def ensure_bucket(self) -> None:
        """Local development only: create the bucket in moto if it is missing and allow browser
        uploads from the web origin. Nothing in it is ever public."""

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

        await asyncio.to_thread(_create)


def get_documents(request: Request) -> DocumentStore:
    """FastAPI dependency: the document store created at start-up."""
    if not request.app.state.settings.documents_bucket:
        raise ServiceUnavailable("document storage is not configured")
    store: DocumentStore = request.app.state.documents
    return store
