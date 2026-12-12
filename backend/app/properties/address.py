"""One-line property addresses for API responses, e.g. "Flat 3, 12 River Street, London E14 5AB".

The SQL expression and the Python function must produce the same text.
"""

from sqlalchemy import ColumnElement, func

from app.properties.models import Property


def property_address_expr() -> ColumnElement[str]:
    """SQL: address line 1, optional line 2, then "town postcode" (NULL parts are skipped)."""
    return func.concat_ws(
        ", ",
        Property.address_line1,
        Property.address_line2,
        Property.town + " " + Property.postcode,
    )


def one_line_address(
    address_line1: str, address_line2: str | None, town: str, postcode: str
) -> str:
    parts = [address_line1, address_line2, f"{town} {postcode}"]
    return ", ".join(p for p in parts if p)
