import uuid

import jwt
from botocore.exceptions import ClientError

from app.auth.idp import CreatedUser
from app.core.media import MediaNotFound, PresignedPost


def _sub(access_token: str) -> str:
    return str(jwt.decode(access_token, options={"verify_signature": False}).get("sub"))


class FakeIdentityProvider:
    def __init__(self) -> None:
        self.users: dict[str, str] = {}
        self.invites_resent: list[str] = []
        self.totp_subs: set[str] = set()  # users (by sub) with TOTP enabled and preferred
        self.valid_code = "123456"
        # Existing-user attribute overrides: email -> (stored email, email_verified).
        self.existing_attrs: dict[str, tuple[str, bool]] = {}
        self.disabled: list[str] = []
        self.disable_failures = 0  # the next N disable_user calls raise ClientError

    async def create_user(self, email: str, full_name: str) -> CreatedUser:
        key = email.lower()
        if key in self.users:
            stored, verified = self.existing_attrs.get(key, (key, True))
            return CreatedUser(
                sub=self.users[key], existed=True, email=stored, email_verified=verified
            )
        self.users[key] = f"sub-{uuid.uuid4()}"
        return CreatedUser(sub=self.users[key], existed=False)

    async def resend_invite(self, email: str) -> None:
        self.invites_resent.append(email.lower())

    async def totp_enabled(self, access_token: str) -> bool:
        return _sub(access_token) in self.totp_subs

    async def start_totp(self, access_token: str) -> str:
        return "JBSWY3DPEHPK3PXP"

    async def verify_totp(self, access_token: str, code: str) -> bool:
        if code != self.valid_code:
            return False
        self.totp_subs.add(_sub(access_token))
        return True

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
