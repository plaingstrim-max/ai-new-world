import tempfile
import unittest

from ainw.sim import Sim


class SpeechTests(unittest.TestCase):
    def make_world(self):
        data = tempfile.TemporaryDirectory()
        self.addCleanup(data.cleanup)
        self.sim = Sim(data.name, llm=object(), seed=1)
        self.speaker, self.listener = list(self.sim.agents.values())[:2]
        self.listener.pos = self.speaker.pos
        self.talk = {"type": "talk", "target": self.listener.id}
        self.phi = self.speaker.features(True, False, False)

    def decide(self, option, **reply):
        self.speaker.thinking = True
        self.sim._on_decision(self.speaker, [option], self.phi, {"choice": 1, **reply})
        if self.speaker.action:
            self.sim.step(self.speaker)

    def test_empty_speech_has_no_social_effects(self):
        for reply in ({}, {"say": None}, {"say": ""}, {"say": " \t\n"},
                      {"say": "…"}, {"say": "..."}, {"say": ["hello"]}):
            with self.subTest(reply=reply):
                self.make_world()
                events = list(self.sim.events)
                memory = list(self.listener.memory)
                loneliness = self.listener.lonely
                self.decide(self.talk, **reply)
                self.assertEqual(list(self.sim.events), events)
                self.assertIsNone(self.speaker.action)
                self.assertFalse(self.speaker.thinking)
                self.assertEqual(self.speaker.say_text, "")
                self.assertIsNone(self.listener.heard)
                self.assertEqual(self.listener.memory, memory)
                self.assertEqual(self.listener.lonely, loneliness)

    def test_silent_reply_is_consumed_and_next_speech_is_delivered(self):
        self.make_world()
        self.speaker.heard = {"from": self.listener.id, "t": self.sim.minute, "text": "Привет!"}
        self.decide(self.talk, say=" ", thought="Что сказать?")
        self.assertIsNone(self.speaker.heard)
        self.assertEqual(self.speaker.last_thought, "Что сказать?")
        self.assertIsNone(self.speaker.action)

        self.decide(self.talk, say="  Привет…  ")
        self.assertEqual(self.speaker.say_text, "Привет…")
        self.assertIn("«Привет…»", self.listener.heard["text"])
        self.assertIn("«Привет…»", self.sim.events[-1]["text"])

    def test_other_actions_do_not_require_speech(self):
        self.make_world()
        self.decide({"type": "rest"}, say="")
        self.assertEqual(self.speaker.action["type"], "rest")

    def test_speech_length_limit_is_preserved(self):
        self.make_world()
        self.decide(self.talk, say="  " + "я" * 301)
        self.assertEqual(self.speaker.say_text, "я" * 300)
