import math
import secrets
import sqlite3
from contextlib import closing

from flask import (Flask, abort, flash, redirect, render_template,
                   request, session, url_for)

app = Flask(__name__)
app.config["SECRET_KEY"] = "change-this-secret-key"
DATABASE = "products.db"
PER_PAGE = 5
LOW_STOCK = 10


def query(sql, params=()):
    with closing(sqlite3.connect(DATABASE)) as conn, conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(sql, params).fetchall()


def init_db():
    query("""
        CREATE TABLE IF NOT EXISTS products (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT NOT NULL,
            category    TEXT NOT NULL,
            price       REAL NOT NULL,
            quantity    INTEGER NOT NULL,
            description TEXT
        )
    """)


@app.context_processor
def inject_token():
    if "token" not in session:
        session["token"] = secrets.token_hex(16)
    return {"token": session["token"], "low_stock": LOW_STOCK}


@app.before_request
def check_token():
    if request.method == "POST":
        if request.form.get("token") != session.get("token"):
            abort(400)


def get_product(product_id):
    rows = query("SELECT * FROM products WHERE id = ?", (product_id,))
    if not rows:
        abort(404)
    return rows[0]


def read_form():
    """Return the form values and a tuple ready to save (or None if invalid)."""
    fields = ("name", "category", "price", "quantity", "description")
    form = {f: request.form.get(f, "").strip() for f in fields}
    try:
        price = float(form["price"])
        quantity = int(form["quantity"])
        valid = (form["name"] and form["category"]
                 and math.isfinite(price) and price >= 0
                 and 0 <= quantity <= 1_000_000_000)
    except ValueError:
        valid = False

    if not valid:
        flash("Enter a name, category, valid price and whole-number quantity.", "danger")
        return form, None
    return form, (form["name"], form["category"].title(), price,
                  quantity, form["description"])


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/dashboard")
def dashboard():
    stats = query("""
        SELECT COUNT(*) AS products,
               COALESCE(SUM(quantity), 0) AS units,
               COALESCE(SUM(price * quantity), 0) AS value,
               COALESCE(AVG(price), 0) AS avg_price
        FROM products
    """)[0]
    categories = query("""
        SELECT category, COUNT(*) AS products, SUM(quantity) AS units,
               SUM(price * quantity) AS value
        FROM products GROUP BY category ORDER BY value DESC
    """)
    low = query("SELECT * FROM products WHERE quantity < ? ORDER BY quantity",
                (LOW_STOCK,))
    return render_template("dashboard.html", stats=stats,
                           categories=categories, low=low)


@app.route("/create", methods=["GET", "POST"])
def create():
    form = {}
    if request.method == "POST":
        form, values = read_form()
        if values:
            query("""INSERT INTO products
                     (name, category, price, quantity, description)
                     VALUES (?, ?, ?, ?, ?)""", values)
            flash("Product added.", "success")
            return redirect(url_for("read"))
    return render_template("create.html", form=form)


@app.route("/products")
def read():
    filters = {
        "q": request.args.get("q", "").strip(),
        "category": request.args.get("category", ""),
        "stock": request.args.get("stock", ""),
        "sort": request.args.get("sort", "newest"),
    }
    conditions, params = [], []

    if filters["q"]:
        conditions.append("(instr(lower(name), lower(?)) OR "
                          "instr(lower(COALESCE(description, '')), lower(?)))")
        params += [filters["q"], filters["q"]]
    if filters["category"]:
        conditions.append("category = ?")
        params.append(filters["category"])
    if filters["stock"] == "low":
        conditions.append("quantity < ?")
        params.append(LOW_STOCK)
    elif filters["stock"] == "ok":
        conditions.append("quantity >= ?")
        params.append(LOW_STOCK)

    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    # Sort options come from a fixed list, never directly from the user
    order = {"newest": "id DESC", "name": "name COLLATE NOCASE",
             "price_low": "price ASC", "price_high": "price DESC"
             }.get(filters["sort"], "id DESC")

    total = query(f"SELECT COUNT(*) FROM products {where}", params)[0][0]
    pages = max(1, math.ceil(total / PER_PAGE))
    page = min(max(request.args.get("page", 1, type=int), 1), pages)
    products = query(
        f"SELECT * FROM products {where} ORDER BY {order} LIMIT ? OFFSET ?",
        params + [PER_PAGE, (page - 1) * PER_PAGE])
    categories = query("SELECT DISTINCT category FROM products ORDER BY category")

    return render_template("read.html", products=products, filters=filters,
                           categories=categories, page=page,
                           pages=pages, total=total)


@app.route("/update/<int:product_id>", methods=["GET", "POST"])
def update(product_id):
    form = get_product(product_id)
    if request.method == "POST":
        form, values = read_form()
        if values:
            query("""UPDATE products SET name=?, category=?, price=?,
                     quantity=?, description=? WHERE id=?""",
                  values + (product_id,))
            flash("Product updated.", "success")
            return redirect(url_for("read"))
    return render_template("update.html", form=form, product_id=product_id)


@app.route("/delete/<int:product_id>", methods=["GET", "POST"])
def delete(product_id):
    product = get_product(product_id)
    if request.method == "POST":
        query("DELETE FROM products WHERE id = ?", (product_id,))
        flash("Product deleted.", "success")
        return redirect(url_for("read"))
    return render_template("delete.html", product=product)


init_db()

if __name__ == "__main__":
    app.run(debug=True)