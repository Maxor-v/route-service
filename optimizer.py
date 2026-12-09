"""TSP-эвристика: nearest neighbor + 2-opt, точный перебор для малых N."""
import math
from itertools import permutations

EARTH_R = 6371.0088  # км


def haversine(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R * math.asin(math.sqrt(a))


def build_matrix(points):
    n = len(points)
    m = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            d = haversine(points[i]["lat"], points[i]["lon"],
                          points[j]["lat"], points[j]["lon"])
            m[i][j] = m[j][i] = d
    return m


def route_length(order, m, closed=False):
    total = sum(m[order[i]][order[i + 1]] for i in range(len(order) - 1))
    if closed and len(order) > 1:
        total += m[order[-1]][order[0]]
    return total


def nearest_neighbor(m, start=0):
    n = len(m)
    visited = [False] * n
    order = [start]
    visited[start] = True
    for _ in range(n - 1):
        last = order[-1]
        nxt = min((j for j in range(n) if not visited[j]),
                  key=lambda j: m[last][j])
        order.append(nxt)
        visited[nxt] = True
    return order


def two_opt(order, m, closed=False, max_passes=200):
    best = order[:]
    best_len = route_length(best, m, closed)
    n = len(best)
    for _ in range(max_passes):
        improved = False
        for i in range(0, n - 1):
            for j in range(i + 2, n):
                if i == 0 and j == n - 1:  # разворот всего маршрута не нужен
                    continue
                candidate = best[:i + 1] + best[i + 1:j + 1][::-1] + best[j + 1:]
                cand_len = route_length(candidate, m, closed)
                if cand_len + 1e-9 < best_len:
                    best, best_len = candidate, cand_len
                    improved = True
        if not improved:
            break
    return best


def exact_route(m, closed=False, limit=8):
    """Полный перебор перестановок. Стартовая точка фиксирована (индекс 0)."""
    n = len(m)
    if n > limit:
        return None
    rest = list(range(1, n))
    best_order, best_len = None, float("inf")
    for perm in permutations(rest):
        order = (0,) + perm
        d = route_length(list(order), m, closed)
        if d < best_len:
            best_order, best_len = list(order), d
    return best_order


def optimize_route(points, closed=False):
    """
    points: [{'address': str, 'lat': float, 'lon': float}, ...]
    Возвращает: {'order': [индексы], 'distance_km': float, 'algorithm': str}
    """
    n = len(points)
    if n == 0:
        raise ValueError("Список точек пуст")
    if n == 1:
        return {"order": [0], "distance_km": 0.0, "algorithm": "trivial"}

    m = build_matrix(points)

    exact = exact_route(m, closed=closed)
    if exact is not None:
        order, algo = exact, "exact (brute force)"
    else:
        order = nearest_neighbor(m, start=0)
        order = two_opt(order, m, closed=closed)
        algo = "nearest neighbor + 2-opt"

    return {
        "order": order,
        "distance_km": round(route_length(order, m, closed), 3),
        "algorithm": algo,
    }