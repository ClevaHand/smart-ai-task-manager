import os
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from functools import wraps
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import Flask, abort, current_app, flash, g, redirect, render_template, request, send_from_directory, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from model import CATEGORIES, PRIORITIES, predict
from planning import recommendations, suggested_deadline

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    priority TEXT NOT NULL,
    due_date TEXT,
    completed INTEGER NOT NULL DEFAULT 0 CHECK (completed IN (0, 1))
);
"""
STATUSES = ("all", "active", "completed")
MAX_TITLE = 240
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")
MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 256


def database():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"], timeout=30)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            if request.path.startswith("/api/"):
                return {"error": "Sign in to continue."}, 401
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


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
    result.update(
        due_date=deadline.isoformat(),
        deadline_label=date_label(deadline.isoformat(), today),
        deadline_source=source,
    )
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
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("TASK_COOKIE_SECURE", "").lower() in {"1", "true", "yes"},
    )
    if config:
        app.config.update(config)
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(app.config["DATABASE"], timeout=30)) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(tasks)")}
        if "user_id" not in columns:
            connection.execute(
                "ALTER TABLE tasks ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE CASCADE"
            )
        connection.execute("CREATE INDEX IF NOT EXISTS tasks_user_id_idx ON tasks(user_id)")
        connection.commit()

    @app.teardown_appcontext
    def close_database(error):
        connection = g.pop("db", None)
        if connection is not None:
            connection.close()

    @app.before_request
    def load_user():
        user_id = session.get("user_id")
        g.user = None
        if user_id is not None:
            g.user = database().execute(
                "SELECT id, username FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if g.user is None:
                session.clear()

    @app.context_processor
    def template_context():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(32)
        return dict(
            csrf_token=session["csrf_token"],
            priorities=PRIORITIES,
            categories=CATEGORIES,
            max_title=MAX_TITLE,
            min_password_length=MIN_PASSWORD_LENGTH,
        )

    @app.before_request
    def verify_form():
        if request.method == "POST" and request.endpoint != "preview":
            supplied = request.form.get("csrf_token", "")
            expected = session.get("csrf_token")
            if not expected or not secrets.compare_digest(supplied.encode(), expected.encode()):
                abort(400, "Refresh the page and try again.")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if g.user is not None:
            return redirect(url_for("dashboard"))
        username = request.form.get("username", "").strip()
        if request.method == "POST":
            password = request.form.get("password", "")
            if not USERNAME_PATTERN.fullmatch(username):
                flash("Choose a username with 3–30 letters, numbers, dots, dashes or underscores.")
            elif not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
                flash(f"Choose a password between {MIN_PASSWORD_LENGTH} and {MAX_PASSWORD_LENGTH} characters.")
            else:
                connection = database()
                try:
                    with connection:
                        existing_users = connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                        result = connection.execute(
                            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                            (username, generate_password_hash(password)),
                        )
                        user_id = result.lastrowid
                        claimed_tasks = 0
                        if existing_users == 0:
                            claimed_tasks = connection.execute(
                                "UPDATE tasks SET user_id = ? WHERE user_id IS NULL",
                                (user_id,),
                            ).rowcount
                except sqlite3.IntegrityError:
                    flash("That username is already in use. Try another one.")
                else:
                    session.clear()
                    session["user_id"] = user_id
                    session["csrf_token"] = secrets.token_hex(32)
                    if claimed_tasks:
                        flash("Your existing tasks are now saved in this account.")
                    else:
                        flash("Your account is ready.")
                    return redirect(url_for("dashboard"))
        return render_template("auth.html", mode="register", username=username)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user is not None:
            return redirect(url_for("dashboard"))
        username = request.form.get("username", "").strip()
        if request.method == "POST":
            password = request.form.get("password", "")
            user = database().execute(
                "SELECT id, username, password_hash FROM users WHERE username = ?",
                (username,),
            ).fetchone()
            if user is None or not check_password_hash(user["password_hash"], password):
                flash("Username or password wasn’t recognized.")
            else:
                session.clear()
                session["user_id"] = user["id"]
                session["csrf_token"] = secrets.token_hex(32)
                return redirect(url_for("dashboard"))
        return render_template("auth.html", mode="login", username=username)

    @app.post("/logout")
    @login_required
    def logout():
        session.clear()
        flash("You’re signed out.")
        return redirect(url_for("login"))

    @app.get("/")
    @login_required
    def dashboard():
        status = request.args.get("status", "all")
        category = request.args.get("category", "")
        query = request.args.get("q", "")[:MAX_TITLE].strip()
        if status not in STATUSES:
            status = "all"
        if category not in CATEGORIES:
            category = ""
        tasks = database().execute(
            """SELECT * FROM tasks WHERE user_id = ?
               ORDER BY completed,
               CASE priority WHEN 'High' THEN 0 WHEN 'Medium' THEN 1 ELSE 2 END,
               due_date IS NULL, due_date, id DESC""",
            (g.user["id"],),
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

    @app.get("/tasks/new")
    @login_required
    def new_task():
        return render_template("new_task.html")

    @app.get("/service-worker.js")
    def service_worker():
        response = send_from_directory(app.static_folder, "sw.js", mimetype="application/javascript")
        response.headers["Service-Worker-Allowed"] = "/"
        response.headers["Cache-Control"] = "no-cache"
        return response

    @app.post("/api/predict")
    @login_required
    def preview():
        payload = request.get_json(silent=True)
        title = payload.get("title") if isinstance(payload, dict) else None
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= MAX_TITLE:
            return {"error": f"Enter a task between 1 and {MAX_TITLE} characters."}, 400
        return analyze(title.strip())

    @app.post("/tasks")
    @login_required
    def create_task():
        try:
            values = task_values(request.form, auto=True)
        except ValueError as error:
            flash(str(error))
        else:
            connection = database()
            with connection:
                connection.execute(
                    """INSERT INTO tasks (user_id, title, category, priority, due_date)
                       VALUES (?, ?, ?, ?, ?)""",
                    (g.user["id"], *values),
                )
            flash("Task added.")
        return redirect(url_for("dashboard"))

    def get_task(task_id):
        task = database().execute(
            "SELECT * FROM tasks WHERE id = ? AND user_id = ?",
            (task_id, g.user["id"]),
        ).fetchone()
        if task is None:
            abort(404)
        return task

    @app.route("/tasks/<int:task_id>/edit", methods=["GET", "POST"])
    @login_required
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
                    """UPDATE tasks SET title = ?, category = ?, priority = ?, due_date = ?
                       WHERE id = ? AND user_id = ?""",
                    (*values, task_id, g.user["id"]),
                )
            flash("Task updated.")
            return redirect(url_for("dashboard"))
        return render_template("edit.html", task=task)

    @app.post("/tasks/<int:task_id>/status")
    @login_required
    def set_status(task_id):
        completed = request.form.get("completed")
        if completed not in ("0", "1"):
            abort(400)
        connection = database()
        with connection:
            result = connection.execute(
                "UPDATE tasks SET completed = ? WHERE id = ? AND user_id = ?",
                (int(completed), task_id, g.user["id"]),
            )
            if result.rowcount == 0:
                abort(404)
        flash("Task completed." if completed == "1" else "Task reopened.")
        return redirect(url_for("dashboard"))

    @app.post("/tasks/<int:task_id>/delete")
    @login_required
    def delete_task(task_id):
        connection = database()
        with connection:
            result = connection.execute(
                "DELETE FROM tasks WHERE id = ? AND user_id = ?",
                (task_id, g.user["id"]),
            )
            if result.rowcount == 0:
                abort(404)
        flash("Task deleted.")
        return redirect(url_for("dashboard"))

    return app
