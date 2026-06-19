"""
geography.py

Resolves a free-text country name (as it appears in the raw source's
metadata.country_name field) to its ISO 3166-1 alpha-3 code.

Design notes
------------
- We try `pycountry` first if it's installed, since it covers the full
  ISO list and handles many name variants out of the box. This is
  wrapped in a try/except ImportError so the pipeline still runs in a
  bare-bones environment with no extra packages.
- A small hardcoded lookup table is kept regardless, because:
    1. It guarantees the specific case required by this task
       ("Timor-Leste" -> "TLS") works even if pycountry is absent or
       its fuzzy search fails to match an informal/short name.
    2. Real-world sources are inconsistent about naming
       ("Timor-Leste" vs "East Timor" vs "Timor Leste"), so a manual
       override table lets us patch known aliases without waiting on
       an upstream library.
- Unresolvable names return None rather than raising or guessing -
  the caller (normalizer.py) is responsible for logging this as an
  anomaly and reflecting it in the confidence score.
"""

from typing import Optional

try:
    import pycountry  # type: ignore
    _HAS_PYCOUNTRY = True
except ImportError:
    _HAS_PYCOUNTRY = False


# Manual override / alias table.
# Keys are lowercased for case-insensitive matching.
# This table takes priority over pycountry's fuzzy search because
# fuzzy search can occasionally return a wrong match for short or
# ambiguous names; an explicit alias is always safer than a guess.
_ALIAS_TABLE = {
    "timor-leste": "TLS",
    "timor leste": "TLS",
    "east timor": "TLS",
    "united kingdom": "GBR",
    "uk": "GBR",
    "great britain": "GBR",
    "united states": "USA",
    "united states of america": "USA",
    "usa": "USA",
    "south korea": "KOR",
    "north korea": "PRK",
    "ivory coast": "CIV",
    "cote d'ivoire": "CIV",
    "russia": "RUS",
    "vietnam": "VNM",
    "laos": "LAO",
    "syria": "SYR",
    "drc": "COD",
    "democratic republic of the congo": "COD",
    "congo-kinshasa": "COD",
    "congo-brazzaville": "COG",
}


def resolve_country_iso3(country_name: Optional[str]) -> Optional[str]:
    """
    Resolve a country name string to an ISO3 code.

    Returns None if the input is missing, empty, or cannot be resolved
    by either the alias table or pycountry. Callers must treat None as
    an anomaly condition, not silently default to a placeholder code.
    """
    if not country_name or not isinstance(country_name, str):
        return None

    normalized = country_name.strip().lower()
    if not normalized:
        return None

    # 1. Manual alias table (highest priority, covers known edge cases)
    if normalized in _ALIAS_TABLE:
        return _ALIAS_TABLE[normalized]

    # 2. pycountry exact/fuzzy lookup, if available
    if _HAS_PYCOUNTRY:
        # Exact match against official/common name first.
        try:
            match = pycountry.countries.lookup(country_name.strip())
            return match.alpha_3
        except LookupError:
            pass

    # 3. Unresolvable
    return None
