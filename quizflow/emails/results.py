"""The result a student gets after submitting a quiz. Sent from results@."""
from ..core import sign_link
from ..models import Quiz, Submission, db
from . import text
from .config import site_url

# Every variable in the template: a sample for previews, and what to print if the value is ever missing.
# No fallback means Resend refuses to send, which is better than a result without a score.
VARIABLES = {
    "STUDENT_NAME": ("Asha Rahman", "there"),
    "QUIZ_TITLE": ("Chapter 3: Photosynthesis", None),
    "OBTAINED_MARKS": ("8", None),
    "TOTAL_MARKS": ("10", None),
    "PERCENTAGE": ("80", None),
    "SCORE_BUBBLES": ("●●●●●●●●○○", "○○○○○○○○○○"),
    "RESULT_STATUS": ("Passed. The pass mark is 50%.", "Completed."),
    "MESSAGE": ("Excellent work. You clearly know this topic.", "Thank you for taking this quiz."),
    "CORRECT_ANSWERS": ("8", None),
    "INCORRECT_ANSWERS": ("1", None),
    "UNANSWERED_QUESTIONS": ("1", None),
    "AWAITING_MARKING": ("0", "0"),
    "TIME_TAKEN": ("12 min 40 s", "Not recorded"),
    "SUBMISSION_DATE": ("24 December 2026, 1:46 PM (Bangladesh time)", "Not recorded"),
    "REFERENCE": ("4F9C21AB", "Not recorded"),
    "RESULTS_URL": ("https://www.quizflow.buzz/result#sample", "https://www.quizflow.buzz"),
}


def _message(submission, quiz):
    if submission.pending_review:
        return "Your answers are in. Open your result again later to see the final score."
    if submission.percentage >= 80:
        return "Excellent work. You clearly know this topic."
    if submission.percentage >= (quiz.pass_percent if quiz else 50):
        return "Well done. A quick look at the questions you missed will make it even stronger."
    return "Every quiz shows you what to study next. Go through your answers and keep going."


def build(submission_id, recipient):
    """Returns the template's variables, or None if this email should no longer be sent."""
    s = db.session.get(Submission, submission_id)
    if not s or s.user.email.lower() != recipient:
        return None
    quiz = db.session.get(Quiz, s.quiz_id) if s.quiz_id else None
    counts, _ = text.tally(s)
    return {
        "STUDENT_NAME": text.clean_name(s.user.name, "there"),
        "QUIZ_TITLE": text.clean(s.quiz_title, "Your quiz"),
        "OBTAINED_MARKS": text.number(s.score), "TOTAL_MARKS": text.number(s.total_questions),
        "PERCENTAGE": text.number(s.percentage), "SCORE_BUBBLES": text.bubbles(s.percentage),
        "RESULT_STATUS": text.verdict(s, quiz), "MESSAGE": _message(s, quiz),
        "CORRECT_ANSWERS": str(counts["correct"]), "INCORRECT_ANSWERS": str(counts["incorrect"]),
        "UNANSWERED_QUESTIONS": str(counts["unanswered"]), "AWAITING_MARKING": str(counts["pending"]),
        "TIME_TAKEN": text.duration(s.quiz_duration_seconds), "SUBMISSION_DATE": text.when(s.submitted_at),
        "REFERENCE": s.submission_id[:8].upper(),
        "RESULTS_URL": site_url("/result#" + sign_link("result", s.id)),
    }
