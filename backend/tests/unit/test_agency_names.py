import pytest

from app.workspaces.names import check_name


@pytest.mark.parametrize(
    "value", ["Hartley Lettings Ltd", "A & B (Leeds)", "O'Neill + Co.", "24/7 Lets", "Élan Homes"]
)
def test_ordinary_names_pass(value: str) -> None:
    assert check_name(value, minimum=2, maximum=120) == value


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("A", "Enter between 2 and 120 characters"),
        ("x" * 121, "Enter between 2 and 120 characters"),
        ("Hartley <b>", "Use letters, numbers, spaces and & ' . , ( ) / + - only"),
        ("https://hartley.example", "Use letters, numbers, spaces and & ' . , ( ) / + - only"),
        ("Hartley\nLettings", "Use letters, numbers, spaces and & ' . , ( ) / + - only"),
        ("& Sons", "Start the name with a letter or a number"),
        ("Property Platform Support", "A name cannot include the platform's name"),
        ("property  platform lets", "A name cannot include the platform's name"),
    ],
)
def test_refused_names(value: str, message: str) -> None:
    with pytest.raises(
        ValueError,
        match=message.replace("(", r"\(")
        .replace(")", r"\)")
        .replace("+", r"\+")
        .replace(".", r"\."),
    ):
        check_name(value, minimum=2, maximum=120)
