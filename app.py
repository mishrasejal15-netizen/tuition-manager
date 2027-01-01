import hashlib
import html
import os
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import pandas as pd
import psycopg2
import streamlit as st
from fpdf import FPDF

# ---------- Brand settings (edit these to change the look and wording) ----------
APP_NAME = "TutorDesk"
TAGLINE = "Run your tuition, effortlessly."
BUILT_BY = "Sejal"
APP_URL = "https://tuition-manager-behlmmfgzu9vqofrsrjpou.streamlit.app/"

st.set_page_config(page_title=APP_NAME, page_icon="🎓", layout="wide")

IST = timezone(timedelta(hours=5, minutes=30))
now = datetime.now(IST)

MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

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


def topbar():
    st.markdown(
        f'<div class="topbar"><div class="logo">T</div><div class="name">{APP_NAME}</div></div>',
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


def new_student_code(name):
    prefix = "".join(ch for ch in name.upper() if "A" <= ch <= "Z")[:3].ljust(3, "X")
    while True:
        code = prefix + "-" + "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
        if not run("SELECT 1 FROM students WHERE student_code = %s", (code,), fetch="one"):
            return code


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
    run("CREATE TABLE IF NOT EXISTS subjects ("
        "id SERIAL PRIMARY KEY, tutor TEXT NOT NULL, name TEXT NOT NULL, subject TEXT NOT NULL, "
        "total_lessons INTEGER NOT NULL DEFAULT 0, completed_lessons INTEGER NOT NULL DEFAULT 0)")
    run("CREATE TABLE IF NOT EXISTS tutor_settings ("
        "tutor TEXT PRIMARY KEY, salt TEXT NOT NULL, password_hash TEXT NOT NULL)")
    # Student IDs: add the column, give every existing student an ID, then make IDs unique
    run("ALTER TABLE students ADD COLUMN IF NOT EXISTS student_code TEXT")
    for student_id, student_name in run(
            "SELECT id, name FROM students WHERE student_code IS NULL", fetch="all"):
        run("UPDATE students SET student_code = %s WHERE id = %s",
            (new_student_code(student_name), student_id))
    run("CREATE UNIQUE INDEX IF NOT EXISTS students_code_unique ON students (student_code)")
    return True


init_db()


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 100000).hex()


def logout():
    st.session_state.user = None
    st.session_state.student_code = None
    st.rerun()


for state_key in ("user", "student_code"):
    if state_key not in st.session_state:
        st.session_state[state_key] = None

# ---------- Login / Sign Up ----------
if st.session_state.user is None and st.session_state.student_code is None:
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
        teacher_tab, student_tab, signup_tab = st.tabs(
            ["Teacher log in", "Student log in", "Create teacher account"])

        with teacher_tab:
            u = st.text_input("Username", key="login_user").strip()
            p = st.text_input("Password", type="password", key="login_pass")
            if st.button("Log in", type="primary", key="teacher_login"):
                row = run("SELECT salt, password_hash FROM users WHERE username = %s", (u,), fetch="one")
                if row and hash_password(p, row[0]) == row[1]:
                    st.session_state.user = u
                    st.rerun()
                else:
                    st.error("Invalid username or password")

        with student_tab:
            sid = st.text_input("Student ID", key="student_id_input").strip().upper()
            spw = st.text_input("Password", type="password", key="student_pass_input")
            st.caption("Your teacher will share your Student ID and the student password. "
                       "You can view your details but not change them.")
            if st.button("Log in", type="primary", key="student_login"):
                record = run("SELECT tutor FROM students WHERE student_code = %s", (sid,), fetch="one")
                config = run("SELECT salt, password_hash FROM tutor_settings WHERE tutor = %s",
                             (record[0],), fetch="one") if record else None
                if record and config and hash_password(spw, config[0]) == config[1]:
                    st.session_state.student_code = sid
                    st.rerun()
                else:
                    st.error("Invalid Student ID or password")

        with signup_tab:
            new_user = st.text_input("Choose a username", key="signup_user").strip()
            new_pass = st.text_input("Choose a password (minimum 8 characters)", type="password",
                                     key="signup_pass")
            if st.button("Create account", type="primary", key="teacher_signup"):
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

# ======================================================================
# STUDENT VIEW (read-only)
# ======================================================================
if st.session_state.student_code is not None:
    info = run("SELECT tutor, name, class_name, fees FROM students WHERE student_code = %s",
               (st.session_state.student_code,), fetch="one")
    if not info:
        logout()
    s_tutor, s_name, s_class, s_fees = info
    s_fees = s_fees or 0

    st.sidebar.markdown(f"Logged in as **{html.escape(s_name)}**")
    if st.sidebar.button("Log out"):
        logout()

    topbar()
    st.markdown(
        f'<div class="greet"><h2>Hello, {html.escape(s_name)}</h2>'
        f'<p>{html.escape(s_class or "")} {"" if not s_class else "&nbsp;|&nbsp;"}'
        f'{now.strftime("%A, %d %B %Y")}</p></div>',
        unsafe_allow_html=True)

    current_period = f"{MONTHS[now.month - 1]} {now.year}"
    paid_this_month = bool(run(
        "SELECT 1 FROM payments WHERE tutor = %s AND name = %s AND month = %s",
        (s_tutor, s_name, current_period), fetch="one"))
    month_key = f"{now.year}-{now.month:02d}%"
    a_total, a_came = run(
        "SELECT COUNT(*), SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END) "
        "FROM attendance WHERE tutor = %s AND name = %s AND date LIKE %s",
        (s_tutor, s_name, month_key), fetch="one")
    a_came = int(a_came or 0)
    last_mark = run("SELECT date, score FROM marks WHERE tutor = %s AND name = %s "
                    "ORDER BY date DESC LIMIT 1", (s_tutor, s_name), fetch="one")
    l_total, l_done = run(
        "SELECT COALESCE(SUM(total_lessons), 0), COALESCE(SUM(completed_lessons), 0) "
        "FROM subjects WHERE tutor = %s AND name = %s", (s_tutor, s_name), fetch="one")

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        stat_card("Fees this month", "Paid" if paid_this_month else "Pending",
                  "#4ADE80" if paid_this_month else "#F87171", f"₹{s_fees} for {current_period}")
    with k2:
        if a_total:
            stat_card("Attendance this month", f"{round(a_came * 100 / a_total)}%", "#14B8A6",
                      f"{a_came} of {a_total} days")
        else:
            stat_card("Attendance this month", "No record", "#1F2D45")
    with k3:
        if last_mark:
            stat_card("Latest score", f"{last_mark[1]} / 100", "#14B8A6", f"on {last_mark[0]}")
        else:
            stat_card("Latest score", "No tests yet", "#1F2D45")
    with k4:
        if l_total:
            stat_card("Lessons completed", f"{l_done} / {l_total}", "#14B8A6",
                      f"{round(l_done * 100 / l_total)}% of the syllabus")
        else:
            stat_card("Lessons completed", "Not set", "#1F2D45")

    st.write("")
    sv_fees, sv_att, sv_marks, sv_subjects = st.tabs(["Fees", "Attendance", "Marks", "Subjects"])

    with sv_fees:
        years = list(range(2026, max(now.year, 2026) + 2))
        fee_year = st.selectbox("Year", years, index=years.index(now.year) if now.year in years else 0,
                                key="sv_fee_year")
        paid_periods = {r[0] for r in run(
            "SELECT month FROM payments WHERE tutor = %s AND name = %s", (s_tutor, s_name), fetch="all")}
        fee_rows = []
        for i, month_name in enumerate(MONTHS):
            label = f"{month_name} {fee_year}"
            if label in paid_periods:
                status = "🟢 Paid"
            elif (fee_year, i + 1) > (now.year, now.month):
                status = "Upcoming"
            else:
                status = "🔴 Pending"
            fee_rows.append({"Month": month_name, "Fees": f"₹{s_fees}", "Status": status})
        st.dataframe(fee_rows)

    with sv_att:
        att_year_col, att_month_col = st.columns(2)
        years = list(range(2026, max(now.year, 2026) + 2))
        att_year = att_year_col.selectbox("Year", years,
                                          index=years.index(now.year) if now.year in years else 0,
                                          key="sv_att_year")
        att_month = att_month_col.selectbox("Month", MONTHS, index=now.month - 1, key="sv_att_month")
        key = f"{att_year}-{MONTHS.index(att_month) + 1:02d}%"
        days = run("SELECT date, status FROM attendance WHERE tutor = %s AND name = %s AND date LIKE %s "
                   "ORDER BY date", (s_tutor, s_name, key), fetch="all")
        if days:
            came = sum(1 for d in days if d[1] == "Present")
            st.markdown(f"**Attendance: {round(came * 100 / len(days))}%** ({came} of {len(days)} days)")
            st.dataframe([{"Date": d[0], "Status": "🟢 Present" if d[1] == "Present" else "🔴 Absent"}
                          for d in days])
        else:
            st.info("No attendance saved for this month")

    with sv_marks:
        scores = run("SELECT date, score FROM marks WHERE tutor = %s AND name = %s ORDER BY date",
                     (s_tutor, s_name), fetch="all")
        if scores:
            st.line_chart([{"Date": d[0], "Score": d[1]} for d in scores], x="Date", y="Score")
            st.dataframe([{"Date": d[0], "Score": f"{d[1]} / 100"} for d in reversed(scores)])
        else:
            st.info("No test scores yet")

    with sv_subjects:
        subject_rows = run(
            "SELECT subject, total_lessons, completed_lessons FROM subjects "
            "WHERE tutor = %s AND name = %s ORDER BY id", (s_tutor, s_name), fetch="all")
        if subject_rows:
            st.dataframe(
                [{"Subject": r[0], "Total lessons": r[1], "Completed": r[2],
                  "Remaining": max(r[1] - r[2], 0),
                  "Progress": round(r[2] * 100 / r[1]) if r[1] else 0} for r in subject_rows],
                column_config={"Progress": st.column_config.ProgressColumn(
                    "Progress", min_value=0, max_value=100, format="%d%%")})
        else:
            st.info("Your teacher has not added subjects yet")

    footer()
    st.stop()

# ======================================================================
# TEACHER VIEW (admin: can edit everything)
# ======================================================================
tutor = st.session_state.user

st.sidebar.markdown(f"Logged in as **{html.escape(tutor)}**")
if st.sidebar.button("Log out"):
    logout()

topbar()

tab_home, tab1, tab2, tab3, tab4, tab5 = st.tabs(
    ["Home", "Students", "Attendance", "Fees", "Marks", "Subjects"])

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
            run("INSERT INTO students (tutor, name, class_name, fees, student_code) "
                "VALUES (%s, %s, %s, %s, %s)",
                (tutor, name.strip(), class_name, int(fees), new_student_code(name)))
            st.success("Student added successfully")

    rows = run("SELECT name, class_name, fees, student_code FROM students WHERE tutor = %s ORDER BY name",
               (tutor,), fetch="all")
    names = [r[0] for r in rows]
    if rows:
        st.dataframe([{"Name": r[0], "Class": r[1], "Fees": r[2], "Student ID": r[3]} for r in rows])
    else:
        st.info("No students yet. Add your first student above.")

    st.subheader("Student access")
    has_password = bool(run("SELECT 1 FROM tutor_settings WHERE tutor = %s", (tutor,), fetch="one"))
    if has_password:
        st.caption("A student password is set. Students log in with their Student ID and this password. "
                   "They can only view their own details.")
    else:
        st.warning("Set a student password so your students can log in and view their details.")

    with st.form("student_password_form", clear_on_submit=True):
        new_student_password = st.text_input("Student password (the same for all your students)",
                                             type="password")
        save_password = st.form_submit_button("Save student password")
    if save_password:
        if len(new_student_password) < 6:
            st.error("Use at least 6 characters")
        else:
            salt = os.urandom(16).hex()
            run("INSERT INTO tutor_settings (tutor, salt, password_hash) VALUES (%s, %s, %s) "
                "ON CONFLICT (tutor) DO UPDATE SET salt = EXCLUDED.salt, "
                "password_hash = EXCLUDED.password_hash",
                (tutor, salt, hash_password(new_student_password, salt)))
            st.success("Student password saved")
            st.rerun()

    if rows:
        share_name = st.selectbox("Send login details to", names, key="share_student")
        share_row = [r for r in rows if r[0] == share_name][0]
        share_message = (f"Hello, here are {share_name}'s {APP_NAME} login details. "
                         f"Student ID: {share_row[3]}. Open {APP_URL} and choose Student log in. "
                         f"I will share the password separately.")
        st.link_button("Share Student ID on WhatsApp", "https://wa.me/?text=" + quote(share_message))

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
                for table in ["attendance", "payments", "marks", "subjects"]:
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
                      for table in ["students", "attendance", "payments", "marks", "subjects"]])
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
        lesson_rows = run(
            "SELECT subject, total_lessons, completed_lessons FROM subjects "
            "WHERE name = %s AND tutor = %s ORDER BY id", (s, tutor), fetch="all")

        lines = [
            f"Name: {s}",
            f"Class: {info[1] or ''}",
            f"Month: {period}",
            f"Attendance: {came} / {total} days" if total else "Attendance: No record",
            f"Fees: Rs. {info[2] or 0} ({'Paid' if s in paid else 'Pending'})",
            "Test Scores:",
        ] + ([f"  {d}:  {m} / 100" for d, m in tests] or ["  No tests this month"])
        if lesson_rows:
            lines.append("Lessons Completed:")
            lines += [f"  {sub}:  {done} / {tot}" for sub, tot, done in lesson_rows]

        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("Helvetica", size=14)
        for line in [f"{APP_NAME} - REPORT CARD", ""] + lines:
            safe = line.encode("latin-1", "replace").decode("latin-1")
            pdf.cell(0, 10, safe, new_x="LMARGIN", new_y="NEXT")

        st.download_button("Download PDF", bytes(pdf.output()),
                           file_name=f"{s}_report.pdf", mime="application/pdf")

# ---------- Subjects (lesson tracker) ----------
with tab5:
    if "subjects_msg" in st.session_state:
        st.success(st.session_state.pop("subjects_msg"))
    if "subjects_version" not in st.session_state:
        st.session_state["subjects_version"] = 0

    if not names:
        st.info("Add a student first, then track their subjects here.")
    else:
        subj_student = st.selectbox("Student", names, key="subjects_student")
        saved = run("SELECT subject, total_lessons, completed_lessons FROM subjects "
                    "WHERE tutor = %s AND name = %s ORDER BY id", (tutor, subj_student), fetch="all")
        table = pd.DataFrame(saved, columns=["Subject", "Total lessons", "Completed lessons"])
        st.caption("Add a row for each subject. Enter how many lessons there are in total and how many "
                   "are completed so far. Use the plus row at the bottom to add a subject.")
        edited = st.data_editor(
            table, num_rows="dynamic", hide_index=True,
            key=f"subjects_{subj_student}_{st.session_state['subjects_version']}",
            column_config={
                "Subject": st.column_config.TextColumn("Subject", required=True),
                "Total lessons": st.column_config.NumberColumn("Total lessons", min_value=0, step=1,
                                                               format="%d"),
                "Completed lessons": st.column_config.NumberColumn("Completed lessons", min_value=0,
                                                                   step=1, format="%d"),
            })

        if st.button("Save subjects", type="primary"):
            cleaned, seen, problem = [], set(), None
            for _, row in edited.iterrows():
                subject = "" if pd.isna(row["Subject"]) else str(row["Subject"]).strip()
                total_l = 0 if pd.isna(row["Total lessons"]) else int(row["Total lessons"])
                done_l = 0 if pd.isna(row["Completed lessons"]) else int(row["Completed lessons"])
                if not subject and not total_l and not done_l:
                    continue
                if not subject:
                    problem = "Every row needs a subject name"
                elif subject.lower() in seen:
                    problem = f"{subject} is listed twice"
                elif done_l > total_l:
                    problem = f"Completed lessons cannot be more than total lessons for {subject}"
                seen.add(subject.lower())
                cleaned.append((subject, total_l, done_l))
            if problem:
                st.error(problem)
            else:
                statements = [("DELETE FROM subjects WHERE tutor = %s AND name = %s",
                               (tutor, subj_student))]
                for subject, total_l, done_l in cleaned:
                    statements.append((
                        "INSERT INTO subjects (tutor, name, subject, total_lessons, completed_lessons) "
                        "VALUES (%s, %s, %s, %s, %s)", (tutor, subj_student, subject, total_l, done_l)))
                run_many(statements)
                st.session_state["subjects_version"] += 1
                st.session_state["subjects_msg"] = "Subjects saved successfully"
                st.rerun()

        if saved:
            st.subheader("Progress")
            st.dataframe(
                [{"Subject": r[0], "Total lessons": r[1], "Completed": r[2],
                  "Remaining": max(r[1] - r[2], 0),
                  "Progress": round(r[2] * 100 / r[1]) if r[1] else 0} for r in saved],
                column_config={"Progress": st.column_config.ProgressColumn(
                    "Progress", min_value=0, max_value=100, format="%d%%")})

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
