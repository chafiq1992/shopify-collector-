"""Sendo driver invoices: bare order names, so the store has to be proven per row."""
import asyncio

import fitz
import pytest

from backend.app import invoice_parser as parser
from backend.app import main
from backend.app.invoice_routing import DRIVER_INVOICE_COMPANY, choose_driver_order, resolve_row_store

HEADER = """Sendo
Services de livraison
Facture Livreur
N°
PO-20261223-1318- driver
Date
2026-12-23
Statut
{status}
Colis
{count}
Devise
MAD
Livreur
ID: driverone
ID : driverone
Zone : Toutes zones
Total Brut
{gross:.2f} DH
Frais
{fees:.2f} DH
Autres frais
0.00 DH
Total Net
{net:.2f} DH
"""
FOOTER = """Totaux de performance
Colis livrés
{count}
Colis retournés
0
Frais/commissions du livreur
- {fees:.2f} DH
Net à remettre à la société
{net:.2f} DH"""


def invoice_text(rows, status="pending"):
    """rows: (code, name, city, row status, cash). One printed cell per line."""
    gross, fees = sum(r[4] for r in rows), 20.0 * len(rows)
    values = {"status": status, "count": len(rows), "gross": gross, "fees": fees, "net": gross - fees}
    body = "\n".join(f"{i} {code}\n2026-12-23\n{name}\n{city}\n{state}\n{cash:.2f}\n20.00\n{cash - 20:.2f}"
                     for i, (code, name, city, state, cash) in enumerate(rows, 1))
    return [(1, HEADER.format(**values) + body), (2, FOOTER.format(**values))]


def parse(pages):
    return asyncio.run(parser.parse_invoice_from_pages(pages))


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def test_driver_invoice_rows_and_totals_reconcile():
    result = parse(invoice_text([("#113510", "Amina Test", "Marrakech", "Livré", 240),
                                 ("#185314", "Karim El Exemple", "Marrakech", "Livré", 570)]))
    assert result["company"] == DRIVER_INVOICE_COMPANY
    assert result["driver"] == "driverone"
    assert result["invoiceNumber"] == "PO-20261223-1318-driver"
    assert result["invoiceDate"] == "2026-12-23"
    assert result["validation"]["complete"] is True
    assert result["validation"]["expectedRows"] == 2
    row = result["rows"][1]
    assert (row["sendCode"], row["orderNumber"], row["customerName"]) == ("#185314", "185314", "Karim El Exemple")
    assert (row["crbt"], row["fees"], row["total"], row["city"], row["pickupDate"]) == (570, 20, 550, "Marrakech", "2026-12-23")


def test_settled_invoice_still_lists_its_deliveries():
    result = parse(invoice_text([("#185314", "Karim Exemple", "Marrakech", "Paid", 570)], status="paid"))
    assert result["rows"][0]["status"] == "Livré"
    assert result["validation"]["complete"] is True


def test_carrier_name_on_a_row_does_not_change_the_layout():
    result = parse(invoice_text([("#185314", "Lionex Fast", "Marrakech", "Livré", 570)]))
    assert result["company"] == DRIVER_INVOICE_COMPANY
    assert result["rows"][0]["customerName"] == "Lionex Fast"


def test_undelivered_or_unreadable_rows_are_flagged_not_dropped():
    pages = invoice_text([("#185314", "Karim Exemple", "Marrakech", "Reporté", 570),
                          ("#185315", "Amina Test", "Marrakech", "Livré", 200)])
    pages[0] = (1, pages[0][1].replace("200.00\n20.00\n180.00", "200.00"))
    result = parse(pages)
    assert [r["extractionComplete"] for r in result["rows"]] == [False, False]
    assert result["validation"]["complete"] is False


def test_order_name_that_is_not_a_number_is_never_looked_up():
    result = parse(invoice_text([("#AB12", "Karim Exemple", "Marrakech", "Livré", 570)]))
    assert result["rows"][0]["sendCode"] == "#AB12"
    assert result["rows"][0]["orderNumber"] == ""


def test_pdf_cells_wrapped_over_two_lines_are_rejoined():
    doc = fitz.open()
    page = doc.new_page()
    y = 40
    for line in HEADER.format(status="pending", count=1, gross=570, fees=20, net=550).splitlines():
        page.insert_text((40, y), line, fontsize=8)
        y += 20
    y += 20
    # Column left edges of the real layout; the city and customer wrap in place.
    for x, dy, cell in [(40, 0, "1 #185314"), (110, 0, "2026-12-23"), (200, -6, "Karim El"), (200, 6, "Exemple"),
                        (300, -6, "Marrake"), (300, 6, "ch"), (350, 0, "Livré"),
                        (400, 0, "570.00"), (450, 0, "20.00"), (500, 0, "550.00")]:
        page.insert_text((x, y + dy), cell, fontsize=9)
    result = parse(parser.extract_pages_text(doc.tobytes()))
    row = result["rows"][0]
    assert (row["customerName"], row["city"]) == ("Karim El Exemple", "Marrakech")
    assert result["validation"]["complete"] is True


def test_pdf_cells_that_almost_touch_stay_separate():
    doc = fitz.open()
    page = doc.new_page()
    for i, line in enumerate(HEADER.format(status="pending", count=1, gross=570, fees=20, net=550).splitlines()):
        page.insert_text((40, 40 + 20 * i), line, fontsize=8)
    y, x = 60 + 20 * (i + 1), 40
    for cell in ["1 #185314", "2026-12-23", "Karim El Exemple", "Sidi Bouzid", "Livré", "570.00", "20.00", "550.00"]:
        page.insert_text((x, y), cell, fontsize=8)
        x += fitz.get_text_length(cell, fontsize=8) + 4.2  # the tightest gap Sendo prints
    row = parse(parser.extract_pages_text(doc.tobytes()))["rows"][0]
    assert (row["customerName"], row["city"], row["status"]) == ("Karim El Exemple", "Sidi Bouzid", "Livré")
    assert (row["crbt"], row["fees"], row["total"]) == (570, 20, 550)


def order(store, *, created="2026-12-22T12:00:00Z", name="Amina Test", total=239.99, **extra):
    return {"store": store, "order_gid": f"gid://{store}", "created_at": created, "customer_name": name,
            "total_price": total, "financial_status": "PENDING", **extra}


OLD = "2025-11-14T05:50:24Z"


def choose(*candidates, name="Amina Test", crbt=240.0, date="2026-12-23"):
    return choose_driver_order(candidates, invoice_crbt=crbt, customer_name=name, delivery_date=date)


def test_recent_order_wins_over_an_old_one_with_the_same_number():
    result = choose(order("irrakids", created=OLD, name="Someone Else", total=240), order("irranova"))
    assert (result["found"], result["store"]) == (True, "irranova")
    assert result["identity_evidence"] == ["order date", "customer name", "amount"]


def test_old_order_alone_is_refused_even_when_its_amount_agrees():
    result = choose(order("irrakids", created=OLD, name="Someone Else", total=240))
    assert result["found"] is False
    assert "irrakids order of 2025-11-14" in result["error"]


def test_number_and_date_need_the_customer_or_the_amount_to_agree():
    assert choose(order("irrakids", name="Someone Else", total=310))["found"] is False
    assert choose(order("irrakids", name="Someone Else"))["identity_evidence"] == ["order date", "amount"]
    # A corrected or combined COD price: still this customer's order.
    assert choose(order("irrakids", total=310))["identity_evidence"] == ["order date", "customer name"]


def test_cancelled_dateless_and_doubtful_matches_are_left_for_review():
    assert "cancelled" in choose(order("irrakids", cancelled_at="2026-12-22T13:00:00Z"))["error"]
    assert choose(order("irrakids"), date=None)["found"] is False
    assert choose()["found"] is False
    both = choose(order("irrakids", name="X"), order("irranova", name="Y"))
    assert (both["found"], both["ambiguous"]) == (False, True)


@pytest.mark.parametrize("printed", ["amina  TEST", "Amina Test Benali", "Àmina-Test"])
def test_customer_name_ignores_case_accents_and_a_missing_surname(printed):
    assert "customer name" in choose(order("irrakids", total=999), name=printed)["identity_evidence"]


def test_only_our_driver_invoices_may_omit_the_store_prefix():
    def route(company, code):
        return resolve_row_store(company=company, invoice_client=None, send_code=code, rules=[], known_stores=[])
    assert route(DRIVER_INVOICE_COMPANY, "#185314")["source"] == "driver_invoice"
    assert route(DRIVER_INVOICE_COMPANY, "9-91531")["store"] == "irranova"
    assert route("12Livery", "185314")["source"] == "missing_prefix"


@pytest.fixture
def shopify(monkeypatch):
    """Two connected stores; the tests put orders in them and read what was paid."""
    state = {"orders": {}, "paid": [], "down": set()}

    async def stores(): return ["irrakids", "irranova"]
    async def rules(): return []
    async def ready(store): return True

    async def graphql(query, variables, *, store):
        if "orderMarkAsPaid" in query:
            state["paid"].append((store, variables["input"]["id"]))
            return {"orderMarkAsPaid": {"order": {"displayFinancialStatus": "PAID"}, "userErrors": []}}
        if store in state["down"]:
            raise RuntimeError("Shopify unavailable")
        number = variables["query"].rsplit("name:", 1)[1]
        node = state["orders"].get((store, number))
        return {"orders": {"edges": [{"node": node}] if node else []}}

    monkeypatch.setattr(main, "known_store_labels", stores)
    monkeypatch.setattr(main, "_invoice_prefix_rules", rules)
    monkeypatch.setattr(main, "_invoice_store_ready", ready)
    monkeypatch.setattr(main, "shopify_graphql", graphql)
    return state


def node(store, number, *, created="2026-12-22T12:00:00Z", name="Amina Test", total="239.99"):
    return {"id": f"gid://{store}/{number}", "name": f"#{number}", "createdAt": created, "cancelledAt": None,
            "shippingAddress": {"name": name}, "currentTotalPriceSet": {"shopMoney": {"amount": total}},
            "displayFinancialStatus": "PENDING"}


ROW = {"company": DRIVER_INVOICE_COMPANY, "send_code": "#113510", "crbt": 240.0,
       "customer_name": "Amina Test", "delivery_date": "2026-12-23"}


def look_up():
    body = main.InvoiceLookupRequest(items=[main.InvoiceLookupItem(order_number="113510", **ROW)])
    return asyncio.run(main.invoice_lookup_orders(body, admin=main.User(id="test")))["rows"][0]


def mark_paid(store, gid, **changes):
    item = main.InvoiceMarkPaidOrder(order_gid=gid, store=store, **{**ROW, **changes})
    return asyncio.run(main.invoice_mark_paid(main.InvoiceMarkPaidRequest(orders=[item]), admin=main.User(id="test")))


def test_lookup_then_payment_uses_the_verified_order(shopify):
    shopify["orders"] = {("irrakids", "113510"): node("irrakids", 113510, created=OLD, name="Someone Else"),
                         ("irranova", "113510"): node("irranova", 113510)}
    found = look_up()
    assert (found["found"], found["store"], found["order_gid"]) == (True, "irranova", "gid://irranova/113510")
    assert mark_paid(found["store"], found["order_gid"])["updated"] == 1
    assert shopify["paid"] == [("irranova", "gid://irranova/113510")]


@pytest.mark.parametrize("store,gid,changes", [
    ("irrakids", "gid://irrakids/113510", {}),
    ("irranova", "gid://irranova/999999", {}),
    ("irranova", "gid://irranova/113510", {"customer_name": "Nobody", "crbt": 999.0}),
    ("irranova", "gid://irranova/113510", {"delivery_date": None}),
    ("irranova", "gid://irranova/113510", {"company": "12Livery"}),
])
def test_payment_is_refused_unless_the_row_proves_the_order(shopify, store, gid, changes):
    shopify["orders"] = {("irrakids", "113510"): node("irrakids", 113510, created=OLD, name="Someone Else"),
                         ("irranova", "113510"): node("irranova", 113510)}
    with pytest.raises(main.HTTPException) as exc:
        mark_paid(store, gid, **changes)
    assert exc.value.status_code == 400
    assert shopify["paid"] == []


def test_amount_alone_waits_for_every_store_but_the_customer_does_not(shopify):
    shopify["down"] = {"irrakids"}
    shopify["orders"] = {("irranova", "113510"): node("irranova", 113510, name="Other Spelling")}
    assert "retry" in look_up()["error"]
    shopify["orders"] = {("irranova", "113510"): node("irranova", 113510)}
    assert look_up()["found"] is True
