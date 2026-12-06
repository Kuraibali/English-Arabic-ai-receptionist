"""Demo listings and lead capture for the real estate office.

Phase 0 keeps both in memory. In Phase 1 listings come from the office's feed
or CSV and leads go to Postgres and the agent's WhatsApp.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime

from .booking import TZ


@dataclass(frozen=True)
class Listing:
    ref: str
    purpose: str  # "rent" (AED per year) or "sale" (AED)
    kind: str  # apartment, villa, townhouse
    area: str
    building: str
    beds: int  # 0 = studio
    price_aed: int
    size_sqft: int
    agent: str


LISTINGS = [
    Listing("PK-1042", "rent", "apartment", "Dubai Marina", "Marina Gate 2", 1, 115_000, 820, "Omar"),
    Listing("PK-1043", "rent", "apartment", "Jumeirah Village Circle", "Binghatti Avenue", 0, 52_000, 420, "Priya"),
    Listing("PK-1050", "rent", "villa", "Arabian Ranches", "Alvorada 3", 4, 330_000, 3900, "Omar"),
    Listing("PK-2011", "sale", "apartment", "Downtown Dubai", "Burj Royale", 2, 3_150_000, 1180, "Fatima"),
    Listing("PK-2015", "sale", "townhouse", "Dubai Hills Estate", "Maple 1", 3, 4_400_000, 2500, "Fatima"),
    Listing("PK-2020", "sale", "apartment", "Al Barsha", "Al Barsha Heights Tower", 1, 980_000, 760, "Priya"),
]


def _norm(text: str) -> str:
    return " ".join(text.lower().replace("-", " ").split())


# What callers actually say for each area. Keys are normalized.
AREA_ALIASES = {
    "jvc": "Jumeirah Village Circle",
    "jumeirah village": "Jumeirah Village Circle",
    "marina": "Dubai Marina",
    "the marina": "Dubai Marina",
    "downtown": "Downtown Dubai",
    "downtown dubai": "Downtown Dubai",
    "dubai hills": "Dubai Hills Estate",
    "hills": "Dubai Hills Estate",
    "barsha": "Al Barsha",
    "al barsha": "Al Barsha",
    "ranches": "Arabian Ranches",
    "arabian ranches": "Arabian Ranches",
}


def canonical_area(area: str) -> str:
    return AREA_ALIASES.get(_norm(area), area)


def _area_matches(asked: str, listing_area: str) -> bool:
    a, l = _norm(canonical_area(asked)), _norm(listing_area)
    return a in l or l in a


def get_listing(ref: str) -> Listing | None:
    want = _norm(ref).replace(" ", "")
    return next((l for l in LISTINGS if l.ref.lower().replace("-", "") == want), None)


def find_listings(
    purpose: str | None = None,
    area: str | None = None,
    beds: int | None = None,
    max_price_aed: int | None = None,
    limit: int = 3,
) -> list[Listing]:
    out = []
    for l in LISTINGS:
        if purpose and l.purpose != purpose:
            continue
        if area and not _area_matches(area, l.area):
            continue
        if beds is not None and l.beds != beds:
            continue
        if max_price_aed is not None and l.price_aed > max_price_aed:
            continue
        out.append(l)
    return out[:limit]


def close_matches(
    purpose: str | None = None, area: str | None = None, beds: int | None = None, max_price_aed: int | None = None,
    stretch: float = 0.10,
) -> list[Listing]:
    """Listings that fit everything except the budget, at most `stretch` (10%) above it."""
    if max_price_aed is None:
        return []
    return [
        l for l in find_listings(purpose=purpose, area=area, beds=beds, limit=len(LISTINGS))
        if max_price_aed < l.price_aed <= max_price_aed * (1 + stretch)
    ][:3]


def listing_card(l: Listing) -> dict:
    return asdict(l)


@dataclass
class Lead:
    name: str
    phone: str
    purpose: str
    area: str | None = None
    beds: int | None = None
    budget_aed: int | None = None
    move_date: str | None = None
    notes: str | None = None
    created: datetime = field(default_factory=lambda: datetime.now(TZ))


@dataclass
class LeadBook:
    leads: list[Lead] = field(default_factory=list)

    def save(self, lead: Lead) -> Lead:
        self.leads.append(lead)
        return lead
