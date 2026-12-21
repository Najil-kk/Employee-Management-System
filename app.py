import csv
import io
import os
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from functools import wraps

import pymysql
from flask import Flask, Response, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__, template_folder=".")
app.secret_key = os.getenv("SECRET_KEY") or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  PERMANENT_SESSION_LIFETIME=timedelta(hours=8))
IST = timezone(timedelta(hours=5, minutes=30))
YEARLY_LEAVE = 18
STAFF = ("admin", "hr")

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS employees (id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(100) NOT NULL, email VARCHAR(120) NOT NULL, department VARCHAR(80) NOT NULL,
    position VARCHAR(80) NOT NULL, salary DECIMAL(10,2) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS users (id INT AUTO_INCREMENT PRIMARY KEY,
    email VARCHAR(120) NOT NULL UNIQUE, password_hash VARCHAR(255) NOT NULL,
    role VARCHAR(10) NOT NULL, employee_id INT NULL UNIQUE)""",
    """CREATE TABLE IF NOT EXISTS attendance (id INT AUTO_INCREMENT PRIMARY KEY,
    employee_id INT NOT NULL, day DATE NOT NULL, check_in TIME NOT NULL, check_out TIME NULL,
    UNIQUE KEY one_per_day (employee_id, day))""",
    """CREATE TABLE IF NOT EXISTS leaves (id INT AUTO_INCREMENT PRIMARY KEY,
    employee_id INT NOT NULL, start_date DATE NOT NULL, end_date DATE NOT NULL, days INT NOT NULL,
    reason VARCHAR(255) NOT NULL, status VARCHAR(10) NOT NULL DEFAULT 'pending')""",
    """CREATE TABLE IF NOT EXISTS audit_logs (id INT AUTO_INCREMENT PRIMARY KEY,
    actor VARCHAR(120) NOT NULL, action VARCHAR(255) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""",
]


def get_connection():
    return pymysql.connect(
        host=os.getenv("DB_HOST", "db"), port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER", "appuser"), password=os.getenv("DB_PASSWORD", "apppassword"),
        database=os.getenv("DB_NAME", "ems_db"), cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=5, autocommit=True)


def query(sql, params=None, one=False):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            if sql.lstrip().upper().startswith(("SELECT", "SHOW")):
                return cursor.fetchone() if one else cursor.fetchall()
            return cursor.rowcount


def initialize_database():
    """Additive only: creates missing tables and columns, never drops."""
    for attempt in range(30):
        try:
            for statement in SCHEMA:
                query(statement)
            if not query("SHOW COLUMNS FROM employees LIKE 'status'"):
                query("ALTER TABLE employees ADD COLUMN status VARCHAR(10) NOT NULL DEFAULT 'active'")
            email, password = os.getenv("ADMIN_EMAIL"), os.getenv("ADMIN_PASSWORD")
            if email and password and not query("SELECT id FROM users WHERE role='admin'"):
                query("INSERT INTO users (email, password_hash, role) VALUES (%s,%s,'admin')",
                      (email.lower(), generate_password_hash(password)))
            return
        except pymysql.err.OperationalError:
            if attempt == 29:
                raise
            time.sleep(2)


def audit(action):
    query("INSERT INTO audit_logs (actor, action) VALUES (%s,%s)", (g.user["email"], action[:255]))


def load_user(user_id):
    return query("SELECT u.id, u.email, u.role, u.employee_id FROM users u "
                 "LEFT JOIN employees e ON e.id=u.employee_id "
                 "WHERE u.id=%s AND COALESCE(e.status,'active')='active'", (user_id,), one=True)


@app.before_request
def guard():
    g.user = None
    if request.endpoint in ("health", "static"):
        return
    session.setdefault("csrf", secrets.token_hex(16))
    if request.method == "POST" and request.form.get("csrf") != session["csrf"]:
        abort(400, "Form expired. Reload the page and try again.")
    if session.get("uid"):
        g.user = load_user(session["uid"])
    if not g.user and request.endpoint != "login":
        return redirect(url_for("login"))


def roles(*allowed):
    def wrap(view):
        @wraps(view)
        def inner(*args, **kwargs):
            if g.user["role"] not in allowed:
                abort(403)
            return view(*args, **kwargs)
        return inner
    return wrap


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = query("SELECT id, password_hash FROM users WHERE email=%s",
                     (request.form.get("email", "").strip().lower(),), one=True)
        if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
            session.clear()
            session.permanent = True
            session["uid"] = user["id"]
            return redirect(url_for("index"))
        flash("Email or password is incorrect.")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


def read_form():
    f = {k: request.form.get(k, "").strip() for k in ("name", "email", "department", "position")}
    try:
        salary = float(request.form.get("salary", ""))
    except ValueError:
        return None
    if not all(f.values()) or not 0 <= salary < 100000000:
        return None
    return (f["name"], f["email"], f["department"], f["position"], salary)


def listing(emp=None):
    if g.user["role"] not in STAFF:
        return redirect(url_for("profile", emp_id=g.user["employee_id"]))
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "active")
    page = max(request.args.get("page", 1, type=int), 1)
    where, params = "WHERE status=%s", [status]
    if q:
        where += " AND (name LIKE %s OR email LIKE %s OR department LIKE %s OR position LIKE %s)"
        params += [f"%{q}%"] * 4
    rows = query(f"SELECT * FROM employees {where} ORDER BY id DESC LIMIT 11 OFFSET %s",
                 params + [(page - 1) * 10])
    departments = query("SELECT department, COUNT(*) AS total FROM employees "
                        "WHERE status='active' GROUP BY department ORDER BY total DESC")
    counts = query("SELECT status, COUNT(*) AS total FROM employees GROUP BY status")
    pending = query("SELECT id FROM leaves WHERE status='pending'")
    return render_template("index.html", employees=rows[:10], more=len(rows) > 10, page=page, q=q,
                           status=status, departments=departments, pending=len(pending),
                           counts={c.get("status"): c.get("total") for c in counts}, emp=emp)


@app.route("/")
def index():
    return listing()


@app.route("/edit/<int:emp_id>")
@roles(*STAFF)
def edit_employee(emp_id):
    return listing(query("SELECT * FROM employees WHERE id=%s", (emp_id,), one=True))


@app.route("/add", methods=["POST"])
@roles(*STAFF)
def add_employee():
    data = read_form()
    if data:
        query("INSERT INTO employees (name, email, department, position, salary) VALUES (%s,%s,%s,%s,%s)", data)
        audit(f"Added employee {data[0]}")
        flash("Employee saved.")
    else:
        flash("Fill every field and enter a valid salary.")
    return redirect(url_for("index"))


@app.route("/update/<int:emp_id>", methods=["POST"])
@roles(*STAFF)
def update_employee(emp_id):
    data = read_form()
    if data:
        query("UPDATE employees SET name=%s, email=%s, department=%s, position=%s, salary=%s WHERE id=%s",
              data + (emp_id,))
        audit(f"Updated employee #{emp_id}")
        flash("Employee updated.")
    else:
        flash("Fill every field and enter a valid salary.")
    return redirect(url_for("index"))


@app.route("/delete/<int:emp_id>", methods=["POST"])
@roles(*STAFF)
def delete_employee(emp_id):
    query("UPDATE employees SET status=IF(status='active','inactive','active') WHERE id=%s", (emp_id,))
    audit(f"Changed status of employee #{emp_id}")
    return redirect(url_for("index"))


@app.route("/employee/<int:emp_id>")
def profile(emp_id):
    if g.user["role"] not in STAFF and g.user["employee_id"] != emp_id:
        abort(403)
    emp = query("SELECT * FROM employees WHERE id=%s", (emp_id,), one=True) or abort(404)
    month = request.args.get("month") or datetime.now(IST).strftime("%Y-%m")
    days = query("SELECT * FROM attendance WHERE employee_id=%s AND DATE_FORMAT(day,'%%Y-%%m')=%s ORDER BY day DESC",
                 (emp_id, month))
    leaves = query("SELECT * FROM leaves WHERE employee_id=%s ORDER BY id DESC", (emp_id,))
    account = query("SELECT role FROM users WHERE employee_id=%s", (emp_id,), one=True)
    return render_template("profile.html", emp=emp, days=days, month=month, leaves=leaves,
                           account=account, balance=balance(emp_id, datetime.now(IST).year))


@app.route("/account/<int:emp_id>", methods=["POST"])
@roles("admin")
def create_account(emp_id):
    emp = query("SELECT email FROM employees WHERE id=%s", (emp_id,), one=True) or abort(404)
    password, role = request.form.get("password", ""), request.form.get("role")
    if len(password) < 8 or role not in ("employee", "hr"):
        flash("Use a password of at least 8 characters.")
    else:
        try:
            query("INSERT INTO users (email, password_hash, role, employee_id) VALUES (%s,%s,%s,%s)",
                  (emp["email"].lower(), generate_password_hash(password), role, emp_id))
            audit(f"Created {role} login for employee #{emp_id}")
            flash("Login created.")
        except pymysql.err.IntegrityError:
            flash("A login with this email already exists.")
    return redirect(url_for("profile", emp_id=emp_id))


@app.route("/password", methods=["GET", "POST"])
def change_password():
    if request.method == "POST":
        current, new = request.form.get("current", ""), request.form.get("password", "")
        row = query("SELECT password_hash FROM users WHERE id=%s", (g.user["id"],), one=True)
        if not row or not check_password_hash(row["password_hash"], current):
            flash("Current password is incorrect.")
        elif len(new) < 8 or new != request.form.get("confirm"):
            flash("New passwords must match and have at least 8 characters.")
        else:
            query("UPDATE users SET password_hash=%s WHERE id=%s", (generate_password_hash(new), g.user["id"]))
            audit("Changed own password")
            flash("Password changed.")
    return render_template("password.html")


@app.route("/reset-password/<int:emp_id>", methods=["POST"])
@roles("admin")
def reset_password(emp_id):
    password = request.form.get("password", "")
    if len(password) < 8:
        flash("Use a password of at least 8 characters.")
    elif query("UPDATE users SET password_hash=%s WHERE employee_id=%s",
               (generate_password_hash(password), emp_id)):
        audit(f"Reset password for employee #{emp_id}")
        flash("Password reset.")
    return redirect(url_for("profile", emp_id=emp_id))


@app.route("/attendance", methods=["POST"])
def attendance():
    emp_id = g.user["employee_id"] or abort(403)
    now = datetime.now(IST)
    day, clock = now.date(), now.strftime("%H:%M:%S")
    if request.form.get("action") == "in":
        changed = query("INSERT IGNORE INTO attendance (employee_id, day, check_in) VALUES (%s,%s,%s)",
                        (emp_id, day, clock))
    else:
        changed = query("UPDATE attendance SET check_out=%s WHERE employee_id=%s AND day=%s AND check_out IS NULL",
                        (clock, emp_id, day))
    flash("Attendance recorded." if changed else "Nothing to record for today.")
    return redirect(url_for("profile", emp_id=emp_id))


def balance(emp_id, year):
    row = query("SELECT COALESCE(SUM(days),0) AS used FROM leaves "
                "WHERE employee_id=%s AND status='approved' AND YEAR(start_date)=%s", (emp_id, year), one=True)
    return YEARLY_LEAVE - int(row["used"])


@app.route("/leave", methods=["POST"])
def apply_leave():
    emp_id = g.user["employee_id"] or abort(403)
    try:
        start = date.fromisoformat(request.form["start"])
        end = date.fromisoformat(request.form["end"])
    except (KeyError, ValueError):
        abort(400)
    days, reason = (end - start).days + 1, request.form.get("reason", "").strip()[:255]
    overlap = query("SELECT id FROM leaves WHERE employee_id=%s AND status<>'rejected' "
                    "AND start_date<=%s AND end_date>=%s", (emp_id, end, start))
    if days < 1 or start.year != end.year or not reason or overlap or days > balance(emp_id, start.year):
        flash("Check the dates, reason and balance. Dates cannot overlap or cross a year.")
    else:
        query("INSERT INTO leaves (employee_id, start_date, end_date, days, reason) VALUES (%s,%s,%s,%s,%s)",
              (emp_id, start, end, days, reason))
        flash("Leave request sent.")
    return redirect(url_for("profile", emp_id=emp_id))


@app.route("/leaves")
@roles(*STAFF)
def leave_requests():
    rows = query("SELECT l.*, e.name FROM leaves l JOIN employees e ON e.id=l.employee_id "
                 "ORDER BY l.status='pending' DESC, l.id DESC LIMIT 100")
    return render_template("table.html", title="Leave requests", rows=rows,
                           columns=["name", "start_date", "end_date", "days", "reason", "status"], decide=True)


@app.route("/leave/<int:leave_id>/<any(approved,rejected):decision>", methods=["POST"])
@roles(*STAFF)
def decide_leave(leave_id, decision):
    row = query("SELECT * FROM leaves WHERE id=%s AND status='pending'", (leave_id,), one=True) or abort(404)
    if row["employee_id"] == g.user["employee_id"]:
        flash("Someone else must decide your own leave.")
    elif decision == "approved" and row["days"] > balance(row["employee_id"], row["start_date"].year):
        flash("Not enough leave balance.")
    else:
        query("UPDATE leaves SET status=%s WHERE id=%s AND status='pending'", (decision, leave_id))
        audit(f"Leave #{leave_id} {decision}")
    return redirect(url_for("leave_requests"))


@app.route("/audit")
@roles("admin")
def audit_log():
    rows = query("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 200")
    return render_template("table.html", title="Audit log", rows=rows,
                           columns=["created_at", "actor", "action"], decide=False)


@app.route("/export.csv")
@roles(*STAFF)
def export():
    columns = ["id", "name", "email", "department", "position", "salary", "status"]
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(columns)
    for row in query("SELECT * FROM employees ORDER BY id"):
        cells = [str(row[c]) for c in columns]
        writer.writerow(["'" + v if v.startswith(("=", "+", "-", "@")) else v for v in cells])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=employees.csv"})


@app.route("/health")
def health():
    try:
        get_connection().close()
        return {"status": "healthy", "database": "connected"}, 200
    except Exception:
        app.logger.exception("Health check failed")
        return {"status": "unhealthy"}, 503


if __name__ == "__main__":
    initialize_database()
    app.run(host="0.0.0.0", port=5000)
