# FlowDesk

FlowDesk is a moderately complex full stack example built with Flask, Python 3, SQLite, HTMX, and Alpine.js.

It demonstrates:

- Server-rendered Flask templates with reusable partials
- SQLite persistence with seeded example data
- HTMX-powered filtering, ticket movement, inline priority updates, and comments
- Alpine.js drawer state, delete confirmation, and toast notifications
- Responsive board layout and a small operational dashboard

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
flask --app app run --debug
```

Then open `http://127.0.0.1:5000`.

The database is created automatically at `instance/flowdesk.sqlite3` and seeded on first run.

## Deploy on Render

This repo includes a `render.yaml` blueprint for a Render web service.

1. Push this project to GitHub.
2. In Render, create a new Blueprint from the GitHub repository.
3. Render will use:
   - Build command: `pip install -r requirements.txt`
   - Start command: `gunicorn app:app`
   - Health check: `/healthz`
   - Persistent SQLite disk mounted at `/var/data`

For production beyond a demo, switch from SQLite on disk to Render Postgres.

## Useful commands

```bash
flask --app app init-db
```

Recreates missing tables and seeds the app if there are no tickets.
