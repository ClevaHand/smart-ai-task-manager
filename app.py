import os
import secrets
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import Flask, abort, current_app, flash, g, redirect, render_template, request, session, url_for

from model import CATEGORIES, PRIORITIES, predict
from planning import recommendations, suggested_deadline

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    priority TEXT NOT NULL,
    due_date TEXT,
    completed INTEGER NOT NULL DEFAULT 0 CHECK (completed IN (0, 1))
);
"""
STATUSES = ("all", "active", "completed")
MAX_TITLE = 240


def database():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def local_today():
    return datetime.now(current_app.config["TIMEZONE"]).date()


def date_label(value, today):
    if not value:
        return "No deadline"
    deadline = date.fromisoformat(value)
    relative = {
        today - timedelta(days=1): "Yesterday",
        today: "Today",
        today + timedelta(days=1): "Tomorrow",
    }
    return relative.get(deadline, f"{deadline:%b} {deadline.day}, {deadline.year}")


def analyze(title):
    result = predict(title)
    today = local_today()
    deadline, source = suggested_deadline(title, result["priority"], today)
    result.update(due_date=deadline.isoformat(), deadline_label=date_label(deadline.isoformat(), today),
                  deadline_source=source)
    return result


def task_values(form, *, auto):
    title = form.get("title", "").strip()
    category = form.get("category", "")
    priority = form.get("priority", "")
    no_deadline = form.get("no_deadline") == "1"
    due = "" if no_deadline else form.get("due_date", "").strip()
    if not title or len(title) > MAX_TITLE:
        raise ValueError(f"Enter a task between 1 and {MAX_TITLE} characters.")
    if category not in CATEGORIES and (category or not auto):
        raise ValueError("Choose a valid category.")
    if priority not in PRIORITIES and (priority or not auto):
        raise ValueError("Choose a valid priority.")
    if auto and (not category or not priority):
        prediction = predict(title)
        category = category or prediction["category"]
        priority = priority or prediction["priority"]
    if not due and auto and not no_deadline:
        due = suggested_deadline(title, priority, local_today())[0].isoformat()
    if due:
        try:
            due = date.fromisoformat(due).isoformat()
        except ValueError:
            raise ValueError("Enter a valid deadline.") from None
    return title, category, priority, due or None


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("TASK_SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.environ.get("TASK_DATABASE") or str(Path(app.instance_path) / "tasks.sqlite3"),
        TIMEZONE=ZoneInfo(os.environ.get("TASK_TIMEZONE", "Africa/Lagos")),
        MAX_CONTENT_LENGTH=16384,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    if config:
        app.config.update(config)
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(app.config["DATABASE"])) as connection:
        connection.executescript(SCHEMA)

    @app.teardown_appcontext
    def close_database(error):
        connection = g.pop("db", None)
        if connection is not None:
            connection.close()

    @app.context_processor
    def template_context():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(32)
        return dict(csrf_token=session["csrf_token"], priorities=PRIORITIES,
                    categories=CATEGORIES, max_title=MAX_TITLE)

    @app.before_request
    def verify_form():
        if request.method == "POST" and request.endpoint != "preview":
            supplied = request.form.get("csrf_token", "")
            expected = session.get("csrf_token")
            if not expected or not secrets.compare_digest(supplied.encode(), expected.encode()):
                abort(400, "Refresh the page and try again.")

    @app.get("/")
    def dashboard():
        status = request.args.get("status", "all")
        category = request.args.get("category", "")
        query = request.args.get("q", "")[:MAX_TITLE].strip()
        if status not in STATUSES:
            status = "all"
        if category not in CATEGORIES:
            category = ""
        tasks = database().execute(
            """SELECT * FROM tasks ORDER BY completed,
               CASE priority WHEN 'High' THEN 0 WHEN 'Medium' THEN 1 ELSE 2 END,
               due_date IS NULL, due_date, id DESC"""
        ).fetchall()
        today = local_today()
        focus, reason = recommendations(tasks, today)
        open_tasks = [task for task in tasks if not task["completed"]]
        visible = [
            task for task in tasks
            if (status == "all" or bool(task["completed"]) == (status == "completed"))
            and (not category or task["category"] == category)
            and query.casefold() in task["title"].casefold()
        ]
        return render_template(
            "index.html", tasks=visible, total=len(tasks), active=len(open_tasks),
            completed=len(tasks) - len(open_tasks), focus=focus, reason=reason, status=status,
            category=category, query=query, today=today,
            today_label=f"{today:%A, %B} {today.day}",
            due_today=sum(task["due_date"] == today.isoformat() for task in open_tasks),
            date_label=date_label,
        )

    @app.post("/api/predict")
    def preview():
        payload = request.get_json(silent=True)
        title = payload.get("title") if isinstance(payload, dict) else None
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= MAX_TITLE:
            return {"error": f"Enter a task between 1 and {MAX_TITLE} characters."}, 400
        return analyze(title.strip())

    @app.post("/tasks")
    def create_task():
        try:
            values = task_values(request.form, auto=True)
        except ValueError as error:
            flash(str(error))
        else:
            connection = database()
            with connection:
                connection.execute(
                    "INSERT INTO tasks (title, category, priority, due_date) VALUES (?, ?, ?, ?)",
                    values,
                )
            flash("Task added.")
        return redirect(url_for("dashboard"))

    def get_task(task_id):
        task = database().execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if task is None:
            abort(404)
        return task

    @app.route("/tasks/<int:task_id>/edit", methods=["GET", "POST"])
    def edit_task(task_id):
        task = dict(get_task(task_id))
        if request.method == "POST":
            try:
                values = task_values(request.form, auto=False)
            except ValueError as error:
                task.update({key: request.form.get(key, "") for key in ("title", "category", "priority", "due_date")})
                return render_template("edit.html", task=task, error=str(error)), 400
            connection = database()
            with connection:
                connection.execute(
                    "UPDATE tasks SET title = ?, category = ?, priority = ?, due_date = ? WHERE id = ?",
                    (*values, task_id),
                )
            flash("Task updated.")
            return redirect(url_for("dashboard"))
        return render_template("edit.html", task=task)

    @app.post("/tasks/<int:task_id>/status")
    def set_status(task_id):
        completed = request.form.get("completed")
        if completed not in ("0", "1"):
            abort(400)
        connection = database()
        with connection:
            result = connection.execute("UPDATE tasks SET completed = ? WHERE id = ?", (int(completed), task_id))
            if result.rowcount == 0:
                abort(404)
        flash("Task completed." if completed == "1" else "Task reopened.")
        return redirect(url_for("dashboard"))

    @app.post("/tasks/<int:task_id>/delete")
    def delete_task(task_id):
        connection = database()
        with connection:
            result = connection.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            if result.rowcount == 0:
                abort(404)
        flash("Task deleted.")
        return redirect(url_for("dashboard"))

    return app
