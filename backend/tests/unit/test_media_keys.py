from uuid import UUID, uuid4

import pytest

from app.listings.media_keys import (
    SIZES,
    private_key,
    public_key,
    public_url,
    upload_key,
)

A = UUID("11111111-1111-1111-1111-111111111111")
L = UUID("22222222-2222-2222-2222-222222222222")
P = UUID("33333333-3333-3333-3333-333333333333")


def test_key_layout() -> None:
    assert SIZES == ("large", "thumb")
    assert upload_key(A, P) == f"uploads/{A}/{P}"
    assert private_key(A, L, P, "large") == f"private/{A}/{L}/{P}/large.webp"
    assert public_key("k3J9xQ2mP0aZ", P, "thumb") == f"public/k3J9xQ2mP0aZ/{P}/thumb.webp"
    assert (
        public_url("https://cdn.test/media/", "k3J9xQ2mP0aZ", P, "large")
        == f"https://cdn.test/media/k3J9xQ2mP0aZ/{P}/large.webp"
    )


@pytest.mark.parametrize("bad", ["../../etc/passwd", str(uuid4()), "x"])
def test_ids_must_be_uuids_never_strings(bad: str) -> None:
    with pytest.raises(TypeError):
        upload_key(bad, P)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        private_key(A, L, bad, "large")  # type: ignore[arg-type]


@pytest.mark.parametrize("slug", ["../secret12", "short", "k3J9xQ2mP0aZ/x", "k3J9xQ2mP0a\n"])
def test_slug_must_be_twelve_alphanumerics(slug: str) -> None:
    with pytest.raises(ValueError):
        public_key(slug, P, "large")


@pytest.mark.parametrize("size", ["original", "../large", ""])
def test_size_must_be_known(size: str) -> None:
    with pytest.raises(ValueError):
        private_key(A, L, P, size)
