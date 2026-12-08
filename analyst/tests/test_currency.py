"""Books kept in a currency other than US dollars: the texts the models read follow the books."""

from analyst import domain as domains
from analyst.eval.plain import RULES, rules_for
from clearledger.currency import DEFAULT, home_currency, localize


class _Conn:
    def __init__(self, row=None, fail=False):
        self.row, self.fail, self.rolled = row, fail, False

    def execute(self, sql):
        if self.fail:
            raise RuntimeError("relation does not exist")
        return self

    def fetchone(self):
        return self.row

    def rollback(self):
        self.rolled = True


def test_home_currency_reads_the_books_and_falls_back():
    assert home_currency(_Conn(("CAD", 300))) == "CAD"
    assert home_currency(_Conn(None)) == DEFAULT
    assert home_currency(_Conn(("not a code", 3))) == DEFAULT
    conn = _Conn(fail=True)
    assert home_currency(conn) == DEFAULT and conn.rolled


def test_localize_leaves_us_dollar_books_alone():
    text = "Total billed in USD, all in US dollars, before giving a dollar figure."
    assert localize(text, "USD") == text
    assert localize(text, "CAD") == "Total billed in CAD, all in Canadian dollars, before giving a figure in CAD."


def test_set_currency_rewords_every_text_once():
    dom = domains.Domain(name="f", title="f", dsn="", executor="sql", schemas=["marts"], as_of=None,
                         tables={"marts.x": {"about": "in US dollars", "columns": {"open": "Owed in USD"}}},
                         terms={"billed": "net, in USD"}, rules=["Convert to USD first."])
    domains.set_currency(dom, "USD")
    assert dom.rules == ["Convert to USD first."]
    domains.set_currency(dom, "CAD")
    assert dom.currency == "CAD"
    assert dom.tables["marts.x"] == {"about": "in Canadian dollars", "columns": {"open": "Owed in CAD"}}
    assert dom.terms == {"billed": "net, in CAD"}
    assert dom.rules[0] == "Convert to CAD first." and "kept in CAD" in dom.rules[1]
    assert "billed in USD counts as from the United States" in dom.rules[1]
    domains.set_currency(dom, "CAD")
    assert len(dom.rules) == 2


def test_plain_arm_gets_the_same_currency_note():
    assert rules_for("USD") == RULES
    cad = rules_for("CAD")
    assert "US dollars" not in cad and "Canadian dollars" in cad
    assert domains.home_rule("CAD") in cad
