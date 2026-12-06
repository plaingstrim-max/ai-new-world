"""Разум жителя: обращение к языковой модели (Ollama) и тексты-подсказки от первого лица.
Модель получает только то, что житель сам видит, чувствует и помнит."""
import itertools
import json
import os
import queue
import re
import threading
import time
import urllib.request

from .agent import FOOD, traits_text
from .world import clock_text, is_dark, part_of_day, plural

OLLAMA = os.environ.get("AINW_OLLAMA", "http://localhost:11434")
MODEL = os.environ.get("AINW_MODEL", "qwen3.8:27b")
NUM_CTX = int(os.environ.get("AINW_NUM_CTX", "16384"))  # совпадает с другими программами на той же модели — иначе Ollama перезагружает её


class LLM:
    """Один запрос за раз: видеокарта может быть общей с другими программами."""

    def __init__(self):
        self.q = queue.PriorityQueue()
        self.busy = False
        self.ok = True
        self.down_until = 0
        self.calls = 0
        self.last_secs = 0.0
        self.enabled = os.environ.get("AINW_LLM", "1") != "0"
        self._seq = itertools.count()
        threading.Thread(target=self._worker, daemon=True).start()

    def available(self):
        return self.enabled and time.time() >= self.down_until

    def idle(self):
        return self.available() and not self.busy and self.q.empty()

    def submit(self, priority, messages, callback):
        self.q.put((priority, next(self._seq), messages, callback))

    def _worker(self):
        while True:
            _, _, messages, cb = self.q.get()
            self.busy = True
            result = None
            try:
                t0 = time.time()
                result = self.chat(messages)
                self.last_secs = time.time() - t0
                self.calls += 1
                self.ok = True
            except Exception as e:  # модель недоступна — жители живут привычками
                self.ok = False
                self.down_until = time.time() + 60
                print("LLM error:", e, flush=True)
            finally:
                self.busy = False
            try:
                cb(result)
            except Exception as e:
                print("callback error:", e, flush=True)

    def chat(self, messages):
        body = json.dumps({
            "model": MODEL, "stream": False, "think": False, "format": "json", "keep_alive": "30m",
            "options": {"temperature": 0.8, "num_predict": 350, "num_ctx": NUM_CTX},
            "messages": messages,
        }).encode()
        req = urllib.request.Request(OLLAMA + "/api/chat", body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            text = json.load(r)["message"]["content"]
        m = re.search(r"\{.*\}", text, re.S)
        return json.loads(m.group(0) if m else text)


# ---------- слова ----------
def g(a, m, f):
    return f if a.sex == "ж" else m


def level(v, words):
    for lim, w in words:
        if v >= lim:
            return w
    return ""


def body_text(a):
    parts = [
        level(a.hunger, [(85, "очень голоден, слабость"), (60, "голоден"), (40, "немного хочется есть")]),
        level(a.thirst, [(85, "мучит жажда"), (55, "хочется пить")]),
        level(a.fatigue, [(85, "валишься с ног от усталости"), (60, "устал"), (40, "немного утомился")]),
        level(a.lonely, [(80, "очень одиноко"), (55, "скучно одному")]),
        level(a.mood, [(15, "на душе хорошо")]) or level(-a.mood, [(15, "на душе тяжело")]),
    ]
    t = ", ".join(p for p in parts if p) or "чувствуешь себя хорошо"
    if a.sex == "ж":
        for m, f in (("голоден", "голодна"), ("устал", "устала"), ("утомился", "утомилась")):
            t = t.replace(m, f)
    return t


def attitude(v):
    return level(v, [(50, "очень тепло"), (20, "хорошо"), (-20, "ровно"), (-50, "настороженно")]) or "неприязненно"


def inv_text(a):
    return ", ".join(f"{k}: {v}" for k, v in a.inv.items()) or "ничего"


def system_prompt(a):
    born = g(a, "проснулся", "проснулась")
    lessons = "\n".join(f"- {l['text']}" for l in a.lessons[-10:])
    s = (f"Тебя зовут {a.name}. Ты {g(a, 'мужчина', 'женщина')}, тебе {a.age} {plural(a.age, 'год', 'года', 'лет')}. По натуре ты {traits_text(a.traits, a.sex)}.\n"
         f"Ты помнишь себя только с того утра, когда {born} в доме в этой деревне. Что было раньше — не знаешь. "
         f"Никто не объяснял тебе, как здесь жить и что правильно, а что нет: до всего доходишь сам{g(a, '', 'а')}, "
         f"по тому, что с тобой происходит и как к тебе относятся другие.\n"
         f"Думай и решай как живой человек: от первого лица, коротко, честно с собой. Говори просто.")
    if a.about_me:
        s += f"\nО себе ты думаешь так: {a.about_me}"
    if lessons:
        s += f"\nЧто ты сам{g(a, '', 'а')} понял{g(a, '', 'а')} о жизни:\n{lessons}"
    return s


def decision_prompt(sim, a, options, habit_hint):
    now = sim.minute
    day, _ = clock_text(now)
    lines = [f"Сейчас {part_of_day(now)}{', темно' if is_dark(now) else ''}. "
             f"Идёт {day}-й день с тех пор, как ты себя помнишь.",
             "Ты " + sim.world.where(a.pos, a.known_places).replace(f"в доме ({sim.world.places[a.home]['name']})", "у себя дома") + ".",
             f"Тело: {body_text(a)}.",
             f"С собой у тебя: {inv_text(a)}."]
    near = sim.nearby(a, 7)
    if near:
        lines.append("Рядом:")
        for o in near:
            d = sim.world.dist(a.pos, o.pos)
            what = sim.doing_text(o)
            carry = f", у {g(o, 'него', 'неё')} с собой: {inv_text(o)}" if o.inv else ""
            rel = f" (ты к {g(o, 'нему', 'ней')} относишься {attitude(a.rel[o.id])})" if o.id in a.rel else ""
            lines.append(f"- {sim.name_for(a, o)}, {'совсем рядом' if d <= 2 else 'неподалёку'}, {what}{carry}{rel}")
    else:
        lines.append("Рядом никого нет.")
    lines.append("Места, которые ты знаешь: " + ", ".join(sim.world.places[p]["name"] for p in sorted(a.known_places)))
    known = [o for o in sim.agents.values() if o.id in a.rel and o.id != a.id]
    if known:
        lines.append("Люди, которых ты встречал" + g(a, "", "а") + ": " +
                     "; ".join(f"{sim.name_for(a, o)} — относишься {attitude(a.rel[o.id])}" for o in known))
    mem = a.memory_text(now, [o.id for o in near])
    if mem:
        lines.append("Что вспоминается:\n" + mem)
    if a.last_thought:
        lines.append(f"Последняя твоя мысль: «{a.last_thought}»")
    if a.heard:
        lines.append(f"ТОЛЬКО ЧТО: {a.heard['text']}")
    if habit_hint:
        lines.append(f"Тебя по привычке тянет {habit_hint}.")
    lines.append("Что ты сделаешь сейчас? Варианты:")
    lines += [f"{i + 1}. {o['label']}" for i, o in enumerate(options)]
    feel = ""
    if a.heard:
        feel = (', "feel": число от -10 до 10 — как изменилось твоё отношение к тому, кто это сказал или сделал')
    lines.append('Ответь только JSON: {"thought": "твоя мысль про себя, 1–2 предложения", "choice": номер варианта, '
                 '"say": "что скажешь вслух (если выбрал разговор или ответ), иначе пустая строка"' + feel + '}')
    return [{"role": "system", "content": system_prompt(a)}, {"role": "user", "content": "\n".join(lines)}]


def reflection_prompt(sim, a):
    now = sim.minute
    fresh = [m for m in a.memory[a.last_reflect_mem:] if m["kind"] != "routine"]
    fresh = sorted(fresh, key=lambda m: -m["imp"])[:18]
    fresh.sort(key=lambda m: m["t"])
    from .world import ago
    mem = "\n".join(f"- {ago(now, m['t'])}: {m['text']}" for m in fresh)
    user = (f"Ты ложишься спать и перебираешь в голове то, что с тобой было:\n{mem}\n\n"
            "Подумай про себя: что из этого было хорошо, что плохо — и почему ты так считаешь? "
            "Что ты понял" + g(a, "", "а") + " о себе, о других, о том, как здесь жить?\n"
            'Ответь только JSON: {"lessons": ["0–3 коротких вывода своими словами, только если правда что-то понял'
            + g(a, "", "а") + '"], "about_me": "одно-два предложения: какой' + g(a, "", "ая") + ' я и чего хочу"}')
    return [{"role": "system", "content": system_prompt(a)}, {"role": "user", "content": user}]


def food_words():
    return list(FOOD)
