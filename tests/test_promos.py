"""Promo codes: made by the admin, checked by the server."""
import re
from datetime import timedelta

import pytest

from quizflow import promos
from quizflow.models import PaymentRequest, PromoCode, Teacher, db, utcnow
from tests.test_app import make_quiz, phone, send_payment
from tests.test_emails import resend  # noqa: F401


def create(admin, expect=200, **over):
    return admin("POST", "/studio/promos", expect=expect,
                 **{"code": "free100", "percent": 100, "maxUses": None, "plan": "", "lastDay": "", **over}).get("promo")


def free(browser, expect=200, email="t@school.edu", promo="FREE100", plan="Basic"):
    return browser()("POST", "/payments", expect=expect, plan=plan, email=email, name="Farhana", promo=promo)


def used(admin):
    return admin("GET", "/studio/promos")["promos"][0]["used"]


def test_a_full_discount_opens_an_account_without_a_payment(admin, browser):
    create(admin)
    quote = browser()("POST", "/payments/promo", code=" free 100 ")
    assert quote["code"] == "FREE100" and quote["prices"] == {"Basic": 0, "Standard": 0, "Premium": 0}
    seen = browser()("POST", "/payments/status", token=free(browser)["token"])
    assert (seen["status"], seen["amount"], seen["promo"]) == ("approved", 0, "FREE100")
    t = browser()
    t("POST", "/staff/login", username="t@school.edu", password=seen["password"])  # no email here, so it is shown
    plan = t("GET", "/staff/me")["me"]["plan"]
    assert (plan["name"], plan["limit"], plan["students"]) == ("Basic", 10, None)
    make_quiz(t)
    row = admin("GET", "/studio/payments")["payments"][0]
    assert (row["status"], row["method"], row["promo"], row["amount"]) == ("approved", "Promo code", "FREE100", 0)
    assert used(admin) == 1


def test_the_password_of_a_free_account_goes_only_to_the_inbox(admin, browser, resend):
    create(admin)
    seen = browser()("POST", "/payments/status", token=free(browser)["token"])
    assert seen["emailed"] and "password" not in seen
    [mail] = resend.of("accounts")
    v = mail["template"]["variables"]
    assert mail["to"] == ["t@school.edu"] and v["PAYMENT_AMOUNT"] == "0 BDT" and v["PAYMENT_METHOD"] == "Promo code"
    browser()("POST", "/staff/login", username="t@school.edu", password=v["SIGN_IN_PASSWORD"])


def test_each_person_once_and_only_so_many_people(admin, browser):
    create(admin, maxUses=2)
    free(browser, email="rafi.ahmed@gmail.com")
    assert "already been used" in free(browser, email="rafiahmed+2@gmail.com", expect=409)["message"]
    assert used(admin) == 1  # a refused try costs nothing
    free(browser, email="b@x.co")
    assert "used up" in free(browser, email="c@x.co", expect=409)["message"]
    browser()("POST", "/payments/promo", code="FREE100", expect=409)
    assert used(admin) == 2


def test_ended_switched_off_and_unknown_codes(app, admin, browser):
    promo = create(admin)
    admin("POST", f"/studio/promos/{promo['id']}/active", active=False)
    free(browser, expect=409)
    admin("POST", f"/studio/promos/{promo['id']}/active", active=True)
    with app.app_context():
        PromoCode.query.update({"ends_at": utcnow() - timedelta(minutes=1)})
        db.session.commit()
    free(browser, expect=409)
    free(browser, promo="NOPE", expect=404)
    with app.app_context():
        assert not Teacher.query.count() and not PaymentRequest.query.count()


def test_a_code_for_one_plan(admin, browser):
    create(admin, plan="Basic")
    assert browser()("POST", "/payments/promo", code="FREE100")["prices"] == {"Basic": 0}
    free(browser, plan="Premium", expect=409)
    free(browser)


def test_a_blocked_teacher_cannot_let_themselves_back_in(app, admin, browser):
    create(admin)
    free(browser)
    create(admin, code="SECOND")
    with app.app_context():
        Teacher.query.update({"is_active": False})
        db.session.commit()
    free(browser, promo="SECOND", expect=409)
    with app.app_context():
        assert not Teacher.query.one().is_active


def test_renewing_with_a_code_does_not_show_a_password(app, admin, browser):
    create(admin)
    free(browser)
    create(admin, code="AGAIN")
    seen = browser()("POST", "/payments/status", token=free(browser, promo="AGAIN", plan="Premium")["token"])
    assert "password" not in seen and "emailed" not in seen
    with app.app_context():
        t = Teacher.query.one()
        assert t.plan == "Premium" and t.expires_at > utcnow() + timedelta(days=59)


def test_part_discount_is_priced_by_the_server_and_checked_by_hand(admin, browser):
    create(admin, code="HALF", percent=50)
    assert browser()("POST", "/payments/promo", code="half")["prices"]["Basic"] == 250
    phone(browser, admin)(amount="250.00")
    token = send_payment(browser, promo="HALF", amount=1, percent=100)
    row = admin("GET", "/studio/payments")["payments"][0]
    assert (row["amount"], row["promo"], row["promoNote"], row["status"]) == (250, "HALF", None, "pending")
    admin("POST", f"/studio/payments/{row['id']}/approve")
    assert browser()("POST", "/payments/status", token=token)["password"]


def test_money_already_sent_is_never_refused_for_a_late_code(admin, browser):
    create(admin, code="HALF", percent=50, maxUses=1)
    send_payment(browser, promo="HALF")
    send_payment(browser, promo="HALF", email="late@x.co", trxId="TRX99999")
    rows = {p["email"]: p for p in admin("GET", "/studio/payments")["payments"]}
    assert rows["late@x.co"]["promoNote"] == promos.USED_UP and rows["late@x.co"]["amount"] == 250
    admin("POST", f"/studio/payments/{rows['late@x.co']['id']}/reject")
    assert used(admin) == 1  # it never held a place
    admin("POST", f"/studio/payments/{rows['t@school.edu']['id']}/reject")
    assert used(admin) == 0  # it did, and gives it back
    send_payment(browser, promo="HALF")  # the same person tries again
    assert used(admin) == 1


def test_a_reused_transaction_does_not_use_up_a_code(admin, browser):
    create(admin, code="HALF", percent=50)
    send_payment(browser)
    send_payment(browser, promo="HALF", email="b@x.co", expect=409)
    assert used(admin) == 0


@pytest.mark.parametrize("bad", [
    {"percent": 0}, {"percent": 101}, {"percent": "100"}, {"percent": None}, {"maxUses": 0}, {"code": "a b"}, {"code": "<b>hello"},
    {"plan": "Gold"}, {"plan": ["Basic"]}, {"lastDay": "2020-01-01"}, {"lastDay": "soon"}, {"lastDay": 5}])
def test_bad_codes_are_not_created(admin, bad):
    create(admin, expect=400, **bad)


def test_making_codes(admin, browser):
    create(admin)
    create(admin, expect=409)  # same name
    create(admin, code="", expect=400)
    made = create(admin, code="LASTDAY", lastDay=(utcnow() + timedelta(hours=6)).date().isoformat())
    assert made["lastDay"] and made["problem"] is None
    admin("POST", "/studio/promos/99/active", active=True, expect=404)
    create(admin, code="TEACHERS")
    free(browser)
    t_browser = browser()
    seen = browser()("POST", "/payments/status", token=free(browser, email="u@x.co")["token"])
    t_browser("POST", "/staff/login", username="u@x.co", password=seen["password"])
    t_browser("GET", "/studio/promos", expect=403)
    t_browser("POST", "/studio/promos", code="MINE", percent=100, expect=403)


def generate(admin, expect=200, **over):
    return admin("POST", "/studio/promos/generate", expect=expect,
                 **{"count": 10, "prefix": "", "percent": 100, "maxUses": 1, "plan": "", "lastDay": "", **over}).get("promos")


def test_a_set_of_generated_codes(admin, browser):
    made = generate(admin, count=100, prefix="school ", plan="Basic")
    codes = {p["code"] for p in made}
    assert len(codes) == 100 and all(re.fullmatch(r"SCHOOL-[A-Z0-9]{8}", c) for c in codes)
    assert {(p["percent"], p["maxUses"], p["plan"], p["used"]) for p in made} == {(100, 1, "Basic", 0)}
    assert len(admin("GET", "/studio/promos")["promos"]) == 100
    first, second = made[0]["code"], made[1]["code"]
    free(browser, promo=first)
    free(browser, promo=first, email="b@x.co", expect=409)  # one person each
    free(browser, promo=second, email="b@x.co")
    assert generate(admin, count=1)[0]["code"].startswith("QF-")
    assert len(generate(admin, count=1, prefix="ABCDEFGHIJ")[0]["code"]) <= 20  # fits the column


def test_a_code_that_exists_is_made_again(admin, monkeypatch):
    create(admin, code="QF-SAMESAME")
    names = iter(["QF-SAMESAME", "QF-DIFFERNT"])
    monkeypatch.setattr(promos, "_random_code", lambda prefix: next(names))
    assert [p["code"] for p in generate(admin, count=1)] == ["QF-DIFFERNT"]


@pytest.mark.parametrize("bad", [{"count": 0}, {"count": 101}, {"count": "5"}, {"count": None}, {"prefix": "=HACK"},
                                 {"prefix": "WAYTOOLONGNAME"}, {"prefix": "\u0986"}, {"percent": 0}, {"plan": "Gold"}])
def test_bad_sets_make_nothing(admin, bad):
    generate(admin, expect=400, **bad)
    assert admin("GET", "/studio/promos")["promos"] == []


def test_codes_cannot_be_guessed_all_day(admin, browser):
    create(admin)
    for n in range(15):
        browser()("POST", "/payments/promo", code=f"GUESS{n}", expect=404)
    browser()("POST", "/payments/promo", code="FREE100", expect=429)
