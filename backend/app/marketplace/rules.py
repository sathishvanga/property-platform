"""Pure rules shared by the marketplace copy, the listing deposit check and search."""

from dataclasses import dataclass

# Annual rent threshold for the deposit cap (Tenant Fees Act 2019): under £50,000 a year the
# cap is 5 weeks' rent, otherwise 6 weeks' rent.
DEPOSIT_THRESHOLD_ANNUAL_PENCE = 5_000_000


def postcode_district(postcode: str) -> str:
    """Outward code only: "LS6 2AB" -> "LS6" (postcodes are stored normalised)."""
    return postcode.split(" ", 1)[0]


def postcode_sector(postcode: str) -> str:
    """Outward code plus the first digit of the inward code: "LS6 2AB" -> "LS6 2"."""
    outward, inward = postcode.split(" ", 1)
    return f"{outward} {inward[0]}"


def rent_pcm_pence(rent_pence: int, frequency: str) -> int:
    """Monthly equivalent: monthly as is; weekly times 52 divided by 12, to the nearest penny
    (halves round up)."""
    if frequency == "monthly":
        return rent_pence
    return (rent_pence * 52 * 2 + 12) // 24


@dataclass(frozen=True)
class DepositCap:
    weeks: int
    cap_pence: int  # rounded down to the penny, so the figure shown is never above the cap

    def allows(self, deposit_pence: int, rent_pence: int, frequency: str) -> bool:
        """Exact comparison in whole pence: deposit <= weeks x weekly rent."""
        if frequency == "weekly":
            return deposit_pence <= self.weeks * rent_pence
        return deposit_pence * 52 <= self.weeks * rent_pence * 12


def england_deposit_cap(rent_pence: int, frequency: str) -> DepositCap:
    """Weekly rent is the monthly rent times 12 divided by 52 when the listing is monthly."""
    annual = rent_pence * (52 if frequency == "weekly" else 12)
    weeks = 5 if annual < DEPOSIT_THRESHOLD_ANNUAL_PENCE else 6
    if frequency == "weekly":
        return DepositCap(weeks, weeks * rent_pence)
    return DepositCap(weeks, weeks * rent_pence * 12 // 52)


def format_pounds(pence: int) -> str:
    """£1,500 for whole pounds, £1,673.07 otherwise (as the app shows money)."""
    if pence % 100 == 0:
        return f"£{pence // 100:,}"
    return f"£{pence / 100:,.2f}"


def deposit_cap_message(cap: DepositCap) -> str:
    return (
        f"The deposit cannot be more than {cap.weeks} weeks' rent "
        f"({format_pounds(cap.cap_pence)}) for a property in England."
    )
