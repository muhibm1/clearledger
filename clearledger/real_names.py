"""Which test settings name the real stack's databases or roles.

Tests run by hand fall back to the real names (warehouse, acme, ...) when a setting is missing,
so the root conftest.py refuses to start them when any setting resolves to one.
./scripts/ci-local.sh sets every one of these to a `_ci` name.
"""

from psycopg.conninfo import conninfo_to_dict

REAL_NAMES = {"acme", "warehouse", "adsdemo", "vtgolden", "clearledger_reader", "ads_reader"}

# Each setting with the default the code uses when it is unset.
PLAIN_SETTINGS = {
    "ODOO_DB": "acme",
    "CLEARLEDGER_PGDATABASE": "warehouse",
    "VOIGHT_GOLDEN_DB": "vtgolden",
    "VOIGHT_SOURCE_DB": "acme",
    "CLEARLEDGER_READER_ROLE": "clearledger_reader",
    "ANALYST_ADS_READER_ROLE": "ads_reader",
}
DSN_SETTINGS = {"CLEARLEDGER_DSN": "warehouse", "ANALYST_ADS_DSN": "adsdemo"}


def _dsn_database(dsn: str) -> str | None:
    try:
        return conninfo_to_dict(dsn).get("dbname")
    except Exception:  # an unreadable DSN names no database here; the code that uses it will fail on its own
        return None


def resolved_names(env) -> dict[str, str]:
    """Every setting's effective database or role name, lowercased: the DSN's dbname, else
    PGDATABASE, else the code's default; a plain setting's value, else its default."""
    out = {}
    for setting, default in DSN_SETTINGS.items():
        out[setting] = _dsn_database(env.get(setting) or "") or env.get("PGDATABASE") or default
    for setting, default in PLAIN_SETTINGS.items():
        out[setting] = env.get(setting) or default
    return {k: v.lower() for k, v in out.items()}


def real_settings(env) -> list[tuple[str, str]]:
    """The settings that resolve to a real name, as (setting, name); empty when it is safe to run."""
    if env.get("GITHUB_ACTIONS") == "true" or env.get("CLEARLEDGER_TESTS_ALLOW_REAL_NAMES") == "1":
        return []
    return [(k, v) for k, v in resolved_names(env).items() if v in REAL_NAMES]
