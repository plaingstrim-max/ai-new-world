"""Карта деревни, места, ресурсы и часы мира."""
from collections import deque

W, H = 48, 32

GRASS, PATH, WATER, FOREST, FIELD, FLOOR, WALL, BRIDGE, WELL, OVEN = range(10)
PASSABLE = {GRASS, PATH, FOREST, FIELD, FLOOR, BRIDGE}
TERRAIN_NAME = {
    GRASS: "на лугу", PATH: "на тропинке", FOREST: "в лесу", FIELD: "в поле",
    FLOOR: "в доме", BRIDGE: "на мосту", WATER: "у воды",
}

MIN_PER_DAY = 1440

# Дома: левый верхний угол (5×5 со стенами, дверь снизу посередине)
HOUSE_CORNERS = [(2, 2), (9, 2), (16, 2), (23, 2), (2, 9)]


class World:
    def __init__(self):
        self.tiles = [[GRASS] * W for _ in range(H)]
        self.places = {}  # id -> {name, kind, pos:(x,y)}
        self.res = {"berries": 30, "grain": 40}
        self._build()

    # ---------- построение карты ----------
    def _set(self, x, y, t):
        if 0 <= x < W and 0 <= y < H:
            self.tiles[y][x] = t

    def _rect(self, x0, y0, x1, y1, t):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                self._set(x, y, t)

    def _path(self, a, b):
        (x0, y0), (x1, y1) = a, b
        step = 1 if x1 >= x0 else -1
        for x in range(x0, x1 + step, step):
            if self.tiles[y0][x] in (GRASS, FIELD, FOREST):
                self._set(x, y0, PATH)
        step = 1 if y1 >= y0 else -1
        for y in range(y0, y1 + step, step):
            if self.tiles[y][x1] in (GRASS, FIELD, FOREST):
                self._set(x1, y, PATH)

    def _build(self):
        # лес за рекой и опушка
        self._rect(37, 0, W - 1, H - 1, FOREST)
        for (x, y) in [(30, 2), (31, 3), (29, 27), (30, 28), (31, 29), (1, 30), (2, 29), (44, 0)]:
            self._set(x, y, FOREST)
        # река с мостом
        self._rect(34, 0, 35, H - 1, WATER)
        self._set(34, 16, BRIDGE)
        self._set(35, 16, BRIDGE)
        # поле
        self._rect(4, 21, 15, 28, FIELD)
        # площадь с колодцем
        self._rect(16, 13, 22, 18, PATH)
        self._set(19, 15, WELL)
        # печь
        self._set(21, 23, OVEN)
        # дома
        doors = []
        for i, (cx, cy) in enumerate(HOUSE_CORNERS):
            self._rect(cx, cy, cx + 4, cy + 4, WALL)
            self._rect(cx + 1, cy + 1, cx + 3, cy + 3, FLOOR)
            door = (cx + 2, cy + 4)
            self._set(*door, FLOOR)
            doors.append(door)
            self.places[f"house{i}"] = {"name": f"дом {i + 1}", "kind": "house", "pos": (cx + 2, cy + 2)}
        # тропинки
        for d in doors:
            self._path((d[0], d[1] + 1), (19, 13))
        self._path((19, 18), (19, 22))
        self._path((19, 22), (10, 22))
        self._path((22, 16), (33, 16))
        self._path((36, 16), (40, 16))
        self.places.update({
            "square": {"name": "площадь", "kind": "square", "pos": (18, 17)},
            "well": {"name": "колодец", "kind": "water", "pos": (19, 16)},
            "field": {"name": "поле с колосьями", "kind": "field", "pos": (9, 24)},
            "oven": {"name": "печь", "kind": "oven", "pos": (21, 24)},
            "river": {"name": "река", "kind": "water", "pos": (33, 10)},
            "forest": {"name": "лес с ягодами", "kind": "forest", "pos": (41, 14)},
        })

    # ---------- геометрия ----------
    def passable(self, x, y):
        return 0 <= x < W and 0 <= y < H and self.tiles[y][x] in PASSABLE

    def find_path(self, start, goal, blocked=None):
        """BFS по клеткам; возвращает список шагов без стартовой клетки."""
        if start == goal:
            return []
        if not self.passable(*goal):
            goal = self.nearest_passable(goal)
        prev = {start: None}
        q = deque([start])
        while q:
            cur = q.popleft()
            if cur == goal:
                break
            x, y = cur
            for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                n = (nx, ny)
                if n not in prev and self.passable(nx, ny):
                    prev[n] = cur
                    q.append(n)
        if goal not in prev:
            return []
        out = []
        cur = goal
        while cur != start:
            out.append(cur)
            cur = prev[cur]
        out.reverse()
        return out

    def nearest_passable(self, p):
        x0, y0 = p
        for r in range(1, 6):
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    if self.passable(x0 + dx, y0 + dy):
                        return (x0 + dx, y0 + dy)
        return p

    @staticmethod
    def dist(a, b):
        return abs(a[0] - b[0]) + abs(a[1] - b[1])

    def where(self, pos, known):
        """Словесное описание места, где стоит житель."""
        best, bd = None, 99
        for pid in known:
            pl = self.places[pid]
            d = self.dist(pos, pl["pos"])
            lim = 2 if pl["kind"] == "house" else 4
            if d <= lim and d < bd:
                best, bd = pl, d
        if best:
            if best["kind"] == "house":
                return f"в доме ({best['name']})"
            return f"у места «{best['name']}»"
        return TERRAIN_NAME.get(self.tiles[pos[1]][pos[0]], "где-то")

    # ---------- ресурсы ----------
    def daily_regrow(self):
        self.res["berries"] = min(40, self.res["berries"] + 10)
        self.res["grain"] = min(60, self.res["grain"] + 12)

    def to_json(self):
        return {"w": W, "h": H, "tiles": self.tiles, "places": self.places}


# ---------- время ----------
def part_of_day(minute):
    h = (minute % MIN_PER_DAY) // 60
    if 5 <= h < 11:
        return "утро"
    if 11 <= h < 17:
        return "день"
    if 17 <= h < 22:
        return "вечер"
    return "ночь"


def is_dark(minute):
    h = (minute % MIN_PER_DAY) // 60
    return h >= 21 or h < 5


def plural(n, one, few, many):
    n = abs(n)
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def ago(now, t):
    d = now // MIN_PER_DAY - t // MIN_PER_DAY
    if d == 0:
        mins = now - t
        if mins < 60:
            return "только что"
        return {"утро": "сегодня утром", "день": "сегодня днём", "вечер": "сегодня вечером",
                "ночь": "этой ночью"}[part_of_day(t)]
    if d == 1:
        return "вчера"
    if d < 7:
        return f"{d} {plural(d, 'день', 'дня', 'дней')} назад"
    w = d // 7
    return f"{w} {plural(w, 'неделю', 'недели', 'недель')} назад"


def clock_text(minute):
    day = minute // MIN_PER_DAY + 1
    h, m = (minute % MIN_PER_DAY) // 60, minute % 60
    return day, f"{h:02d}:{m:02d}"
