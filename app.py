import hashlib
import html
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import psycopg2
import streamlit as st
from fpdf import FPDF

# ---------- Brand settings (edit these to change the look and wording) ----------
APP_NAME = "TutorDesk"
TAGLINE = "Run your tuition, effortlessly."
BUILT_BY = "Sejal"

st.set_page_config(page_title=APP_NAME, page_icon="🎓", layout="wide")

IST = timezone(timedelta(hours=5, minutes=30))
now = datetime.now(IST)

MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]

STYLE = """
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;700&family=Sora:wght@600;800&display=swap');

.stApp { font-family: 'DM Sans', sans-serif; }
h1, h2, h3, .brand-word, .greet h2, .stat-value { font-family: 'Sora', sans-serif; letter-spacing: -0.02em; }

#MainMenu, footer { visibility: hidden; }
.block-container { padding-top: 2rem; max-width: 1100px; }

/* Login hero */
.hero { padding: 3.5rem 0 2rem 0; max-width: 760px; margin: 0 auto; }
.logo { width: 56px; height: 56px; border-radius: 14px; background: #14B8A6; color: #0A1320;
        font-family: 'Sora', sans-serif; font-weight: 800; font-size: 30px;
        display: flex; align-items: center; justify-content: center; margin-bottom: 1.4rem; }
.brand-word { font-size: clamp(3rem, 9vw, 5.5rem); font-weight: 800; line-height: 1; margin: 0; color: #E8EEF7; }
.brand-word span { color: #14B8A6; }
.tagline { font-size: 1.35rem; color: #8FA1BC; margin: 1rem 0 0 0; }
.promise { font-size: 1rem; color: #8FA1BC; margin: 0.6rem 0 0 0; max-width: 520px; line-height: 1.6; }

/* Top bar after login */
.topbar { display: flex; align-items: center; gap: 12px; margin-bottom: 1rem; }
.topbar .logo { width: 36px; height: 36px; border-radius: 10px; font-size: 19px; margin: 0; }
.topbar .name { font-family: 'Sora', sans-serif; font-weight: 800; font-size: 1.25rem; color: #E8EEF7; }

/* Home */
.greet h2 { font-size: 2rem; margin: 0.4rem 0 0 0; }
.greet p { color: #8FA1BC; margin: 0.3rem 0 1.4rem 0; }

/* Stat cards: flat panels, status colour on the left edge */
.stat-card { background: #101C2E; border: 1px solid #1F2D45; border-radius: 12px; padding: 1.1rem 1.2rem; }
.stat-label { color: #8FA1BC; font-size: 0.92rem; margin-bottom: 0.35rem; }
.stat-value { color: #E8EEF7; font-size: 2rem; font-weight: 800; }
.stat-note { color: #8FA1BC; font-size: 0.85rem; margin-top: 0.2rem; }

/* Controls */
.stButton > button, .stDownloadButton > button, .stLinkButton > a { border-radius: 10px; font-weight: 700; }
.stTabs [data-baseweb="tab"] { font-weight: 700; }
[data-testid="stSidebar"] { border-right: 1px solid #1F2D45; }

.site-footer { color: #8FA1BC; font-size: 0.85rem; margin-top: 3rem; padding-top: 1rem; border-top: 1px solid #1F2D45; }
</style>
"""
st.markdown(STYLE, unsafe_allow_html=True)


def footer():
    st.markdown(f'<div class="site-footer">{APP_NAME} was built by {html.escape(BUILT_BY)}.</div>',
                unsafe_allow_html=True)


def stat_card(label, value, accent="#1F2D45", note=""):
    note_html = f'<div class="stat-note">{note}</div>' if note else ""
    st.markdown(
        f'<div class="stat-card" style="border-left: 5px solid {accent};">'
        f'<div class="stat-label">{label}</div><div class="stat-value">{value}</div>{note_html}</div>',
        unsafe_allow_html=True)


# ---------- Database setup ----------
try:
    DATABASE_URL = st.secrets["database"]["url"]
except Exception:
    st.error("Database URL not found. Add it to .streamlit/secrets.toml (local) or to the app's Secrets (online).")
    st.stop()


@st.cache_resource
def get_connection():
    return psycopg2.connect(DATABASE_URL)


def _with_connection(action):
    # Retry once with a fresh connection if the database dropped an idle connection
    for attempt in range(2):
        conn = get_connection()
        try:
            result = action(conn)
            conn.commit()
            return result
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            get_connection.clear()
            if attempt == 1:
                raise
        except Exception:
            conn.rollback()
            raise


def run(query, params=(), fetch=None):
    def action(conn):
        with conn.cursor() as cur:
            cur.execute(query, params)
            if fetch == "all":
                return cur.fetchall()
            if fetch == "one":
                return cur.fetchone()
    return _with_connection(action)


def run_many(statements):
    def action(conn):
        with conn.cursor() as cur:
            for query, params in statements:
                cur.execute(query, params)
    return _with_connection(action)


@st.cache_resource
def init_db():
    run("CREATE TABLE IF NOT EXISTS users ("
        "username TEXT PRIMARY KEY, salt TEXT NOT NULL, password_hash TEXT NOT NULL)")
    run("CREATE TABLE IF NOT EXISTS students ("
        "id SERIAL PRIMARY KEY, tutor TEXT NOT NULL, name TEXT NOT NULL, "
        "class_name TEXT, fees INTEGER)")
    run("CREATE TABLE IF NOT EXISTS attendance ("
        "id SERIAL PRIMARY KEY, tutor TEXT NOT NULL, date TEXT NOT NULL, "
        "name TEXT NOT NULL, status TEXT NOT NULL)")
    run("CREATE TABLE IF NOT EXISTS payments ("
        "id SERIAL PRIMARY KEY, tutor TEXT NOT NULL, month TEXT NOT NULL, name TEXT NOT NULL)")
    run("CREATE TABLE IF NOT EXISTS marks ("
        "id SERIAL PRIMARY KEY, tutor TEXT NOT NULL, date TEXT NOT NULL, "
        "name TEXT NOT NULL, score INTEGER NOT NULL)")
    return True


init_db()


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 100000).hex()


if "user" not in st.session_state:
    st.session_state.user = None

# ---------- Login / Sign Up ----------
if st.session_state.user is None:
    st.markdown(
        f'<div class="hero">'
        f'<div class="logo">T</div>'
        f'<h1 class="brand-word">Tutor<span>Desk</span></h1>'
        f'<p class="tagline">{TAGLINE}</p>'
        f'<p class="promise">Keep your students, attendance, fees and report cards in one place, '
        f'and send fee reminders on WhatsApp in a tap.</p>'
        f'</div>',
        unsafe_allow_html=True)

    _, form_col, _ = st.columns([1, 2, 1])
    with form_col:
        login_tab, signup_tab = st.tabs(["Log in", "Create account"])

        with login_tab:
            u = st.text_input("Username", key="login_user").strip()
            p = st.text_input("Password", type="password", key="login_pass")
            if st.button("Log in", type="primary"):
                row = run("SELECT salt, password_hash FROM users WHERE username = %s", (u,), fetch="one")
                if row and hash_password(p, row[0]) == row[1]:
                    st.session_state.user = u
                    st.rerun()
                else:
                    st.error("Invalid username or password")

        with signup_tab:
            new_user = st.text_input("Choose a username", key="signup_user").strip()
            new_pass = st.text_input("Choose a password (minimum 8 characters)", type="password",
                                     key="signup_pass")
            if st.button("Create account", type="primary"):
                if not new_user or len(new_pass) < 8:
                    st.error("Enter a username and a password of at least 8 characters")
                elif run("SELECT 1 FROM users WHERE username = %s", (new_user,), fetch="one"):
                    st.error("Username already taken")
                else:
                    salt = os.urandom(16).hex()
                    created = run(
                        "INSERT INTO users (username, salt, password_hash) VALUES (%s, %s, %s) "
                        "ON CONFLICT (username) DO NOTHING RETURNING username",
                        (new_user, salt, hash_password(new_pass, salt)), fetch="one")
                    if created:
                        st.success("Account created. Please log in.")
                    else:
                        st.error("Username already taken")
    footer()
    st.stop()

tutor = st.session_state.user

st.sidebar.markdown(f"Logged in as **{html.escape(tutor)}**")
if st.sidebar.button("Log out"):
    st.session_state.user = None
    st.rerun()

st.markdown(
    f'<div class="topbar"><div class="logo">T</div><div class="name">{APP_NAME}</div></div>',
    unsafe_allow_html=True)

tab_home, tab1, tab2, tab3, tab4 = st.tabs(["Home", "Students", "Attendance", "Fees", "Marks"])

# ---------- Students ----------
with tab1:
    with st.form("add_student", clear_on_submit=True):
        name = st.text_input("Student Name")
        class_name = st.text_input("Class")
        fees = st.number_input("Monthly Fees (₹)", min_value=0, step=100)
        submitted = st.form_submit_button("Add student")

    if submitted:
        existing = [r[0].strip().lower() for r in
                    run("SELECT name FROM students WHERE tutor = %s", (tutor,), fetch="all")]
        if not name.strip():
            st.error("Please enter the student's name")
        elif name.strip().lower() in existing:
            st.error("A student with this name is already added")
        else:
            run("INSERT INTO students (tutor, name, class_name, fees) VALUES (%s, %s, %s, %s)",
                (tutor, name.strip(), class_name, int(fees)))
            st.success("Student added successfully")

    rows = run("SELECT name, class_name, fees FROM students WHERE tutor = %s ORDER BY name",
               (tutor,), fetch="all")
    names = [r[0] for r in rows]
    if rows:
        st.dataframe([{"Name": r[0], "Class": r[1], "Fees": r[2]} for r in rows])
    else:
        st.info("No students yet. Add your first student above.")

    st.subheader("Edit student")
    if "msg" in st.session_state:
        st.success(st.session_state.pop("msg"))

    if names:
        old = st.selectbox("Student to edit", names)
        current = [r for r in rows if r[0] == old][0]

        with st.form("edit_student"):
            new_name = st.text_input("Name", value=current[0], key=f"name_{old}")
            new_class = st.text_input("Class", value=current[1] or "", key=f"class_{old}")
            new_fees = st.number_input("Fees (₹)", min_value=0, step=100,
                                       value=int(current[2] or 0), key=f"fees_{old}")
            save = st.form_submit_button("Save changes")

        if save:
            new_name = new_name.strip()
            if not new_name:
                st.error("Name cannot be empty")
            elif new_name != old and new_name in names:
                st.error("A student with this name already exists")
            else:
                statements = [(
                    "UPDATE students SET name = %s, class_name = %s, fees = %s "
                    "WHERE name = %s AND tutor = %s",
                    (new_name, new_class, int(new_fees), old, tutor))]
                for table in ["attendance", "payments", "marks"]:
                    statements.append((
                        f"UPDATE {table} SET name = %s WHERE name = %s AND tutor = %s",
                        (new_name, old, tutor)))
                run_many(statements)
                st.session_state["msg"] = "Student updated successfully"
                st.rerun()

    st.subheader("Remove student")
    if names:
        remove = st.selectbox("Student to remove", names)
        confirm = st.checkbox(f"Yes, delete all records of {remove}")

        if st.button("Delete student") and confirm:
            run_many([(f"DELETE FROM {table} WHERE name = %s AND tutor = %s", (remove, tutor))
                      for table in ["students", "attendance", "payments", "marks"]])
            st.rerun()

    st.subheader("Remove duplicate")
    all_rows = run("SELECT id, name, class_name, fees FROM students WHERE tutor = %s ORDER BY id",
                   (tutor,), fetch="all")
    keys = [r[1].strip().lower() for r in all_rows]
    dups = {f"ID {r[0]} | {r[1]} | Class {r[2]} | ₹{r[3]}": r[0]
            for r in all_rows if keys.count(r[1].strip().lower()) > 1}

    if dups:
        pick = st.selectbox("Duplicate entry to remove", list(dups))
        sure = st.checkbox("Yes, remove only this entry", key=f"sure_{dups[pick]}")
        if st.button("Remove this entry") and sure:
            run("DELETE FROM students WHERE id = %s AND tutor = %s", (dups[pick], tutor))
            st.rerun()
    else:
        st.info("No duplicate names found")

# ---------- Attendance ----------
with tab2:
    date = st.date_input("Date", value=now.date())
    present = st.multiselect("Who is present?", names)

    if st.button("Save attendance", type="primary"):
        statements = [("DELETE FROM attendance WHERE date = %s AND tutor = %s", (str(date), tutor))]
        for n in names:
            status = "Present" if n in present else "Absent"
            statements.append((
                "INSERT INTO attendance (tutor, date, name, status) VALUES (%s, %s, %s, %s)",
                (tutor, str(date), n, status)))
        run_many(statements)
        st.success("Attendance saved successfully")

    records = run("SELECT name, status FROM attendance WHERE date = %s AND tutor = %s ORDER BY name",
                  (str(date), tutor), fetch="all")
    st.dataframe([{"Name": r[0], "Status": ("🟢 Present" if r[1] == "Present" else "🔴 Absent")}
                  for r in records])

    st.subheader(f"Monthly attendance: {date.strftime('%B %Y')}")
    report = []
    for n in names:
        total, came = run(
            "SELECT COUNT(*), SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END) "
            "FROM attendance WHERE name = %s AND tutor = %s AND date LIKE %s",
            (n, tutor, date.strftime("%Y-%m") + "%"), fetch="one")
        came = int(came or 0)
        if total:
            report.append({"Name": n, "Present": came, "Total Days": total,
                           "Attendance %": round(came * 100 / total)})

    if report:
        st.dataframe(report)
    else:
        st.info("No attendance saved for this month")

# ---------- Fees ----------
with tab3:
    years = list(range(2026, max(now.year, 2026) + 2))
    pick_month, pick_year = st.columns(2)
    month = pick_month.selectbox("Month", MONTHS, index=now.month - 1)
    year = pick_year.selectbox("Year", years, index=years.index(now.year) if now.year in years else 0)
    period = f"{month} {year}"

    student = st.selectbox("Student", names)
    if st.button("Mark as paid", type="primary") and student:
        run_many([
            ("DELETE FROM payments WHERE month = %s AND name = %s AND tutor = %s",
             (period, student, tutor)),
            ("INSERT INTO payments (tutor, month, name) VALUES (%s, %s, %s)",
             (tutor, period, student)),
        ])
        st.success("Fees marked as paid")

    paid = [r[0] for r in run("SELECT name FROM payments WHERE month = %s AND tutor = %s",
                              (period, tutor), fetch="all")]
    st.dataframe([{"Name": r[0], "Fees": r[2],
                   "Status": "🟢 Paid" if r[0] in paid else "🔴 Pending"} for r in rows])

    st.subheader(f"Summary for {period}")
    c1, c2, c3 = st.columns(3)
    with c1:
        stat_card("Students", len(rows), "#14B8A6")
    with c2:
        stat_card("Fees collected", f"₹{sum(r[2] or 0 for r in rows if r[0] in paid)}", "#4ADE80")
    with c3:
        stat_card("Fees pending", f"₹{sum(r[2] or 0 for r in rows if r[0] not in paid)}", "#F87171")

    st.subheader("Send reminder")
    pending_students = [r for r in rows if r[0] not in paid]

    if pending_students:
        choice = st.selectbox("Pending student", [r[0] for r in pending_students])
        amount = [r[2] for r in pending_students if r[0] == choice][0]
        message = (f"Hello, this is a gentle reminder that {choice}'s tuition fee of "
                   f"₹{amount} for {period} is pending. Thank you.")
        st.text_area("Message", message, disabled=True)
        st.link_button("Send on WhatsApp", "https://wa.me/?text=" + quote(message))
    else:
        st.success("No pending fees for this month")

# ---------- Marks ----------
with tab4:
    who = st.selectbox("Select student", names)
    test_date = st.date_input("Test date", value=now.date())
    score = st.number_input("Score (out of 100)", min_value=0, max_value=100)

    if st.button("Save marks", type="primary") and who:
        run("INSERT INTO marks (tutor, date, name, score) VALUES (%s, %s, %s, %s)",
            (tutor, str(test_date), who, int(score)))
        st.success("Marks saved successfully")

    data = run("SELECT date, score FROM marks WHERE name = %s AND tutor = %s ORDER BY date",
               (who, tutor), fetch="all")
    if data:
        st.line_chart([{"Date": d[0], "Score": d[1]} for d in data], x="Date", y="Score")

    st.subheader("PDF report card")
    if names:
        s = st.selectbox("Student for report", names)
        info = [r for r in rows if r[0] == s][0]
        key = f"{year}-{MONTHS.index(month) + 1:02d}%"
        total, came = run(
            "SELECT COUNT(*), SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END) "
            "FROM attendance WHERE name = %s AND tutor = %s AND date LIKE %s",
            (s, tutor, key), fetch="one")
        came = int(came or 0)
        tests = run(
            "SELECT date, score FROM marks WHERE name = %s AND tutor = %s AND date LIKE %s ORDER BY date",
            (s, tutor, key), fetch="all")

        lines = [
            f"Name: {s}",
            f"Class: {info[1] or ''}",
            f"Month: {period}",
            f"Attendance: {came} / {total} days" if total else "Attendance: No record",
            f"Fees: Rs. {info[2] or 0} ({'Paid' if s in paid else 'Pending'})",
            "Test Scores:",
        ] + ([f"  {d}:  {m} / 100" for d, m in tests] or ["  No tests this month"])

        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("Helvetica", size=14)
        for line in [f"{APP_NAME} - REPORT CARD", ""] + lines:
            safe = line.encode("latin-1", "replace").decode("latin-1")
            pdf.cell(0, 10, safe, new_x="LMARGIN", new_y="NEXT")

        st.download_button("Download PDF", bytes(pdf.output()),
                           file_name=f"{s}_report.pdf", mime="application/pdf")

# ---------- Home (filled last so it always shows fresh numbers) ----------
with tab_home:
    hour = now.hour
    greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
    st.markdown(
        f'<div class="greet"><h2>{greeting}, {html.escape(tutor)}</h2>'
        f'<p>{now.strftime("%A, %d %B %Y")}</p></div>',
        unsafe_allow_html=True)

    if not rows:
        st.info("Welcome to TutorDesk. Open the Students tab and add your first student to get started.")
    else:
        current_period = f"{MONTHS[now.month - 1]} {now.year}"
        paid_now = [r[0] for r in run(
            "SELECT name FROM payments WHERE month = %s AND tutor = %s",
            (current_period, tutor), fetch="all")]
        collected_now = sum(r[2] or 0 for r in rows if r[0] in paid_now)
        pending_now = sum(r[2] or 0 for r in rows if r[0] not in paid_now)
        pending_count = sum(1 for r in rows if r[0] not in paid_now)

        today_total, today_present = run(
            "SELECT COUNT(*), SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END) "
            "FROM attendance WHERE date = %s AND tutor = %s",
            (str(now.date()), tutor), fetch="one")
        today_present = int(today_present or 0)

        h1, h2, h3, h4 = st.columns(4)
        with h1:
            stat_card("Students", len(rows), "#14B8A6")
        with h2:
            stat_card("Collected this month", f"₹{collected_now}", "#4ADE80", current_period)
        with h3:
            stat_card("Pending this month", f"₹{pending_now}", "#F87171",
                      f"{pending_count} student(s) yet to pay")
        with h4:
            if today_total:
                stat_card("Present today", f"{today_present} / {today_total}", "#14B8A6")
            else:
                stat_card("Present today", "Not marked", "#1F2D45", "Mark it in the Attendance tab")

footer()
