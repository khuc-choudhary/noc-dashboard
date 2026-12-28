"""The monitoring engine: check every service, then open or close tickets."""
import ipaddress
import platform
import re
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import psutil
import requests

import alerts
import config
import db

round_lock = threading.Lock()   # only one round of checks at a time
state = {"offline": False, "last_round": None}


# ---------- The three kinds of check. Each returns (ok, milliseconds, error) ----------

def check_http(url):
    start = time.perf_counter()
    try:
        with requests.get(url, timeout=config.TIMEOUT, stream=True,
                          headers={"User-Agent": "NOC/1.0"}) as reply:
            ms = round((time.perf_counter() - start) * 1000)
            if reply.status_code >= 400:
                return False, ms, f"HTTP {reply.status_code}"
            return True, ms, None
    except requests.Timeout:
        return False, None, "Timed out"
    except requests.exceptions.SSLError:
        return False, None, "SSL certificate problem"
    except requests.RequestException:
        return False, None, "Could not connect"


def check_port(host, port):
    start = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=config.TIMEOUT):
            return True, round((time.perf_counter() - start) * 1000), None
    except socket.gaierror:
        return False, None, "DNS lookup failed"
    except socket.timeout:
        return False, None, f"Port {port} timed out"
    except OSError:
        return False, None, f"Port {port} is closed"


def check_ping(host):
    windows = platform.system() == "Windows"
    if windows:
        command = ["ping", "-4", "-n", "1", "-w", "4000", host]
    else:
        command = ["ping", "-c", "1", "-W", "4", host]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, errors="replace", timeout=12,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return False, None, "Ping failed"
    return read_ping(result.stdout)


def read_ping(output):
    # Windows reports success even for "Destination host unreachable",
    # so look for TTL, which only appears in a real reply.
    if "ttl=" not in output.lower():
        return False, None, "No ping reply"
    found = re.search(r"[=<]\s*([\d.]+)\s*ms", output)
    return True, round(float(found.group(1))) if found else None, None


def run_check(service):
    try:
        if service["kind"] == "http":
            return check_http(service["target"])
        if service["kind"] == "port":
            return check_port(service["target"], service["port"])
        return check_ping(service["target"])
    except Exception as err:   # one bad service must not stop the others
        return False, None, f"Check error ({type(err).__name__})"


# ---------- Is it the service, or is it this laptop's internet? ----------

def is_local(service):
    host = service["target"]
    if service["kind"] == "http":
        host = urlparse(host).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return False


def internet_works():
    for address in (("1.1.1.1", 443), ("8.8.8.8", 53)):
        try:
            socket.create_connection(address, timeout=3).close()
            return True
        except OSError:
            pass
    return False


# ---------- Turning results into statuses and tickets ----------

def save_result(service_id, ok, ms, error):
    """Store one result. Returns an alert (ticket_id, subject, text) or None."""
    now = int(time.time())
    with db.connect() as con:
        s = con.execute("SELECT * FROM services WHERE id=?", (service_id,)).fetchone()
        if s is None:   # deleted while it was being checked
            return None
        con.execute("INSERT INTO checks (service_id, at, ok, ms, error) VALUES (?,?,?,?,?)",
                    (service_id, now, int(ok), ms, error))
        ticket = con.execute(
            "SELECT * FROM tickets WHERE service_id=? AND status!='RESOLVED'",
            (service_id,)).fetchone()

        if ok:
            con.execute(
                "UPDATE services SET status='UP', fail_count=0, first_fail_at=NULL, "
                "last_checked=?, last_ms=?, last_error=NULL WHERE id=?",
                (now, ms, service_id))
            if ticket is None:
                return None
            con.execute("UPDATE tickets SET status='RESOLVED', resolved_at=? WHERE id=?",
                        (now, ticket["id"]))
            downtime = duration(now - ticket["opened_at"])
            db.add_event(con, ticket["id"], f"Service recovered after {downtime}")
            return (ticket["id"], f"RECOVERED: {s['name']}",
                    f"Back up after {downtime}. Ticket #{ticket['id']} closed.")

        fails = s["fail_count"] + 1
        first_fail = s["first_fail_at"] or now
        down = fails >= config.FAILS_BEFORE_ALERT
        con.execute(
            "UPDATE services SET status=?, fail_count=?, first_fail_at=?, "
            "last_checked=?, last_ms=?, last_error=? WHERE id=?",
            ("DOWN" if down else "FAILING", fails, first_fail, now, ms, error, service_id))
        if not down or ticket is not None:
            return None
        ticket_id = con.execute(
            "INSERT INTO tickets (service_id, service_name, priority, cause, opened_at) "
            "VALUES (?,?,?,?,?)",
            (service_id, s["name"], s["priority"], error, first_fail)).lastrowid
        db.add_event(con, ticket_id, f"Ticket opened after {fails} failed checks: {error}")
        return (ticket_id, f"{s['priority']} DOWN: {s['name']}",
                f"{error}\nTarget: {s['target']}\nTicket #{ticket_id} opened.")


def run_round():
    """Check every service once."""
    with round_lock:
        with db.connect() as con:
            services = con.execute("SELECT * FROM services").fetchall()
        with ThreadPoolExecutor(max_workers=10) as pool:
            results = list(zip(services, pool.map(run_check, services)))

        # If every outside check failed and the internet is unreachable, the
        # problem is this laptop's connection, so don't blame the services.
        outside = [ok for s, (ok, _, _) in results if not is_local(s)]
        offline = bool(outside) and not any(outside) and not internet_works()
        state["offline"] = offline

        pending = []
        for service, (ok, ms, error) in results:
            if offline and not is_local(service):
                continue
            alert = save_result(service["id"], ok, ms, error)
            if alert:
                pending.append(alert)
        state["last_round"] = int(time.time())

    for ticket_id, subject, text in pending:
        for line in alerts.send(subject, text):
            with db.connect() as con:
                db.add_event(con, ticket_id, line)


def save_laptop_stats():
    cpu = psutil.cpu_percent(interval=1)
    memory = psutil.virtual_memory().percent
    disk = psutil.disk_usage(str(config.BASE.anchor)).percent
    with db.connect() as con:
        con.execute("INSERT INTO laptop_stats VALUES (?,?,?,?)",
                    (int(time.time()), cpu, memory, disk))


def delete_old_data():
    limit = int(time.time()) - config.KEEP_DAYS * 86400
    with db.connect() as con:
        con.execute("DELETE FROM checks WHERE at<?", (limit,))
        con.execute("DELETE FROM laptop_stats WHERE at<?", (limit,))


def run_forever():
    while True:
        started = time.time()
        for job in (save_laptop_stats, run_round, delete_old_data):
            try:
                job()
            except Exception as err:   # keep monitoring whatever happens
                print(f"[monitor] {job.__name__} failed: {err}")
        time.sleep(max(1, config.CHECK_INTERVAL - (time.time() - started)))


def start():
    threading.Thread(target=run_forever, daemon=True).start()


def duration(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds} sec"
    if seconds < 3600:
        return f"{seconds // 60} min"
    if seconds < 86400:
        return f"{seconds // 3600} h {seconds % 3600 // 60} min"
    return f"{seconds // 86400} d {seconds % 86400 // 3600} h"
