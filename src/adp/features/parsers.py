"""Pure parsing helpers for Bronze → Silver transformation.

No I/O, no side effects — every function is a straight value transform.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

Status = Literal["scheduled", "delayed", "departed", "landed", "cancelled"]

TARGET_IATAS: frozenset[str] = frozenset(
    {"IST", "SAW", "ESB", "ADB", "AYT", "TZX", "GZT", "ASR", "BJV", "DLM"}
)

# Uppercase lookup — keys must match `raw.strip().upper()`.
_STATUS_EXACT: dict[str, Status] = {
    "": "scheduled",
    "-": "scheduled",
    "ZAMANINDA - ON TIME": "scheduled",
    "KONTUAR ACIK-CHECK-IN OPEN": "scheduled",
    "KONTUAR BEKLENIYOR-WAIT FOR COUNTER": "scheduled",
    "KAPIYA GIDINIZ - GO TO GATE": "scheduled",
    "KAPI KAPANDI - GATE CLOSED": "scheduled",
    "INDI - LANDED": "landed",
    "ERKEN GELIS-EARLY": "landed",
    "KALKTI - DEPARTED": "departed",
    "IPTAL-CANCELLED": "cancelled",
    "IPTAL - CANCELLED": "cancelled",
    "GECIKMELI - DELAYED": "delayed",
}

# Dynamic delay wording: "1 sa 35 dk GECİKME-1 hour 35 min. DELAYED"
_DELAYED_PATTERN = re.compile(r"GEC[IİÌ]KME.*DELAYED", re.IGNORECASE)


def parse_flight_date(raw: str | None) -> date | None:
    """``"DD.MM.YYYY"`` → ``date``. Returns ``None`` on any bad input."""
    if not raw or not isinstance(raw, str):
        return None
    raw = raw.strip()
    if not raw:
        return None
    try:
        return datetime.strptime(raw, "%d.%m.%Y").date()
    except ValueError:
        return None


def parse_local_time_to_utc(
    hhmm: str | None,
    flight_date: date,
    tz: str = "Europe/Istanbul",
) -> datetime | None:
    """Combine ``flight_date`` + ``HH:MM`` in ``tz`` → UTC ``datetime``."""
    if not hhmm or not isinstance(hhmm, str):
        return None
    hhmm = hhmm.strip()
    if not re.fullmatch(r"[0-2][0-9]:[0-5][0-9]", hhmm):
        return None
    hour, minute = int(hhmm[:2]), int(hhmm[3:])
    if hour > 23:
        return None
    local = datetime.combine(
        flight_date, datetime.min.time().replace(hour=hour, minute=minute)
    ).replace(tzinfo=ZoneInfo(tz))
    return local.astimezone(ZoneInfo("UTC"))


def _fold_turkish(s: str) -> str:
    """Fold Turkish-specific letters to ASCII so lookup keys are stable.

    DHMI sometimes returns the same token with subtly different Turkish
    forms (İ vs I, ğ vs g). The exact table stores ASCII-folded keys.
    """
    return (
        s.translate(
            str.maketrans(
                {
                    "İ": "I",
                    "ı": "i",
                    "Ğ": "G",
                    "ğ": "g",
                    "Ç": "C",
                    "ç": "c",
                    "Ş": "S",
                    "ş": "s",
                    "Ü": "U",
                    "ü": "u",
                    "Ö": "O",
                    "ö": "o",
                }
            )
        )
    ).upper()


def normalize_status(raw: str | None) -> Status:
    """Collapse every observed DHMİ status string into the 5-value enum.

    Unknown strings fall back to ``"scheduled"`` and are logged as a
    data-quality warning.
    """
    if raw is None:
        return "scheduled"
    key = _fold_turkish(raw.strip())
    if key in _STATUS_EXACT:
        return _STATUS_EXACT[key]
    if _DELAYED_PATTERN.search(key):
        return "delayed"
    logger.warning("unknown DHMI status %r — falling back to 'scheduled'", raw)
    return "scheduled"


def _normalize_display(s: str) -> str:
    """Normalize a display string for IATA lookup.

    Folds Turkish diacritics to ASCII (so ``ÇUKUROVA`` ≡ ``CUKUROVA``),
    replaces ``?`` with ``I`` (DHMİ source occasionally returns ``?`` where
    an ``İ`` was lost in encoding round-trip), collapses whitespace runs
    to a single space, and strips. Returns uppercase ASCII.
    """
    folded = _fold_turkish(s).replace("?", "I")
    return re.sub(r"\s+", " ", folded).strip()


def resolve_iata(display: str | None, airports: list[dict[str, Any]]) -> str | None:
    """Look up an IATA code from a DHMİ "Yer" (location) display string.

    Matching applies ``_normalize_display`` to both the needle and every
    ``dhmi_display_names`` entry, so spelling drifts (diacritics, ``?``
    placeholders, doubled spaces) all collapse to a single canonical form.
    Returns ``None`` when the display string is empty or matches no airport.
    """
    if not display or not isinstance(display, str):
        return None
    needle = _normalize_display(display)
    if not needle:
        return None
    for ap in airports:
        names = [_normalize_display(str(n)) for n in ap.get("dhmi_display_names", [])]
        if needle in names:
            return ap["iata"]
    return None


def resolve_origin_destination(
    scrape_iata: str,
    direction: str,
    location_display: str | None,
    airports: list[dict[str, Any]],
) -> tuple[str | None, str | None]:
    """Decide origin and destination IATA codes for a Bronze row.

    - Scrape airport is origin for departures, destination for arrivals.
    - Scrape airport is only kept if it's one of the 10 target hubs;
      ``D{dhmi_id}`` placeholders resolve to ``None``.
    - Location_display is the other side; resolved via display-name lookup.
    """
    scrape_is_target = scrape_iata in TARGET_IATAS
    other = resolve_iata(location_display, airports)
    if direction == "departure":
        return (scrape_iata if scrape_is_target else None), other
    if direction == "arrival":
        return other, (scrape_iata if scrape_is_target else None)
    return None, None


def clamp_delay_min(minutes: float | None) -> int | None:
    """Apply delay clamp rules.

    - ``[-30, 600]``: return ``max(0, int)`` (clamp small negatives to 0)
    - ``< -60``: assume midnight wrap, try ``+1440`` then re-evaluate
    - Out of range afterwards: return ``None``
    """
    if minutes is None:
        return None
    if minutes < -60:
        minutes += 1440
    if -30 <= minutes <= 600:
        return max(0, int(minutes))
    return None
