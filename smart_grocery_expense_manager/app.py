import os
import sqlite3
import statistics
from datetime import date, datetime, timedelta
from functools import wraps

import numpy as np
import pandas as pd
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, g
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-before-deployment")
app.config["DATABASE"] = os.environ.get("DATABASE_PATH", os.path.join(app.instance_path, "grocery.db"))
os.makedirs(app.instance_path, exist_ok=True)

CATEGORIES = ["Vegetables", "Fruits", "Dairy", "Grains & Rice", "Snacks", "Beverages", "Meat & Fish", "Household", "Other"]


@app.context_processor
def inject_template_globals():
    return {"now_date": date.today().strftime("%d %b %Y")}


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(app.config["DATABASE"])
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        email TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS expenses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        item_name TEXT NOT NULL,
        category TEXT NOT NULL,
        quantity REAL NOT NULL DEFAULT 1,
        unit TEXT NOT NULL DEFAULT 'item',
        amount REAL NOT NULL,
        shop_name TEXT DEFAULT '',
        purchase_date TEXT NOT NULL,
        notes TEXT DEFAULT '',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS budgets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        month TEXT NOT NULL,
        amount REAL NOT NULL,
        UNIQUE(user_id, month),
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS shopping_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        item_name TEXT NOT NULL,
        quantity REAL NOT NULL DEFAULT 1,
        estimated_price REAL NOT NULL DEFAULT 0,
        is_purchased INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
    );
    """)
    db.commit()
    db.close()


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper


def current_month():
    return date.today().strftime("%Y-%m")


def money(value):
    return round(float(value or 0), 2)


def get_expenses(user_id, start=None, end=None):
    sql = "SELECT * FROM expenses WHERE user_id = ?"
    params = [user_id]
    if start:
        sql += " AND purchase_date >= ?"
        params.append(start)
    if end:
        sql += " AND purchase_date <= ?"
        params.append(end)
    sql += " ORDER BY purchase_date DESC, id DESC"
    return get_db().execute(sql, params).fetchall()


def month_total(user_id, month):
    row = get_db().execute(
        "SELECT COALESCE(SUM(amount),0) AS total FROM expenses WHERE user_id=? AND substr(purchase_date,1,7)=?",
        (user_id, month)
    ).fetchone()
    return money(row["total"])


def get_budget(user_id, month=None):
    month = month or current_month()
    row = get_db().execute("SELECT amount FROM budgets WHERE user_id=? AND month=?", (user_id, month)).fetchone()
    return money(row["amount"]) if row else 0.0


def monthly_history(user_id, months=6):
    today = date.today().replace(day=1)
    results = []
    for offset in range(months - 1, -1, -1):
        month_date = today
        for _ in range(offset):
            month_date = (month_date - timedelta(days=1)).replace(day=1)
        key = month_date.strftime("%Y-%m")
        results.append((key, month_total(user_id, key)))
    return results


def bayesian_spending_prediction(history):
    """Simple transparent Bayesian estimate using high/low spending classes.
    The prediction is a smoothed estimate, not a guaranteed future bill.
    """
    values = [float(v) for _, v in history if float(v) > 0]
    if not values:
        return {"estimate": 0, "high_probability": 0, "confidence": "Not enough data", "message": "Add purchases across a few weeks to build a useful prediction."}

    recent = values[-3:]
    baseline = float(np.mean(recent))
    if len(values) < 3:
        return {"estimate": round(baseline, 2), "high_probability": 0, "confidence": "Low", "message": "This is an early estimate. Record at least three months for a more useful trend."}

    threshold = float(np.median(values))
    high = [v for v in values if v >= threshold]
    low = [v for v in values if v < threshold]
    # Evidence: recent average is above the historical median.
    evidence = baseline >= threshold
    p_high = (len(high) + 1) / (len(values) + 2)
    p_low = 1 - p_high
    likelihood_evidence_high = 0.75 if evidence else 0.25
    likelihood_evidence_low = 0.30 if evidence else 0.70
    denominator = likelihood_evidence_high * p_high + likelihood_evidence_low * p_low
    posterior = (likelihood_evidence_high * p_high / denominator) if denominator else p_high

    # Blend recent average with all-time average to avoid overreacting to one month.
    estimate = 0.65 * baseline + 0.35 * float(np.mean(values))
    confidence = "Medium" if len(values) >= 4 else "Low"
    return {
        "estimate": round(max(0, estimate), 2),
        "high_probability": round(posterior * 100, 1),
        "confidence": confidence,
        "message": "Recent spending is above the historical median." if evidence else "Recent spending is at or below the historical median."
    }


def make_suggestions(user_id):
    month = current_month()
    rows = get_db().execute(
        """SELECT category, SUM(amount) total FROM expenses
           WHERE user_id=? AND substr(purchase_date,1,7)=?
           GROUP BY category ORDER BY total DESC""", (user_id, month)
    ).fetchall()
    suggestions = []
    total = month_total(user_id, month)
    budget = get_budget(user_id, month)
    if budget > 0 and total >= budget * 0.9:
        suggestions.append(("warning", "Your grocery budget is nearly used", "You have used at least 90% of this month's budget. Review the shopping list before buying more."))
    if rows:
        top = rows[0]
        share = (top["total"] / total * 100) if total else 0
        if share >= 35:
            suggestions.append(("info", f"{top['category']} is your largest category", f"It accounts for {share:.0f}% of this month's recorded grocery spending. Compare prices and check quantities before the next purchase."))
    recent = get_db().execute(
        """SELECT item_name, COUNT(*) count FROM expenses WHERE user_id=?
           AND purchase_date >= date('now','-45 day') GROUP BY lower(item_name)
           ORDER BY count DESC LIMIT 1""", (user_id,)
    ).fetchone()
    if recent and recent["count"] >= 3:
        suggestions.append(("success", f"You buy {recent['item_name']} frequently", "Consider adding it to your reusable shopping list so it is not forgotten."))
    if not suggestions:
        suggestions.append(("success", "Good start!", "Keep recording purchases. More history helps the app produce more useful spending insights."))
    return suggestions


def detect_unusual_expenses(user_id):
    rows = get_db().execute(
        """SELECT * FROM expenses WHERE user_id=?
           AND purchase_date >= date('now','-90 day')
           ORDER BY purchase_date DESC""", (user_id,)
    ).fetchall()
    grouped = {}
    for row in rows:
        grouped.setdefault(row["category"], []).append(float(row["amount"]))
    unusual = []
    for row in rows:
        values = grouped.get(row["category"], [])
        if len(values) < 5:
            continue
        median = float(np.median(values))
        mad = float(np.median(np.abs(np.array(values) - median)))
        # Robust threshold: at least 2.5x median, or a robust deviation above normal.
        threshold = max(median * 2.5, median + 3 * mad, median + 100)
        if float(row["amount"]) > threshold:
            unusual.append({
                "item_name": row["item_name"], "category": row["category"],
                "amount": money(row["amount"]), "date": row["purchase_date"],
                "usual_level": money(median),
                "reason": "This purchase is much higher than your recent typical purchase amount in this category."
            })
    return unusual[:8]


def optimize_shopping_list(user_id, budget_limit):
    items = get_db().execute(
        "SELECT * FROM shopping_items WHERE user_id=? AND is_purchased=0 ORDER BY estimated_price DESC",
        (user_id,)
    ).fetchall()
    # 0/1 knapsack: maximize the number/value of list items that fit in the budget.
    # A simple priority score rewards more expensive items slightly less; users can
    # change the list and estimates. This is a planning aid, not a purchase command.
    candidates = [(r, max(0, float(r["estimated_price"]))) for r in items]
    if not candidates or budget_limit <= 0:
        return {"selected": [], "total": 0, "not_selected": [r["item_name"] for r, _ in candidates]}
    scale = 100  # work in paise-like integer units
    capacity = min(int(budget_limit * scale), 2000000)
    dp = [0] * (capacity + 1)
    take = [[False] * (capacity + 1) for _ in range(len(candidates))]
    for i, (row, price) in enumerate(candidates):
        weight = int(round(price * scale))
        if weight <= 0 or weight > capacity:
            continue
        for cap in range(capacity, weight - 1, -1):
            # Each item contributes one unit of usefulness; tie-break by lower cost.
            if dp[cap - weight] + 1 > dp[cap]:
                dp[cap] = dp[cap - weight] + 1
                take[i][cap] = True
    cap = capacity
    selected = []
    selected_ids = set()
    for i in range(len(candidates) - 1, -1, -1):
        if take[i][cap]:
            row, price = candidates[i]
            selected.append({"id": row["id"], "name": row["item_name"], "price": money(price)})
            selected_ids.add(row["id"])
            cap -= int(round(price * scale))
    selected.reverse()
    total = sum(x["price"] for x in selected)
    return {"selected": selected, "total": money(total),
            "not_selected": [r["item_name"] for r, _ in candidates if r["id"] not in selected_ids]}


@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not name or not email or len(password) < 8:
            flash("Enter your name and email. Password must be at least 8 characters.", "danger")
            return render_template("register.html")
        try:
            db = get_db()
            cur = db.execute("INSERT INTO users(name,email,password_hash) VALUES(?,?,?)",
                             (name, email, generate_password_hash(password)))
            db.commit()
            session["user_id"] = cur.lastrowid
            session["user_name"] = name
            flash("Account created. Welcome!", "success")
            return redirect(url_for("dashboard"))
        except sqlite3.IntegrityError:
            flash("An account with that email already exists.", "warning")
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = get_db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            flash("Welcome back!", "success")
            return redirect(url_for("dashboard"))
        flash("Invalid email or password.", "danger")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    uid = session["user_id"]
    month = current_month()
    total = month_total(uid, month)
    budget = get_budget(uid, month)
    history = monthly_history(uid, 6)
    recent = get_expenses(uid)[:6]
    category_rows = get_db().execute(
        """SELECT category, SUM(amount) total FROM expenses
           WHERE user_id=? AND substr(purchase_date,1,7)=?
           GROUP BY category ORDER BY total DESC""", (uid, month)
    ).fetchall()
    prediction = bayesian_spending_prediction(history)
    return render_template("dashboard.html", total=total, budget=budget,
                           remaining=max(0, budget-total), history=history,
                           recent=recent, categories=category_rows,
                           prediction=prediction, month=month)


@app.route("/expenses")
@login_required
def expenses():
    rows = get_expenses(session["user_id"])
    return render_template("expenses.html", expenses=rows)


@app.route("/expenses/add", methods=["GET", "POST"])
@login_required
def add_expense():
    if request.method == "POST":
        name = request.form.get("item_name", "").strip()
        category = request.form.get("category", "Other")
        quantity = request.form.get("quantity", "1")
        unit = request.form.get("unit", "item").strip() or "item"
        amount = request.form.get("amount", "0")
        purchase_date = request.form.get("purchase_date", date.today().isoformat())
        shop = request.form.get("shop_name", "").strip()
        notes = request.form.get("notes", "").strip()
        try:
            quantity, amount = float(quantity), float(amount)
            datetime.strptime(purchase_date, "%Y-%m-%d")
            if not name or quantity <= 0 or amount < 0:
                raise ValueError()
        except ValueError:
            flash("Please enter valid item, quantity, amount and date.", "danger")
            return render_template("add_expense.html", categories=CATEGORIES, today=date.today().isoformat())
        get_db().execute(
            """INSERT INTO expenses(user_id,item_name,category,quantity,unit,amount,shop_name,purchase_date,notes)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (session["user_id"], name, category, quantity, unit, amount, shop, purchase_date, notes)
        )
        get_db().commit()
        flash("Grocery purchase saved.", "success")
        return redirect(url_for("expenses"))
    return render_template("add_expense.html", categories=CATEGORIES, today=date.today().isoformat())


@app.route("/expenses/delete/<int:expense_id>", methods=["POST"])
@login_required
def delete_expense(expense_id):
    get_db().execute("DELETE FROM expenses WHERE id=? AND user_id=?", (expense_id, session["user_id"]))
    get_db().commit()
    flash("Purchase deleted.", "info")
    return redirect(url_for("expenses"))


@app.route("/budget", methods=["GET", "POST"])
@login_required
def budget():
    uid = session["user_id"]
    month = request.values.get("month", current_month())
    if request.method == "POST":
        try:
            amount = float(request.form.get("amount", "0"))
            if amount <= 0:
                raise ValueError()
            get_db().execute(
                """INSERT INTO budgets(user_id,month,amount) VALUES(?,?,?)
                   ON CONFLICT(user_id,month) DO UPDATE SET amount=excluded.amount""",
                (uid, month, amount)
            )
            get_db().commit()
            flash("Budget saved.", "success")
        except ValueError:
            flash("Enter a budget greater than zero.", "danger")
        return redirect(url_for("budget", month=month))
    spent = month_total(uid, month)
    limit = get_budget(uid, month)
    return render_template("budget.html", month=month, spent=spent, limit=limit,
                           remaining=max(0, limit-spent), percent=min(100, (spent/limit*100) if limit else 0))


@app.route("/analysis")
@login_required
def analysis():
    uid = session["user_id"]
    history = monthly_history(uid, 12)
    categories = get_db().execute(
        """SELECT category, SUM(amount) total FROM expenses
           WHERE user_id=? AND substr(purchase_date,1,7)=?
           GROUP BY category ORDER BY total DESC""", (uid, current_month())
    ).fetchall()
    return render_template("analysis.html", history=history, categories=categories)


@app.route("/ai-insights")
@login_required
def ai_insights():
    uid = session["user_id"]
    history = monthly_history(uid, 6)
    prediction = bayesian_spending_prediction(history)
    suggestions = make_suggestions(uid)
    unusual = detect_unusual_expenses(uid)
    return render_template("ai_insights.html", prediction=prediction, history=history,
                           suggestions=suggestions, unusual=unusual)


@app.route("/shopping-list", methods=["GET", "POST"])
@login_required
def shopping_list():
    uid = session["user_id"]
    if request.method == "POST":
        name = request.form.get("item_name", "").strip()
        try:
            quantity = float(request.form.get("quantity", "1"))
            price = float(request.form.get("estimated_price", "0"))
            if not name or quantity <= 0 or price < 0:
                raise ValueError()
            get_db().execute("INSERT INTO shopping_items(user_id,item_name,quantity,estimated_price) VALUES(?,?,?,?)",
                             (uid, name, quantity, price))
            get_db().commit()
            flash("Item added to shopping list.", "success")
        except ValueError:
            flash("Enter valid shopping item details.", "danger")
        return redirect(url_for("shopping_list"))
    items = get_db().execute("SELECT * FROM shopping_items WHERE user_id=? ORDER BY is_purchased, item_name",
                             (uid,)).fetchall()
    return render_template("shopping_list.html", items=items)


@app.route("/shopping-list/toggle/<int:item_id>", methods=["POST"])
@login_required
def toggle_shopping_item(item_id):
    get_db().execute("UPDATE shopping_items SET is_purchased=1-is_purchased WHERE id=? AND user_id=?",
                     (item_id, session["user_id"]))
    get_db().commit()
    return redirect(url_for("shopping_list"))


@app.route("/shopping-list/delete/<int:item_id>", methods=["POST"])
@login_required
def delete_shopping_item(item_id):
    get_db().execute("DELETE FROM shopping_items WHERE id=? AND user_id=?", (item_id, session["user_id"]))
    get_db().commit()
    return redirect(url_for("shopping_list"))


@app.route("/api/optimize", methods=["POST"])
@login_required
def api_optimize():
    data = request.get_json(silent=True) or {}
    try:
        limit = float(data.get("budget", 0))
        if limit <= 0:
            raise ValueError()
    except (TypeError, ValueError):
        return jsonify({"error": "Enter a valid budget."}), 400
    return jsonify(optimize_shopping_list(session["user_id"], limit))


@app.route("/health")
def health():
    return jsonify({"status": "ok", "app": "Smart Grocery & Expense Manager"})


with app.app_context():
    init_db()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1",
            host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
