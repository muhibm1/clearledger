"""Which test settings name the real stack's databases, roles, port or Odoo folder.

Tests run by hand fall back to the real names (warehouse, acme, ...) when a setting is missing,
so the root conftest.py refuses to start them when any setting resolves to one.
./scripts/end-to-end.sh sets every one of these to a `_ci` name.
"""

from pathlib import PurePath

from psycopg.conninfo import conninfo_to_dict

# The same list as real_names in scripts/end-to-end.sh; tests/test_real_names.py fails when they differ.
REAL_NAMES = {"acme", "warehouse", "adsdemo", "vtgolden", "vte_", "clearledger_reader", "ads_reader",
              "8069", "8070", "8072", ".odoo"}

# Each setting with the default the code uses when it is unset.
PLAIN_SETTINGS = {
    "ODOO_DB": "acme",
    "CLEARLEDGER_PGDATABASE": "warehouse",
    "VOIGHT_GOLDEN_DB": "vtgolden",
    "VOIGHT_SOURCE_DB": "acme",
    "CLEARLEDGER_READER_ROLE": "clearledger_reader",
    "ANALYST_ADS_READER_ROLE": "ads_reader",
    "VOIGHT_DB_PREFIX": "vte_",  # Voight drops and recreates <prefix>slot0
}
DSN_SETTINGS = {"CLEARLEDGER_DSN": "warehouse", "ANALYST_ADS_DSN": "adsdemo"}
FOLDER_SETTINGS = {"ODOO_HOME": ".odoo"}  # compared by the folder's own name
PORT_SETTINGS = {"VOIGHT_ODOO_PORT": "8070"}  # compared as a number, so 08070 is 8070


def _dsn_database(dsn: str) -> str | None:
    try:
        return conninfo_to_dict(dsn).get("dbname")
    except Exception:  # an unreadable DSN names no database here; the code that uses it will fail on its own
        return None


def resolved_names(env) -> dict[str, str]:
    """Every setting's effective name, lowercased: the DSN's dbname, else PGDATABASE, else the
    code's default; a folder's last name; a port as a number; any other setting's value; each
    falling back to the code's default when unset."""
    out = {}
    for setting, default in DSN_SETTINGS.items():
        out[setting] = _dsn_database(env.get(setting) or "") or env.get("PGDATABASE") or default
    for setting, default in PLAIN_SETTINGS.items():
        out[setting] = env.get(setting) or default
    for setting, default in FOLDER_SETTINGS.items():
        out[setting] = PurePath(env.get(setting) or default).name
    for setting, default in PORT_SETTINGS.items():
        value = (env.get(setting) or default).strip()
        out[setting] = str(int(value)) if value.isdigit() else value
    return {k: v.lower() for k, v in out.items()}


def real_settings(env) -> list[tuple[str, str]]:
    """The settings that resolve to a real name, as (setting, name); empty when it is safe to run."""
    if env.get("GITHUB_ACTIONS") == "true" or env.get("CLEARLEDGER_TESTS_ALLOW_REAL_NAMES") == "1":
        return []
    return [(k, v) for k, v in resolved_names(env).items() if v in REAL_NAMES]
