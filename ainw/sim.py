"""Ход мира: время, восприятие, выбор, поступки и их последствия."""
import json
import math
import os
import random
import threading
import time
from collections import deque

from . import mind
from .agent import ACTION_RU, FOOD, Agent, make_founders
from .world import MIN_PER_DAY, W, H, World, clock_text, is_dark

SEE = 7          # радиус зрения, клеток
NEAR = 2         # «совсем рядом» — можно говорить, передавать
SOCIAL = ("approach", "talk", "give", "take")


def gen(name):  # родительный падеж: у Ивана, у Марьи
    if name[-1] in "яа":
        return name[:-1] + ("и" if name[-1] == "я" or name[-2] in "гкхжшчщ" else "ы")
    return name + "а"


def dat(name):  # дательный падеж: Ивану, Марье
    if name[-1] in "яа":
        return name[:-1] + "е"
    return name + "у"


class Sim:
    def __init__(self, data_dir, llm=None, seed=None):
        self.lock = threading.RLock()
        self.data_dir = data_dir
        self.state_file = os.path.join(data_dir, "state.json")
        self.rng = random.Random(seed)
        self.world = World()
        self.llm = llm or mind.LLM()
        self.minute = 6 * 60  # первый день, 06:00
        self.agents = {}
        self.events = deque(maxlen=400)
        self.ev_id = 0
        self.paused = False
        self.speed = 1.0
        self.day_real_seconds = float(os.environ.get("AINW_DAY_SECONDS", "1200"))  # сутки мира = 20 минут
        if not self.load():
            self.agents = make_founders(self.world, self.rng)
            for a in self.agents.values():
                a.remember(self.minute, f"{mind.g(a, 'Проснулся', 'Проснулась')} в доме. Ничего не помню о том, что было раньше.", 6)
            self.log("Мир начался. В деревне проснулись пятеро: они ничего не помнят и ничего не знают.")

    # ---------- журнал ----------
    def log(self, text, who=None):
        self.ev_id += 1
        day, hm = clock_text(self.minute)
        self.events.append({"id": self.ev_id, "day": day, "time": hm, "who": who, "text": text})

    # ---------- взгляд жителя ----------
    def nearby(self, a, r):
        return [o for o in self.agents.values()
                if o.id != a.id and o.alive and self.world.dist(a.pos, o.pos) <= r]

    def name_for(self, viewer, o):
        if o.id in viewer.known_names:
            return o.name
        return o.look

    def doing_text(self, o):
        if o.thinking:
            return "стоит задумавшись"
        act = o.action
        if not act:
            return "стоит"
        if act["path"] and act["type"] not in SOCIAL:
            return "идёт куда-то"
        return {"sleep": "спит", "berries": "собирает ягоды", "harvest": "рвёт колосья", "wood": "собирает хворост",
                "bake": "возится у печи", "drink": "пьёт воду", "eat": "ест", "rest": "отдыхает",
                "square": "стоит на площади", "explore": "осматривается", "approach": "идёт к кому-то",
                "talk": "разговаривает", "give": "что-то протягивает", "take": "тянется к чужому"}.get(act["type"], "")

    def perceive(self, a):
        for pid, pl in self.world.places.items():
            if pid not in a.known_places and self.world.dist(a.pos, pl["pos"]) <= SEE:
                a.known_places.add(pid)
                a.remember(self.minute, f"{mind.g(a, 'Нашёл', 'Нашла')} новое место: {pl['name']}.", 4)
                self.log(f"{a.name} впервые {mind.g(a, 'увидел', 'увидела')}: {pl['name']}", a.id)
        bx, by = a.pos[0] // 4, a.pos[1] // 4
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                a.seen_blocks.add((bx + dx, by + dy))
        for o in self.nearby(a, SEE):
            if o.id not in a.rel:
                a.rel[o.id] = 0
                a.remember(self.minute, f"Впервые {mind.g(a, 'увидел', 'увидела')} человека: {self.name_for(a, o)}.", 5, [o.id])

    # ---------- варианты поступков ----------
    def options(self, a):
        w, opts = self.world, []
        kp = a.known_places
        opts.append({"type": "explore", "label": "Пойти осмотреть незнакомые места"})
        if "forest" in kp:
            opts.append({"type": "berries", "label": "Пойти в лес собирать ягоды"})
            opts.append({"type": "wood", "label": "Набрать хвороста в лесу"})
        if "field" in kp:
            opts.append({"type": "harvest", "label": "Нарвать колосьев в поле"})
        if "oven" in kp and a.inv.get("колосья", 0) >= 2 and a.inv.get("хворост", 0) >= 1:
            opts.append({"type": "bake", "label": "Попробовать испечь хлеб в печи (есть колосья и хворост)"})
        waters = [p for p in ("well", "river") if p in kp]
        if waters:
            p = min(waters, key=lambda p: w.dist(a.pos, w.places[p]["pos"]))
            opts.append({"type": "drink", "place": p, "label": f"Попить воды ({w.places[p]['name']})"})
        for food in FOOD:
            if a.inv.get(food, 0) > 0:
                opts.append({"type": "eat", "item": food, "label": f"Поесть: {food} (у тебя {a.inv[food]})"})
        opts.append({"type": "sleep", "label": "Пойти домой и лечь спать"})
        opts.append({"type": "rest", "label": "Посидеть, отдохнуть"})
        if "square" in kp:
            opts.append({"type": "square", "label": "Пойти на площадь"})
        heard_from = a.heard["from"] if a.heard else None
        for o in self.nearby(a, SEE):
            n = self.name_for(a, o)
            sleeping = o.action and o.action["type"] == "sleep" and not o.action["path"]
            if o.id == heard_from:
                opts.append({"type": "talk", "target": o.id, "label": f"Ответить: {n}"})
            elif not sleeping:
                opts.append({"type": "talk", "target": o.id, "label": f"Заговорить: {n}"})
            if w.dist(a.pos, o.pos) > NEAR:
                opts.append({"type": "approach", "target": o.id, "label": f"Подойти: {n}"})
            for food in FOOD:
                if a.inv.get(food, 0) > 0:
                    opts.append({"type": "give", "target": o.id, "item": food, "label": f"Дать ({n}): {food}"})
            for item, cnt in o.inv.items():
                if cnt > 0:
                    opts.append({"type": "take", "target": o.id, "item": item,
                                 "label": f"Взять без спроса ({n}): {item}" + (" — пока спит" if sleeping else "")})
        return opts

    # ---------- выбор ----------
    def decide(self, a):
        opts = self.options(a)
        near = self.nearby(a, SEE)
        phi = a.features(bool(near), any(a.rel.get(o.id, 0) < -30 for o in near), is_dark(self.minute))
        vals = [a.habits.value(o["type"], phi) for o in opts]
        ranked = sorted(range(len(opts)), key=lambda i: -vals[i])
        hint = ""
        if a.habits.n and sum(a.habits.n.values()) >= 5:
            good = [opts[i]["label"].lower() for i in ranked[:2] if vals[i] > 1]
            hint = " или ".join(f"«{x}»" for x in good)
        if self.llm.available() and (a.heard or self.llm.idle()):
            a.thinking = True
            a.thinking_since = self.minute
            msgs = mind.decision_prompt(self, a, opts, hint)
            prio = 0 if a.heard else 1
            self.llm.submit(prio, msgs, lambda res, a=a, opts=opts, phi=phi: self._on_decision(a, opts, phi, res))
            return
        # интуиция: привычки, без слов (заговорить без модели житель не может)
        # сначала «чего хочется» (вид дела), потом конкретный вариант — чтобы число вариантов не решало за жителя
        by_type = {}
        for i, o in enumerate(opts):
            if o["type"] != "talk":
                by_type.setdefault(o["type"], []).append(i)
        types = list(by_type)
        temp = 3.0
        tv = [vals[by_type[t][0]] for t in types]
        mx = max(tv)
        t = self.rng.choices(types, [math.exp((v - mx) / temp) for v in tv])[0]
        i = self.rng.choice(by_type[t])
        a.last_how = "по привычке"
        a.heard = None
        self.start(a, opts[i], phi)

    def _on_decision(self, a, opts, phi, res):
        with self.lock:
            a.thinking = False
            if not a.alive:
                return
            if not res:
                a.heard = None
                return  # на следующем шаге решит привычкой
            try:
                i = int(res.get("choice", 0)) - 1
            except (TypeError, ValueError):
                i = -1
            if not 0 <= i < len(opts):
                i = 0
            opt = dict(opts[i])
            a.last_thought = str(res.get("thought", ""))[:400]
            a.last_how = "обдумал" if a.sex == "м" else "обдумала"
            if a.heard and res.get("feel") is not None:
                try:
                    f = max(-10, min(10, float(res["feel"])))
                    a.feel(a.heard["from"], f * 2)
                except (TypeError, ValueError):
                    pass
            if a.last_thought:
                a.remember(self.minute, f"Подумал{mind.g(a, '', 'а')}: «{a.last_thought}»", 2, kind="thought")
            a.heard = None
            if opt["type"] == "talk":
                say = res.get("say")
                text = say.strip() if isinstance(say, str) else ""
                if text in ("", "…", "..."):
                    return  # Без слов не начинаем разговор. На следующем шаге житель решит снова.
                opt["say"] = text[:300]
            self.start(a, opt, phi)

    # ---------- начало поступка ----------
    def _jitter(self, pos, r=2):
        for _ in range(10):
            p = (pos[0] + self.rng.randint(-r, r), pos[1] + self.rng.randint(-r, r))
            if self.world.passable(*p):
                return p
        return self.world.nearest_passable(pos)

    def start(self, a, opt, phi):
        t = opt["type"]
        P = self.world.places
        dest, work = a.pos, 0
        if t == "explore":
            unseen = [(bx, by) for bx in range(W // 4) for by in range(H // 4) if (bx, by) not in a.seen_blocks]
            if unseen:
                unseen.sort(key=lambda b: abs(b[0] * 4 - a.pos[0]) + abs(b[1] * 4 - a.pos[1]))
                bx, by = self.rng.choice(unseen[:4])
                dest = self.world.nearest_passable((bx * 4 + 2, by * 4 + 2))
            else:
                dest = self.world.nearest_passable((self.rng.randrange(W), self.rng.randrange(H)))
            work = 5
        elif t in ("berries", "wood"):
            dest, work = self._jitter(P["forest"]["pos"], 3), 40 if t == "berries" else 30
        elif t == "harvest":
            dest, work = self._jitter(P["field"]["pos"], 3), 45
        elif t == "bake":
            dest, work = P["oven"]["pos"], 60
        elif t == "drink":
            dest, work = P[opt["place"]]["pos"], 5
        elif t == "eat":
            work = 10
        elif t == "sleep":
            dest, work = P[a.home]["pos"], 10 ** 6
        elif t == "rest":
            work = 30
        elif t == "square":
            dest, work = self._jitter(P["square"]["pos"], 2), 20
        elif t in SOCIAL:
            work = 3
        path = [] if t in SOCIAL else self.world.find_path(a.pos, dest)
        a.action = dict(opt, path=path, work=work, wb0=a.wellbeing(), phi=phi, began=False, t0=self.minute)

    # ---------- шаг мира ----------
    def tick(self):
        with self.lock:
            self.minute += 1
            if self.minute % MIN_PER_DAY == 0:
                self.world.daily_regrow()
                day, _ = clock_text(self.minute)
                self.log(f"Наступил день {day}.")
            for a in self.agents.values():
                if not a.alive:
                    continue
                act = a.action
                sleeping = bool(act and act["type"] == "sleep" and act["began"])
                a.body_tick(sleeping)
                self.perceive(a)
                if a.say_text and self.minute > a.say_until:
                    a.say_text = ""
                if a.thinking:
                    if self.minute - getattr(a, "thinking_since", self.minute) > 120:
                        a.thinking = False  # долго не отвечает модель — решит иначе
                    continue
                if a.heard and self.minute - a.heard.get("t", self.minute) > 90:
                    a.heard = None  # момент упущен
                if not act and a.fatigue >= 99:  # свалился от усталости прямо где стоял
                    a.action = dict(type="sleep", label="уснуть где стоит", path=[], work=10 ** 6, wb0=a.wellbeing(),
                                    phi=a.features(False, False, is_dark(self.minute)), began=True, t0=self.minute)
                    a.remember(self.minute, "Так устал" + mind.g(a, "", "а") + ", что уснул" + mind.g(a, "", "а") + " прямо на месте.", 4)
                    continue
                if act and a.heard and act["type"] not in ("sleep", "eat", "drink", "talk"):
                    a.action = None  # окликнули — отвлёкся
                    act = None
                if act:
                    self.step(a)
                else:
                    self.decide(a)
            if self.minute % 60 == 0:
                self.save()

    def step(self, a):
        act = a.action
        t = act["type"]
        if t in SOCIAL:
            o = self.agents.get(act["target"])
            if not o or not o.alive:
                return self.finish(a)
            need = 1 if t == "take" else NEAR
            if self.world.dist(a.pos, o.pos) > need:
                if not act["path"] or self.minute % 4 == 0:
                    act["path"] = self.world.find_path(a.pos, o.pos)[:-1] or self.world.find_path(a.pos, o.pos)
                if act["path"]:
                    a.pos = act["path"].pop(0)
                if self.minute - act["t0"] > 120:
                    return self.finish(a)  # не догнал
                return
            if t == "approach":
                return self.finish(a)
        elif act["path"]:
            a.pos = act["path"].pop(0)
            return
        if not act["began"]:
            act["began"] = True
            self.begin(a, act)
            if a.action is None:
                return
        if t == "sleep":
            if a.fatigue <= 3 or a.hunger > 85 or a.thirst > 85:
                self.finish(a)
            return
        if t == "rest":
            a.fatigue = max(0, a.fatigue - 0.12)
        if t == "square" and self.nearby(a, 4):
            a.lonely = max(0, a.lonely - 0.05)
        act["work"] -= 1
        if act["work"] <= 0:
            self.finish(a)

    def begin(self, a, act):
        t = act["type"]
        if t == "talk":
            o = self.agents[act["target"]]
            text = act["say"]
            a.say_text, a.say_until = text, self.minute + 8
            for x, y in ((a, o), (o, a)):
                x.lonely = max(0, x.lonely - 15)
                x.rel.setdefault(y.id, 0)
            if a.name.lower() in text.lower():
                o.known_names.add(a.id)
            a.remember(self.minute, f"Я сказал{mind.g(a, '', 'а')} ({self.name_for(a, o)}): «{text}»", 4, [o.id])
            o.remember(self.minute, f"{self.name_for(o, a)} сказал{mind.g(a, '', 'а')} мне: «{text}»", 5, [a.id])
            o.heard = {"from": a.id, "t": self.minute, "text": f"{self.name_for(o, a)} говорит тебе: «{text}»"}
            # отношение собеседника — это последствие для того, кто говорит
            warmth = o.rel.get(a.id, 0)
            a.mood += warmth / 10
            last = a.__dict__.setdefault("last_deed", {}).get(o.id)
            if last and self.minute - last["t"] < 600 and abs(warmth) > 10:
                a.habits.learn(last["type"], last["phi"], warmth / 4)  # «как мой поступок отозвался»
            self.witness(a, o, 2, say=text)
            self.log(f"{a.name} → {o.name}: «{text}»", a.id)
        elif t == "give":
            o = self.agents[act["target"]]
            item = act["item"]
            if a.inv.get(item, 0) <= 0:
                return self.finish(a)
            a.add(item, -1)
            o.add(item, 1)
            o.feel(a.id, 15)
            o.mood += 8
            a.remember(self.minute, f"Отдал{mind.g(a, '', 'а')} ({self.name_for(a, o)}): {item}.", 5, [o.id])
            o.remember(self.minute, f"{self.name_for(o, a)} дал{mind.g(a, '', 'а')} мне: {item}.", 7, [a.id])
            o.heard = {"from": a.id, "t": self.minute, "text": f"{self.name_for(o, a)} протягивает тебе: {item}."}
            self.mark_deed(a, o, act)
            self.witness(a, o, 4, deed=f"дал{mind.g(a, '', 'а')}", item=item)
            self.log(f"{a.name} дал{mind.g(a, '', 'а')} {dat(o.name)}: {item}", a.id)
        elif t == "take":
            o = self.agents[act["target"]]
            item = act["item"]
            if o.inv.get(item, 0) <= 0:
                return self.finish(a)
            n = min(2, o.inv[item])
            o.add(item, -n)
            a.add(item, n)
            asleep = bool(o.action and o.action["type"] == "sleep" and o.action["began"])
            a.remember(self.minute, f"Взял{mind.g(a, '', 'а')} без спроса ({self.name_for(a, o)}): {item}, {n}.", 6, [o.id])
            self.mark_deed(a, o, act)
            if asleep:
                o.__dict__.setdefault("missing", []).append(item)
            else:
                o.feel(a.id, -30)
                o.mood -= 10
                o.remember(self.minute, f"{self.name_for(o, a)} забрал{mind.g(a, '', 'а')} у меня без спроса: {item}.", 8, [a.id])
                o.heard = {"from": a.id, "t": self.minute, "text": f"{self.name_for(o, a)} только что забрал{mind.g(a, '', 'а')} у тебя без спроса: {item}."}
                a.remember(self.minute, f"{self.name_for(a, o)} это {mind.g(o, 'заметил', 'заметила')}.", 5, [o.id])
            self.witness(a, o, 7, deed=f"взял{mind.g(a, '', 'а')} без спроса у", item=item, bad=True)
            self.log(f"{a.name} взял{mind.g(a, '', 'а')} без спроса у {gen(o.name)}: {item}"
                     + (f" ({mind.g(o, 'тот спал', 'та спала')})" if asleep else ""), a.id)
        elif t == "sleep":
            long_day = self.minute - a.__dict__.get("last_reflect_t", 0) > 16 * 60
            if len(a.memory) - a.last_reflect_mem >= 5 and long_day and (is_dark(self.minute) or a.fatigue > 70) \
                    and self.llm.available():
                a.last_reflect_t = self.minute
                start = len(a.memory)
                msgs = mind.reflection_prompt(self, a)
                self.llm.submit(2, msgs, lambda res, a=a, start=start: self._on_reflect(a, start, res))

    def mark_deed(self, a, o, act):
        a.__dict__.setdefault("last_deed", {})[o.id] = {"type": act["type"], "phi": act["phi"], "t": self.minute}

    def witness(self, a, o, imp, say=None, deed=None, item=None, bad=False):
        """Те, кто рядом и не спит, видят и слышат — и запоминают."""
        for w in self.nearby(a, 5):
            if w.id == o.id:
                continue
            if w.action and w.action["type"] == "sleep" and w.action["began"]:
                continue
            if say is not None:
                msg = f"{mind.g(w, 'Слышал', 'Слышала')}, как {self.name_for(w, a)} {mind.g(a, 'сказал', 'сказала')} ({self.name_for(w, o)}): «{say}»"
            else:
                msg = f"{mind.g(w, 'Видел', 'Видела')}, как {self.name_for(w, a)} {deed} ({self.name_for(w, o)}): {item}."
            w.remember(self.minute, msg, imp, [a.id, o.id])
            if bad:
                w.feel(a.id, -12)
            elif deed:
                w.feel(a.id, 5)

    def finish(self, a):
        act = a.action
        a.action = None
        if not act:
            return
        t = act["type"]
        sk = a.skill
        res = self.world.res
        if t == "berries":
            n = min(res["berries"], round(1 + 3 * (0.5 + sk("сбор"))))
            res["berries"] -= n
            a.practice("сбор")
            if n:
                a.add("ягоды", n)
                a.remember(self.minute, f"{mind.g(a, 'Собрал', 'Собрала')} в лесу ягоды: {n}.", 2, kind="routine")
            else:
                a.remember(self.minute, "В лесу не осталось ягод, всё обобрано.", 4)
        elif t == "wood":
            n = round(1 + 2 * (0.5 + sk("сбор")))
            a.add("хворост", n)
            a.practice("сбор", 0.03)
            a.remember(self.minute, f"{mind.g(a, 'Набрал', 'Набрала')} хвороста: {n}.", 1, kind="routine")
        elif t == "harvest":
            n = min(res["grain"], round(2 + 3 * (0.5 + sk("поле"))))
            res["grain"] -= n
            a.practice("поле")
            if n:
                a.add("колосья", n)
                a.remember(self.minute, f"{mind.g(a, 'Нарвал', 'Нарвала')} колосьев: {n}.", 2, kind="routine")
            else:
                a.remember(self.minute, "Поле пустое, колосья все сорваны.", 4)
        elif t == "bake":
            if a.inv.get("колосья", 0) >= 2 and a.inv.get("хворост", 0) >= 1:
                ok = self.rng.random() < 0.3 + 0.5 * sk("печь")
                a.practice("печь", 0.12)
                if ok:
                    a.add("колосья", -2)
                    a.add("хворост", -1)
                    n = 2 + round(sk("печь"))
                    a.add("хлеб", n)
                    first = not any("хлеб" in m["text"] and "испёк" in m["text"].lower() for m in a.memory)
                    a.remember(self.minute, f"Испёк{mind.g(a, '', 'ла')} хлеб: {n}! Вышло.", 7 if first else 3)
                    self.log(f"{a.name} {mind.g(a, 'испёк', 'испекла')} хлеб ({n})" + (" — впервые!" if first else ""), a.id)
                else:
                    a.add("колосья", -1)
                    a.remember(self.minute, "Пытал" + mind.g(a, "ся", "ась") + " испечь хлеб — не вышло, колосья подгорели.", 4)
        elif t == "drink":
            a.thirst = 0
            a.remember(self.minute, f"Напил{mind.g(a, 'ся', 'ась')} воды.", 1, kind="routine")
        elif t == "eat":
            item = act["item"]
            eaten = 0
            while a.inv.get(item, 0) > 0 and a.hunger > 12 and eaten < 4:
                a.add(item, -1)
                a.hunger = max(0, a.hunger - FOOD[item])
                eaten += 1
            if eaten:
                a.remember(self.minute, f"Поел{mind.g(a, '', 'а')}: {item}.", 1, kind="routine")
        elif t == "sleep" and act["began"]:
            a.remember(self.minute, "Выспал" + mind.g(a, "ся", "ась") + ".", 1, kind="routine")
            for item in a.__dict__.pop("missing", []):
                a.remember(self.minute, f"{mind.g(a, 'Проснулся', 'Проснулась')} — а у меня пропало: {item}. Кто-то взял, пока я спал{mind.g(a, '', 'а')}.", 7)
                a.mood -= 8
        # обучение привычки на собственном опыте
        reward = a.wellbeing() - act["wb0"]
        a.habits.learn(t, act["phi"], reward)

    # ---------- сохранение ----------
    def save(self):
        os.makedirs(self.data_dir, exist_ok=True)
        data = {"minute": self.minute, "res": self.world.res, "ev_id": self.ev_id, "events": list(self.events),
                "agents": [self._agent_json(a) for a in self.agents.values()]}
        tmp = self.state_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, self.state_file)

    @staticmethod
    def _agent_json(a):
        d = a.to_json()
        d.pop("last_deed", None)
        d.pop("missing", None)
        d.pop("thinking_since", None)
        return d

    def load(self):
        if not os.path.exists(self.state_file):
            return False
        with open(self.state_file, encoding="utf-8") as f:
            data = json.load(f)
        self.minute = data["minute"]
        self.world.res = data["res"]
        self.ev_id = data["ev_id"]
        self.events.extend(data["events"])
        self.agents = {d["id"]: Agent.from_json(d) for d in data["agents"]}
        self.log("Мир продолжился с того же места.")
        return True

    # ---------- для наблюдателя ----------
    def snapshot(self, since=0):
        with self.lock:
            day, hm = clock_text(self.minute)
            return {
                "day": day, "time": hm, "minute": self.minute, "dark": is_dark(self.minute),
                "paused": self.paused, "speed": self.speed,
                "llm": {"busy": self.llm.busy, "ok": self.llm.ok, "on": self.llm.available(),
                        "queue": self.llm.q.qsize(), "calls": self.llm.calls, "secs": round(self.llm.last_secs, 1)},
                "res": self.world.res,
                "agents": [{"id": a.id, "name": a.name, "sex": a.sex, "x": a.pos[0], "y": a.pos[1],
                            "doing": self.doing_text(a), "say": a.say_text, "thinking": a.thinking,
                            "alive": a.alive} for a in self.agents.values()],
                "events": [e for e in self.events if e["id"] > since][-80:],
            }

    def agent_detail(self, aid):
        with self.lock:
            a = self.agents.get(aid)
            if not a:
                return None
            from .world import ago
            now = self.minute
            ranked = sorted(((round(a.habits.value(t, a.features(False, False, is_dark(now))), 1), ACTION_RU[t], a.habits.n.get(t, 0))
                             for t in a.habits.w), reverse=True)
            return {
                "id": a.id, "name": a.name, "sex": a.sex, "age": a.age, "traits": a.traits,
                "doing": self.doing_text(a), "how": a.last_how, "thought": a.last_thought,
                "needs": {"голод": round(a.hunger), "жажда": round(a.thirst), "усталость": round(a.fatigue),
                          "одиночество": round(a.lonely)},
                "mood": round(a.mood, 1), "wellbeing": round(a.wellbeing()),
                "inv": a.inv, "skills": a.skills,
                "places": [self.world.places[p]["name"] for p in sorted(a.known_places)],
                "rel": [{"name": self.agents[k].name, "known_name": k in a.known_names, "v": round(v)}
                        for k, v in a.rel.items()],
                "lessons": [{"ago": ago(now, l["t"]), "text": l["text"]} for l in a.lessons][::-1],
                "about_me": a.about_me,
                "memory": [{"ago": ago(now, m["t"]), "text": m["text"], "imp": m["imp"]} for m in a.memory[-40:]][::-1],
                "habits": [{"v": v, "what": w, "n": n} for v, w, n in ranked],
            }

    def _on_reflect(self, a, start, res):
        with self.lock:
            a.last_reflect_mem = start
            if not res:
                return
            for l in (res.get("lessons") or [])[:3]:
                l = str(l).strip()
                if l:
                    a.lessons.append({"t": self.minute, "text": l[:300]})
                    self.log(f"{a.name} {mind.g(a, 'понял', 'поняла')} для себя: «{l[:200]}»", a.id)
            a.lessons = a.lessons[-40:]
            if res.get("about_me"):
                a.about_me = str(res["about_me"])[:400]

    # ---------- главный цикл ----------
    def run(self, stop_event):
        while not stop_event.is_set():
            t0 = time.time()
            if not self.paused:
                self.tick()
            dt = self.day_real_seconds / MIN_PER_DAY / max(0.1, self.speed)
            time.sleep(max(0.0, dt - (time.time() - t0)))
