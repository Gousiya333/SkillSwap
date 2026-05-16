from flask import Flask, render_template, request, redirect, session
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from datetime import datetime
import sqlite3
import os

app = Flask(__name__)
app.secret_key = "secret123"

from flask_socketio import SocketIO, emit, join_room

socketio = SocketIO(app, cors_allowed_origins="*") 

# ✅ ONLINE USERS STORAGE
online_users = set()

@socketio.on("join")
def handle_join(data):
    user_id = data["user_id"]
    join_room(str(user_id))

@socketio.on("typing")
def typing(data):
    receiver_id = data["to"]
    socketio.emit("typing", {
        "user": data["user"]
    }, room=str(receiver_id))

@socketio.on("connect")
def connect():
    if "user_id" in session:
        online_users.add(session["user_id"])
        emit("user_status", {
            "user_id": session["user_id"], 
            "status": "online"
        }, broadcast=True)

@socketio.on("disconnect")
def disconnect():
    if "user_id" in session:
        online_users.discard(session["user_id"])
        emit("user_status", {
            "user_id": session["user_id"], 
            "status": "offline"
        }, broadcast=True)

UPLOAD_FOLDER = "static/uploads"
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "admin123"

# ---------- DATABASE ----------
def get_db():
    conn = sqlite3.connect("skillswap.db",check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def create_tables():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE,
        password TEXT,
        have TEXT,
        want TEXT,
        image TEXT,
        time TEXT
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sender_id INTEGER,
        receiver_id INTEGER,
        sender TEXT,
        text TEXT,
        time TEXT,
        seen INTEGER DEFAULT 0
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS reviews (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        reviewer TEXT,
        rating INTEGER,
        comment TEXT,
        likes INTEGER DEFAULT 0,
        dislikes INTEGER DEFAULT 0,
        time TEXT
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS bookings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sender_id INTEGER,
        receiver_id INTEGER,
        sender_name TEXT,
        date TEXT,
        time TEXT,
        mode TEXT,
        meeting_link TEXT,
        status TEXT DEFAULT 'Pending',
        receiver_status TEXT DEFAULT 'pending',
        admin_status TEXT DEFAULT 'pending'
    )
    """)

    # ADD THIS
    try:
        cur.execute(
            "ALTER TABLE bookings ADD COLUMN seen INTEGER DEFAULT 0"
        )
    except:
        pass  

    try:
        cur.execute(
            "ALTER TABLE bookings ADD COLUMN mode TEXT"
       )
    except:
        pass

    try:
        cur.execute(
            "ALTER TABLE bookings ADD COLUMN meeting_link TEXT"
       )
    except:
        pass 
    try:
        cur.execute(
            "ALTER TABLE bookings ADD COLUMN location TEXT"
       )
    except:
        pass

    conn.commit()
    conn.close()

create_tables()

# ---------- LOADING PAGE ----------
@app.route("/")
def loading():
    return render_template("loading.html")

# ---------- HOME ----------
@app.route("/home-page")
def home():
    return render_template("index.html")

# ---------- REGISTER ----------
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        try:
            username = request.form["username"].strip()
            password = request.form["password"]

            # ✅ VALIDATION: minimum 4 characters
            if len(username) < 4:
                return render_template("register.html", error="Username must be at least 4 characters")  
            
            # ✅ PASSWORD VALIDATION (minimum 5 characters)
            if len(password) < 5:
                return render_template("register.html", error="Password must be at least 5 characters")

            file = request.files["image"]
            filename = None

            if file and file.filename != "":
                filename = secure_filename(file.filename)
                file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))

            conn = get_db()
            cur = conn.cursor()

            cur.execute("""
            INSERT INTO users (username, password, have, want, image, time)
            VALUES (?, ?, ?, ?, ?, ?)
            """, (
                username,
                generate_password_hash(request.form["password"]),
                request.form["have"],
                request.form["want"],
                filename,
                datetime.now().strftime("%d-%m-%Y %H:%M")
            ))

            conn.commit()
            conn.close()
            return redirect("/login")

        except Exception as e:
            return str(e)

    return render_template("register.html")

# ---------- LOGIN ----------
@app.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        conn = get_db()
        cur = conn.cursor()

        cur.execute("SELECT * FROM users WHERE username=?", (request.form["username"],))
        user = cur.fetchone()
        conn.close()

        if user and check_password_hash(user["password"], request.form["password"]):
            session["user"] = user["username"]
            session["user_id"] = user["id"]
            session["image"] = user["image"]
            return redirect("/users")
        else:
            error = "Invalid credentials"

    return render_template("login.html", error=error)

# ---------- FORGOT PASSWORD ----------
@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():

    error = None
    success = None

    if request.method == "POST":

        username = request.form["username"]
        new_password = request.form["password"]

        conn = get_db()
        cur = conn.cursor()

        # CHECK USER EXISTS
        cur.execute(
            "SELECT * FROM users WHERE username=?",
            (username,)
        )

        user = cur.fetchone()

        if user:

            # UPDATE PASSWORD
            cur.execute("""
            UPDATE users
            SET password=?
            WHERE username=?
            """, (
                generate_password_hash(new_password),
                username
            ))

            conn.commit()
            success = "Password updated successfully"

        else:
            error = "Username not found"

        conn.close()

    return render_template(
        "forgot_password.html",
        error=error,
        success=success
    )

# ---------- LOGOUT ----------
@app.route("/logout")
def logout():
    session.clear()
    return redirect("/login")

# ---------- USERS ----------
@app.route("/users")
def users():

    if "user" not in session:
        return redirect("/login")

    search = request.args.get("search")

    if search:
        search = search.strip()
    else:
        search = ""

    conn = get_db()
    cur = conn.cursor()

    current_id = session["user_id"]

    # 🔔 UNREAD MESSAGES
    cur.execute("""
    SELECT COUNT(*) as unread
    FROM messages
    WHERE receiver_id=? AND seen=0
    """, (current_id,))

    unread = cur.fetchone()["unread"]

    # 🔔 BOOKING NOTIFICATIONS
    if session.get("admin"):

        cur.execute("""
        SELECT COUNT(*) as count
        FROM bookings
        WHERE receiver_status='accepted'
        AND admin_status='pending'
        """)

    else:

        cur.execute("""
        SELECT COUNT(*) as count
        FROM bookings
        WHERE receiver_id=?
        AND receiver_status='pending'
        AND seen=0
        """, (current_id,))

    booking_notif = cur.fetchone()["count"]

    # 🔍 SEARCH USERS
    if search != "":

        cur.execute("""
        SELECT *
        FROM users
        WHERE id !=?
        AND (
            username LIKE ?
            OR have LIKE ?
            OR want LIKE ?
        )
        """, (
            current_id,
            f"%{search}%",
            f"%{search}%",
            f"%{search}%"
        ))

    else:

        cur.execute("SELECT * FROM users")

    data = cur.fetchall()

    all_users = [dict(u) for u in data]

    users_list = [u for u in all_users if u["id"] != current_id]
        
    
    # 🤝 MATCHING LOGIC (FINAL CORRECT)
    def clean(text):
        return text.strip().lower()

    matches = []
    matched_user_ids = set()

    # ✅ GET CURRENT USER FROM DATABASE
    cur.execute("SELECT * FROM users WHERE id=?", (current_id,))
    current_user = dict(cur.fetchone())
    
    # 👉 MATCH ONLY WITH CURRENT USER
    for u in users_list:

        if (
            clean(u["have"]) == clean(current_user["want"]) and
            clean(u["want"]) == clean(current_user["have"])
        ):

            matched_user_ids.add(u["id"])

            matches.append({
                "user": current_user["username"],
                "skill": current_user["want"],
                "match": u["username"]
            })

    
    # ✅ OUTSIDE LOOP BUT INSIDE FUNCTION
    conn.close()

    return render_template(
        "users.html",
        users=users_list,
        matches=matches,
        matched_user_ids=matched_user_ids,
        unread=0,
        booking_notif=0,
        time=datetime.now().strftime("%d-%m-%Y %H:%M")

    )

# ---------- CHAT ----------
@app.route("/chat/<int:id>", methods=["GET", "POST"])
def chat(id):
    if "user" not in session:
        return redirect("/login")

    conn = get_db()
    cur = conn.cursor()
    current_id = session["user_id"]
    
    # CHECK MATCH
    cur.execute(
         "SELECT have, want FROM users WHERE id=?",
         (id,))
    receiver = cur.fetchone()

    cur.execute(
         "SELECT have, want FROM users WHERE id=?",
         (current_id,))
    sender = cur.fetchone()

    if not receiver or not sender:
        return "Invalid user ❌"

    if not (
        receiver["have"].strip().lower() == sender["want"].strip().lower()
        and
        receiver["want"].strip().lower() == sender["have"].strip().lower()
    ):
        return "❌ You can only chat with matched users"

    # SEND MESSAGE
    if request.method == "POST":
        msg = request.form["message"].strip()

        if msg:
            cur.execute("""
            INSERT INTO messages (sender_id, receiver_id, sender, text, time, seen)
            VALUES (?, ?, ?, ?, ?, 0)
            """, (
                current_id,
                id,
                session["user"],
                msg,
                datetime.now().strftime("%H:%M")
            ))
            conn.commit()

            # 🔔 REAL-TIME MESSAGE
            socketio.emit(
                "new_message",
                {
                    "sender": session["user"],
                    "sender_id": current_id,
                    "message": msg
                },
                room=str(id)
            )

    # MARK AS SEEN
    cur.execute("""
    UPDATE messages
    SET seen=1
    WHERE receiver_id=? AND sender_id=?
    """, (current_id, id))
    conn.commit()

    # GET MESSAGES
    cur.execute("""
    SELECT sender, text, time
    FROM messages
    WHERE (sender_id=? AND receiver_id=?)
       OR (sender_id=? AND receiver_id=?)
    ORDER BY id
    """, (current_id, id, id, current_id))

    msgs = cur.fetchall()

       # GET USER
    cur.execute("SELECT username FROM users WHERE id=?", (id,))
    user = cur.fetchone()

    conn.close()

    return render_template(
        "chat.html",
        user=user,
        messages=msgs
    )
    
   
# ---------- CLEAR NOTIFICATION ----------
@app.route("/clear-notification")
def clear_notification():

    if "user_id" in session:

        conn = get_db()
        cur = conn.cursor()

        cur.execute("""
        UPDATE messages
        SET seen=1
        WHERE receiver_id=?
        """, (session["user_id"],))

        conn.commit()
        conn.close()

    return "ok"

# ---------- PROFILE ----------
@app.route("/user/<int:id>", methods=["GET", "POST"])
def profile(id):
    if "user" not in session:
        return redirect("/login")

    conn = get_db()
    cur = conn.cursor()
    current_id = session["user_id"]

    # CHECK CHAT EXISTS
    cur.execute("""
    SELECT * FROM messages
    WHERE (sender_id=? AND receiver_id=?)
       OR (sender_id=? AND receiver_id=?)
    """, (current_id, id, id, current_id))
    chat_exists = cur.fetchone()

    # CHECK REVIEW
    cur.execute("""
    SELECT * FROM reviews WHERE user_id=? AND reviewer=?
    """, (id, session["user"]))
    already_reviewed = cur.fetchone()

    # ADD REVIEW
    if request.method == "POST":

        rating = request.form.get("rating")
        comment = request.form.get("comment")

        if rating and comment:

            if not already_reviewed:
                cur.execute("""
                INSERT INTO reviews (user_id, reviewer, rating, comment, time)
                VALUES (?, ?, ?, ?, ?)
                """, (
                    id,
                    session["user"],
                    int(rating),
                    comment,
                    datetime.now().strftime("%d-%m-%Y %H:%M")
                ))

                conn.commit()
 
                return redirect(f"/user/{id}")             

    # USER DATA
    cur.execute("SELECT * FROM users WHERE id=?", (id,))
    user = cur.fetchone()

    # REVIEWS
    cur.execute("SELECT * FROM reviews WHERE user_id=?", (id,))
    data = cur.fetchall()

    reviews = [dict(r) for r in data]

    # AVERAGE RATING
    avg = round(sum(r["rating"] for r in reviews) / len(reviews), 2) if reviews else 0

    conn.close()

    return render_template("profile.html",
        user=user,
        reviews=reviews,
        avg=avg,
        chat_exists=chat_exists,
        already_reviewed=already_reviewed
    )

#-------like/dislike----------
@app.route("/like/<int:id>")
def like(id):
    conn = get_db()
    cur = conn.cursor()

    cur.execute("UPDATE reviews SET likes = likes + 1 WHERE id=?", (id,))
    conn.commit()
    conn.close()

    return redirect(request.referrer)


@app.route("/dislike/<int:id>")
def dislike(id):
    conn = get_db()
    cur = conn.cursor()

    cur.execute("UPDATE reviews SET dislikes = dislikes + 1 WHERE id=?", (id,))
    conn.commit()
    conn.close()

    return redirect(request.referrer)

# ---------- BOOK ----------
@app.route("/book/<int:id>", methods=["GET", "POST"])
def book(id):
    if "user" not in session:
        return redirect("/login")

    if id == session["user_id"]:
        return "You cannot book yourself ❌"

    conn = get_db()
    cur = conn.cursor()

    # CHECK MATCH BEFORE BOOKING
    cur.execute("SELECT have, want FROM users WHERE id=?", (id,))
    receiver = cur.fetchone()

    cur.execute("SELECT have, want FROM users WHERE id=?", (session["user_id"],))
    sender = cur.fetchone()

    if not receiver or not sender:
        return "Invalid user data ❌"

    if not receiver["have"] or not sender["want"] or not sender["have"] or not sender["want"]:
        return "Skill data missing ❌"

    # CHECK MUTUAL MATCH
    if not (
        receiver["have"].strip().lower() == sender["want"].strip().lower()
        and
        receiver["want"].strip().lower() == sender["have"].strip().lower()
    ):
        return "❌ You can only book matched users"

    # CONTINUE BOOKING
    if request.method == "POST":
        cur.execute("""
        INSERT INTO bookings
        (sender_id, receiver_id, sender_name, date, time, mode,  meeting_link, location)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            session["user_id"],
            id,
            session["user"],
            request.form["date"],
            request.form["time"],
            request.form["mode"],
            request.form.get("meeting_link"),
            request.form.get("location") 
        ))

        conn.commit()

        # 🔔 RECEIVER NOTIFICATION
        socketio.emit("booking_request", {
            "sender": session["user"]
        }, room=str(id)
        )

        print("📡 Sent booking notification to room:", id)

        # 🔔 ADMIN NOTIFICATION
        socketio.emit("admin_booking_notification", {
            "message": "New booking approval pending"
        })

        conn.close()
        return redirect("/users")

    cur.execute("SELECT username FROM users WHERE id=?", (id,))
    user = cur.fetchone()
    conn.close()

    return render_template("book.html", user=user)


# ---------- MY BOOKINGS ----------
@app.route("/my-bookings")
def my_bookings():
    if "user" not in session:
        return redirect("/login")

    conn = get_db()
    cur = conn.cursor()

    if session.get("admin"):
        cur.execute("SELECT * FROM bookings")
    else:
        cur.execute("""
        SELECT * FROM bookings 
        WHERE sender_id=? OR receiver_id=?
        """, (session["user_id"], session["user_id"]))

    bookings = cur.fetchall()

    booking_list = []

    for b in bookings:
        b = dict(b)

        # ✅ FINAL CONDITION ADDED HERE
        if b["receiver_status"] == "accepted" and b["admin_status"] == "accepted":
            b["booking_confirmed"] = True
        else:
            b["booking_confirmed"] = False

        booking_list.append(b)


    # CLEAR BOOKING NOTIFICATION
    cur.execute("""
    UPDATE bookings
    SET seen=1
    WHERE receiver_id=?
    """, (session["user_id"],))

    conn.commit()

    socketio.emit(
        "booking_request",
        {
            "sender": session["user"]
        },
        room=str(id)
    )
    conn.close()

    return render_template("bookings.html", bookings=booking_list)

# ---------- RECEIVER APPROVAL ----------
@app.route("/receiver-action/<int:id>/<action>")
def receiver_action(id, action):

    conn = get_db()
    cur = conn.cursor()

    if action == "accept":
        cur.execute("""
        UPDATE bookings 
        SET receiver_status='accepted' 
        WHERE id=?
        """, (id,))
    else:
        cur.execute("""
        UPDATE bookings 
        SET receiver_status='rejected' 
        WHERE id=?
        """, (id,))

    conn.commit()
    
    if action == "accept":

        socketio.emit("admin_booking_notification", {
            "message": "New booking waiting for admin approval"
        })

    conn.close()
    return redirect("/my-bookings")


# ---------- ADMIN APPROVAL ----------
@app.route("/admin-action/<int:id>/<action>")
def admin_action(id, action):

    if not session.get("admin"):
        return "Admin only ❌"

    conn = get_db()
    cur = conn.cursor()

    if action == "accept":
        cur.execute("""
        UPDATE bookings 
        SET admin_status='accepted' 
        WHERE id=?
        """, (id,))
    else:
        cur.execute("""
        UPDATE bookings 
        SET admin_status='rejected' 
        WHERE id=?
        """, (id,))

    conn.commit()
    conn.close()
    return redirect("/admin/dashboard")

# ---------- ADMIN LOGIN ----------
@app.route("/admin", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        if request.form["username"] == ADMIN_USERNAME and request.form["password"] == ADMIN_PASSWORD:
            session["admin"] = True
            return redirect("/admin/dashboard")
    return render_template("admin_login.html")

# ---------- ADMIN DASHBOARD ----------
@app.route("/admin/dashboard")
def admin_dashboard():
    if not session.get("admin"):
        return redirect("/admin")

    conn = get_db()
    cur = conn.cursor()

    # 👤 USERS
    cur.execute("SELECT * FROM users")
    users = cur.fetchall()

    # 💬 MESSAGES (CHAT MONITORING)
    cur.execute("""
    SELECT sender, text, time, sender_id, receiver_id
    FROM messages
    ORDER BY id DESC
    LIMIT 50
    """)
    messages = cur.fetchall()

    # 📅 BOOKINGS (FULL CONTROL)
    cur.execute("""
    SELECT b.*, u.username as receiver_name
    FROM bookings b
    JOIN users u ON b.receiver_id = u.id
    ORDER BY b.id DESC
    """)
    bookings = cur.fetchall()

    # 🔔 NEW: ADMIN NOTIFICATIONS
    cur.execute("""
    SELECT COUNT(*) as count FROM bookings
    WHERE receiver_status='accepted' AND admin_status='pending'
    """)
    notif = cur.fetchone()["count"]

    conn.close()

    return render_template("admin_dashboard.html",
        users=users,
        messages=messages,
        bookings=bookings,
        notif=notif
    )

# ---------- DELETE USER ----------
@app.route("/admin/delete/<int:id>")
def delete_user(id):
    if not session.get("admin"):
        return redirect("/admin")

    conn = get_db()
    cur = conn.cursor()
    cur.execute("DELETE FROM users WHERE id=?", (id,))
    conn.commit()
    conn.close()

    return redirect("/admin/dashboard")

# ---------- ADMIN LOGOUT ----------
@app.route("/admin/logout")
def admin_logout():
    session.pop("admin", None)
    return redirect("/admin")

# ---------- RUN ----------
if __name__ == "__main__":
    socketio.run(app, host="0.0.0.0", port=5000)