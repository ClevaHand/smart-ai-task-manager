import re
from datetime import date, timedelta

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
DEFAULT_DAYS = {"High": 1, "Medium": 3, "Low": 7}
RELATIVE_DATE = re.compile(
    r"\b(?:"
    r"(?P<iso>\d{4}-\d{2}-\d{2})|"
    r"(?P<after_tomorrow>day after tomorrow)|"
    r"(?P<tomorrow>tomorrow)|"
    r"(?P<today>today|tonight)|"
    r"in (?P<amount>\d{1,3}) (?P<unit>days?|weeks?)|"
    r"(?:(?P<next>next) )?(?P<weekday>" + "|".join(WEEKDAYS) + r")"
    r")\b",
    re.IGNORECASE,
)


def suggested_deadline(task, priority, today):
    """Return the first supported date in the task, or a planning estimate."""
    for match in RELATIVE_DATE.finditer(task):
        if match["iso"]:
            try:
                return date.fromisoformat(match["iso"]), "From task text"
            except ValueError:
                continue
        if match["amount"]:
            days = int(match["amount"])
            if match["unit"].lower().startswith("week"):
                days *= 7
        elif match["weekday"]:
            weekday = WEEKDAYS.index(match["weekday"].lower())
            days = (weekday - today.weekday()) % 7
            if match["next"]:
                days = 7 - today.weekday() + weekday
        else:
            days = {"after_tomorrow": 2, "tomorrow": 1, "today": 0}[match.lastgroup]
        return today + timedelta(days=days), "From task text"
    return today + timedelta(days=DEFAULT_DAYS[priority]), "Estimated from predicted priority"


def recommendations(tasks, today):
    active = [task for task in tasks if not task["completed"]]
    if not active:
        return None, "Add a task to get a recommendation based on its priority and deadline."

    soon = (today + timedelta(days=1)).isoformat()
    priority_order = {"High": 0, "Medium": 1, "Low": 2}

    def rank(task):
        due = task["due_date"] or "9999-12-31"
        if due <= soon:
            return (0, due, priority_order[task["priority"]], task["id"])
        return (1, priority_order[task["priority"]], due, task["id"])

    task = min(active, key=rank)
    due = task["due_date"]
    if due and due < today.isoformat():
        reason = "This task is overdue. Finish it first or update its deadline."
    elif due == today.isoformat():
        reason = "This task is due today. Give it the next available block of time."
    elif due == soon:
        reason = "This task is due tomorrow. Make a start today."
    elif task["priority"] == "High":
        reason = "This is your highest-priority open task. Set aside time to start it."
    else:
        reason = "This is the best next task based on your open priorities and deadlines."
    return task, reason
