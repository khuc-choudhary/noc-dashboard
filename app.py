"""NOC Dashboard: the web pages. Start with `python app.py`."""
import csv
import io
import re
import time
from datetime import datetime
from urllib.parse import urlparse

from flask import (Flask, Response, abort, jsonify, redirect, render_template,
                   request, url_for)

import config
import db
import monitor

app = Flask(__name__)
app.jinja_env.filters["duration"] = monitor.duration
PERIODS = {"24h": ("24 hours", 1), "7d": ("7 days", 7), "30d": ("30 days", 30)}


@app.template_filter("when")
def when(timestamp):
    return datetime.fromtimestamp(timestamp).strftime("%d %b, %H:%M") if timestamp else "-"


@app.before_request
def block_other_sites():
    """Refuse forms that were submitted from some other website."""
    origin = request.headers.get("Origin")
    if request.method == "POST" and origin and urlparse(origin).netloc != request.host:
        abort(403)


# ---------- Dashboard ----------

def dashboard_data():
    with db.connect() as con:
        services = []
        for row in con.execute(
                "SELECT * FROM services ORDER BY CASE status WHEN 'DOWN' THEN 0 "
                "WHEN 'FAILING' THEN 1 ELSE 2 END, priority, name").fetchall():
            history = con.execute(
                "SELECT ok, at, ms, error FROM checks WHERE service_id=? "
                "ORDER BY id DESC LIMIT 30", (row["id"],)).fetchall()
            services.append({**dict(row), "history": history[::-1]})
        tickets = con.execute(
            "SELECT * FROM tickets WHERE status!='RESOLVED' "
            "ORDER BY priority, opened_at").fetchall()
        laptop = con.execute(
            "SELECT * FROM laptop_stats ORDER BY at DESC LIMIT 1").fetchone()
    return {"services": services, "tickets": tickets, "laptop": laptop,
            "down": sum(s["status"] == "DOWN" for s in services),
            "failing": sum(s["status"] == "FAILING" for s in services),
            "waiting": any(s["status"] == "NEW" for s in services),
            "state": monitor.state, "now": int(time.time()),
            "fails_needed": config.FAILS_BEFORE_ALERT}


@app.get("/")
def dashboard():
    return render_template("dashboard.html", page="dashboard", **dashboard_data())


@app.get("/live")
def live():
    """Just the changing part of the dashboard, fetched every few seconds."""
    return render_template("_live.html", **dashboard_data())


@app.get("/api/response-times/<int:service_id>")
def response_times(service_id):
    with db.connect() as con:
        rows = con.execute(
            "SELECT at, ms, ok FROM checks WHERE service_id=? ORDER BY id DESC LIMIT 60",
            (service_id,)).fetchall()[::-1]
    return jsonify(
        labels=[datetime.fromtimestamp(r["at"]).strftime("%H:%M:%S") for r in rows],
        values=[r["ms"] if r["ok"] else None for r in rows])


@app.post("/check-now")
def check_now():
    monitor.run_round()
    return redirect(url_for("dashboard"))


# ---------- Services ----------

def read_service_form(form):
    """Check the form. Returns (values, error message)."""
    name = form.get("name", "").strip()[:60]
    kind = form.get("kind")
    target = form.get("target", "").strip()
    priority = form.get("priority")
    port = None
    if not name:
        return None, "Give the service a name."
    if kind not in ("http", "port", "ping") or priority not in ("P1", "P2", "P3"):
        return None, "Choose a check type and a priority."
    if kind == "http":
        if "://" not in target:
            target = "https://" + target
        try:
            url = urlparse(target)
            valid = url.scheme in ("http", "https") and url.hostname
        except ValueError:
            valid = False
        if not valid:
            return None, "Enter a full website address, like https://example.com."
    elif not re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", target):
        return None, "Enter a host name or IP address, like 8.8.8.8 (no https://)."
    if kind == "port":
        text = form.get("port", "").strip()
        if not re.fullmatch(r"[0-9]{1,5}", text) or not 1 <= int(text) <= 65535:
            return None, "Enter a port number from 1 to 65535."
        port = int(text)
    return (name, kind, target, port, priority), None


@app.route("/services", methods=["GET", "POST"])
def services():
    error = None
    if request.method == "POST":
        values, error = read_service_form(request.form)
        if not error:
            with db.connect() as con:
                con.execute("INSERT INTO services (name, kind, target, port, priority) "
                            "VALUES (?,?,?,?,?)", values)
            return redirect(url_for("services"))
    with db.connect() as con:
        rows = con.execute("SELECT * FROM services ORDER BY name").fetchall()
    return render_template("services.html", page="services", services=rows, error=error,
                           form=request.form), 400 if error else 200


@app.post("/services/<int:service_id>/delete")
def delete_service(service_id):
    with db.connect() as con:
        for t in con.execute("SELECT id FROM tickets WHERE service_id=? "
                             "AND status!='RESOLVED'", (service_id,)).fetchall():
            con.execute("UPDATE tickets SET status='RESOLVED', resolved_at=? WHERE id=?",
                        (int(time.time()), t["id"]))
            db.add_event(con, t["id"], "Closed because the service was removed")
        con.execute("DELETE FROM checks WHERE service_id=?", (service_id,))
        con.execute("DELETE FROM services WHERE id=?", (service_id,))
    return redirect(url_for("services"))


# ---------- Tickets ----------

@app.get("/tickets")
def tickets():
    with db.connect() as con:
        rows = con.execute("SELECT * FROM tickets ORDER BY status='RESOLVED', "
                           "opened_at DESC LIMIT 200").fetchall()
    return render_template("tickets.html", page="tickets", tickets=rows, now=int(time.time()))


@app.get("/tickets/<int:ticket_id>")
def ticket(ticket_id):
    with db.connect() as con:
        row = con.execute("SELECT * FROM tickets WHERE id=?", (ticket_id,)).fetchone()
        events = con.execute("SELECT * FROM ticket_events WHERE ticket_id=? ORDER BY id",
                             (ticket_id,)).fetchall()
    if row is None:
        abort(404)
    return render_template("ticket.html", page="tickets", t=row, events=events,
                           now=int(time.time()))


@app.post("/tickets/<int:ticket_id>/acknowledge")
def acknowledge(ticket_id):
    with db.connect() as con:
        changed = con.execute("UPDATE tickets SET status='ACKNOWLEDGED' "
                              "WHERE id=? AND status='OPEN'", (ticket_id,)).rowcount
        if changed:
            db.add_event(con, ticket_id, "Acknowledged: someone is working on it")
    return redirect(url_for("ticket", ticket_id=ticket_id))


@app.post("/tickets/<int:ticket_id>/note")
def add_note(ticket_id):
    note = request.form.get("note", "").strip()[:1000]
    with db.connect() as con:
        if not con.execute("SELECT 1 FROM tickets WHERE id=?", (ticket_id,)).fetchone():
            abort(404)
        if note:
            db.add_event(con, ticket_id, f"Note: {note}")
    return redirect(url_for("ticket", ticket_id=ticket_id))


# ---------- Uptime report ----------

def report_rows(days):
    now = int(time.time())
    since = now - days * 86400
    rows = []
    with db.connect() as con:
        for s in con.execute("SELECT * FROM services ORDER BY name").fetchall():
            c = con.execute("SELECT COUNT(*) total, SUM(ok) good, "
                            "AVG(CASE WHEN ok THEN ms END) ms "
                            "FROM checks WHERE service_id=? AND at>=?",
                            (s["id"], since)).fetchone()
            incidents = con.execute(
                "SELECT opened_at, resolved_at FROM tickets WHERE service_id=? "
                "AND COALESCE(resolved_at, ?)>=?", (s["id"], now, since)).fetchall()
            # Count only the part of each incident that falls inside the period.
            downtime = sum((i["resolved_at"] or now) - max(i["opened_at"], since)
                           for i in incidents)
            rows.append({
                "name": s["name"], "checks": c["total"],
                "uptime": 100 * c["good"] / c["total"] if c["total"] else None,
                "ms": round(c["ms"]) if c["ms"] is not None else None,
                "incidents": len(incidents), "downtime": downtime})
    return rows


@app.get("/report")
def report():
    period = request.args.get("period", "24h")
    if period not in PERIODS:
        period = "24h"
    return render_template("report.html", page="report", rows=report_rows(PERIODS[period][1]),
                           period=period, periods=PERIODS)


@app.get("/report.csv")
def report_csv():
    period = request.args.get("period", "24h")
    if period not in PERIODS:
        period = "24h"
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Service", "Uptime %", "Average response (ms)", "Incidents",
                     "Downtime (seconds)", "Checks"])
    for r in report_rows(PERIODS[period][1]):
        # A leading quote stops Excel from running a name like "=1+1" as a formula.
        name = "'" + r["name"] if r["name"][0] in "=+-@" else r["name"]
        writer.writerow([name, "" if r["uptime"] is None else round(r["uptime"], 2),
                         r["ms"], r["incidents"], r["downtime"], r["checks"]])
    return Response(out.getvalue(), mimetype="text/csv", headers={
        "Content-Disposition": f"attachment; filename=uptime-{period}.csv"})


if __name__ == "__main__":
    db.setup()
    monitor.start()
    print("\n  NOC Dashboard is running: http://127.0.0.1:5050")
    print("  Press Ctrl+C to stop.\n")
    app.run(host="127.0.0.1", port=5050, threaded=True)
