"""Who each kind of email comes from and which Resend template it uses."""
import os
from collections import namedtuple

Kind = namedtuple("Kind", "sender template_env alias name subject")

KINDS = {
    "results": Kind("QuizFlow Results <results@mail.quizflow.buzz>", "RESEND_RESULTS_TEMPLATE_ID",
                    "quizflow-student-quiz-results", "QuizFlow - Student Quiz Results",
                    "Your result: {{{QUIZ_TITLE}}}"),
    "reports": Kind("QuizFlow Reports <reports@mail.quizflow.buzz>", "RESEND_REPORTS_TEMPLATE_ID",
                    "quizflow-teacher-quiz-report", "QuizFlow - Teacher Quiz Completion Report",
                    "{{{STUDENT_NAME}}} finished {{{QUIZ_TITLE}}}: {{{OBTAINED_MARKS}}}/{{{TOTAL_MARKS}}}"),
    "accounts": Kind("QuizFlow Accounts <accounts@mail.quizflow.buzz>", "RESEND_ACCOUNTS_TEMPLATE_ID",
                     "quizflow-payment-confirmation", "QuizFlow - Payment Confirmation",
                     "Payment confirmed: {{{PAYMENT_AMOUNT}}} for {{{SUBSCRIPTION_NAME}}}"),
}


def api_key():
    return os.getenv("RESEND_API_KEY", "").strip()


def template_id(kind):
    return os.getenv(KINDS[kind].template_env, "").strip()


def enabled(kind):
    """Leaving a template ID empty switches that kind of email off."""
    if kind == "results" and os.getenv("SEND_STUDENT_EMAILS", "true").strip().lower() not in ("1", "true", "yes"):
        return False
    return bool(api_key() and template_id(kind))


def site_url(path=""):
    """Fixed, not taken from the request: the queue may run on an address that people cannot open."""
    return (os.getenv("SITE_URL", "").strip() or "https://www.quizflow.buzz").rstrip("/") + path
