"""Questions from a PDF. The real Claude library runs; only the network is replaced."""
import io
import json
import time

import httpx
import pytest

from quizflow import pdf
from quizflow.models import PdfRead, Teacher, db

JPEG = b"\xff\xd8\xff\xe0 a page"
MCQ = {"type": "multiple_choice", "text": "পানির সংকেত কোনটি?", "options": ["CO₂", "H₂O", "O₂", "NaCl"], "answer": "B",
       "answer_from": "pages", "sample_answer": "", "note": ""}


def sse(text, stop="end_turn"):
    usage = {"input_tokens": 3000, "output_tokens": 400}
    events = [
        {"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant", "model": pdf.MODEL,
                                              "content": [], "stop_reason": None, "stop_sequence": None, "usage": usage}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": usage},
        {"type": "message_stop"}]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


@pytest.fixture
def claude(monkeypatch):
    """Call it with questions, or a status, to set the next answer. `.sent` holds what Claude was asked."""
    import anthropic

    class Fake:
        sent, reply = [], None

        def __call__(self, *questions, left_out=(), stop="end_turn", status=200, text=None):
            answer = text if text is not None else json.dumps({"questions": questions, "left_out": left_out})
            self.reply = (httpx.Response(200, text=sse(answer, stop), headers={"content-type": "text/event-stream"})
                          if status == 200 else
                          httpx.Response(status, json={"type": "error", "error": {"type": "x", "message": "secret detail"}}))

        def handle(self, request):
            self.sent.append((dict(request.headers), json.loads(request.content)))
            return self.reply

    fake = Fake()
    fake.sent = []
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(pdf, "_client", lambda: anthropic.Anthropic(
        api_key="test-key", max_retries=0, http_client=httpx.Client(transport=httpx.MockTransport(fake.handle))))
    return fake


@pytest.fixture
def send():
    def post(b, pages=1, expect=200, header=True, data=JPEG, **form):
        r = b.client.post("/api/studio/pdf", headers={"X-QuizFlow": "1"} if header else {},
                          data={"kind": "paper", **form, "pages": [(io.BytesIO(data), f"{n}.jpg") for n in range(pages)]})
        assert r.status_code == expect, (r.status_code, r.get_data(as_text=True))
        return r.get_json()
    return post


@pytest.fixture
def teacher(app, browser, admin):  # the admin signs in first, which creates the tables
    from werkzeug.security import generate_password_hash
    from datetime import timedelta
    from quizflow.models import utcnow

    def make(email="t@school.edu", limit=10, days=30):
        with app.app_context():
            db.session.add(Teacher(email=email, password_hash=generate_password_hash("a-password-1", method="pbkdf2:sha256:1000"),
                                   plan="Basic", quiz_limit=limit, must_change_password=False,
                                   expires_at=utcnow() + timedelta(days=days)))
            db.session.commit()
        b = browser()
        b("POST", "/staff/login", username=email, password="a-password-1")
        return b
    return make


def reads(app):
    with app.app_context():
        return PdfRead.query.count()


def test_reads_a_paper_and_the_quiz_saves(admin, claude, send, app):
    claude(MCQ, {**MCQ, "text": "Capital of Bangladesh?", "options": ["Khulna", "Dhaka"], "answer": "B", "answer_from": "suggested"},
           {**MCQ, "type": "written", "text": "Define demand.", "options": [], "answer": "none", "sample_answer": "Want and means."},
           left_out=["Question 4 needs its graph."])
    r = send(admin, pages=2)
    first, second, third = r["questions"]
    assert first == {"type": "multiple_choice", "text": MCQ["text"], "options": MCQ["options"], "correct": 1, "note": ""}
    assert second["options"] == ["Khulna", "Dhaka", "", ""] and second["correct"] == 1 and "suggestion" in second["note"]
    assert third["sampleAnswer"] == "Want and means." and third["note"] == ""
    assert r["leftOut"] == ["Question 4 needs its graph."] and r["pdf"]["left"] == pdf.ADMIN_READS - 1
    admin("POST", "/studio/quizzes", title="From a PDF", minutes=20, passMark=50, questions=r["questions"])
    headers, asked = claude.sent[0]
    assert asked["model"] == "claude-opus-5-6" and asked["fallbacks"] == "default" and "fallback" in headers["anthropic-beta"]
    kinds = [part["type"] for part in asked["messages"][0]["content"]]
    assert kinds == ["image", "image", "text"] and asked["output_config"]["format"]["schema"] == pdf.SCHEMA
    with app.app_context():
        row = PdfRead.query.one()
        assert (row.pages, row.questions, row.input_tokens, row.output_tokens) == (2, 3, 3000, 400)


def test_a_lesson_asks_for_the_number_wanted(admin, claude, send):
    claude(MCQ)
    send(admin, kind="lesson", count="12")
    assert "Write 12 multiple-choice questions" in claude.sent[0][1]["messages"][0]["content"][-1]["text"]
    for bad in ("0", "31", "many", ""):
        send(admin, kind="lesson", count=bad, expect=400)
    assert len(claude.sent) == 1


@pytest.mark.parametrize("change, options, correct, note", [
    ({"answer": "none"}, MCQ["options"], None, "Shade"),
    ({"options": ["Same", "Same", "Other"], "answer": "C"}, ["Same", "Other", "", ""], 1, ""),
    ({"options": ["", "x", "y"], "answer": "C"}, ["x", "y", "", ""], 1, ""),
    ({"options": ["only"], "answer": "A"}, ["only", "", "", ""], 0, "missing options"),
    ({"options": ["a", "b"], "answer": "D"}, ["a", "b", "", ""], None, "Shade"),
    ({"options": ["a", "b", "c", "d", "e"], "answer": "A"}, ["a", "b", "c", "d"], 0, ""),
])
def test_doubtful_answers_are_left_to_the_teacher(admin, claude, send, change, options, correct, note):
    claude({**MCQ, **change})
    q = send(admin)["questions"][0]
    assert (q["options"], q["correct"]) == (options, correct) and note in q["note"]


@pytest.mark.parametrize("answer, expect", [
    ({"status": 401}, 503), ({"status": 400}, 503), ({"status": 429}, 503), ({"status": 529}, 503),
    ({"stop": "max_tokens", "text": '{"questions": ['}, 422), ({"stop": "refusal", "text": ""}, 422),
    ({"stop": "schema_enforcement_failed", "text": ""}, 503), ({"text": "not json"}, 503), ({"text": '{"questions": 5}'}, 503)])
def test_a_failed_read_is_explained_and_not_counted(admin, claude, send, app, answer, expect):
    claude(**answer)
    message = send(admin, expect=expect)["message"]
    assert "secret" not in message and message.endswith(".")
    assert reads(app) == 0


class Slow(httpx.SyncByteStream):
    """An answer that arrives in pieces, with a silence or a lost connection in the middle."""
    def __init__(self, wait=0, breaks=False):
        self.wait, self.breaks = wait, breaks

    def __iter__(self):
        start, rest = sse(json.dumps({"questions": [MCQ], "left_out": []})).encode().split(b"event: content_block_delta")
        yield start
        time.sleep(self.wait)
        if self.breaks:
            raise httpx.ReadError("connection lost")
        yield b"event: content_block_delta" + rest


@pytest.mark.parametrize("stream, expect, says", [
    (Slow(wait=1.5), 504, "fewer pages"), (Slow(breaks=True), 503, "busy"), (Slow(wait=.1), 200, None)])
def test_silence_and_lost_connections(admin, claude, send, app, monkeypatch, stream, expect, says):
    monkeypatch.setattr(pdf, "SECONDS", .8)
    claude.reply = httpx.Response(200, stream=stream, headers={"content-type": "text/event-stream"})
    began = time.monotonic()
    answer = send(admin, expect=expect)
    assert says is None or says in answer["message"]
    assert reads(app) == (1 if expect == 200 else 0)
    assert time.monotonic() - began < 1.4  # it answers on time, not when Claude does


def test_plan_limits(teacher, claude, send, app):
    b, other = teacher(limit=1), teacher("other@school.edu", limit=1)
    claude(MCQ)
    assert b("GET", "/staff/me")["me"]["pdf"] == {"left": 3, "pages": 10}
    assert [send(b)["pdf"]["left"] for _ in range(3)] == [2, 1, 0]
    assert "3 PDFs" in send(b, expect=429)["message"]
    assert len(claude.sent) == 3 and reads(app) == 3
    send(other)  # one teacher's reads never use up another's


def test_the_whole_site_has_a_daily_limit(admin, claude, send, app, monkeypatch):
    monkeypatch.setattr(pdf, "SITE_READS_A_DAY", 1)
    claude(MCQ)
    send(admin)
    assert "today" in send(admin, expect=429)["message"]
    assert reads(app) == 1


def test_who_and_what_is_refused(browser, admin, teacher, claude, send, app):
    claude(MCQ)
    send(browser(), expect=401)
    send(admin, header=False, expect=403)
    send(teacher(days=-1), expect=403)
    send(admin, pages=0, expect=400)
    send(admin, pages=11, expect=400)
    send(admin, data=b"%PDF-1.7", expect=400)
    assert not claude.sent and reads(app) == 0


def test_off_without_a_key(admin, send):
    assert admin("GET", "/staff/me")["me"]["pdf"] is None
    send(admin, expect=503)
    for page in ("/pricing", "/privacy", "/"):
        text = admin.client.get(page).get_data(as_text=True)
        assert "Anthropic" not in text and "from a PDF" not in text and "PDF into questions" not in text


def test_pages_say_so_when_it_is_on(admin, claude):
    assert "up to 10 pages" in admin.client.get("/pricing").get_data(as_text=True)
    assert "Anthropic keeps them" in admin.client.get("/privacy").get_data(as_text=True)
    assert "wasm-unsafe-eval" in admin.client.get("/admin").headers["Content-Security-Policy"]
    assert "wasm" not in admin.client.get("/quiz").headers["Content-Security-Policy"]
