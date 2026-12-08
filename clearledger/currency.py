"""The currency the books are kept in (the company currency), read from the books themselves.

Odoo stores every invoice twice: in the currency it was billed in (amount_total) and in the company
currency (amount_total_signed). For invoices billed in the company currency the two are equal, so the
company currency is the billing currency of most invoices whose two amounts match. A company billing
only in foreign currencies at varying rates still has none matching, and then the default stands.
"""

DEFAULT = "USD"

# From the raw copies, before dbt has built anything: what the pipeline passes to dbt.
RAW_SQL = """
    with m as (
        select distinct on (odoo_id) payload from raw.account_move order by odoo_id, write_date desc)
    select payload->'currency_id'->>1, count(*) from m
    where jsonb_typeof(payload->'currency_id') = 'array'
      and (payload->>'amount_total')::numeric <> 0
      and abs((payload->>'amount_total')::numeric) = abs((payload->>'amount_total_signed')::numeric)
    group by 1 order by 2 desc, 1 limit 1"""

# From the built warehouse: what the analyst reads.
WAREHOUSE_SQL = """
    select currency, count(*) from intermediate.int_invoices
    where currency is not null and amount_in_invoice_currency <> 0
      and abs(amount_in_invoice_currency) = abs(amount)
    group by 1 order by 2 desc, 1 limit 1"""


def home_currency(conn, sql: str = WAREHOUSE_SQL) -> str:
    """The company currency as an ISO code, or USD when the books cannot say."""
    try:
        row = conn.execute(sql).fetchone()
    except Exception:  # table not built yet: the default stands
        try:
            conn.rollback()
        except Exception:
            pass
        return DEFAULT
    code = (row[0] or "").strip().upper() if row else ""
    return code if len(code) == 3 and code.isalpha() else DEFAULT


NAMES = {"USD": "US dollars", "CAD": "Canadian dollars", "EUR": "euros", "GBP": "pounds sterling",
         "AUD": "Australian dollars", "MXN": "Mexican pesos", "CHF": "Swiss francs", "JPY": "yen",
         "NZD": "New Zealand dollars", "INR": "rupees"}


def localize(text: str, code: str) -> str:
    """A text written for a US-dollar company, reworded for books kept in another currency."""
    if not text or code == DEFAULT:
        return text
    name = NAMES.get(code, code)
    return (text.replace("US dollars", name).replace("USD", code)
            .replace("a dollar figure", f"a figure in {code}"))
