"""The free trial: one quiz, one inbox, a limited class."""
from datetime import timedelta

import pytest

from quizflow import billing
from quizflow.emails import __main__ as setup
from quizflow.models import Teacher, Trial, db, utcnow
from tests.test_app import join, make_quiz, mc, send_payment
from tests.test_emails import logs, resend  # noqa: F401


def ask(browser, email="new@school.edu", **kw):
    b = browser()
    answer = b("POST", "/trial", **{"email": email, "name": "Farhana", **kw})
    b("POST", "/emails/run")
    return answer


def sign_in(browser, resend, email="new@school.edu"):
    v = resend.of("trials")[-1]["template"]["variables"]
    t = browser()
    t("POST", "/staff/login", username=email, password=v["SIGN_IN_PASSWORD"])
    return t


def test_trial_from_email_to_results(browser, resend):
    assert ask(browser) == {"success": True}  # no password, no link
    [mail] = resend.of("trials")
    assert mail["to"] == ["new@school.edu"] and "accounts@" in mail["from"]
    assert set(mail["template"]["variables"]) == set(setup.VARIABLES["trials"])
    t = sign_in(browser, resend)
    plan = t("GET", "/staff/me")["me"]["plan"]
    assert (plan["name"], plan["limit"], plan["students"], plan["expired"]) == ("Free trial", 1, 30, False)
    assert (plan["used"], plan["joined"]) == (0, 0)
    make_quiz(t, askPhoto=True, shuffle=True, penalty=0.25)
    assert t("GET", "/staff/me")["me"]["plan"]["used"] == 1
    t("POST", "/studio/quizzes", title="Second", minutes=5, questions=[mc()], expect=403)


def test_one_trial_for_each_inbox_and_the_answer_never_tells(app, browser, resend):
    first = ask(browser, "Rafi.Ahmed@gmail.com")
    for same in ("rafi.ahmed@gmail.com", "rafiahmed+2@gmail.com", "r.afiahmed@googlemail.com"):
        assert ask(browser, same) == first
    ask(browser, "rafi.ahmed@school.edu")  # dots matter everywhere else
    assert [m["to"][0] for m in resend.of("trials")] == ["rafi.ahmed@gmail.com", "rafi.ahmed@school.edu"]
    with app.app_context():
        assert Teacher.query.count() == Trial.query.count() == 2


def test_a_paying_teacher_is_left_alone(app, admin, browser, resend):
    send_payment(browser)
    admin("POST", f"/studio/payments/{admin('GET', '/studio/payments')['payments'][0]['id']}/approve")
    ask(browser, "t@school.edu")
    assert not resend.of("trials")
    with app.app_context():
        assert Teacher.query.one().student_limit is None


def test_full_class_is_turned_away_but_nobody_who_started(app, browser, resend):
    ask(browser)
    with app.app_context():
        Teacher.query.update({"student_limit": 2})
        db.session.commit()
    t = sign_in(browser, resend)
    make_quiz(t)
    joined = lambda: t("GET", "/staff/me")["me"]["plan"]["joined"]
    students = [browser() for _ in range(3)]
    for n, s in enumerate(students):
        join(s, email=f"s{n}@x.co")
    assert joined() == 0  # a place is taken by starting, not by opening the page
    students[0]("POST", "/quiz/start")
    assert joined() == 1
    students[1]("POST", "/quiz/start")
    assert joined() == 2
    assert "free trial" in students[2]("POST", "/quiz/start", expect=409)["message"]
    join(browser(), email="late@x.co", expect=409)
    join(browser(), email="s0@x.co")  # rejoining from another browser
    students[0]("POST", "/quiz/start")
    students[1]("POST", "/quiz/submit", answers={})
    assert joined() == 2


def test_paying_lifts_the_limits_and_starts_a_full_plan(app, admin, browser, resend):
    ask(browser, "t@school.edu")
    t = sign_in(browser, resend, "t@school.edu")
    make_quiz(t)
    token = send_payment(browser)
    account = admin("POST", f"/studio/payments/{admin('GET', '/studio/payments')['payments'][0]['id']}/approve")
    assert account["password"] is None  # whoever paid cannot read the password of an account that exists
    assert "password" not in browser()("POST", "/payments/status", token=token)
    plan = t("GET", "/staff/me")["me"]["plan"]
    assert plan["students"] is None and plan["joined"] is None and plan["used"] == 0 and plan["name"] != "Free trial"
    with app.app_context():
        left = Teacher.query.one().expires_at - utcnow()
        assert timedelta(days=29) < left <= timedelta(days=30)  # free days are not added
    ask(browser, "t@school.edu")
    assert len(resend.of("trials")) == 1


def test_expired_trial_cannot_open_a_quiz(app, browser, resend):
    ask(browser)
    t = sign_in(browser, resend)
    quiz = make_quiz(t, open_it=False)
    with app.app_context():
        Teacher.query.update({"expires_at": utcnow() - timedelta(days=1)})
        db.session.commit()
    t("POST", f"/studio/quizzes/{quiz['id']}/open", open=True, expect=403)
    assert t("GET", "/studio/quizzes")["quizzes"]


def test_the_password_is_not_sent_after_it_was_changed(app, browser, resend):
    resend.answers = [(500, "application_error")]
    ask(browser)
    with app.app_context():
        Teacher.query.update({"must_change_password": False, "session_version": 2})
        db.session.commit()
        from quizflow.emails import trials
        assert trials.build(Trial.query.one().id, "new@school.edu") is None


def test_limits(browser, resend, monkeypatch):
    monkeypatch.setattr(billing, "TRIALS_PER_DAY", 2)
    ask(browser, "a@x.co")
    ask(browser, "b@x.co")
    browser()("POST", "/trial", email="c@x.co", name="C", expect=429)
    for bad in ({"email": "nope", "name": "x"}, {"email": "d@x.co", "name": " "}, {}):
        browser()("POST", "/trial", **bad, expect=400)


def test_one_address_cannot_ask_all_day(browser, resend):
    for n in range(8):
        ask(browser, f"s{n}@x.co")
    browser()("POST", "/trial", email="s9@x.co", name="x", expect=429)


@pytest.mark.parametrize("name, value", [("RESEND_API_KEY", ""), ("FREE_TRIAL", "false")])
def test_closed_without_email_or_when_switched_off(app, browser, resend, monkeypatch, name, value):
    c = app.test_client()
    assert c.get("/try").status_code == 200 and "/try" in c.get("/").get_data(as_text=True)
    monkeypatch.setenv(name, value)
    browser()("POST", "/trial", email="a@x.co", name="A", expect=403)
    assert c.get("/try").status_code == 302
    assert not any('"/try"' in c.get(page).get_data(as_text=True) for page in ("/", "/pricing"))
