"""Negative marking, shuffling, leaving the page, and the class report."""
from datetime import timedelta

import pytest

from quizflow.models import Attempt, db, utcnow
from tests.test_app import WRITTEN, answers_for, join, make_quiz, mc, pay


def sit(browser, email, *values, seconds=None, app=None):
    s = browser()
    join(s, email=email)
    paper = s("POST", "/quiz/start")
    if seconds:
        with app.app_context():
            Attempt.query.filter_by(submitted_at=None).update({"started_at": utcnow() - timedelta(seconds=seconds)})
            db.session.commit()
    return s("POST", "/quiz/submit", answers=answers_for(paper, *values))["result"]


@pytest.mark.parametrize("penalty, score, percentage", [(0, 1, 33.33), (0.25, 0.75, 25), (0.5, 0.5, 16.67), (1, 0, 0)])
def test_wrong_answers_lose_marks_and_blanks_do_not(admin, browser, penalty, score, percentage):
    quiz = make_quiz(admin, penalty=penalty, questions=[mc(), mc("a"), mc("b")])
    assert quiz["penalty"] == penalty
    result = sit(browser, "a@b.co", 1, 0)
    assert (result["score"], result["percentage"]) == (score, percentage)
    assert admin("GET", "/studio/results")["results"][0]["score"] == score


def test_marks_can_go_below_zero_but_the_percentage_cannot(admin, browser):
    make_quiz(admin, penalty=1)
    result = sit(browser, "a@b.co", 0, 1)
    assert (result["score"], result["percentage"]) == (-2, 0)
    assert ",Maths,-2,2,0," in admin.client.get("/api/studio/results.csv").get_data(as_text=True)  # a number, not text


def test_marking_a_written_answer_keeps_what_was_lost(admin, browser):
    quiz = make_quiz(admin, penalty=0.5, questions=[mc(), WRITTEN])
    sit(browser, "a@b.co", 0, "উত্তর")
    admin("POST", f"/studio/quizzes/{quiz['id']}/open", open=False)
    admin("PUT", f"/studio/quizzes/{quiz['id']}", **{**quiz, "penalty": 0})  # a later change is not retroactive
    rid = admin("GET", "/studio/results")["results"][0]["id"]
    assert admin("POST", f"/studio/results/{rid}/mark", index=1, correct=True)["score"] == 0.5
    assert admin("POST", f"/studio/results/{rid}/mark", index=1, correct=False)["score"] == -0.5


@pytest.mark.parametrize("bad", [0.3, -1, 2, "0.25", [1], {"a": 1}])
def test_odd_penalties_are_refused(admin, bad):
    admin("POST", "/studio/quizzes", title="x", minutes=5, penalty=bad, questions=[mc()], expect=400)


def test_shuffled_papers_differ_but_are_marked_the_same(admin, browser):
    questions = [{"type": "multiple_choice", "text": f"Q{n}", "options": ["w", "x", "y", "z"], "correct": n % 4} for n in range(8)]
    make_quiz(admin, shuffle=True, questions=[*questions, WRITTEN])
    papers = []
    for n in range(3):
        s = browser()
        join(s, email=f"s{n}@x.co")
        paper = s("POST", "/quiz/start")
        assert s("GET", "/quiz")["questions"] == paper["questions"]  # a reload keeps the order
        assert all(sorted(q["order"]) == [0, 1, 2, 3] for q in paper["questions"] if q["type"] == "multiple_choice")
        papers.append([(q["text"], q["order"]) for q in paper["questions"]])
        answers = {str(q["id"]): int(q["text"][1]) % 4 for q in paper["questions"] if q["type"] == "multiple_choice"}
        result = s("POST", "/quiz/submit", answers=answers)["result"]
        assert result["score"] == 8 and [d["question"] for d in result["details"]][:3] == ["Q0", "Q1", "Q2"]
    assert papers[0] != papers[1] != papers[2]


def test_unshuffled_papers_keep_the_teachers_order(admin, browser):
    make_quiz(admin)
    s = browser()
    join(s)
    assert [(q["text"], q["order"]) for q in s("POST", "/quiz/start")["questions"]] == [("2+2?", None), ("1+2?", None)]


def test_leaving_the_page_is_counted(app, admin, browser):
    make_quiz(admin)
    s = browser()
    s("POST", "/quiz/away", seconds=5, expect=401)
    join(s)
    s("POST", "/quiz/away", seconds=5)  # before the start: nothing to count
    s("POST", "/quiz/start")
    with app.app_context():
        Attempt.query.update({"started_at": utcnow() - timedelta(seconds=60)})
        db.session.commit()
    for bad in (0, -5, "5", 1.5, None):
        s("POST", "/quiz/away", seconds=bad, expect=400)
    s("POST", "/quiz/away", seconds=20)
    s("POST", "/quiz/away", seconds=9999)  # never more than the time since the start
    s("POST", "/quiz/submit", answers={})
    s("POST", "/quiz/away", seconds=30)  # after submitting: ignored
    [row] = admin("GET", "/studio/results")["results"]
    assert row["away"]["times"] == 2 and 80 <= row["away"]["seconds"] <= 85
    assert admin("GET", f"/studio/results/{row['id']}")["result"]["away"] == row["away"]


def test_class_report(app, admin, browser):
    quiz = make_quiz(admin, penalty=0.5)
    path = f"/studio/quizzes/{quiz['id']}/report"
    assert admin("GET", path)["count"] == 0
    sit(browser, "slow@x.co", 1, 0, seconds=300, app=app)
    sit(browser, "fast@x.co", 1, 0, seconds=100, app=app)
    sit(browser, "tied@x.co", 1, 0, seconds=100, app=app)
    sit(browser, "last@x.co", 1, 2, seconds=50, app=app)
    r = admin("GET", path)
    assert [(s["place"], s["email"], s["score"]) for s in r["students"]] == [
        (1, "fast@x.co", 2), (1, "tied@x.co", 2), (3, "slow@x.co", 2), (4, "last@x.co", 0.5)]
    assert (r["count"], r["passed"], r["average"]) == (4, 3, 81.2)
    assert [(q["right"], q["wrong"], q["blank"]) for q in r["questions"]] == [(4, 0, 0), (3, 1, 0)]


def test_only_the_owner_gets_the_report(admin, browser):
    quiz = make_quiz(admin)
    _, account, _ = pay(browser, admin)
    teacher = browser()
    teacher("POST", "/staff/login", username="t@school.edu", password=account["password"])
    teacher("GET", f"/studio/quizzes/{quiz['id']}/report", expect=404)


def test_privacy_page_and_contact(app, monkeypatch):
    c = app.test_client()
    assert "mailto:" not in c.get("/privacy").get_data(as_text=True)
    monkeypatch.setenv("SUPPORT_EMAIL", "help@school.edu")
    assert "mailto:help@school.edu" in c.get("/privacy").get_data(as_text=True)
