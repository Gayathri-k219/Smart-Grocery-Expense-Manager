"""Optional demo data: run `python seed_demo.py` after registering an account."""
from datetime import date, timedelta
from app import app, get_db, session
import sqlite3

with app.app_context():
    db = get_db()
    user = db.execute("SELECT id FROM users ORDER BY id LIMIT 1").fetchone()
    if not user:
        print("Register an account first, then run this script.")
    else:
        uid = user["id"]
        today = date.today()
        sample = [
            ("Rice", "Grains & Rice", 5, "kg", 420, "Local Store", 4),
            ("Tomato", "Vegetables", 2, "kg", 80, "Market", 3),
            ("Milk", "Dairy", 4, "litre", 240, "Dairy Shop", 2),
            ("Banana", "Fruits", 1, "dozen", 70, "Market", 1),
            ("Cooking oil", "Other", 1, "litre", 180, "Supermarket", 8),
        ]
        for name, category, qty, unit, amount, shop, days_ago in sample:
            db.execute("""INSERT INTO expenses(user_id,item_name,category,quantity,unit,amount,shop_name,purchase_date)
                          VALUES(?,?,?,?,?,?,?,?)""",
                       (uid, name, category, qty, unit, amount, shop, (today-timedelta(days=days_ago)).isoformat()))
        db.execute("INSERT OR IGNORE INTO budgets(user_id,month,amount) VALUES(?,?,?)",
                   (uid, today.strftime("%Y-%m"), 6000))
        db.commit()
        print("Sample purchases and a monthly budget added.")
