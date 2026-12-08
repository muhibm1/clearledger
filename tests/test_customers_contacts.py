"""Which customer a contact belongs to, on a small invented company (see fixture_world.py): a contact
rolls up into the company Odoo files it under unless its own email domain says otherwise. Skipped
without a Postgres to make a scratch database in, or without dbt."""

import pytest
from fixture_world import World, build_world, drop_world


def build() -> World:
    w = World()
    w.partner(1, "Ashbourne Health System", email="ap@ashbournehealth.example.com")
    # A client firm filed by mistake as a contact of an unrelated hospital group.
    w.partner(2, "Ashbourne Capital Advisors", email="finance@ashbournecapital.example.com", commercial=1)
    # An ordinary billing contact on the company's own domain, and one with no email.
    w.partner(3, "Dana Ruiz", email="dana@ashbournehealth.example.com", commercial=1)
    w.partner(4, "Lee Park", commercial=1)
    # A contact on a personal mailbox follows Odoo.
    w.partner(5, "Sam Ode", email="sam.ode@gmail.com", commercial=1)
    # A contact filed under the wrong company, on the domain of another company in the books.
    w.partner(6, "Calloway Health Systems", email="ar@callowayhealth.example.com")
    w.partner(7, "Calloway Foods", email="ar@callowayfoods.example.com")
    w.partner(8, "Priya Nandakumar", email="priya@callowayhealth.example.com", commercial=7)
    # The same domain under a branch subdomain prefix stays with its company.
    w.partner(9, "Ops Desk", email="ops@billing.ashbournehealth.example.com", commercial=1)
    for i, partner in enumerate([2, 3, 4, 5, 8, 9], start=101):
        w.invoice(i, f"INV/{i}", partner, "2026-05-01", "2026-06-01", 1000, 1000)
    return w


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    conn = build_world(build(), tmp_path_factory.mktemp("dbt"))
    if conn is None:
        pytest.skip("no scratch Postgres or no dbt here")
    yield conn
    drop_world(conn)


def _customer(db, partner_id):
    return db.execute("select customer_name from intermediate.int_customers where partner_id = %s",
                      (partner_id,)).fetchone()[0]


def test_a_client_filed_as_a_contact_of_an_unrelated_company_stays_its_own_customer(db):
    assert _customer(db, 2) == "Ashbourne Capital Advisors"
    billed = db.execute("select invoiced from marts.revenue_by_customer "
                        "where customer_name = 'Ashbourne Capital Advisors'").fetchone()[0]
    assert billed == 1000


def test_ordinary_contacts_still_roll_up_into_their_company(db):
    for partner in (3, 4, 5, 9):
        assert _customer(db, partner) == "Ashbourne Health System"


def test_a_contact_on_another_companys_domain_goes_to_that_company(db):
    assert _customer(db, 8) == "Calloway Health Systems"
