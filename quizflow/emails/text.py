"""Turns stored values into text that is ready to print.

Resend templates have no conditions and put values into the page as they are,
so every choice and all the cleaning happens here.
"""
import re
from datetime import timedelta

BUBBLES = 10


def clean(value, fallback, limit=200):
    """Makes text typed by a person safe inside HTML and inside a subject line."""
    value = "".join(c if c.isprintable() or c in "\u200c\u200d" else " " for c in str(value or ""))
    value = " ".join(value.split()).replace("<", "‹").replace(">", "›").replace("{{", "{ {").replace("}}", "} }")
    return (value[:limit - 1] + "…" if len(value) > limit else value) or fallback


def clean_name(value, fallback):
    """Anyone with a quiz code can type a name, so it must not become a link in somebody's inbox."""
    value = re.sub(r"\w+://|www\.", " ", str(value or ""), flags=re.I)
    return clean(re.sub(r"(?<=\w)\.(?=\w)", ". ", value), fallback, 100)


def number(value):
    return f"{value:g}"


def when(value):
    """Times are stored in UTC and shown in Bangladesh time, which has no daylight saving."""
    local = value + timedelta(hours=6)
    return f"{local.day} {local:%B %Y}, {int(local.strftime('%I'))}:{local:%M %p} (Bangladesh time)"


def day(value):
    local = value + timedelta(hours=6)
    return f"{local.day} {local:%B %Y}"


def duration(seconds):
    if seconds is None:
        return "Not recorded"
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    return f"{minutes} min {seconds} s" if minutes else f"{seconds} s"


def bubbles(percentage):
    """The answer sheet's shaded bubbles, as text so they show even with images off."""
    full = max(0, min(BUBBLES, int(percentage / 100 * BUBBLES + .5)))
    return "●" * full + "○" * (BUBBLES - full)


def tally(submission):
    """Counts each question once: correct, incorrect, unanswered or still to be marked."""
    counts = {"correct": 0, "incorrect": 0, "unanswered": 0, "pending": 0}
    marks = []
    for n, d in enumerate(submission.detailed_results or [], 1):
        if d.get("answered") is False:
            kind, mark = "unanswered", "–"
        elif d.get("is_correct") is None:
            kind, mark = "pending", "?"
        else:
            kind, mark = ("correct", "✓") if d["is_correct"] else ("incorrect", "✗")
        counts[kind] += 1
        marks.append(f"{n}\u00a0{mark}")
    return counts, " · ".join(marks)[:1900] or "Not available"


def verdict(submission, quiz):
    pending = submission.pending_review or 0
    if pending:
        answers = "1 written answer is" if pending == 1 else f"{pending} written answers are"
        return f"{answers} still to be marked, so this score may go up."
    if not quiz:
        return "Completed."
    passed = submission.percentage >= quiz.pass_percent
    return f"{'Passed' if passed else 'Not passed'}. The pass mark is {quiz.pass_percent}%."
