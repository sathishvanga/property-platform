import pytest

from app.auth.router import safe_return_to


def test_apply_path_is_accepted() -> None:
    assert safe_return_to("/apply/k3J9xQ2mP0aZ") == "/apply/k3J9xQ2mP0aZ"


def test_the_viewing_form_of_an_apply_page_is_accepted() -> None:
    assert safe_return_to("/apply/k3J9xQ2mP0aZ#viewing") == "/apply/k3J9xQ2mP0aZ#viewing"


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
        "/apply/k3J9xQ2mP0aZ#",
        "/apply/k3J9xQ2mP0aZ#other",
        "/apply/k3J9xQ2mP0aZ#viewing\n",
        "/apply/k3J9xQ2mP0aZ#viewing/../people",
        "/apply/k3J9xQ2mP0aZ/#viewing",
        "//evil.example/apply/k3J9xQ2mP0aZ#viewing",
        "https://evil.example/apply/k3J9xQ2mP0aZ#viewing",
        "https://evil.example#viewing",
        "/#viewing",
    ],
)
def test_anything_else_is_ignored(value: str | None) -> None:
    assert safe_return_to(value) is None


@pytest.mark.parametrize("value", ["/start-agency", "/start-workspace", "/join"])
def test_the_onboarding_paths_are_kept(value: str) -> None:
    assert safe_return_to(value) == value


@pytest.mark.parametrize(
    "value", ["/start-agency/", "/start-workspace/x", "/joined", "//join", "/join/../people"]
)
def test_nothing_near_them_is(value: str) -> None:
    assert safe_return_to(value) is None
