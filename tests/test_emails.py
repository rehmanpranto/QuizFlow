"""The email system against a stand-in for Resend that sits below its real SDK."""
import base64
import hashlib
import hmac
import json
import re
import time
from datetime import timedelta

import pytest
import requests
from sqlalchemy import update

from quizflow.emails import __main__ as setup, config, service, text
from quizflow.models import EmailLog, Quiz, Submission, Teacher, db, utcnow
from tests.test_app import WRITTEN, answers_for, join, make_quiz, mc, pay, phone, send_payment

SECRET = "whsec_" + base64.b64encode(b"webhook-secret-for-tests").decode()


class FakeResend:
    """Keeps Resend's documented rules: idempotency keys, and every variable without a fallback is required."""

    def __init__(self):
        self.sent, self.calls, self.keys, self.answers = [], 0, {}, []

    def request(self, method, url, headers, json=None, **_):
        assert (method, url) == ("post", "https://api.resend.com/emails")
        assert headers["Authorization"] == "Bearer re_test"
        self.calls += 1
        answer = self.answers.pop(0) if self.answers else None
        if isinstance(answer, tuple):
            return self.reply(answer[0], {"statusCode": answer[0], "name": answer[1], "message": "No, a@b.co"})
        key, body = headers["Idempotency-Key"], repr(json)
        if key in self.keys:
            if self.keys[key][0] != body:
                return self.reply(409, {"statusCode": 409, "name": "invalid_idempotent_request", "message": "Changed"})
        else:
            kind = json["template"]["id"].replace("tpl-", "")
            needed = {n for n, (_, fallback) in setup.VARIABLES[kind].items() if not fallback}
            assert needed <= set(json["template"]["variables"]) and "subject" not in json and "html" not in json
            self.keys[key] = (body, f"re-{len(self.keys) + 1}")
            self.sent.append(json)
        if answer == "timeout":  # Resend took it, but we never hear back
            raise requests.ConnectionError("timed out")
        return self.reply(200, {"id": self.keys[key][1]})

    @staticmethod
    def reply(status, data):
        r = requests.Response()
        r.status_code, r._content = status, json.dumps(data).encode()
        r.headers["content-type"] = "application/json"
        return r

    def of(self, kind):
        return [m for m in self.sent if m["template"]["id"] == f"tpl-{kind}"]


@pytest.fixture
def resend(app, monkeypatch):
    fake = FakeResend()
    monkeypatch.setattr(requests, "request", fake.request)
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("RESEND_WEBHOOK_SECRET", SECRET)
    for kind, k in config.KINDS.items():
        monkeypatch.setenv(k.template_env, f"tpl-{kind}")
    return fake


@pytest.fixture
def teacher(admin, browser, resend):
    send_payment(browser, name="Farhana Akter")
    pid = admin("GET", "/studio/payments")["payments"][0]["id"]
    account = admin("POST", f"/studio/payments/{pid}/approve")
    t = browser()
    t("POST", "/staff/login", username="t@school.edu", password=account["password"])
    return t


def take(browser, *answers, email="a@b.co", code="ABCD12", run=True):
    s = browser()
    join(s, email=email, code=code)
    paper = s("POST", "/quiz/start")
    s("POST", "/quiz/submit", answers=answers_for(paper, *answers))
    if run:
        s("POST", "/emails/run")
    return s


def logs(app, **where):
    with app.app_context():
        return [{c.name: getattr(e, c.name) for c in EmailLog.__table__.columns}
                for e in EmailLog.query.filter_by(**where).order_by(EmailLog.id)]


@pytest.fixture
def later(monkeypatch):
    """Moves the email system's clock forward."""
    ahead = [timedelta()]
    monkeypatch.setattr(service, "utcnow", lambda: utcnow() + ahead[0])

    def move(**delta):
        ahead[0] += timedelta(**delta)
    return move


def event(app, kind, email_id, secret=SECRET, age=0, **data):
    payload = json.dumps({"type": kind, "data": {"email_id": email_id, **data}})
    stamp = str(int(time.time()) - age)
    digest = hmac.new(base64.b64decode(secret[6:]), f"msg_1.{stamp}.{payload}".encode(), hashlib.sha256).digest()
    return app.test_client().post("/api/webhooks/resend", data=payload, headers={
        "svix-id": "msg_1", "svix-timestamp": stamp, "svix-signature": "v1," + base64.b64encode(digest).decode()})


# --- Student results

def test_student_gets_their_result(app, admin, browser, resend):
    make_quiz(admin, questions=[mc(), mc("1+2?", 0), mc("x", 0)])
    take(browser, 1, 2)
    [mail] = resend.of("results")
    assert mail["to"] == ["a@b.co"] and "results@mail.quizflow.buzz" in mail["from"]
    v = mail["template"]["variables"]
    assert set(v) == set(setup.VARIABLES["results"]) and all(v.values())
    assert (v["STUDENT_NAME"], v["QUIZ_TITLE"], v["OBTAINED_MARKS"], v["TOTAL_MARKS"], v["PERCENTAGE"]) == (
        "Asha", "Maths", "1", "3", "33.33")
    assert (v["CORRECT_ANSWERS"], v["INCORRECT_ANSWERS"], v["UNANSWERED_QUESTIONS"]) == ("1", "1", "1")
    assert v["RESULT_STATUS"].startswith("Not passed") and "Bangladesh" in v["SUBMISSION_DATE"]
    # The link works in another browser, and only as it was sent.
    address, token = v["RESULTS_URL"].split("#")
    assert address == "https://www.quizflow.buzz/result" and app.test_client().get("/result").status_code == 200
    result = browser()("POST", "/result", token=token)["result"]
    assert (result["score"], result["student"]) == (1, "Asha")
    for bad in (token[:-1] + ("A" if token[-1] != "A" else "B"), "1", token.split(".")[0]):
        browser()("POST", "/result", token=bad, expect=404)
    browser()("POST", "/payments/status", token=token, expect=404)
    with app.app_context():
        Submission.query.update({"submitted_at": utcnow() - timedelta(days=91)})
        db.session.commit()
    browser()("POST", "/result", token=token, expect=410)


def test_written_answers_are_reported_as_waiting(admin, browser, resend):
    make_quiz(admin, questions=[mc(), WRITTEN])
    take(browser, 1, "উত্তর")
    v = resend.of("results")[0]["template"]["variables"]
    assert (v["AWAITING_MARKING"], v["INCORRECT_ANSWERS"]) == ("1", "0") and "may go up" in v["RESULT_STATUS"]


def test_submitting_again_sends_nothing_more(app, admin, browser, resend):
    make_quiz(admin)
    s = take(browser, 1, 0)
    for _ in range(3):
        s("POST", "/quiz/submit", answers={})
        s("GET", "/quiz")
        s("POST", "/emails/run")
    assert len(resend.of("results")) == 1 and resend.calls == 1
    with app.app_context():
        assert service.enqueue("results", 1, "a@b.co") is False  # the table itself refuses a second row
        db.session.commit()
    assert len(logs(app)) == 1


# --- Teacher reports

def test_only_the_quiz_owner_gets_the_report(app, admin, browser, teacher, resend):
    with app.app_context():  # another teacher, who must never hear about this quiz
        db.session.add(Teacher(email="other@school.edu", password_hash="x", plan="Basic", quiz_limit=1, expires_at=utcnow()))
        db.session.commit()
    make_quiz(teacher)
    take(browser, 1, 2, email="first@x.co")
    take(browser, 1, 0, email="second@x.co")
    first, second = resend.of("reports")
    assert first["to"] == second["to"] == ["t@school.edu"] and "reports@mail.quizflow.buzz" in first["from"]
    v = second["template"]["variables"]
    assert set(v) == set(setup.VARIABLES["reports"]) and all(v.values())
    assert (v["TEACHER_NAME"], v["STUDENT_NAME"], v["STUDENT_EMAIL"]) == ("Farhana Akter", "Asha", "second@x.co")
    assert (v["OBTAINED_MARKS"], v["PERCENTAGE"], v["CLASS_AVERAGE"], v["CLASS_SUBMISSIONS"]) == ("2", "100", "75", "2")
    assert first["template"]["variables"]["QUESTION_BREAKDOWN"] == "1\u00a0✓ · 2\u00a0✗"
    rid = re.fullmatch(r"https://www\.quizflow\.buzz/admin#result/(\d+)", v["REPORT_URL"])[1]
    assert teacher("GET", f"/studio/results/{rid}")["result"]["email"] == "second@x.co"
    browser()("GET", f"/studio/results/{rid}", expect=401)
    assert "other@school.edu" not in str(resend.sent)


@pytest.mark.parametrize("change", ["blocked", "moved", "deleted"])
def test_report_is_dropped_if_the_teacher_may_no_longer_see_it(app, admin, browser, teacher, resend, change):
    quiz = make_quiz(teacher)
    take(browser, 1, 0, run=False)
    if change == "deleted":
        teacher("DELETE", f"/studio/quizzes/{quiz['id']}")
    with app.app_context():
        if change == "blocked":
            Teacher.query.update({"is_active": False})
        if change == "moved":
            Quiz.query.update({"owner_id": None})
        db.session.commit()
    browser()("POST", "/emails/run")
    assert resend.of("reports") == [] and len(resend.of("results")) == 1
    [row] = logs(app, email_type="reports")
    assert row["status"] == "failed" and "may no longer see it" in row["error_message"]


def test_admin_quizzes_report_to_the_admin_address(admin, browser, resend, monkeypatch):
    make_quiz(admin)
    take(browser, 1, 0)
    assert resend.of("reports") == []
    monkeypatch.setenv("ADMIN_EMAIL_RECIPIENT", "Owner@x.co")
    take(browser, 1, 0, email="b@b.co")
    assert resend.of("reports")[0]["to"] == ["owner@x.co"]


# --- Payments

def test_payment_is_confirmed_once_and_only_after_approval(app, admin, browser, resend):
    send_payment(browser, name="Farhana", plan="Standard")
    browser()("POST", "/emails/run")
    assert resend.sent == []  # filling in the form proves nothing
    pid = admin("GET", "/studio/payments")["payments"][0]["id"]
    approved = admin("POST", f"/studio/payments/{pid}/approve")
    assert approved["emailed"] is True
    admin("POST", f"/studio/payments/{pid}/approve", expect=409)
    browser()("POST", "/emails/run")
    [mail] = resend.of("accounts")
    assert mail["to"] == ["t@school.edu"] and "accounts@mail.quizflow.buzz" in mail["from"]
    v = mail["template"]["variables"]
    assert set(v) == set(setup.VARIABLES["accounts"]) and all(v.values())
    assert (v["TEACHER_NAME"], v["PAYMENT_AMOUNT"], v["TRANSACTION_ID"], v["PAYMENT_METHOD"], v["SUBSCRIPTION_NAME"],
            v["QUIZ_LIMIT"]) == ("Farhana", "1,000 BDT", "TRX12345", "bKash", "Standard plan", "15")
    # The temporary password signs them in, and they may keep it.
    assert v["SIGN_IN_PASSWORD"] == approved["password"] and v["DASHBOARD_URL"].endswith("/admin")
    me = browser()("POST", "/staff/login", username="t@school.edu", password=v["SIGN_IN_PASSWORD"])["me"]
    assert me["firstPassword"] and not me["mustChangePassword"]
    assert approved["password"] not in str(logs(app))
    pay(browser, admin, trx="RENEW123")
    renewal = resend.of("accounts")[1]["template"]["variables"]
    assert renewal["SIGN_IN_PASSWORD"] == "The one you already use" and "already have" in renewal["NEXT_STEP"]
    assert approved["password"] not in str(renewal)


def test_a_late_confirmation_does_not_show_a_replaced_password(app, admin, browser, resend, later):
    resend.answers = [(500, "application_error")]
    _, account, _ = pay(browser, admin)
    t = browser()
    t("POST", "/staff/login", username="t@school.edu", password=account["password"])
    t("POST", "/staff/password", current=account["password"], new="a-new-password")
    later(minutes=2)
    t("POST", "/emails/run")
    [mail] = resend.of("accounts")
    assert mail["template"]["variables"]["SIGN_IN_PASSWORD"] == "The one you already use"


def test_rejected_payment_sends_no_confirmation(app, admin, browser, resend):
    send_payment(browser)
    pid = admin("GET", "/studio/payments")["payments"][0]["id"]
    admin("POST", f"/studio/payments/{pid}/reject")
    browser()("POST", "/emails/run")
    assert resend.sent == [] and logs(app) == []
    send_payment(browser)  # sent again and approved this time
    admin("POST", f"/studio/payments/{pid}/approve")
    assert len(resend.of("accounts")) == 1


def test_wallet_sms_approval_confirms_once(admin, browser, resend):
    send = phone(browser, admin)
    send_payment(browser)
    assert send()["approved"] is True and send()["approved"] is False
    assert len(resend.of("accounts")) == 1


# --- Reliability

@pytest.mark.parametrize("answer", ["timeout", (500, "application_error"), (422, "validation_error"), (401, "validation_error")])
def test_email_trouble_never_touches_results_or_payments(app, admin, browser, resend, answer):
    resend.answers = [answer] * 20
    pid, account, token = pay(browser, admin)
    assert account["emailed"] is False
    assert browser()("POST", "/payments/status", token=token)["status"] == "approved"
    make_quiz(admin)
    take(browser, 1, 0)
    assert admin("GET", "/studio/results")["results"][0]["score"] == 2


def test_queue_failure_does_not_undo_the_submission(app, admin, browser, resend):
    make_quiz(admin)
    with app.app_context():
        EmailLog.__table__.drop(db.engine)
    s = take(browser, 1, 0, run=False)
    assert s("GET", "/quiz")["result"]["score"] == 2


def test_lost_answer_is_retried_without_a_second_email(app, admin, browser, resend, later):
    make_quiz(admin)
    resend.answers = ["timeout"]
    s = take(browser, 1, 0)
    [row] = logs(app)
    assert row["status"] == "pending" and row["maybe_sent_at"] and "HttpClientError" in row["error_message"]
    s("POST", "/emails/run")
    assert resend.calls == 1  # not due yet
    later(minutes=2)
    s("POST", "/emails/run")
    [row] = logs(app)
    assert (row["status"], row["resend_email_id"], resend.calls, len(resend.sent)) == ("accepted", "re-1", 2, 1)


def test_unknown_outcome_is_not_repeated_after_the_key_expires(app, admin, browser, resend, later):
    make_quiz(admin)
    resend.answers = ["timeout"]
    s = take(browser, 1, 0)
    later(hours=24)
    s("POST", "/emails/run")
    [row] = logs(app)
    assert row["status"] == "failed" and "may have been sent" in row["error_message"] and resend.calls == 1


def test_result_marked_between_tries_still_sends_once(app, admin, browser, resend, later):
    make_quiz(admin, questions=[mc(), WRITTEN])
    resend.answers = ["timeout"]
    s = take(browser, 1, "answer")
    rid = admin("GET", "/studio/results")["results"][0]["id"]
    admin("POST", f"/studio/results/{rid}/mark", index=1, correct=True)
    later(minutes=2)
    s("POST", "/emails/run")
    assert len(resend.sent) == 1 and logs(app)[0]["status"] == "accepted"


def test_retries_stop_and_the_admin_can_send_again(app, admin, browser, resend, later):
    make_quiz(admin)
    resend.answers = [(500, "application_error")] * 6
    s = take(browser, 1, 0)
    for _ in range(8):
        later(hours=7)
        with app.app_context():  # keep the unknown-outcome limit out of this test
            db.session.execute(update(EmailLog).values(maybe_sent_at=None))
            db.session.commit()
        s("POST", "/emails/run")
    [row] = logs(app)
    assert (row["status"], resend.calls) == ("failed", 6)
    listed = admin("GET", "/studio/emails")["emails"][0]
    assert listed["status"] == "failed" and "@" not in listed["error"]
    assert admin("POST", f"/studio/emails/{row['id']}/retry")["status"] == "accepted"
    admin("POST", f"/studio/emails/{row['id']}/retry", expect=409)
    assert len(resend.sent) == 1


def test_daily_limit_holds_everything_until_tomorrow(app, admin, browser, resend, later):
    make_quiz(admin)
    for n in range(3):
        take(browser, 1, 0, email=f"s{n}@x.co", run=False)
    resend.answers = [(429, "daily_quota_exceeded")]
    b = browser()
    assert b("POST", "/emails/run")["more"] is False
    rows = logs(app)
    midnight = utcnow().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    assert resend.calls == 1 and all(r["next_attempt_at"] > midnight and r["attempts"] == 0 for r in rows)
    later(days=1, minutes=10)
    b("POST", "/emails/run")
    assert len(resend.sent) == 3


def test_rate_limit_asks_the_page_to_come_back(app, admin, browser, resend, later):
    make_quiz(admin)
    resend.answers = [(429, "rate_limit_exceeded")]
    s = take(browser, 1, 0, run=False)
    assert s("POST", "/emails/run")["more"] is True
    later(seconds=4)
    assert s("POST", "/emails/run")["more"] is False and len(resend.sent) == 1


def test_only_one_sender_runs_at_a_time(app, admin, browser, resend):
    make_quiz(admin)
    s = take(browser, 1, 0, run=False)
    with app.app_context():
        lease = service._take_lease()
        assert lease and service._take_lease() is None
        assert service.run() is True and resend.calls == 0
        db.session.execute(update(service.Setting).where(service.Setting.key == "email_lease").values(value=""))
        db.session.commit()
    s("POST", "/emails/run")
    assert resend.calls == 1


# --- Delivery reports

def test_webhook_tracks_delivery(app, admin, browser, resend):
    make_quiz(admin)
    take(browser, 1, 0)
    status = lambda: logs(app)[0]["status"]
    assert status() == "accepted"  # Resend took it; that is not delivery
    assert event(app, "email.sent", "re-1").status_code == 200 and status() == "sent"
    event(app, "email.delivery_delayed", "re-1")
    assert "delayed" in logs(app)[0]["error_message"]
    event(app, "email.delivered", "re-1")
    event(app, "email.sent", "re-1")  # late and out of order
    assert status() == "delivered" and logs(app)[0]["error_message"] is None
    event(app, "email.bounced", "re-1", bounce={"message": "No mailbox a@b.co"})
    assert status() == "bounced" and logs(app)[0]["error_message"] == "No mailbox [address]"
    assert event(app, "email.delivered", "someone-elses").get_json()["recorded"] is False


def test_webhook_needs_a_fresh_signature(app, admin, browser, resend, monkeypatch):
    make_quiz(admin)
    take(browser, 1, 0)
    wrong = "whsec_" + base64.b64encode(b"guess").decode()
    assert event(app, "email.delivered", "re-1", secret=wrong).status_code == 401
    assert event(app, "email.delivered", "re-1", age=3600).status_code == 401
    assert app.test_client().post("/api/webhooks/resend", json={"type": "email.delivered"}).status_code == 401
    monkeypatch.setenv("RESEND_WEBHOOK_SECRET", "")
    assert event(app, "email.delivered", "re-1").status_code == 401
    assert logs(app)[0]["status"] == "accepted"


def test_webhook_settles_an_email_whose_answer_was_lost(app, admin, browser, resend, later):
    make_quiz(admin)
    resend.answers = ["timeout"]
    s = take(browser, 1, 0)
    tags = {t["name"]: t["value"] for t in resend.sent[0]["tags"]}
    event(app, "email.delivered", "re-1", tags=tags, to=["stranger@x.co"])
    assert logs(app)[0]["status"] == "pending"
    event(app, "email.delivered", "re-1", tags=tags, to=["a@b.co"])
    later(minutes=2)
    s("POST", "/emails/run")
    [row] = logs(app)
    assert (row["status"], row["resend_email_id"], resend.calls) == ("delivered", "re-1", 1)


# --- Switches, access and content

def test_nothing_is_queued_until_it_is_set_up(app, admin, browser, resend, monkeypatch):
    make_quiz(admin)
    monkeypatch.setenv("SEND_STUDENT_EMAILS", "false")
    take(browser, 1, 0)
    monkeypatch.setenv("SEND_STUDENT_EMAILS", "true")
    monkeypatch.setenv("RESEND_RESULTS_TEMPLATE_ID", "")
    take(browser, 1, 0, email="b@b.co")
    assert logs(app) == [] and resend.calls == 0


def test_email_pages_are_private(app, browser, teacher, monkeypatch):
    teacher("GET", "/studio/emails", expect=403)
    teacher("POST", "/studio/emails/1/retry", expect=403)
    c = app.test_client()
    assert c.get("/api/emails/cron", headers={"Authorization": "Bearer "}).status_code == 401
    monkeypatch.setenv("CRON_SECRET", "s" * 20)
    assert c.get("/api/emails/cron").status_code == 401
    assert c.get("/api/emails/cron", headers={"Authorization": "Bearer " + "s" * 20}).status_code == 200


def test_teacher_can_change_their_name(teacher):
    assert teacher("GET", "/staff/me")["me"]["displayName"] == "Farhana Akter"
    assert teacher("POST", "/staff/name", name=" F. Akter ")["me"]["displayName"] == "F. Akter"


def test_typed_text_cannot_change_the_email():
    assert text.clean('<img src=x onerror="a()">\n{{{RESULTS_URL}}}', "-") == '‹img src=x onerror="a()"› { {{RESULTS_URL} }}'
    assert "http" not in text.clean_name("Win at http://evil.com/x www.bad.co", "-")
    assert text.clean_name("Md.Rahman", "-") == "Md. Rahman" and text.clean_name("  ", "there") == "there"
    assert text.clean("আশা", "-") == "আশা" and len(text.clean("x" * 500, "-")) == 200


@pytest.mark.parametrize("kind", config.KINDS)
def test_templates_and_code_agree_on_variables(kind):
    html = setup.source(kind) + config.KINDS[kind].subject
    used = set(re.findall(r"\{\{\{(\w+)\}\}\}", html))
    assert used == set(setup.VARIABLES[kind]) and len(used) <= 50
    assert "{" not in re.sub(r"<style>.*?</style>", "", setup.fill(html, setup.samples(kind)), flags=re.S)
    assert "localhost" not in html and "/static/email/quizflow-logo.png" in html
