"""Student API: join with a code, sit the quiz, see the result."""
import base64
import binascii
import random
import uuid
from datetime import timedelta

from flask import Blueprint, session
from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError

from . import mailer
from .core import (ApiError, apply_totals, body, check_rate, client_key, email_field, grade, int_field, iso, ok,
                   read_link, record_rate, text_field)
from .emails import config as email_config, reports, service as emails
from .models import PHOTO_LIFE, Attempt, Quiz, Selfie, Submission, Teacher, User, db, utcnow

bp = Blueprint("student", __name__, url_prefix="/api")

GRACE = timedelta(seconds=20)  # allows for a slow connection at time-up
MAX_WRITTEN = 10000
MAX_PHOTO = 300_000  # bytes; the page sends about 30,000
MAX_PHOTOS = 20  # for one student and quiz
LINK_DAYS = timedelta(days=90)  # how long the link in a result email works


def _find_user(email):
    return User.query.filter(func.lower(User.email) == email).first()


def _submission_for(user_id, quiz_id):
    return Submission.query.filter_by(user_id=user_id, quiz_id=quiz_id).first()


def _quiz_summary(quiz):
    return {"title": quiz.title, "description": quiz.description or "", "minutes": quiz.minutes,
            "questionCount": len(quiz.questions), "passMark": quiz.pass_percent,
            "penalty": quiz.wrong_penalty or 0}


@bp.post("/join")
def join():
    data = body()
    code = text_field(data, "code", "Access code", 20).upper()
    name = text_field(data, "name", "Full name", 100)
    email = email_field(data)

    # Only wrong codes count: a whole class may share one school IP address.
    key = client_key("code")
    check_rate(key, 40, 10)
    quiz = Quiz.query.filter(func.upper(Quiz.quiz_access_code) == code).first()
    if not quiz or not quiz.is_active or not quiz.questions:
        record_rate(key)
        raise ApiError("No open quiz uses that code. Check it with your teacher.", 404)

    user = _find_user(email)
    if not user:
        user = User(name=name, email=email, password="")
        db.session.add(user)
        try:
            db.session.commit()
        except IntegrityError:  # two tabs joined at once
            db.session.rollback()
            user = _find_user(email)

    attempt = Attempt.query.filter_by(user_id=user.id, quiz_id=quiz.id).first()
    if attempt and not attempt.submitted_at and utcnow() > attempt.deadline + GRACE:
        _finish(attempt)
    if _submission_for(user.id, quiz.id):
        if session.get("student_id") == user.id and session.get("quiz_id") == quiz.id:
            return ok(next="result")
        # Knowing a classmate's email must not reveal their result.
        raise ApiError("This email address has already taken this quiz.", 409)

    if not attempt:
        _require_room(quiz)
    session.pop("student_id", None)
    session.update(student_id=user.id, quiz_id=quiz.id, student_name=name)
    return ok(next="quiz", quiz=_quiz_summary(quiz))


def _current():
    user = db.session.get(User, session["student_id"]) if session.get("student_id") else None
    quiz = db.session.get(Quiz, session["quiz_id"]) if session.get("quiz_id") else None
    if not user or not quiz:
        raise ApiError("Enter your access code to open a quiz.", 401)
    return user, quiz, Attempt.query.filter_by(user_id=user.id, quiz_id=quiz.id).first()


def _require_room(quiz):
    """A free trial has a limit on students. Those who have already started are never turned away."""
    owner = db.session.get(Teacher, quiz.owner_id) if quiz.owner_id else None
    if owner and owner.student_limit and Attempt.query.filter_by(quiz_id=quiz.id).count() >= owner.student_limit:
        raise ApiError(f"This quiz is full. It is on a free trial, which allows {owner.student_limit} students. "
                       "Tell your teacher.", 409)


def _needs_photo(user, quiz):
    """Asked in every browser, so a second person who opens the same attempt is photographed too."""
    return quiz.ask_photo is True and session.get("photo") != [user.id, quiz.id]


def _require_photo(user, quiz):
    if _needs_photo(user, quiz):
        raise ApiError("Take your photo before you go on.", 409)


def forget_old_photos():
    Selfie.query.filter(Selfie.created_at < utcnow() - PHOTO_LIFE).delete()


@bp.post("/quiz/selfie")
def selfie():
    user, quiz, attempt = _current()
    if not quiz.ask_photo or _submission_for(user.id, quiz.id) or not (attempt or quiz.is_active):
        raise ApiError("This quiz is not asking for a photo.", 409)
    if Selfie.query.filter_by(user_id=user.id, quiz_id=quiz.id).count() >= MAX_PHOTOS:
        raise ApiError("Too many photos were taken for this quiz. Tell your teacher.", 429)
    given, image = body().get("image"), None
    if given is not None:  # null means that the student has no camera; the teacher sees that
        prefix = "data:image/jpeg;base64,"
        try:
            if not isinstance(given, str) or not given.startswith(prefix) or len(given) > MAX_PHOTO * 4 // 3 + 100:
                raise ValueError
            image = base64.b64decode(given[len(prefix):], validate=True)
        except (ValueError, binascii.Error):
            image = b""
        if not image.startswith(b"\xff\xd8\xff"):
            raise ApiError("That photo could not be read. Take it again.")
    forget_old_photos()
    db.session.add(Selfie(user_id=user.id, quiz_id=quiz.id, image=image))
    db.session.commit()
    session["photo"] = [user.id, quiz.id]
    return ok()


def _paper(quiz, attempt):
    questions, order = list(quiz.questions), None
    if quiz.shuffle:
        # Seeded by the attempt, so a reload shows the same order. Answers are still saved by the original position.
        own = random.Random(f"quizflow-{attempt.id}")
        own.shuffle(questions)
        order = {q.id: own.sample(range(len(q.choices)), len(q.choices)) for q in questions if not q.is_written}
    return {
        "quiz": _quiz_summary(quiz),
        "attempt": attempt.id,
        "secondsLeft": max(0, int((attempt.deadline - utcnow()).total_seconds())),
        "answers": attempt.answers or {},
        # The correct answer is deliberately absent.
        "questions": [{
            "id": q.id, "text": q.question_text, "type": "written" if q.is_written else "multiple_choice",
            "options": [] if q.is_written else q.choices, "order": order.get(q.id) if order else None,
            "maxWords": q.options.get("maxWords") if q.is_written and isinstance(q.options, dict) else None,
        } for q in questions],
    }


@bp.get("/quiz")
def get_quiz():
    user, quiz, attempt = _current()
    if attempt and not attempt.submitted_at and utcnow() > attempt.deadline + GRACE:
        _finish(attempt)
    submission = _submission_for(user.id, quiz.id)
    if submission:
        return ok(state="done", result=_result(submission, quiz))
    if not attempt:
        return ok(state="ready", quiz=_quiz_summary(quiz), student=user.name, needsPhoto=_needs_photo(user, quiz))
    if _needs_photo(user, quiz):
        return ok(state="photo", quiz=_quiz_summary(quiz), student=user.name)
    return ok(state="running", student=user.name, **_paper(quiz, attempt))


@bp.post("/quiz/start")
def start():
    user, quiz, attempt = _current()
    if _submission_for(user.id, quiz.id):
        raise ApiError("You have already taken this quiz.", 409)
    _require_photo(user, quiz)
    if not attempt:
        if not quiz.is_active:
            raise ApiError("Your teacher has closed this quiz.", 409)
        _require_room(quiz)
        now = utcnow()
        attempt = Attempt(user_id=user.id, quiz_id=quiz.id, started_at=now, answers={},
                          deadline=now + timedelta(minutes=quiz.minutes))
        db.session.add(attempt)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            attempt = Attempt.query.filter_by(user_id=user.id, quiz_id=quiz.id).one()
    return ok(state="running", student=user.name, **_paper(quiz, attempt))


def _clean_answers(quiz, raw):
    if not isinstance(raw, dict):
        raise ApiError("Answers must be an object.")
    clean = {}
    for q in quiz.questions:
        value = raw.get(str(q.id))
        if q.is_written and isinstance(value, str):
            clean[str(q.id)] = value[:MAX_WRITTEN]
        elif not q.is_written and type(value) is int and 0 <= value < len(q.choices):
            clean[str(q.id)] = value
    return clean


@bp.put("/quiz/answers")
def save_answers():
    user, quiz, attempt = _current()
    if not attempt or attempt.submitted_at or utcnow() > attempt.deadline + GRACE:
        raise ApiError("This quiz is no longer accepting answers.", 409)
    _require_photo(user, quiz)
    clean = _clean_answers(quiz, body().get("answers"))
    # Conditional, so a late save can never land after submission.
    db.session.execute(update(Attempt).where(
        Attempt.id == attempt.id, Attempt.submitted_at.is_(None)).values(answers=clean))
    db.session.commit()
    return ok(secondsLeft=max(0, int((attempt.deadline - utcnow()).total_seconds())))


@bp.post("/quiz/away")
def away():
    """The page reports how long it was hidden: another tab, another app or a locked phone."""
    _, _, attempt = _current()
    seconds = int_field(body(), "seconds", "Seconds", 1, 86400, None)
    if attempt and not attempt.submitted_at:
        seconds = min(seconds, max(1, int((utcnow() - attempt.started_at).total_seconds())))
        db.session.execute(update(Attempt).where(Attempt.id == attempt.id).values(
            away_count=func.coalesce(Attempt.away_count, 0) + 1,
            away_seconds=func.coalesce(Attempt.away_seconds, 0) + seconds))
        db.session.commit()
    return ok()


@bp.post("/quiz/submit")
def submit():
    user, quiz, attempt = _current()
    if not attempt:
        raise ApiError("Start the quiz before submitting it.", 409)
    if not attempt.submitted_at:
        _require_photo(user, quiz)
        # Past the deadline only the answers already saved are marked.
        on_time = utcnow() <= attempt.deadline + GRACE
        _finish(attempt, _clean_answers(quiz, body().get("answers")) if on_time else None)
    submission = _submission_for(user.id, quiz.id)
    if not submission:
        raise ApiError("Your answers are still being marked. Reload in a moment.", 409)
    return ok(result=_result(submission, quiz))


def _finish(attempt, answers=None):
    """Closes the attempt and records its result in one transaction."""
    now = utcnow()
    values = {"submitted_at": min(now, attempt.deadline)}
    if answers is not None:
        values["answers"] = answers
    claimed = db.session.execute(update(Attempt).where(
        Attempt.id == attempt.id, Attempt.submitted_at.is_(None)).values(**values)).rowcount
    if not claimed:  # another request got here first
        db.session.commit()
        return
    db.session.flush()
    db.session.refresh(attempt)
    quiz = db.session.get(Quiz, attempt.quiz_id)
    submission = Submission(
        submission_id=str(uuid.uuid4()), user_id=attempt.user_id, quiz_id=quiz.id, quiz_title=quiz.title,
        access_code=quiz.quiz_access_code, submitted_at=attempt.submitted_at,
        quiz_start_time=attempt.started_at,
        quiz_duration_seconds=int((attempt.submitted_at - attempt.started_at).total_seconds()))
    apply_totals(submission, grade(quiz, attempt.answers or {}), quiz.wrong_penalty or 0)
    db.session.add(submission)
    db.session.flush()
    # Saved together with the result and sent afterwards, so email cannot hold up or undo a submission.
    emails.enqueue("results", submission.id, submission.user.email)
    owner = reports.recipient(quiz)
    if owner:
        emails.enqueue("reports", submission.id, owner[0])
    db.session.commit()
    if not email_config.enabled("results"):
        _send_result_email(submission, quiz)


def _send_result_email(submission, quiz):
    """Plain email over SMTP, for a site that does not use Resend."""
    if not mailer.student_emails_enabled():
        return
    lines = [f"Hi {submission.user.name},", "", f'Your answers for "{quiz.title}" are in.',
             f"Score: {submission.marks:g} out of {submission.total_questions} ({submission.percentage:g}%)"]
    if submission.pending_review:
        lines.append(f"{submission.pending_review} written answer(s) still need to be marked, "
                     "so this score may go up.")
    mailer.send(submission.user.email, f"Your result: {quiz.title}", "\n".join(lines))


@bp.post("/result")
def result_from_link():
    """Opens a result from the link in its email. POST keeps the token out of server logs."""
    submission_id = read_link("result", text_field(body(), "token", "The link", 200))
    submission = db.session.get(Submission, submission_id) if isinstance(submission_id, int) else None
    if not submission:
        raise ApiError("This result link is not valid. Open the full link from your email.", 404)
    quiz = db.session.get(Quiz, submission.quiz_id) if submission.quiz_id else None
    if not quiz or utcnow() - submission.submitted_at > LINK_DAYS:
        raise ApiError("This result is no longer available here. Ask your teacher for a copy.", 410)
    return ok(result=_result(submission, quiz, submission.user.name))


def _result(submission, quiz, name=None):
    details = []
    for d in submission.detailed_results or []:
        row = {"question": d.get("question_text"), "type": d.get("type", "multiple_choice"),
               "yours": d.get("user_selected_answer_text"), "correct": d.get("is_correct"),
               "answered": d.get("answered", True)}
        if quiz.reveals_answers:
            row["answer"] = d.get("correct_answer_text")
        details.append(row)
    return {
        "student": name or session.get("student_name") or submission.user.name,
        "quizTitle": submission.quiz_title or quiz.title, "score": submission.marks,
        "total": submission.total_questions, "percentage": submission.percentage,
        "pending": submission.pending_review or 0, "passMark": quiz.pass_percent,
        "seconds": submission.quiz_duration_seconds, "submittedAt": iso(submission.submitted_at),
        "reference": submission.submission_id[:8].upper(), "details": details,
    }
