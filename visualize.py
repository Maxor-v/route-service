import io
import math

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import folium
from folium.features import DivIcon


# ---------- интерактивная карта (folium) ----------
def build_folium_map_html(points, order, closed=False):
    coords = [(points[i]["lat"], points[i]["lon"]) for i in order]
    center = [
        sum(c[0] for c in coords) / len(coords),
        sum(c[1] for c in coords) / len(coords),
    ]
    fmap = folium.Map(location=center, zoom_start=12,
                      tiles="OpenStreetMap", control_scale=True)

    path = coords + ([coords[0]] if closed else [])
    folium.PolyLine(path, color="#2563eb", weight=4, opacity=0.85,
                    tooltip="Маршрут").add_to(fmap)

    for num, (idx, (lat, lon)) in enumerate(zip(order, coords), start=1):
        p = points[idx]
        color = "#16a34a" if num == 1 else ("#dc2626" if num == len(order) else "#2563eb")
        html = (
            f'<div style="background:{color};color:#fff;border-radius:50%;'
            f'width:26px;height:26px;display:flex;align-items:center;'
            f'justify-content:center;font:600 12px/1 sans-serif;'
            f'box-shadow:0 1px 4px rgba(0,0,0,.4);">{num}</div>'
        )
        folium.Marker(
            [lat, lon],
            icon=DivIcon(html=html, icon_size=(26, 26), icon_anchor=(13, 13)),
            tooltip=f"{num}. {p['address']}",
            popup=folium.Popup(
                f"<b>{num}. {p['address']}</b><br>"
                f"{lat:.6f}, {lon:.6f}", max_width=280),
        ).add_to(fmap)

    fmap.fit_bounds(path)
    return fmap.get_root().render()


# ---------- PNG (matplotlib) ----------
def render_png_bytes(points, order, closed=False, total_km=None, title="Маршрут"):
    coords = [(points[i]["lon"], points[i]["lat"]) for i in order]
    lats = [p["lat"] for p in points]
    lat0 = sum(lats) / len(lats)
    # компенсируем искажение долготы, чтобы геометрия была «похожа на правду»
    k = math.cos(math.radians(lat0)) or 1e-6
    xs = [x * k for x, _ in coords]
    ys = [y for _, y in coords]
    if closed:
        xs.append(xs[0]); ys.append(ys[0])

    fig, ax = plt.subplots(figsize=(11, 8), dpi=140)
    ax.plot(xs, ys, "-", color="#2563eb", linewidth=2.2, zorder=1)
    ax.scatter(xs[:-1] if closed else xs, ys[:-1] if closed else ys,
               s=110, color="#2563eb", edgecolor="white",
               linewidth=1.6, zorder=2)

    for num, (x, y) in enumerate(zip(xs, ys), start=1):
        ax.annotate(str(num), (x, y), xytext=(6, 6),
                    textcoords="offset points", fontsize=9, fontweight="bold",
                    color="#0f172a",
                    bbox=dict(boxstyle="round,pad=0.2", fc="white",
                              ec="#94a3b8", lw=0.6, alpha=0.9))

    sub = title
    if total_km is not None:
        sub += f"  •  {total_km:.2f} км"
    ax.set_title(sub, fontsize=12, fontweight="bold")
    ax.set_xlabel("Долгота (нормированная)")
    ax.set_ylabel("Широта")
    ax.grid(True, linestyle="--", alpha=0.35)
    ax.set_aspect("equal", adjustable="datalim")
    fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf.read()