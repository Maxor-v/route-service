import csv
import io
import os
from dotenv import load_dotenv


from flask import (Flask, render_template, request, redirect,
                   url_for, flash, send_file, abort, Response)

from database import init_db, get_db, close_db
from optimizer import optimize_route
from visualize import build_folium_map_html, render_png_bytes
from collections import Counter

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))
MAX_POINTS = 200


# ---------------- утилиты парсинга ----------------
def _to_float(raw: str) -> float:
    return float(str(raw).strip().replace(",", "."))


def _validate(lat, lon):
    if not (-90 <= lat <= 90):
        raise ValueError(f"Широта вне диапазона: {lat}")
    if not (-180 <= lon <= 180):
        raise ValueError(f"Долгота вне диапазона: {lon}")


def _row_from_parts(parts, line_no):
    """parts: ['адрес', 'lat', 'lon'] или ['lat', 'lon']."""
    parts = [p.strip() for p in parts if p is not None]
    parts = [p for p in parts if p != ""]
    if len(parts) == 2:
        address, lat, lon = f"Точка {line_no}", parts[0], parts[1]
    elif len(parts) >= 3:
        address, lat, lon = parts[0], parts[-2], parts[-1]
    else:
        raise ValueError(f"Строка {line_no}: недостаточно данных")
    lat, lon = _to_float(lat), _to_float(lon)
    _validate(lat, lon)
    return {"address": address or f"Точка {line_no}", "lat": lat, "lon": lon}


def parse_text(text: str):
    rows = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        sep = ";" if ";" in line else ","
        parts = line.split(sep)
        rows.append(_row_from_parts(parts, line_no))
    return rows




def _detect_delimiter(text: str) -> str:
    """Выбирает разделитель, при котором больше всего строк имеют
    валидные числовые широту и долготу в последних двух колонках.
    Запятая внутри адреса (без кавычек) при этом не ломает парсинг."""
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        return ","

    best, best_score = ",", -1.0
    for delim in (";", "\t", ",", "|"):
        if not any(delim in l for l in lines):
            continue

        valid = 0
        col_counts = []
        for line in lines:
            parts = line.split(delim)
            col_counts.append(len(parts))
            if len(parts) >= 3:
                try:
                    _to_float(parts[-2])
                    _to_float(parts[-1])
                    valid += 1
                except Exception:
                    pass

        if valid == 0:
            continue

        # насколько «ровные» строки по числу колонок
        common_count, common_freq = Counter(col_counts).most_common(1)[0]
        consistency = common_freq / len(col_counts)

        # приоритет — числу валидных строк, тай-брейк — консистентности.
        # Это автоматически ставит ; и \t выше , когда в адресах есть запятые.
        score = valid + consistency
        if score > best_score:
            best_score, best = score, delim

    return best


def parse_csv(file_storage):
    raw = file_storage.read()
    text = None
    for enc in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("Не удалось определить кодировку файла")

    delim = _detect_delimiter(text)
    reader = list(csv.reader(io.StringIO(text), delimiter=delim))
    reader = [r for r in reader if any((c or "").strip() for c in r)]
    if not reader:
        raise ValueError("CSV пуст")

    def looks_numeric(cell):
        try:
            _to_float(cell)
            return True
        except Exception:
            return False

    first = reader[0]
    has_header = (
        len(first) >= 2
        and not (looks_numeric(first[-1]) and looks_numeric(first[-2]))
    )
    if has_header:
        reader = reader[1:]

    rows = []
    for i, parts in enumerate(reader, start=2 if has_header else 1):
        rows.append(_row_from_parts(parts, i))
    return rows

# ---------------- приложение ----------------
def create_app():
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-change-me"),
        DATABASE=os.path.join(
            BASE_DIR, os.environ.get("DATABASE_PATH", "routes.db")
        ),
        MAX_CONTENT_LENGTH=int(os.environ. ("MAX_UPLOAD_MB", "4")) * 1024 * 1024,
        SESSION_COOKIE_SECURE=os.environ.get("FLASK_ENV") == "production",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    init_db(app)
    app.teardown_appcontext(close_db)
    return app

app = create_app()


@app.get("/")
def index():
    db = get_db()
    routes = db.execute(
        "SELECT id, name, created_at, total_distance, points_count "
        "FROM routes ORDER BY id DESC LIMIT 20"
    ).fetchall()
    return render_template("index.html", routes=routes)


@app.post("/upload")
def upload():
    name = (request.form.get("name") or "Маршрут").strip()[:120]
    closed = request.form.get("closed") == "on"
    raw_text = request.form.get("addresses", "")
    file = request.files.get("csv_file")

    try:
        if file and file.filename:
            rows = parse_csv(file)
        elif raw_text.strip():
            rows = parse_text(raw_text)
        else:
            raise ValueError("Загрузите CSV или введите список вручную")
    except ValueError as e:
        flash(str(e), "error")
        return redirect(url_for("index"))

    if len(rows) < 2:
        flash("Нужно минимум 2 точки для расчёта маршрута", "error")
        return redirect(url_for("index"))
    if len(rows) > MAX_POINTS:
        flash(f"Слишком много точек ({len(rows)}), максимум {MAX_POINTS}", "error")
        return redirect(url_for("index"))

    result = optimize_route(rows, closed=closed)

    db = get_db()
    cur = db.execute(
        "INSERT INTO routes(name, total_distance, points_count, closed) "
        "VALUES (?,?,?,?)",
        (name, result["distance_km"], len(rows), int(closed)),
    )
    route_id = cur.lastrowid
    for pos, idx in enumerate(result["order"]):
        p = rows[idx]
        db.execute(
            "INSERT INTO points(route_id, address, lat, lon, position) "
            "VALUES (?,?,?,?,?)",
            (route_id, p["address"], p["lat"], p["lon"], pos),
        )
    db.commit()
    return redirect(url_for("show_route", route_id=route_id))


def _load_route(route_id):
    db = get_db()
    route = db.execute("SELECT * FROM routes WHERE id=?", (route_id,)).fetchone()
    if route is None:
        abort(404)
    pts = db.execute(
        "SELECT address, lat, lon, position FROM points "
        "WHERE route_id=? ORDER BY position", (route_id,)
    ).fetchall()
    return route, pts


@app.get("/route/<int:route_id>")
def show_route(route_id):
    route, pts = _load_route(route_id)
    return render_template("route.html", route=route, points=pts)


@app.get("/route/<int:route_id>/map.html")
def route_map(route_id):
    route, pts = _load_route(route_id)
    points = [{"address": p["address"], "lat": p["lat"], "lon": p["lon"]} for p in pts]
    html = build_folium_map_html(points, list(range(len(points))),
                                 closed=bool(route["closed"]))
    return Response(html, mimetype="text/html")


@app.get("/route/<int:route_id>/export.png")
def export_png(route_id):
    route, pts = _load_route(route_id)
    points = [{"address": p["address"], "lat": p["lat"], "lon": p["lon"]} for p in pts]
    data = render_png_bytes(points, list(range(len(points))),
                            closed=bool(route["closed"]),
                            total_km=route["total_distance"],
                            title=route["name"])
    return send_file(io.BytesIO(data), mimetype="image/png", as_attachment=True,
                     download_name=f"route_{route_id}.png")


@app.get("/route/<int:route_id>/export.csv")
def export_csv(route_id):
    route, pts = _load_route(route_id)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["order", "address", "lat", "lon"])
    for p in pts:
        w.writerow([p["position"] + 1, p["address"], p["lat"], p["lon"]])
    return send_file(io.BytesIO(buf.getvalue().encode("utf-8-sig")),
                     mimetype="text/csv", as_attachment=True,
                     download_name=f"route_{route_id}.csv")


@app.post("/route/<int:route_id>/delete")
def delete_route(route_id):
    db = get_db()
    db.execute("DELETE FROM routes WHERE id=?", (route_id,))
    db.commit()
    flash("Маршрут удалён", "ok")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)