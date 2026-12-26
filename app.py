import hashlib
import os
from urllib.parse import quote

import psycopg2
import streamlit as st
from fpdf import FPDF

st.set_page_config(page_title="Tuition Manager")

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
    st.title("Tuition Manager")
    login_tab, signup_tab = st.tabs(["Login", "Sign Up"])

    with login_tab:
        u = st.text_input("Username", key="login_user").strip()
        p = st.text_input("Password", type="password", key="login_pass")
        if st.button("Login"):
            row = run("SELECT salt, password_hash FROM users WHERE username = %s", (u,), fetch="one")
            if row and hash_password(p, row[0]) == row[1]:
                st.session_state.user = u
                st.rerun()
            else:
                st.error("Invalid username or password")

    with signup_tab:
        new_user = st.text_input("Choose a username", key="signup_user").strip()
        new_pass = st.text_input("Choose a password (minimum 8 characters)", type="password", key="signup_pass")
        if st.button("Create Account"):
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
    st.stop()

tutor = st.session_state.user

st.sidebar.write(f"Logged in as {tutor}")
if st.sidebar.button("Logout"):
    st.session_state.user = None
    st.rerun()

st.title("Tuition Manager")
tab1, tab2, tab3, tab4 = st.tabs(["Students", "Attendance", "Fees", "Marks"])

# ---------- Students ----------
with tab1:
    with st.form("add_student", clear_on_submit=True):
        name = st.text_input("Student Name")
        class_name = st.text_input("Class")
        fees = st.number_input("Monthly Fees (₹)", min_value=0, step=100)
        submitted = st.form_submit_button("Add Student")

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
    st.dataframe([{"Name": r[0], "Class": r[1], "Fees": r[2]} for r in rows])

    st.subheader("Edit Student")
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
            save = st.form_submit_button("Save Changes")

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

    st.subheader("Remove Student")
    if names:
        remove = st.selectbox("Student to remove", names)
        confirm = st.checkbox(f"Yes, delete all records of {remove}")

        if st.button("Delete Student") and confirm:
            run_many([(f"DELETE FROM {table} WHERE name = %s AND tutor = %s", (remove, tutor))
                      for table in ["students", "attendance", "payments", "marks"]])
            st.rerun()

    st.subheader("Remove Duplicate")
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
    date = st.date_input("Date")
    present = st.multiselect("Who is present?", names)

    if st.button("Save Attendance"):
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
    st.dataframe([{"Name": r[0], "Status": r[1]} for r in records])

    st.subheader(f"Monthly Attendance: {date.strftime('%B %Y')}")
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
    months = ["January", "February", "March", "April", "May", "June", "July",
              "August", "September", "October", "November", "December"]
    month = st.selectbox("Month", months)
    year = st.selectbox("Year", [2026, 2027])
    period = f"{month} {year}"

    student = st.selectbox("Student", names)
    if st.button("Mark as Paid") and student:
        run_many([
            ("DELETE FROM payments WHERE month = %s AND name = %s AND tutor = %s",
             (period, student, tutor)),
            ("INSERT INTO payments (tutor, month, name) VALUES (%s, %s, %s)",
             (tutor, period, student)),
        ])
        st.success("Fees marked as paid")

    paid = [r[0] for r in run("SELECT name FROM payments WHERE month = %s AND tutor = %s",
                              (period, tutor), fetch="all")]
    st.dataframe([{"Name": r[0], "Fees": r[2], "Status": "Paid" if r[0] in paid else "Pending"}
                  for r in rows])

    st.subheader(f"Summary: {period}")
    col1, col2, col3 = st.columns(3)
    col1.metric("Total Students", len(rows))
    col2.metric("Fees Collected", f"₹{sum(r[2] or 0 for r in rows if r[0] in paid)}")
    col3.metric("Fees Pending", f"₹{sum(r[2] or 0 for r in rows if r[0] not in paid)}")

    st.subheader("Send Reminder")
    pending_students = [r for r in rows if r[0] not in paid]

    if pending_students:
        choice = st.selectbox("Pending Student", [r[0] for r in pending_students])
        amount = [r[2] for r in pending_students if r[0] == choice][0]
        message = (f"Hello, this is a gentle reminder that {choice}'s tuition fee of "
                   f"₹{amount} for {period} is pending. Thank you.")
        st.text_area("Message", message, disabled=True)
        st.link_button("Send on WhatsApp", "https://wa.me/?text=" + quote(message))
    else:
        st.success("No pending fees for this month")

# ---------- Marks ----------
with tab4:
    who = st.selectbox("Select Student", names)
    test_date = st.date_input("Test Date")
    score = st.number_input("Score (out of 100)", min_value=0, max_value=100)

    if st.button("Save Marks") and who:
        run("INSERT INTO marks (tutor, date, name, score) VALUES (%s, %s, %s, %s)",
            (tutor, str(test_date), who, int(score)))
        st.success("Marks saved successfully")

    data = run("SELECT date, score FROM marks WHERE name = %s AND tutor = %s ORDER BY date",
               (who, tutor), fetch="all")
    if data:
        st.line_chart([{"Date": d[0], "Score": d[1]} for d in data], x="Date", y="Score")

    st.subheader("PDF Report Card")
    if names:
        s = st.selectbox("Student for report", names)
        info = [r for r in rows if r[0] == s][0]
        key = f"{year}-{months.index(month) + 1:02d}%"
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
        for line in ["REPORT CARD", ""] + lines:
            safe = line.encode("latin-1", "replace").decode("latin-1")
            pdf.cell(0, 10, safe, new_x="LMARGIN", new_y="NEXT")

        st.download_button("Download PDF", bytes(pdf.output()),
                           file_name=f"{s}_report.pdf", mime="application/pdf")