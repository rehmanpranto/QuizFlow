"""The report a teacher gets when a student submits their quiz. Sent from reports@."""
import os

from sqlalchemy import func

from ..models import Quiz, Submission, Teacher, db
from . import text
from .config import site_url

VARIABLES = {
    "TEACHER_NAME": ("Farhana Akter", "Teacher"),
    "STUDENT_NAME": ("Asha Rahman", "A student"),
    "STUDENT_EMAIL": ("asha@example.com", "Not recorded"),
    "REFERENCE": ("4F9C21AB", "Not recorded"),
    "QUIZ_TITLE": ("Chapter 3: Photosynthesis", None),
    "QUIZ_CODE": ("BIO123", "Not recorded"),
    "OBTAINED_MARKS": ("8", None),
    "TOTAL_MARKS": ("10", None),
    "PERCENTAGE": ("80", None),
    "SCORE_BUBBLES": ("●●●●●●●●○○", "○○○○○○○○○○"),
    "RESULT_STATUS": ("Passed. The pass mark is 50%.", "Completed."),
    "CORRECT_ANSWERS": ("8", None),
    "INCORRECT_ANSWERS": ("1", None),
    "UNANSWERED_QUESTIONS": ("1", None),
    "AWAITING_MARKING": ("0", "0"),
    "QUESTION_BREAKDOWN": ("1 ✓ · 2 ✓ · 3 ✓ · 4 ✗ · 5 ✓ · 6 ✓ · 7 ✓ · 8 – · 9 ✓ · 10 ✓", "Not available"),
    "TIME_TAKEN": ("12 min 40 s", "Not recorded"),
    "SUBMISSION_DATE": ("24 December 2026, 1:46 PM (Bangladesh time)", "Not recorded"),
    "CLASS_AVERAGE": ("72.5", "Not available"),
    "CLASS_SUBMISSIONS": ("14", "Not available"),
    "REPORT_URL": ("https://www.quizflow.buzz/admin#result/1", "https://www.quizflow.buzz/admin"),
}


def recipient(quiz):
    """The one person allowed to see this quiz's results by email: (address, name) or None.

    A quiz belongs to the teacher who wrote it. The admin's own quizzes have no
    owner, so their reports go to the admin's address if one is set.
    """
    if quiz is None:
        return None
    if quiz.owner_id is None:
        address = os.getenv("ADMIN_EMAIL_RECIPIENT", "").strip().lower()
        return (address, "QuizFlow admin") if address else None
    teacher = db.session.get(Teacher, quiz.owner_id)
    return (teacher.email.lower(), teacher.name) if teacher and teacher.is_active else None


def build(submission_id, address):
    s = db.session.get(Submission, submission_id)
    quiz = db.session.get(Quiz, s.quiz_id) if s and s.quiz_id else None
    owner = recipient(quiz)
    # Asked again at sending time: the teacher may have been blocked, or the quiz deleted, since it was queued.
    if not owner or owner[0] != address:
        return None
    counts, breakdown = text.tally(s)
    # Only results up to this one, so a retry says exactly what the first try said.
    average, total = db.session.query(func.avg(Submission.percentage), func.count()).filter(
        Submission.quiz_id == quiz.id, Submission.id <= s.id).one()
    return {
        "TEACHER_NAME": text.clean_name(owner[1], "Teacher"),
        "STUDENT_NAME": text.clean_name(s.user.name, "A student"), "STUDENT_EMAIL": text.clean(s.user.email, "Not recorded"),
        "REFERENCE": s.submission_id[:8].upper(),
        "QUIZ_TITLE": text.clean(s.quiz_title, "Your quiz"), "QUIZ_CODE": text.clean(s.access_code, "Not recorded"),
        "OBTAINED_MARKS": text.number(s.score), "TOTAL_MARKS": text.number(s.total_questions),
        "PERCENTAGE": text.number(s.percentage), "SCORE_BUBBLES": text.bubbles(s.percentage),
        "RESULT_STATUS": text.verdict(s, quiz),
        "CORRECT_ANSWERS": str(counts["correct"]), "INCORRECT_ANSWERS": str(counts["incorrect"]),
        "UNANSWERED_QUESTIONS": str(counts["unanswered"]), "AWAITING_MARKING": str(counts["pending"]),
        "QUESTION_BREAKDOWN": breakdown,
        "TIME_TAKEN": text.duration(s.quiz_duration_seconds), "SUBMISSION_DATE": text.when(s.submitted_at),
        "CLASS_AVERAGE": text.number(round(float(average), 1)), "CLASS_SUBMISSIONS": str(total),
        "REPORT_URL": site_url(f"/admin#result/{s.id}"),
    }
