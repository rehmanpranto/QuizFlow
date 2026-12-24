"""The first email of a free trial, with the password. Sent from accounts@."""
from ..models import Teacher, Trial, db
from . import text
from .config import site_url

VARIABLES = {
    "TEACHER_NAME": ("Farhana Akter", "Teacher"),
    "ACCOUNT_EMAIL": ("farhana@example.com", None),
    "SIGN_IN_PASSWORD": ("kq7m2xw4tzb3na", None),
    "STUDENT_LIMIT": ("30", None),
    "TRIAL_END": ("23 January 2027", None),
    "DASHBOARD_URL": ("https://www.quizflow.buzz/admin", "https://www.quizflow.buzz/admin"),
}


def build(trial_id, recipient):
    from ..billing import TRIAL, trial_password
    trial = db.session.get(Trial, trial_id)
    teacher = Teacher.query.filter_by(email=recipient).first()
    # Only while that password still works.
    if not trial or trial.email.lower() != recipient or not teacher or not teacher.has_first_password:
        return None
    return {
        "TEACHER_NAME": text.clean_name(teacher.name, "Teacher"),
        "ACCOUNT_EMAIL": text.clean(teacher.email, "your address"), "SIGN_IN_PASSWORD": trial_password(trial),
        "STUDENT_LIMIT": str(TRIAL["students"]), "TRIAL_END": text.day(teacher.expires_at),
        "DASHBOARD_URL": site_url("/admin"),
    }
