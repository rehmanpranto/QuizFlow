"""The selfie students take before a quiz."""
import base64
from datetime import timedelta

import pytest

from quizflow.models import Selfie, db, utcnow
from tests.test_app import answers_for, join, make_quiz, pay

JPEG = b"\xff\xd8\xff\xe0" + b"picture" * 50
PHOTO = "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()


def test_quiz_waits_for_the_selfie(admin, browser):
    make_quiz(admin, askPhoto=True)
    s = browser()
    join(s)
    assert s("GET", "/quiz")["needsPhoto"] is True
    s("POST", "/quiz/start", expect=409)
    s("POST", "/quiz/selfie", image=PHOTO)
    assert s("GET", "/quiz")["needsPhoto"] is False
    paper = s("POST", "/quiz/start")
    s("POST", "/quiz/submit", answers=answers_for(paper, 1, 0))
    [row] = admin("GET", "/studio/results")["results"]
    [photo] = admin("GET", f"/studio/results/{row['id']}")["result"]["photos"]
    assert row["photos"] == [photo]
    r = admin.client.get(f"/api/studio/results/{row['id']}/photos/{photo['id']}")
    assert (r.data, r.mimetype, r.headers["Cache-Control"]) == (JPEG, "image/jpeg", "no-store")
    s("POST", "/quiz/selfie", image=PHOTO, expect=409)


def test_a_second_browser_needs_its_own_selfie(admin, browser):
    make_quiz(admin, askPhoto=True)
    real, other = browser(), browser()
    join(real)
    real("POST", "/quiz/selfie", image=PHOTO)
    paper = real("POST", "/quiz/start")
    join(other)
    seen = other("GET", "/quiz")
    assert seen["state"] == "photo" and "questions" not in seen
    for method, path in (("POST", "/quiz/start"), ("PUT", "/quiz/answers"), ("POST", "/quiz/submit")):
        other(method, path, answers={}, expect=409)
    other("POST", "/quiz/selfie", image=None)  # no camera: allowed, and visible to the teacher
    assert other("GET", "/quiz")["state"] == "running"
    real("POST", "/quiz/submit", answers=answers_for(paper, 1, 0))
    photos = admin("GET", "/studio/results")["results"][0]["photos"]
    assert len(photos) == 2 and photos[0]["id"] and photos[1]["id"] is None


def test_the_same_browser_cannot_reuse_a_selfie_for_another_student(admin, browser):
    make_quiz(admin, askPhoto=True)
    s = browser()
    join(s)
    s("POST", "/quiz/selfie", image=PHOTO)
    join(s, email="friend@x.co")
    assert s("GET", "/quiz")["needsPhoto"] is True


def test_only_the_quiz_owner_sees_photos(admin, browser):
    _, account, _ = pay(browser, admin)
    teacher = browser()
    teacher("POST", "/staff/login", username="t@school.edu", password=account["password"])
    make_quiz(admin, askPhoto=True)
    s = browser()
    join(s)
    s("POST", "/quiz/selfie", image=PHOTO)
    s("POST", "/quiz/start")
    s("POST", "/quiz/submit", answers={})
    [row] = admin("GET", "/studio/results")["results"]
    path = f"/studio/results/{row['id']}/photos/{row['photos'][0]['id']}"
    for b, code in ((teacher, 404), (s, 401), (browser(), 401)):
        b("GET", path, expect=code)


@pytest.mark.parametrize("bad", ["", "x", 5, "data:image/png;base64,AAAA", "data:image/jpeg;base64,!!!",
                                 "data:image/jpeg;base64," + base64.b64encode(b"<script>").decode(),
                                 "data:image/jpeg;base64," + "A" * 500_000])
def test_bad_photos_are_refused(admin, browser, bad):
    make_quiz(admin, askPhoto=True)
    s = browser()
    join(s)
    s("POST", "/quiz/selfie", image=bad, expect=400)
    assert s("GET", "/quiz")["needsPhoto"] is True


def test_photos_are_deleted(app, admin, browser, monkeypatch):
    quiz = make_quiz(admin, askPhoto=True)
    s = browser()
    join(s)
    s("POST", "/quiz/selfie", image=PHOTO)
    s("POST", "/quiz/start")
    s("POST", "/quiz/submit", answers={})
    [row] = admin("GET", "/studio/results")["results"]
    with app.app_context():
        Selfie.query.update({"created_at": utcnow() - timedelta(days=31)})
        db.session.commit()
    assert admin("GET", "/studio/results")["results"][0]["photos"] == []
    admin("GET", f"/studio/results/{row['id']}/photos/{row['photos'][0]['id']}", expect=404)
    monkeypatch.setenv("CRON_SECRET", "s" * 20)
    app.test_client().get("/api/emails/cron", headers={"Authorization": "Bearer " + "s" * 20})
    with app.app_context():
        assert Selfie.query.count() == 0
    late = browser()
    join(late, email="b@b.co")
    late("POST", "/quiz/selfie", image=PHOTO)
    admin("DELETE", f"/studio/quizzes/{quiz['id']}")
    with app.app_context():
        assert Selfie.query.count() == 0


def test_quizzes_do_not_ask_unless_told_to(app, admin, browser):
    quiz = make_quiz(admin)
    assert quiz["askPhoto"] is False
    s = browser()
    join(s)
    assert s("GET", "/quiz")["needsPhoto"] is False
    s("POST", "/quiz/selfie", image=PHOTO, expect=409)
    c = app.test_client()
    assert "camera=(self)" in c.get("/quiz").headers["Permissions-Policy"]
    assert "camera=()" in c.get("/").headers["Permissions-Policy"]
