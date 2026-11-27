from __future__ import annotations

import hmac
import os
import re
import secrets
import sqlite3
from datetime import datetime
from functools import wraps
from pathlib import Path

from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"
INSTANCE_DIR.mkdir(exist_ok=True)
load_dotenv(BASE_DIR / ".env")

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-this-secret-key"),
    DATABASE=os.environ.get("DATABASE_PATH", str(INSTANCE_DIR / "studylink.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set COOKIE_SECURE=1 when the site is served over HTTPS in production.
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
    MAX_CONTENT_LENGTH=1 * 1024 * 1024,
)

CATEGORIES = ["数学", "英語", "国語", "理科", "社会", "その他"]
GRADES = ["高1", "高2", "高3"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    display_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    grade TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    is_resolved INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (post_id) REFERENCES posts (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS likes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (post_id, user_id),
    FOREIGN KEY (post_id) REFERENCES posts (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_posts_created_at ON posts(created_at);
CREATE INDEX IF NOT EXISTS idx_posts_category ON posts(category);
CREATE INDEX IF NOT EXISTS idx_comments_post_id ON comments(post_id);
"""


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        db_path = Path(app.config["DATABASE"])
        db_path.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(db_path)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_error=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    db = get_db()
    db.executescript(SCHEMA)
    db.commit()


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def get_csrf_token() -> str:
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


@app.context_processor
def inject_template_values():
    return {
        "current_user": get_current_user(),
        "csrf_token": get_csrf_token,
        "categories": CATEGORIES,
        "grades": GRADES,
    }


@app.before_request
def protect_post_requests():
    if request.method == "POST":
        submitted = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not submitted or not hmac.compare_digest(submitted, expected):
            abort(400, description="フォームの有効期限が切れました。ページを再読み込みしてください。")


def get_current_user():
    user_id = session.get("user_id")
    if user_id is None:
        return None
    return get_db().execute(
        "SELECT id, display_name, email, grade FROM users WHERE id = ?", (user_id,)
    ).fetchone()


def login_required(view):
    @wraps(view)
    def wrapped_view(**kwargs):
        if get_current_user() is None:
            flash("この操作にはログインが必要です。", "info")
            return redirect(url_for("login", next=request.path))
        return view(**kwargs)

    return wrapped_view


def post_query(where_sql: str = "", params: tuple = (), order_sql: str = "p.created_at DESC"):
    sql = f"""
        SELECT p.*, u.display_name, u.grade AS author_grade,
               (SELECT COUNT(*) FROM likes l WHERE l.post_id = p.id) AS like_count,
               (SELECT COUNT(*) FROM comments c WHERE c.post_id = p.id) AS comment_count
        FROM posts p
        JOIN users u ON u.id = p.user_id
        {where_sql}
        ORDER BY {order_sql}
    """
    return get_db().execute(sql, params).fetchall()


@app.route("/")
def index():
    latest_posts = post_query(order_sql="p.created_at DESC")[:5]
    popular_posts = post_query(order_sql="like_count DESC, p.created_at DESC")[:3]
    return render_template("index.html", latest_posts=latest_posts, popular_posts=popular_posts)


@app.route("/register", methods=["GET", "POST"])
def register():
    if get_current_user():
        return redirect(url_for("index"))

    if request.method == "POST":
        display_name = request.form.get("display_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        password_confirm = request.form.get("password_confirm", "")
        grade = request.form.get("grade", "")

        if not display_name or len(display_name) > 20:
            flash("ユーザー名は1〜20文字で入力してください。", "error")
        elif not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or len(email) > 254:
            flash("有効なメールアドレスを入力してください。", "error")
        elif grade not in GRADES:
            flash("学年を選択してください。", "error")
        elif len(password) < 8:
            flash("パスワードは8文字以上にしてください。", "error")
        elif password != password_confirm:
            flash("確認用パスワードが一致しません。", "error")
        else:
            db = get_db()
            try:
                cursor = db.execute(
                    "INSERT INTO users (display_name, email, password_hash, grade, created_at) VALUES (?, ?, ?, ?, ?)",
                    (display_name, email, generate_password_hash(password), grade, now_text()),
                )
                db.commit()
            except sqlite3.IntegrityError:
                flash("このメールアドレスはすでに登録されています。", "error")
            else:
                session.clear()
                session["user_id"] = cursor.lastrowid
                get_csrf_token()
                flash("アカウントを作成しました。StudyLinkへようこそ！", "success")
                return redirect(url_for("index"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if get_current_user():
        return redirect(url_for("index"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("メールアドレスまたはパスワードが正しくありません。", "error")
        else:
            session.clear()
            session["user_id"] = user["id"]
            get_csrf_token()
            flash("ログインしました。", "success")
            next_url = request.args.get("next", "")
            # Only allow local paths to prevent open redirects.
            if next_url.startswith("/") and not next_url.startswith("//"):
                return redirect(next_url)
            return redirect(url_for("index"))

    return render_template("login.html")


@app.post("/logout")
@login_required
def logout():
    session.clear()
    flash("ログアウトしました。", "success")
    return redirect(url_for("index"))


@app.route("/posts")
def posts():
    keyword = request.args.get("q", "").strip()[:100]
    category = request.args.get("category", "")
    grade = request.args.get("grade", "")
    conditions = []
    params = []

    if keyword:
        conditions.append("(p.title LIKE ? OR p.content LIKE ?)")
        params.extend([f"%{keyword}%", f"%{keyword}%"])
    if category in CATEGORIES:
        conditions.append("p.category = ?")
        params.append(category)
    if grade in GRADES:
        conditions.append("u.grade = ?")
        params.append(grade)

    where_sql = "WHERE " + " AND ".join(conditions) if conditions else ""
    result_posts = post_query(where_sql, tuple(params))
    return render_template(
        "posts.html", posts=result_posts, keyword=keyword, selected_category=category, selected_grade=grade
    )


@app.route("/post/new", methods=["GET", "POST"])
@login_required
def new_post():
    if request.method == "POST":
        category = request.form.get("category", "")
        title = request.form.get("title", "").strip()
        content = request.form.get("content", "").strip()
        user = get_current_user()

        if category not in CATEGORIES:
            flash("カテゴリーを選択してください。", "error")
        elif not title or len(title) > 80:
            flash("タイトルは1〜80文字で入力してください。", "error")
        elif not content or len(content) > 2000:
            flash("本文は1〜2000文字で入力してください。", "error")
        else:
            db = get_db()
            cursor = db.execute(
                "INSERT INTO posts (user_id, category, title, content, created_at) VALUES (?, ?, ?, ?, ?)",
                (user["id"], category, title, content, now_text()),
            )
            db.commit()
            flash("投稿しました！", "success")
            return redirect(url_for("post_detail", post_id=cursor.lastrowid))

    return render_template("post_form.html")


@app.route("/post/<int:post_id>")
def post_detail(post_id: int):
    item = post_query("WHERE p.id = ?", (post_id,))
    if not item:
        abort(404)
    post = item[0]
    comments = get_db().execute(
        """SELECT c.*, u.display_name FROM comments c
           JOIN users u ON u.id = c.user_id
           WHERE c.post_id = ? ORDER BY c.created_at ASC""",
        (post_id,),
    ).fetchall()
    user = get_current_user()
    liked = False
    if user:
        liked = get_db().execute(
            "SELECT 1 FROM likes WHERE post_id = ? AND user_id = ?", (post_id, user["id"])
        ).fetchone() is not None
    return render_template("post_detail.html", post=post, comments=comments, liked=liked)


@app.post("/post/<int:post_id>/comment")
@login_required
def add_comment(post_id: int):
    db = get_db()
    post = db.execute("SELECT id FROM posts WHERE id = ?", (post_id,)).fetchone()
    if post is None:
        abort(404)
    content = request.form.get("content", "").strip()
    if not content or len(content) > 1000:
        flash("コメントは1〜1000文字で入力してください。", "error")
    else:
        user = get_current_user()
        db.execute(
            "INSERT INTO comments (post_id, user_id, content, created_at) VALUES (?, ?, ?, ?)",
            (post_id, user["id"], content, now_text()),
        )
        db.commit()
        flash("コメントを投稿しました。", "success")
    return redirect(url_for("post_detail", post_id=post_id) + "#comments")


@app.post("/post/<int:post_id>/like")
@login_required
def toggle_like(post_id: int):
    db = get_db()
    post = db.execute("SELECT id FROM posts WHERE id = ?", (post_id,)).fetchone()
    if post is None:
        abort(404)
    user = get_current_user()
    existing = db.execute(
        "SELECT id FROM likes WHERE post_id = ? AND user_id = ?", (post_id, user["id"])
    ).fetchone()
    if existing:
        db.execute("DELETE FROM likes WHERE id = ?", (existing["id"],))
    else:
        db.execute(
            "INSERT INTO likes (post_id, user_id, created_at) VALUES (?, ?, ?)",
            (post_id, user["id"], now_text()),
        )
    db.commit()
    return redirect(url_for("post_detail", post_id=post_id))


@app.post("/post/<int:post_id>/resolve")
@login_required
def toggle_resolved(post_id: int):
    db = get_db()
    post = db.execute("SELECT user_id, is_resolved FROM posts WHERE id = ?", (post_id,)).fetchone()
    if post is None:
        abort(404)
    user = get_current_user()
    if post["user_id"] != user["id"]:
        abort(403)
    db.execute("UPDATE posts SET is_resolved = ? WHERE id = ?", (0 if post["is_resolved"] else 1, post_id))
    db.commit()
    flash("解決状態を更新しました。", "success")
    return redirect(url_for("post_detail", post_id=post_id))


@app.post("/post/<int:post_id>/delete")
@login_required
def delete_post(post_id: int):
    db = get_db()
    post = db.execute("SELECT user_id FROM posts WHERE id = ?", (post_id,)).fetchone()
    if post is None:
        abort(404)
    user = get_current_user()
    if post["user_id"] != user["id"]:
        abort(403)
    db.execute("DELETE FROM posts WHERE id = ?", (post_id,))
    db.commit()
    flash("投稿を削除しました。", "success")
    return redirect(url_for("mypage"))


@app.route("/mypage")
@login_required
def mypage():
    user = get_current_user()
    mine = post_query("WHERE p.user_id = ?", (user["id"],))
    return render_template("mypage.html", posts=mine)


@app.route("/ranking")
def ranking():
    ranked_posts = post_query(order_sql="like_count DESC, p.created_at DESC")[:20]
    return render_template("ranking.html", posts=ranked_posts)


@app.errorhandler(400)
def bad_request(error):
    return render_template("error.html", code=400, message=getattr(error, "description", "リクエストを確認してください。")), 400


@app.errorhandler(403)
def forbidden(_error):
    return render_template("error.html", code=403, message="この操作を行う権限がありません。"), 403


@app.errorhandler(404)
def not_found(_error):
    return render_template("error.html", code=404, message="ページが見つかりませんでした。"), 404


# Create the database tables when the app starts.
with app.app_context():
    init_db()


if __name__ == "__main__":
    # Development only. Use a production WSGI server for deployment.
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1", host="127.0.0.1", port=5000)
