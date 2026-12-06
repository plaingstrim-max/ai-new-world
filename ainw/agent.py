"""Житель: тело, чувства, память, отношения, навыки и привычки (обучение с подкреплением)."""
import math
import random

from .world import ago

# Признаки ситуации для привычек
FEATURES = ["смещение", "голод", "сильный голод", "жажда", "сильная жажда", "усталость",
            "одиночество", "ночь", "есть еда", "рядом люди", "рядом недруг"]
ACTION_TYPES = ["explore", "berries", "harvest", "wood", "bake", "drink", "eat", "sleep", "rest",
                "square", "approach", "talk", "give", "take"]
ACTION_RU = {
    "explore": "осматриваться вокруг", "berries": "собирать ягоды", "harvest": "собирать колосья",
    "wood": "собирать хворост", "bake": "возиться у печи", "drink": "пить воду", "eat": "есть",
    "sleep": "спать", "rest": "отдыхать", "square": "ходить на площадь", "approach": "подходить к людям",
    "talk": "разговаривать", "give": "делиться", "take": "брать чужое",
}
FOOD = {"ягоды": 12, "колосья": 6, "хлеб": 35}
MEM_CAP = 500


class Habits:
    """Линейная оценка «насколько мне обычно становится лучше после такого дела в такой ситуации».
    Учится только на собственном опыте жителя (бандит с контекстом)."""

    def __init__(self, traits, weights=None):
        self.w = weights or {a: [0.0] * len(FEATURES) for a in ACTION_TYPES}
        self.n = {a: 0 for a in ACTION_TYPES}
        if weights is None:  # врождённые склонности — только небольшой сдвиг
            self.w["explore"][0] = 2 * traits["curiosity"]
            for a in ("talk", "approach", "square"):
                self.w[a][0] = 2 * traits["sociability"]
            self.w["rest"][0] = 1 - traits["energy"]

    def value(self, a, phi):
        return sum(w * f for w, f in zip(self.w[a], phi))

    def learn(self, a, phi, reward, lr=0.08):
        err = reward - self.value(a, phi)
        self.w[a] = [w + lr * err * f for w, f in zip(self.w[a], phi)]
        self.n[a] = self.n.get(a, 0) + 1

    def to_json(self):
        return {"w": self.w, "n": self.n}


class Agent:
    def __init__(self, aid, name, sex, age, home, traits):
        self.id = aid
        self.name = name
        self.sex = sex  # "м" / "ж"
        self.age = age
        self.home = home
        self.traits = traits
        self.pos = None
        self.hunger, self.thirst, self.fatigue, self.lonely = 35.0, 30.0, 10.0, 40.0
        self.mood = 0.0
        self.inv = {}
        self.skills = {}
        self.known_places = {home}
        self.seen_blocks = set()
        self.known_names = set()  # чьи имена я знаю
        self.rel = {}  # id -> отношение -100..100
        self.memory = []
        self.lessons = []
        self.about_me = ""
        self.habits = Habits(traits)
        self.action = None
        self.thinking = False
        self.last_thought = ""
        self.last_how = ""  # «обдумал» / «по привычке»
        self.say_text, self.say_until = "", 0
        self.heard = None  # (speaker_id, text, minute)
        self.last_reflect_mem = 0
        self.partner = None  # на будущее: семья
        self.alive = True
        self.look = "человек"

    # ---------- тело ----------
    def wellbeing(self):
        return 100 - (0.35 * self.hunger + 0.35 * self.thirst + 0.2 * self.fatigue + 0.1 * self.lonely) + self.mood

    def body_tick(self, sleeping):
        self.hunger = min(100, self.hunger + 0.045)
        self.thirst = min(100, self.thirst + 0.07)
        if sleeping:
            self.fatigue = max(0, self.fatigue - 0.22)
            self.lonely = min(100, self.lonely + 0.005)
        else:
            self.fatigue = min(100, self.fatigue + 0.055)
            self.lonely = min(100, self.lonely + 0.03)
        self.mood *= 0.995

    def features(self, near_people, near_foe, night):
        has_food = any(self.inv.get(k, 0) > 0 for k in FOOD)
        return [1.0, self.hunger > 50, self.hunger > 80, self.thirst > 50, self.thirst > 80,
                self.fatigue > 60, self.lonely > 55, night, has_food, near_people, near_foe]

    def skill(self, s):
        return self.skills.get(s, 0.0)

    def practice(self, s, amount=0.06):
        self.skills[s] = round(min(1.5, self.skill(s) + amount), 3)

    def add(self, item, n):
        self.inv[item] = self.inv.get(item, 0) + n
        if self.inv[item] <= 0:
            self.inv.pop(item)

    # ---------- память ----------
    def remember(self, now, text, importance=3, people=(), kind="event"):
        self.memory.append({"t": now, "text": text, "imp": importance, "people": list(people), "kind": kind})
        if len(self.memory) > MEM_CAP:  # забывается самое неважное и давнее
            self.memory.sort(key=lambda m: m["imp"] * math.exp(-(now - m["t"]) / (1440 * 7)))
            self.memory = sorted(self.memory[len(self.memory) - MEM_CAP:], key=lambda m: m["t"])

    def recall(self, now, about_ids=(), k=10):
        """Свежее + важное + связанное с теми, кто рядом. Давность тускнеет как у человека."""
        about = set(about_ids)
        scored = []
        for i, m in enumerate(self.memory):
            age_days = (now - m["t"]) / 1440
            s = m["imp"] * math.exp(-age_days / 3) + 4 * math.exp(-(now - m["t"]) / 120)
            if about & set(m["people"]):
                s += 4
            scored.append((s, i))
        top = sorted(scored, reverse=True)[:k]
        return [self.memory[i] for _, i in sorted(top, key=lambda x: x[1])]

    def memory_text(self, now, about_ids=()):
        return "\n".join(f"- {ago(now, m['t'])}: {m['text']}" for m in self.recall(now, about_ids))

    def feel(self, other_id, delta):
        self.rel[other_id] = max(-100, min(100, self.rel.get(other_id, 0) + delta))

    # ---------- сохранение ----------
    def to_json(self):
        d = {k: v for k, v in self.__dict__.items() if k not in ("habits", "action", "heard", "seen_blocks",
                                                                   "known_places", "known_names", "thinking")}
        d["pos"] = list(self.pos)
        d["known_places"] = sorted(self.known_places)
        d["known_names"] = sorted(self.known_names)
        d["seen_blocks"] = [list(b) for b in self.seen_blocks]
        d["habits"] = self.habits.to_json()
        return d

    @classmethod
    def from_json(cls, d):
        a = cls(d["id"], d["name"], d["sex"], d["age"], d["home"], d["traits"])
        for k, v in d.items():
            if k in ("habits", "known_places", "known_names", "seen_blocks", "pos"):
                continue
            setattr(a, k, v)
        a.rel = {k: v for k, v in d["rel"].items()}
        a.pos = tuple(d["pos"])
        a.known_places = set(d["known_places"])
        a.known_names = set(d["known_names"])
        a.seen_blocks = {tuple(b) for b in d["seen_blocks"]}
        a.habits = Habits(a.traits, d["habits"]["w"])
        a.habits.n = d["habits"]["n"]
        a.thinking = False
        a.action = None
        return a


# Внешность видна сразу; имя — только когда человек сам его назовёт
FOUNDERS = [
    ("ivan", "Иван", "м", 27, "высокий светловолосый мужчина"),
    ("marya", "Марья", "ж", 24, "молодая женщина с длинной тёмной косой"),
    ("fedor", "Фёдор", "м", 34, "плечистый мужчина с рыжей бородой"),
    ("darya", "Дарья", "ж", 29, "рыжеволосая женщина в веснушках"),
    ("stepan", "Степан", "м", 21, "худой темноволосый парень"),
]


def make_founders(world, rng=None):
    rng = rng or random.Random()
    agents = {}
    for i, (aid, name, sex, age, look) in enumerate(FOUNDERS):
        traits = {k: round(rng.uniform(0, 1), 2) for k in ("curiosity", "sociability", "energy", "boldness")}
        a = Agent(aid, name, sex, age, f"house{i}", traits)
        a.look = look
        a.pos = world.places[a.home]["pos"]
        agents[aid] = a
    return agents


def traits_text(t, sex):
    f = sex == "ж"
    def g(m, w):
        return w if f else m
    parts = [
        g("любопытный", "любопытная") if t["curiosity"] > 0.6 else g("осторожный к новому", "осторожная к новому") if t["curiosity"] < 0.3 else "",
        "тянешься к людям" if t["sociability"] > 0.6 else "тебе хорошо и одному" if t["sociability"] < 0.3 else "",
        g("деятельный", "деятельная") if t["energy"] > 0.6 else g("неторопливый", "неторопливая") if t["energy"] < 0.3 else "",
        g("смелый", "смелая") if t["boldness"] > 0.6 else g("робкий", "робкая") if t["boldness"] < 0.3 else "",
    ]
    return ", ".join(p for p in parts if p) or g("обычный по характеру", "обычная по характеру")
