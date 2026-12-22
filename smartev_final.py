"""
SmartEV Charge - ONE-FILE backend (Flask + MySQL)  -- FINAL (works with old MySQL servers)

Put in the same folder:
    smartev_final.py
    OOAD_front.html

Run:   pip install flask mysql-connector-python
       python smartev_final.py
Open:  http://localhost:5000
"""
import os
import random
from datetime import datetime
from functools import wraps

import mysql.connector
from flask import Flask, jsonify, request, session, Response
from werkzeug.security import generate_password_hash, check_password_hash

# ================= CONFIG =================
DB_HOST = "127.0.0.1"
DB_PORT = 3306
DB_USER = "root"
DB_PASSWORD = "root123"
DB_NAME = "smartev"
HTML_FILE = "OOAD_front.html"
ADMIN_USER, ADMIN_PASS = "admin", "admin123"
# ==========================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__)
app.secret_key = "change-this-secret-key"


# ---------------------------- DATABASE ----------------------------
def get_conn(with_db=True):
    cfg = dict(host=DB_HOST, port=DB_PORT, user=DB_USER, password=DB_PASSWORD)
    if with_db:
        cfg["database"] = DB_NAME
    last_err = None
    # old MySQL servers don't know utf8mb4, so fall back to utf8 / latin1
    for cs in ("utf8mb4", "utf8", "latin1"):
        try:
            return mysql.connector.connect(charset=cs, **cfg)
        except mysql.connector.errors.ProgrammingError as e:
            if e.errno == 1115:          # unknown character set
                last_err = e
                continue
            raise
    raise last_err


def query(sql, params=(), fetch="all", commit=False):
    conn = get_conn()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute(sql, params)
        result = None
        if fetch == "all":
            result = cur.fetchall()
        elif fetch == "one":
            result = cur.fetchone()
        if commit:
            conn.commit()
        return result
    finally:
        conn.close()


def init_db():
    conn = get_conn(with_db=False)
    cur = conn.cursor()
    cur.execute(f"CREATE DATABASE IF NOT EXISTS `{DB_NAME}`")
    conn.commit()
    conn.close()

    conn = get_conn()
    cur = conn.cursor()
    ddl = [
        """CREATE TABLE IF NOT EXISTS users (
            email VARCHAR(120) PRIMARY KEY,
            full_name VARCHAR(100) NOT NULL,
            phone VARCHAR(30) NOT NULL,
            password_hash VARCHAR(255) NOT NULL,
            default_vehicle VARCHAR(80) DEFAULT 'Tesla Model S',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""",
        """CREATE TABLE IF NOT EXISTS admins (
            username VARCHAR(50) PRIMARY KEY,
            password_hash VARCHAR(255) NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS stations (
            id VARCHAR(20) PRIMARY KEY,
            location VARCHAR(150) NOT NULL,
            type VARCHAR(40) NOT NULL,
            rate VARCHAR(30) NOT NULL,
            status ENUM('Available','Occupied','Maintenance') NOT NULL DEFAULT 'Available',
            speed_kw INT NOT NULL DEFAULT 50)""",
        """CREATE TABLE IF NOT EXISTS bookings (
            id VARCHAR(20) PRIMARY KEY,
            user_email VARCHAR(120) NOT NULL,
            station_id VARCHAR(20) NOT NULL,
            vehicle_model VARCHAR(80) NOT NULL,
            plate_number VARCHAR(30) NOT NULL,
            date_time DATETIME NOT NULL,
            cost DECIMAL(8,2) NOT NULL,
            status ENUM('Confirmed','Completed','Cancelled') NOT NULL DEFAULT 'Confirmed',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_email) REFERENCES users(email) ON DELETE CASCADE ON UPDATE CASCADE,
            FOREIGN KEY (station_id) REFERENCES stations(id) ON DELETE CASCADE ON UPDATE CASCADE,
            INDEX idx_station_time (station_id, date_time))""",
    ]
    for stmt in ddl:
        cur.execute(stmt + " ENGINE=InnoDB")

    cur.execute("SELECT COUNT(*) FROM stations")
    if cur.fetchone()[0] == 0:
        cur.executemany(
            "INSERT INTO stations (id, location, type, rate, status, speed_kw) VALUES (%s,%s,%s,%s,%s,%s)",
            [("CS-101", "Downtown Hub - Bay 1", "Fast DC 50kW", "$0.28/kWh", "Available", 50),
             ("CS-102", "Downtown Hub - Bay 2", "Fast DC 150kW", "$0.35/kWh", "Occupied", 150),
             ("CS-103", "Airport Road - Bay 1", "Level 2 AC 22kW", "$0.20/kWh", "Available", 22)])

    cur.execute("SELECT 1 FROM admins WHERE username=%s", (ADMIN_USER,))
    if not cur.fetchone():
        cur.execute("INSERT INTO admins VALUES (%s,%s)", (ADMIN_USER, generate_password_hash(ADMIN_PASS)))

    cur.execute("SELECT 1 FROM users WHERE email=%s", ("user@smartev.com",))
    if not cur.fetchone():
        cur.execute(
            "INSERT INTO users (email, full_name, phone, password_hash, default_vehicle) VALUES (%s,%s,%s,%s,%s)",
            ("user@smartev.com", "Alex Rivera", "+1 (555) 019-8234",
             generate_password_hash("user123"), "Tesla Model S"))
    conn.commit()
    conn.close()


# ---------------------------- HELPERS ----------------------------
def station_json(r):
    return {"id": r["id"], "location": r["location"], "type": r["type"],
            "rate": r["rate"], "status": r["status"], "speedKw": r["speed_kw"]}


def user_json(r):
    return {"fullName": r["full_name"], "email": r["email"], "phone": r["phone"],
            "defaultVehicle": r["default_vehicle"]}


def booking_json(r):
    return {"id": r["id"], "userEmail": r["user_email"], "userName": r["full_name"],
            "stationId": r["station_id"], "stationLocation": r["location"],
            "stationType": r["type"], "vehicleModel": r["vehicle_model"],
            "plateNumber": r["plate_number"],
            "dateTime": r["date_time"].strftime("%Y-%m-%dT%H:%M"),
            "cost": f"${float(r['cost']):.2f}", "status": r["status"],
            "createdTime": r["created_at"].isoformat()}


BOOKING_SELECT = """SELECT b.*, u.full_name, s.location, s.type FROM bookings b
                    JOIN users u ON u.email=b.user_email
                    JOIN stations s ON s.id=b.station_id"""


def login_required(role=None):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            r = session.get("role")
            if not r or (role and r != role):
                return jsonify({"error": "Not authorized"}), 401
            return fn(*a, **kw)
        return wrapper
    return deco


# ---------------------------- PAGE ----------------------------
@app.route("/")
def index():
    path = os.path.join(BASE_DIR, HTML_FILE)
    if not os.path.exists(path):
        return f"Put {HTML_FILE} in the same folder as this script: {BASE_DIR}", 404
    with open(path, encoding="utf-8") as f:
        html = f.read()
    inject = "<script>\n" + BRIDGE_JS + "\n</script>\n</body>"
    html = html.replace("</body>", inject) if "</body>" in html else html + inject
    return Response(html, mimetype="text/html")


# ---------------------------- AUTH API ----------------------------
@app.get("/api/me")
def me():
    role = session.get("role", "guest")
    user = None
    if role == "user":
        row = query("SELECT * FROM users WHERE email=%s", (session["email"],), "one")
        if row:
            user = user_json(row)
        else:
            session.clear()
            role = "guest"
    return jsonify({"role": role, "user": user})


@app.post("/api/register")
def register():
    d = request.get_json(force=True)
    name, email = d.get("fullName", "").strip(), d.get("email", "").strip().lower()
    phone, pw = d.get("phone", "").strip(), d.get("password", "")
    if not (name and email and phone and len(pw) >= 6):
        return jsonify({"error": "All fields required (password min 6 chars)."}), 400
    if query("SELECT email FROM users WHERE email=%s", (email,), "one"):
        return jsonify({"error": "An account with this email is already registered."}), 409
    query("INSERT INTO users (email, full_name, phone, password_hash) VALUES (%s,%s,%s,%s)",
          (email, name, phone, generate_password_hash(pw)), None, True)
    session.clear()
    session.update(role="user", email=email)
    return jsonify({"user": user_json(query("SELECT * FROM users WHERE email=%s", (email,), "one"))})


@app.post("/api/login")
def login():
    d = request.get_json(force=True)
    email = d.get("email", "").strip().lower()
    row = query("SELECT * FROM users WHERE email=%s", (email,), "one")
    if not row or not check_password_hash(row["password_hash"], d.get("password", "")):
        return jsonify({"error": "Invalid email or password. Please try again."}), 401
    session.clear()
    session.update(role="user", email=email)
    return jsonify({"user": user_json(row)})


@app.post("/api/admin/login")
def admin_login():
    d = request.get_json(force=True)
    row = query("SELECT * FROM admins WHERE username=%s", (d.get("username", "").strip(),), "one")
    if not row or not check_password_hash(row["password_hash"], d.get("password", "")):
        return jsonify({"error": "Invalid administrator credentials."}), 401
    session.clear()
    session["role"] = "admin"
    return jsonify({"ok": True})


@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify({"ok": True})


@app.put("/api/profile")
@login_required("user")
def update_profile():
    d = request.get_json(force=True)
    query("UPDATE users SET full_name=%s, phone=%s, default_vehicle=%s WHERE email=%s",
          (d["fullName"].strip(), d["phone"].strip(), d.get("defaultVehicle", "").strip(),
           session["email"]), None, True)
    return jsonify({"user": user_json(query("SELECT * FROM users WHERE email=%s", (session["email"],), "one"))})


# ---------------------------- STATIONS API ----------------------------
@app.get("/api/stations")
def list_stations():
    return jsonify([station_json(r) for r in query("SELECT * FROM stations ORDER BY id")])


@app.post("/api/stations")
@login_required("admin")
def add_station():
    d = request.get_json(force=True)
    sid = d["id"].strip().upper()
    if query("SELECT id FROM stations WHERE id=%s", (sid,), "one"):
        return jsonify({"error": f"Station ID '{sid}' is already registered."}), 409
    t = d["type"]
    speed = 150 if "150kW" in t else (50 if "50kW" in t else 22)
    query("INSERT INTO stations (id, location, type, rate, status, speed_kw) VALUES (%s,%s,%s,%s,'Available',%s)",
          (sid, d["location"].strip(), t, d["rate"].strip(), speed), None, True)
    return jsonify({"ok": True, "id": sid})


@app.put("/api/stations/<sid>/toggle")
@login_required("admin")
def toggle_station(sid):
    row = query("SELECT * FROM stations WHERE id=%s", (sid,), "one")
    if not row:
        return jsonify({"error": "Station not found"}), 404
    nxt = {"Available": "Occupied", "Occupied": "Maintenance"}.get(row["status"], "Available")
    query("UPDATE stations SET status=%s WHERE id=%s", (nxt, sid), None, True)
    return jsonify({"status": nxt})


@app.delete("/api/stations/<sid>")
@login_required("admin")
def delete_station(sid):
    active = query("SELECT COUNT(*) AS c FROM bookings WHERE station_id=%s AND status='Confirmed'",
                   (sid,), "one")["c"]
    if active:
        return jsonify({"error": f"Cannot remove {sid}: active reservations exist for this port."}), 409
    query("DELETE FROM stations WHERE id=%s", (sid,), None, True)
    return jsonify({"ok": True})


# ---------------------------- BOOKINGS API ----------------------------
@app.get("/api/bookings")
@login_required()
def list_bookings():
    if session["role"] == "admin":
        rows = query(BOOKING_SELECT + " ORDER BY b.created_at DESC")
    else:
        rows = query(BOOKING_SELECT + " WHERE b.user_email=%s ORDER BY b.created_at DESC", (session["email"],))
    return jsonify([booking_json(r) for r in rows])


@app.post("/api/bookings")
@login_required("user")
def create_booking():
    d = request.get_json(force=True)
    st = query("SELECT * FROM stations WHERE id=%s", (d.get("stationId"),), "one")
    if not st:
        return jsonify({"error": "Invalid station selection."}), 400
    if st["status"] == "Maintenance":
        return jsonify({"error": "This station is under maintenance."}), 409
    try:
        when = datetime.strptime(d["dateTime"], "%Y-%m-%dT%H:%M")
    except (ValueError, KeyError):
        return jsonify({"error": "Invalid date/time."}), 400

    conflict = query("""SELECT id FROM bookings WHERE station_id=%s AND status='Confirmed'
                        AND ABS(TIMESTAMPDIFF(MINUTE, date_time, %s)) < 45 LIMIT 1""",
                     (st["id"], when), "one")
    if conflict:
        return jsonify({"error": "Slot conflict: This station is already reserved for that time. "
                                 "Please pick another slot or station."}), 409

    cost = float(str(d.get("cost", "0")).replace("$", "") or 0)
    bid = "EV-BKG-" + str(random.randint(10000, 99999))
    query("""INSERT INTO bookings (id, user_email, station_id, vehicle_model, plate_number, date_time, cost)
             VALUES (%s,%s,%s,%s,%s,%s,%s)""",
          (bid, session["email"], st["id"], d["vehicleModel"], d["plateNumber"].strip().upper(), when, cost),
          None, True)
    if abs((when - datetime.now()).total_seconds()) < 3600:
        query("UPDATE stations SET status='Occupied' WHERE id=%s AND status='Available'", (st["id"],), None, True)
    return jsonify({"id": bid})


def _set_status(bid, new_status):
    b = query("SELECT * FROM bookings WHERE id=%s", (bid,), "one")
    if not b:
        return jsonify({"error": "Booking not found"}), 404
    if session["role"] == "user" and b["user_email"] != session["email"]:
        return jsonify({"error": "Not authorized"}), 403
    query("UPDATE bookings SET status=%s WHERE id=%s", (new_status, bid), None, True)
    query("UPDATE stations SET status='Available' WHERE id=%s AND status='Occupied'", (b["station_id"],), None, True)
    return jsonify({"ok": True})


@app.put("/api/bookings/<bid>/cancel")
@login_required()
def cancel_booking(bid):
    return _set_status(bid, "Cancelled")


@app.put("/api/bookings/<bid>/complete")
@login_required("admin")
def complete_booking(bid):
    return _set_status(bid, "Completed")


# ---------------------------- FRONTEND BRIDGE (injected into your HTML) ----------------------------
BRIDGE_JS = r"""
async function api(path, method = "GET", body) {
  const res = await fetch("/api" + path, {
    method, headers: { "Content-Type": "application/json" }, credentials: "same-origin",
    body: body ? JSON.stringify(body) : undefined,
  });
  let data = {};
  try { data = await res.json(); } catch (e) {}
  if (!res.ok) throw new Error(data.error || "Server error (" + res.status + ")");
  return data;
}
function syncState() {
  saveData(STORAGE_KEY.SESSION_USER, currentUser);
  saveData(STORAGE_KEY.SESSION_ROLE, currentRole);
}
async function refreshStations() { try { stations = await api("/stations"); } catch (e) { showAlert(e.message, "danger"); } }
async function refreshBookings() {
  if (currentRole === "guest") { bookings = []; return; }
  try { bookings = await api("/bookings"); } catch (e) { bookings = []; }
}
async function refreshAll() { await Promise.all([refreshStations(), refreshBookings()]); }

async function handleUserLogin(e) {
  e.preventDefault();
  try {
    const r = await api("/login", "POST", { email: $("userLoginEmail").value, password: $("userLoginPass").value });
    currentUser = r.user; currentRole = "user"; syncState();
    await refreshAll();
    showAlert(`Welcome back, ${currentUser.fullName}!`);
    switchView("userDashboardView");
  } catch (err) { showAlert(err.message, "danger"); }
}
async function handleUserRegister(e) {
  e.preventDefault();
  if ($("regPassword").value !== $("regConfirmPass").value) { showAlert("Passwords do not match.", "danger"); return; }
  try {
    const r = await api("/register", "POST", {
      fullName: $("regFullName").value, email: $("regEmail").value,
      phone: $("regPhone").value, password: $("regPassword").value });
    currentUser = r.user; currentRole = "user"; syncState();
    await refreshAll();
    showAlert("Account created successfully! Welcome to SmartEV Charge.");
    switchView("userDashboardView");
  } catch (err) { showAlert(err.message, "danger"); }
}
async function handleAdminLogin(e) {
  e.preventDefault();
  try {
    await api("/admin/login", "POST", { username: $("adminUsername").value, password: $("adminPassword").value });
    currentRole = "admin"; currentUser = null; syncState();
    await refreshAll();
    closeAdminModal();
    showAlert("Administrator authenticated successfully.");
    switchView("adminDashboardView");
  } catch (err) {
    showAlert(err.message, "danger");
    const box = document.querySelector("#adminLoginModal .modal-box");
    box.style.animation = "shake 0.4s";
    setTimeout(() => box.style.animation = "", 400);
  }
}
async function handleLogout() {
  try { await api("/logout", "POST"); } catch (e) {}
  currentUser = null; currentRole = "guest"; bookings = []; syncState();
  showAlert("You have signed out successfully.");
  switchView("welcomeView");
}
async function handleUserBooking(e) {
  e.preventDefault();
  const stId = $("bookStationSelect").value;
  const st = stations.find(s => s.id === stId);
  const p = { stationId: stId, vehicleModel: $("bookVehicleModel").value,
              plateNumber: $("bookPlateNumber").value, dateTime: $("bookDateTime").value,
              cost: $("sumCost").textContent };
  try {
    const r = await api("/bookings", "POST", p);
    $("modalBookingId").textContent = r.id;
    $("modalStation").textContent = `${stId} (${st ? st.location : ""})`;
    $("modalPlate").textContent = p.plateNumber.toUpperCase();
    $("modalTime").textContent = p.dateTime.replace("T", " ");
    $("modalCost").textContent = p.cost;
    await refreshAll();
    openConfirmModal(); renderUserStationDirectory(); populateStationSelect(); renderUserBookings();
  } catch (err) { showAlert(err.message, "danger"); }
}
async function cancelUserBooking(bId) {
  try {
    await api(`/bookings/${bId}/cancel`, "PUT");
    await refreshAll();
    renderUserBookings(); renderUserStationDirectory(); populateStationSelect();
    showAlert(`Booking ${bId} has been cancelled and the bay is now free.`);
  } catch (err) { showAlert(err.message, "danger"); }
}
async function handleProfileUpdate(e) {
  e.preventDefault();
  try {
    const r = await api("/profile", "PUT", { fullName: $("profName").value, phone: $("profPhone").value,
                                              defaultVehicle: $("profVehicle").value });
    currentUser = r.user; syncState(); updateNavbar();
    $("userGreeting").textContent = `Welcome back, ${currentUser.fullName}`;
    showAlert("Driver profile details saved successfully.");
  } catch (err) { showAlert(err.message, "danger"); }
}
async function handleAdminAddStation(e) {
  e.preventDefault();
  try {
    const r = await api("/stations", "POST", { id: $("admStationId").value, location: $("admStationLoc").value,
                                                type: $("admStationType").value, rate: $("admStationRate").value });
    await refreshStations(); renderAdminStations(); renderAdminOverview();
    $("adminAddStationForm").reset();
    showAlert(`Station '${r.id}' added to network!`);
  } catch (err) { showAlert(err.message, "danger"); }
}
async function toggleAdminStationStatus(idx) {
  const st = stations[idx]; if (!st) return;
  try {
    const r = await api(`/stations/${encodeURIComponent(st.id)}/toggle`, "PUT");
    await refreshStations(); renderAdminStations(); renderAdminOverview();
    showAlert(`Station ${st.id} status changed to ${r.status}.`);
  } catch (err) { showAlert(err.message, "danger"); }
}
async function deleteAdminStation(idx) {
  const st = stations[idx]; if (!st) return;
  try {
    await api(`/stations/${encodeURIComponent(st.id)}`, "DELETE");
    await refreshStations(); renderAdminStations(); renderAdminOverview();
    showAlert(`Station ${st.id} decommissioned.`);
  } catch (err) { showAlert(err.message, "danger"); }
}
async function adminCompleteBooking(bId) {
  try {
    await api(`/bookings/${bId}/complete`, "PUT");
    await refreshAll(); renderAdminBookingsTable(); renderAdminOverview();
    showAlert(`Booking ${bId} marked completed. Bay freed.`);
  } catch (err) { showAlert(err.message, "danger"); }
}
async function adminCancelBooking(bId) {
  try {
    await api(`/bookings/${bId}/cancel`, "PUT");
    await refreshAll(); renderAdminBookingsTable(); renderAdminOverview();
    showAlert(`Admin cancelled reservation ${bId}.`);
  } catch (err) { showAlert(err.message, "danger"); }
}
window.addEventListener("load", async () => {
  try { const me = await api("/me"); currentRole = me.role; currentUser = me.user; }
  catch (e) { currentRole = "guest"; currentUser = null; }
  syncState();
  await refreshAll();
  if (currentRole === "admin") switchView("adminDashboardView");
  else if (currentRole === "user") switchView("userDashboardView");
  else switchView("welcomeView");
});
"""


# ---------------------------- MAIN ----------------------------
if __name__ == "__main__":
    init_db()
    print("Database ready. Open http://localhost:5000")
    app.run(host="127.0.0.1", port=5001, debug=False, use_reloader=False, threaded=True)
