import pytest

from app.auth.router import safe_return_to


def test_apply_path_is_accepted() -> None:
    assert safe_return_to("/apply/k3J9xQ2mP0aZ") == "/apply/k3J9xQ2mP0aZ"


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "/",
        "/apply/short",
        "/apply/k3J9xQ2mP0aZ1",
        "/apply/k3J9xQ2mP0aZ/",
        "/apply/k3J9xQ2mP0aZ\n",
        "/apply/k3J9xQ2mP0a-",
        "//evil.example/apply/k3J9xQ2mP0aZ",
        "https://evil.example/apply/k3J9xQ2mP0aZ",
        "/apply/../properties/x",
        "/properties",
        "/apply/k3J9xQ2mP0aZ?next=https://evil.example",
        "\\\\evil.example/apply/k3J9xQ2mP0aZ",
    ],
)
def test_anything_else_is_ignored(value: str | None) -> None:
    assert safe_return_to(value) is None
