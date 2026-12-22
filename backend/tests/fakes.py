import uuid

from botocore.exceptions import ClientError

from app.auth.idp import CreatedUser
from app.core.email import Email
from app.core.media import MediaNotFound, MediaTooLarge, PresignedPost


class FakeIdentityProvider:
    def __init__(self) -> None:
        self.users: dict[str, str] = {}
        self.invites_resent: list[str] = []
        # Existing-user attribute overrides: email -> (stored email, email_verified).
        self.existing_attrs: dict[str, tuple[str, bool]] = {}
        self.disabled: list[str] = []
        self.disable_failures = 0  # the next N disable_user calls raise ClientError
        self.invites_suppressed: list[str] = []  # identities created with no email sent
        self.resend_unsupported: set[str] = set()  # emails whose identity set its own password

    async def create_user(
        self, email: str, full_name: str, *, send_invite: bool = True
    ) -> CreatedUser:
        key = email.lower()
        if key in self.users:
            stored, verified = self.existing_attrs.get(key, (key, True))
            return CreatedUser(
                sub=self.users[key], existed=True, email=stored, email_verified=verified
            )
        self.users[key] = f"sub-{uuid.uuid4()}"
        if not send_invite:
            self.invites_suppressed.append(key)
        return CreatedUser(sub=self.users[key], existed=False)

    async def resend_invite(self, email: str) -> None:
        if email.lower() in self.resend_unsupported:
            raise ClientError(
                {"Error": {"Code": "UnsupportedUserStateException", "Message": "fake"}},
                "AdminCreateUser",
            )
        self.invites_resent.append(email.lower())

    async def disable_user(self, sub: str) -> None:
        if self.disable_failures > 0:
            self.disable_failures -= 1
            raise ClientError(
                {"Error": {"Code": "InternalErrorException", "Message": "fake"}},
                "AdminDisableUser",
            )
        self.disabled.append(sub)


class FakeMediaStore:
    """In-memory MediaStore: objects are (bytes, content_type) by key."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.posts: list[tuple[str, int, tuple[str, ...], int]] = []
        self.cache_controls: dict[str, str | None] = {}

    def presign_post(
        self, key: str, *, max_bytes: int, content_types: tuple[str, ...], expires: int = 300
    ) -> PresignedPost:
        self.posts.append((key, max_bytes, content_types, expires))
        return PresignedPost(url="https://media.test/upload", fields={"key": key})

    def presign_get(self, key: str, *, expires: int = 300) -> str:
        return f"https://media.test/get/{key}?expires={expires}"

    async def get(self, key: str, *, max_bytes: int = 10 * 1024 * 1024) -> bytes:
        if key not in self.objects:
            raise MediaNotFound(key)
        return self.objects[key][0]

    async def put(
        self, key: str, data: bytes, content_type: str, *, cache_control: str | None = None
    ) -> None:
        self.objects[key] = (data, content_type)
        self.cache_controls[key] = cache_control

    async def copy(self, src: str, dst: str, *, cache_control: str | None = None) -> None:
        if src not in self.objects:
            raise MediaNotFound(src)
        self.objects[dst] = self.objects[src]
        self.cache_controls[dst] = cache_control

    async def delete(self, key: str) -> None:
        self.objects.pop(key, None)

    def keys(self, prefix: str = "") -> set[str]:
        return {k for k in self.objects if k.startswith(prefix)}


class FakeDocumentStore:
    """In-memory DocumentStore: objects and their tags by key; deletes are recorded."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.object_tags: dict[str, dict[str, str]] = {}
        self.posts: list[tuple[str, int, int]] = []
        self.gets: list[tuple[str, str, str, int]] = []
        self.inline_gets: list[str] = []  # keys presigned for inline display (thumbnails)
        self.deleted: list[str] = []
        self.put_types: dict[str, str] = {}
        self.delete_failures = 0  # the next N deletes raise

    def presign_post(self, key: str, *, max_bytes: int, expires: int = 300) -> PresignedPost:
        self.posts.append((key, max_bytes, expires))
        return PresignedPost(url="https://documents.test/upload", fields={"key": key})

    def presign_get(
        self,
        key: str,
        *,
        filename: str,
        content_type: str,
        expires: int = 300,
        inline: bool = False,
    ) -> str:
        self.gets.append((key, filename, content_type, expires))
        if inline:
            self.inline_gets.append(key)
        return f"https://documents.test/get/{key}?expires={expires}"

    async def get(self, key: str, *, max_bytes: int) -> bytes:
        if key not in self.objects:
            raise MediaNotFound(key)
        if len(self.objects[key]) > max_bytes:
            raise MediaTooLarge(key)
        return self.objects[key]

    async def put(self, key: str, data: bytes, *, content_type: str) -> None:
        self.objects[key] = data
        self.put_types[key] = content_type

    async def tags(self, key: str) -> dict[str, str]:
        return dict(self.object_tags.get(key, {}))

    async def delete(self, key: str) -> None:
        if self.delete_failures > 0:
            self.delete_failures -= 1
            raise ClientError(
                {"Error": {"Code": "InternalError", "Message": "fake"}}, "DeleteObject"
            )
        self.deleted.append(key)
        self.objects.pop(key, None)


class FakeEmailSender:
    """Records every message; `fail_next` makes the next N sends raise."""

    def __init__(self) -> None:
        self.sent: list[Email] = []
        self.fail_next = 0

    async def send(self, email: Email) -> str | None:
        if self.fail_next > 0:
            self.fail_next -= 1
            raise ClientError({"Error": {"Code": "Throttling", "Message": "fake"}}, "SendEmail")
        self.sent.append(email)
        return f"msg-{len(self.sent)}"

    def of_type(self, type_: str) -> list[Email]:
        return [e for e in self.sent if e.type == type_]
