from __future__ import annotations

import os
import sqlite3
from datetime import datetime
from pathlib import Path

from flask import Flask, current_app, g, redirect, render_template, request, url_for


BASE_DIR = Path(__file__).resolve().parent
DATABASE = Path(os.environ.get("FLOWDESK_DB", BASE_DIR / "instance" / "flowdesk.sqlite3"))

STATUSES = ["Backlog", "In Progress", "Review", "Done"]
PRIORITIES = ["Low", "Medium", "High", "Urgent"]


def create_app() -> Flask:
    app = Flask(__name__)
    app.config["DATABASE"] = DATABASE

    @app.teardown_appcontext
    def close_db(error: BaseException | None = None) -> None:
        db = g.pop("db", None)
        if db is not None:
            db.close()

    @app.get("/")
    def index():
        filters = {
            "q": request.args.get("q", "").strip(),
            "status": request.args.get("status", "").strip(),
            "priority": request.args.get("priority", "").strip(),
            "assignee": request.args.get("assignee", "").strip(),
        }
        tickets = list_tickets(filters)
        grouped = {status: [] for status in STATUSES}
        for ticket in tickets:
            grouped[ticket["status"]].append(ticket)

        context = {
            "tickets": tickets,
            "grouped": grouped,
            "stats": dashboard_stats(),
            "assignees": list_assignees(),
            "statuses": STATUSES,
            "priorities": PRIORITIES,
            "filters": filters,
        }
        if is_htmx():
            return render_template("partials/board.html", **context)
        return render_template("index.html", **context)

    @app.get("/healthz")
    def healthz():
        get_db().execute("SELECT 1").fetchone()
        return {"status": "ok"}

    @app.post("/tickets")
    def create_ticket():
        title = request.form.get("title", "").strip()
        if not title:
            return render_template(
                "partials/ticket_form.html",
                statuses=STATUSES,
                priorities=PRIORITIES,
                form=request.form,
                error="A title is required.",
            ), 422

        db = get_db()
        db.execute(
            """
            INSERT INTO tickets
                (title, summary, status, priority, assignee, due_date, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                title,
                request.form.get("summary", "").strip(),
                safe_choice(request.form.get("status"), STATUSES, "Backlog"),
                safe_choice(request.form.get("priority"), PRIORITIES, "Medium"),
                request.form.get("assignee", "").strip() or "Unassigned",
                request.form.get("due_date", "").strip(),
                utc_now(),
                utc_now(),
            ),
        )
        db.commit()
        return redirect(url_for("index"))

    @app.get("/tickets/new")
    def new_ticket_form():
        return render_template(
            "partials/ticket_form.html",
            statuses=STATUSES,
            priorities=PRIORITIES,
            form={},
            error=None,
        )

    @app.get("/tickets/<int:ticket_id>")
    def ticket_detail(ticket_id: int):
        ticket = get_ticket(ticket_id)
        comments = get_comments(ticket_id)
        return render_template(
            "partials/ticket_detail.html",
            ticket=ticket,
            comments=comments,
            statuses=STATUSES,
            priorities=PRIORITIES,
        )

    @app.post("/tickets/<int:ticket_id>/status")
    def update_status(ticket_id: int):
        status = safe_choice(request.form.get("status"), STATUSES, "Backlog")
        db = get_db()
        db.execute(
            "UPDATE tickets SET status = ?, updated_at = ? WHERE id = ?",
            (status, utc_now(), ticket_id),
        )
        db.commit()
        if is_htmx():
            return render_template(
                "partials/ticket_card.html",
                ticket=get_ticket(ticket_id),
                statuses=STATUSES,
            )
        return redirect(url_for("index"))

    @app.post("/tickets/<int:ticket_id>/priority")
    def update_priority(ticket_id: int):
        priority = safe_choice(request.form.get("priority"), PRIORITIES, "Medium")
        db = get_db()
        db.execute(
            "UPDATE tickets SET priority = ?, updated_at = ? WHERE id = ?",
            (priority, utc_now(), ticket_id),
        )
        db.commit()
        return render_template("partials/ticket_detail.html", ticket=get_ticket(ticket_id), comments=get_comments(ticket_id), statuses=STATUSES, priorities=PRIORITIES)

    @app.post("/tickets/<int:ticket_id>/comments")
    def add_comment(ticket_id: int):
        body = request.form.get("body", "").strip()
        author = request.form.get("author", "").strip() or "Product Team"
        if body:
            db = get_db()
            db.execute(
                "INSERT INTO comments (ticket_id, author, body, created_at) VALUES (?, ?, ?, ?)",
                (ticket_id, author, body, utc_now()),
            )
            db.execute("UPDATE tickets SET updated_at = ? WHERE id = ?", (utc_now(), ticket_id))
            db.commit()
        return render_template("partials/comments.html", comments=get_comments(ticket_id), ticket=get_ticket(ticket_id))

    @app.post("/tickets/<int:ticket_id>/delete")
    def delete_ticket(ticket_id: int):
        db = get_db()
        db.execute("DELETE FROM tickets WHERE id = ?", (ticket_id,))
        db.commit()
        return redirect(url_for("index"))

    @app.cli.command("init-db")
    def init_db_command() -> None:
        init_db(seed=True)
        print("Initialized FlowDesk database.")

    return app


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        db_path = Path(current_app.config["DATABASE"])
        db_path.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(db_path)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def init_db(seed: bool = False) -> None:
    db = get_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL,
            priority TEXT NOT NULL,
            assignee TEXT NOT NULL DEFAULT 'Unassigned',
            due_date TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
            author TEXT NOT NULL,
            body TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )

    if seed and db.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] == 0:
        now = utc_now()
        seed_tickets = [
            ("Design onboarding checklist", "Turn the activation journey into a step-by-step launch checklist.", "Backlog", "High", "Maya", "2026-06-22"),
            ("Wire billing event audit", "Record plan changes, payment retries, and cancellation reasons.", "In Progress", "Urgent", "Ravi", "2026-06-18"),
            ("Add saved filter presets", "Let ops leads store board filters for their weekly review rituals.", "Review", "Medium", "Elena", "2026-06-20"),
            ("Polish empty states", "Replace generic copy with contextual prompts for each workflow.", "Done", "Low", "Noah", "2026-06-12"),
            ("Export roadmap CSV", "Generate a CSV snapshot respecting the active filters.", "Backlog", "Medium", "Maya", "2026-06-28"),
        ]
        db.executemany(
            """
            INSERT INTO tickets
                (title, summary, status, priority, assignee, due_date, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [(*ticket, now, now) for ticket in seed_tickets],
        )
        db.executemany(
            "INSERT INTO comments (ticket_id, author, body, created_at) VALUES (?, ?, ?, ?)",
            [
                (1, "Maya", "Need a compact variant for repeat customers.", now),
                (2, "Ravi", "Webhook receiver is working locally; retries are next.", now),
                (3, "Elena", "Ready for product review after copy pass.", now),
            ],
        )
    db.commit()


def list_tickets(filters: dict[str, str]) -> list[sqlite3.Row]:
    query = "SELECT * FROM tickets WHERE 1 = 1"
    params: list[str] = []
    if filters.get("q"):
        query += " AND (title LIKE ? OR summary LIKE ?)"
        needle = f"%{filters['q']}%"
        params.extend([needle, needle])
    if filters.get("status"):
        query += " AND status = ?"
        params.append(filters["status"])
    if filters.get("priority"):
        query += " AND priority = ?"
        params.append(filters["priority"])
    if filters.get("assignee"):
        query += " AND assignee = ?"
        params.append(filters["assignee"])
    query += " ORDER BY CASE priority WHEN 'Urgent' THEN 0 WHEN 'High' THEN 1 WHEN 'Medium' THEN 2 ELSE 3 END, due_date"
    return get_db().execute(query, params).fetchall()


def dashboard_stats() -> dict[str, int]:
    db = get_db()
    rows = db.execute("SELECT status, COUNT(*) AS total FROM tickets GROUP BY status").fetchall()
    stats = {status: 0 for status in STATUSES}
    stats.update({row["status"]: row["total"] for row in rows})
    stats["total"] = sum(stats.values())
    stats["urgent"] = db.execute("SELECT COUNT(*) FROM tickets WHERE priority = 'Urgent'").fetchone()[0]
    return stats


def list_assignees() -> list[str]:
    rows = get_db().execute("SELECT DISTINCT assignee FROM tickets ORDER BY assignee").fetchall()
    return [row["assignee"] for row in rows]


def get_ticket(ticket_id: int) -> sqlite3.Row:
    ticket = get_db().execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    if ticket is None:
        raise ValueError(f"Ticket {ticket_id} not found")
    return ticket


def get_comments(ticket_id: int) -> list[sqlite3.Row]:
    return get_db().execute(
        "SELECT * FROM comments WHERE ticket_id = ? ORDER BY created_at DESC, id DESC",
        (ticket_id,),
    ).fetchall()


def safe_choice(value: str | None, choices: list[str], default: str) -> str:
    return value if value in choices else default


def is_htmx() -> bool:
    return request.headers.get("HX-Request") == "true"


def utc_now() -> str:
    return datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")


app = create_app()


with app.app_context():
    init_db(seed=True)
