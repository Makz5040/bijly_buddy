"""Bijli Buddy - demo web app. Run: streamlit run app.py
Not affiliated with K-Electric. Tariff, schedule and centers are demo data."""
import calendar
import hmac
import os
import sqlite3
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import streamlit as st

DB = os.environ.get("BIJLI_DB", "bijli.db")
PKT = timezone(timedelta(hours=5))
AREAS = ["Gulshan-e-Iqbal", "North Nazimabad", "Korangi", "Malir", "Saddar"]
STATUSES = ["Submitted", "In progress", "Resolved"]

# SAMPLE rates, not the real tariff. Change them in the sidebar to match your bill.
SAMPLE_SLABS = [(100, 20.0), (200, 30.0), (300, 35.0), (700, 45.0), (100000, 55.0)]


def rate_for(units, slabs):
    for limit, rate in slabs:
        if units <= limit:
            return rate
    return slabs[-1][1]


def predict(units_used, days_passed, days_total):
    return units_used / days_passed * days_total


def estimate_bill(units, slabs):
    # Simple model: all units are charged at the rate of the slab the total falls in.
    return units * rate_for(units, slabs)


def days_to_next_slab(units_used, days_passed, slabs):
    daily = units_used / days_passed
    for limit, _ in slabs[:-1]:
        if units_used <= limit:
            return limit, (limit - units_used) / daily if daily > 0 else None
    return None, None


def query(sql, args=()):
    con = sqlite3.connect(DB)
    try:
        with con:
            cur = con.execute(sql, args)
            return cur.fetchall(), cur.lastrowid
    finally:
        con.close()


def init_db():
    query("CREATE TABLE IF NOT EXISTS readings(user TEXT, day TEXT, reading INTEGER, PRIMARY KEY(user, day))")
    query("CREATE TABLE IF NOT EXISTS complaints(id INTEGER PRIMARY KEY, day TEXT, area TEXT, kind TEXT, details TEXT, status TEXT)")
    query("CREATE TABLE IF NOT EXISTS schedule(area TEXT, start TEXT, end TEXT)")
    # Convert statuses saved by the earlier Roman Urdu version.
    for old, new in zip(["Darj ho gayi", "Kaam jari hai", "Hal ho gayi"], STATUSES):
        query("UPDATE complaints SET status=? WHERE status=?", (new, old))
    if not query("SELECT 1 FROM schedule LIMIT 1")[0]:
        for i, area in enumerate(AREAS):
            for h in (9 + i, 17 + i):
                query("INSERT INTO schedule VALUES(?,?,?)", (area, f"{h:02d}:00", f"{h + 1:02d}:00"))


def now():
    return datetime.now(PKT)


def outage_now(rows):
    t = now().strftime("%H:%M")
    return any(s <= t < e for s, e in rows)


def area_schedule(area):
    return query("SELECT start, end FROM schedule WHERE area=? ORDER BY start", (area,))[0]


def history(user):
    rows = query("SELECT day, reading FROM readings WHERE user=? ORDER BY day", (user,))[0]
    return pd.DataFrame(rows, columns=["Date", "Reading"])


def home(user, area, slabs):
    rows = area_schedule(area)
    if outage_now(rows):
        st.error(f"{area}: load-shedding is in progress now (demo schedule).")
    else:
        st.success(f"{area}: power should be on right now (demo schedule).")

    st.subheader("This billing cycle")
    today = now().date()
    month_days = calendar.monthrange(today.year, today.month)[1]
    last = history(user)["Reading"] if user else pd.Series(dtype=int)
    prev = st.number_input("Previous billing reading", 0, value=1000)
    curr = st.number_input("Today's meter reading", 0, value=int(last.iloc[-1]) if len(last) else 1120)
    days = st.number_input("Days since the billing cycle started", 1, 35, value=12)
    total = st.number_input("Days in the billing cycle", 28, 35, value=month_days)

    if curr < prev:
        st.error("Today's reading cannot be lower than the previous reading.")
        return
    if days > total:
        st.error("Days passed cannot be more than the days in the cycle.")
        return
    used = curr - prev
    expected = predict(used, days, total)
    c1, c2, c3 = st.columns(3)
    c1.metric("Units used so far", used)
    c2.metric("Estimated units", f"{expected:.0f}")
    c3.metric("Estimated bill", f"Rs {estimate_bill(expected, slabs):,.0f}")
    limit, left = days_to_next_slab(used, days, slabs)
    if left is not None and left <= total - days:
        st.warning(f"At this rate, you will cross {limit} units in {left:.0f} days.")
        target = max(limit - used, 0) / max(total - days, 1)
        st.info(f"To stay within {limit} units, use no more than {target:.1f} units per day.")
    else:
        st.success("You are not expected to move into the next slab this cycle.")


def readings_page(user):
    st.subheader("Meter readings and history")
    if not user:
        st.info("First enter your name or nickname in the sidebar.")
        return
    day = st.date_input("Date", now().date(), max_value=now().date())
    value = st.number_input("Meter reading", 0, value=None, step=1)
    if st.button("Save reading"):
        if value is None:
            st.error("Please enter a reading.")
        else:
            d = day.isoformat()
            low = query("SELECT MAX(reading) FROM readings WHERE user=? AND day<?", (user, d))[0][0][0]
            high = query("SELECT MIN(reading) FROM readings WHERE user=? AND day>?", (user, d))[0][0][0]
            if (low is not None and value < low) or (high is not None and value > high):
                st.error("This reading conflicts with an earlier or later reading.")
            else:
                query("INSERT OR REPLACE INTO readings VALUES(?,?,?)", (user, d, int(value)))
                st.success("Reading saved.")
    df = history(user)
    if len(df):
        st.dataframe(df, hide_index=True)
        st.line_chart(df.set_index("Date"))


def complaints_page(area):
    st.subheader("Register a complaint")
    with st.form("complaint", clear_on_submit=True):
        kind = st.selectbox("Type", ["Power outage", "Billing", "Meter", "Hazard / broken wire"])
        details = st.text_area("Details (do not include phone numbers or your full address)", max_chars=500)
        sent = st.form_submit_button("Submit")
    if sent:
        if not details.strip():
            st.error("Please enter the details.")
        else:
            _, cid = query(
                "INSERT INTO complaints(day, area, kind, details, status) VALUES(?,?,?,?,?)",
                (now().date().isoformat(), area, kind, details.strip(), STATUSES[0]))
            st.success(f"Your complaint number is {cid}. Please keep it safe.")
    st.caption("This is a demo; complaints are not sent to K-Electric. In an emergency, call the K-Electric helpline.")

    st.subheader("Check complaint status")
    cid = st.number_input("Complaint number", 1, value=None, step=1)
    if cid:
        row = query("SELECT day, area, kind, status FROM complaints WHERE id=?", (int(cid),))[0]
        if row:
            day, c_area, kind, status = row[0]
            st.info(f"{kind}, {c_area}, {day}: {status}")
            st.progress((STATUSES.index(status) + 1) / len(STATUSES))
        else:
            st.warning("No complaint found with this number.")


def schedule_page(area):
    st.subheader(f"Load-shedding schedule: {area}")
    st.warning("Demo data. Confirm the actual schedule with K-Electric.")
    st.table(pd.DataFrame(area_schedule(area), columns=["Start", "End"]))


def centers_page():
    st.subheader("Customer centers (demo)")
    st.warning("These are fictional locations, for demonstration only.")
    df = pd.DataFrame(
        [["Demo Center A", "Gulshan-e-Iqbal", 24.92, 67.09],
         ["Demo Center B", "North Nazimabad", 24.94, 67.04],
         ["Demo Center C", "Korangi", 24.83, 67.13]],
        columns=["Center", "Area", "lat", "lon"])
    st.map(df)
    st.dataframe(df[["Center", "Area"]], hide_index=True)


def appliances_page():
    st.subheader("Appliance calculator")
    default = pd.DataFrame(
        [["AC", 1500, 1, 6], ["Fridge", 200, 1, 12], ["Fan", 80, 3, 14],
         ["Water motor", 750, 1, 1], ["Iron", 1000, 1, 0.5], ["LED bulb", 12, 6, 6]],
        columns=["Appliance", "Watts", "Quantity", "Hours/day"])
    df = st.data_editor(default, num_rows="dynamic").dropna()
    if not df.empty:
        df["Units/month"] = df["Watts"] * df["Quantity"] * df["Hours/day"] * 30 / 1000
        df = df.sort_values("Units/month", ascending=False)
        st.bar_chart(df.set_index("Appliance")["Units/month"])
        st.metric("Total units/month", f"{df['Units/month'].sum():.0f}")
        st.info(f"Highest consumption: {df.iloc[0]['Appliance']}")


def admin_page():
    st.subheader("Admin dashboard")
    secret = os.environ.get("BIJLI_ADMIN_PASSWORD", "")
    if not secret:
        st.info("Admin is disabled. Set BIJLI_ADMIN_PASSWORD and restart the app.")
        return
    typed = st.text_input("Password", type="password")
    if not hmac.compare_digest(typed.encode(), secret.encode()):
        return
    rows = query("SELECT id, day, area, kind, details, status FROM complaints ORDER BY id DESC")[0]
    st.dataframe(pd.DataFrame(rows, columns=["No.", "Date", "Area", "Type", "Details", "Status"]), hide_index=True)
    if rows:
        cid = st.selectbox("Complaint number", [r[0] for r in rows])
        status = st.selectbox("New status", STATUSES)
        if st.button("Update status"):
            query("UPDATE complaints SET status=? WHERE id=?", (status, cid))
            st.rerun()

    st.subheader("Add a schedule slot")
    area = st.selectbox("Area", AREAS, key="admin_area")
    start = st.time_input("Start")
    end = st.time_input("End")
    if st.button("Add slot"):
        if start >= end:
            st.error("End time must be after start time.")
        else:
            query("INSERT INTO schedule VALUES(?,?,?)", (area, f"{start:%H:%M}", f"{end:%H:%M}"))
            st.success("Slot added.")


def main():
    st.set_page_config(page_title="Bijli Buddy", page_icon="⚡")
    init_db()
    st.title("⚡ Bijli Buddy")
    st.caption("Demo app. Not affiliated with K-Electric.")

    with st.sidebar:
        user = st.text_input("Your name / nickname").strip().lower()
        area = st.selectbox("Area", AREAS)
        page = st.radio("Menu", ["Home", "Readings", "Complaints", "Load-shedding",
                                 "Appliances", "Centers", "Admin"])
        with st.expander("Tariff (sample rates)"):
            slabs = []
            for limit, rate in SAMPLE_SLABS:
                label = f"Up to {limit} units" if limit < 100000 else "Above 700 units"
                slabs.append((limit, st.number_input(label, 0.0, value=rate, step=1.0)))

    if page == "Home":
        home(user, area, slabs)
    elif page == "Readings":
        readings_page(user)
    elif page == "Complaints":
        complaints_page(area)
    elif page == "Load-shedding":
        schedule_page(area)
    elif page == "Appliances":
        appliances_page()
    elif page == "Centers":
        centers_page()
    else:
        admin_page()


if __name__ == "__main__":
    main()
