"""The admin's first page."""
from datetime import timedelta

from quizflow.models import EmailLog, PaymentRequest, Teacher, db, utcnow
from tests.test_app import join, make_quiz, pay, send_payment


def look(admin):
    return admin("GET", "/studio/overview")["overview"]


def test_an_empty_site(admin):
    assert look(admin) == {"payments": 0, "marks": 0, "emails": 0, "income": 0, "sales": 0, "teachers": 0, "trials": 0,
                           "submissions": 0, "open": [], "latest": []}


def test_overview_counts(app, admin, browser):
    written = {"type": "written", "text": "Why?", "sampleAnswer": "Because", "maxWords": 50}
    make_quiz(admin, questions=[written])
    s = browser()
    join(s)
    s("POST", "/quiz/start")
    question = s("GET", "/quiz")["questions"][0]["id"]
    s("POST", "/quiz/submit", answers={str(question): "I think so"})
    pay(browser, admin, plan="Standard")
    send_payment(browser, email="b@x.co", trxId="TRX99999")
    o = look(admin)
    assert (o["payments"], o["marks"], o["income"], o["sales"], o["teachers"], o["submissions"]) == (1, 1, 1000, 1, 1, 1)
    assert o["open"][0]["submissionCount"] == 1 and o["open"][0]["code"]
    assert o["latest"][0]["student"] and o["latest"][0]["quiz"]
    with app.app_context():  # old money, a trial, and an email that bounced
        PaymentRequest.query.filter_by(status="approved").update({"reviewed_at": utcnow() - timedelta(days=31)})
        Teacher.query.update({"student_limit": 30})
        db.session.add(EmailLog(email_type="results", reference_id=99, recipient="x@x.co", sender="s", status="bounced"))
        db.session.commit()
    o = look(admin)
    assert (o["income"], o["sales"], o["teachers"], o["trials"], o["emails"]) == (0, 0, 0, 1, 1)


def test_only_the_admin_sees_it(admin, browser):
    _, account, _ = pay(browser, admin)
    t = browser()
    t("POST", "/staff/login", username=account["email"], password=account["password"])
    t("GET", "/studio/overview", expect=403)
    assert admin("GET", "/studio/teachers")["teachers"][0]["name"] == ""
