"""Headless simulation checks. Run with python -m unittest from the repo root."""

import os
import tempfile
import unittest
from unittest.mock import patch

from ainw.sim import Sim
from ainw.world import MIN_PER_DAY


@patch.dict(os.environ, {"AINW_LLM": "0"})
class HeadlessSimTests(unittest.TestCase):
    def test_three_days_without_a_model(self):
        with tempfile.TemporaryDirectory() as directory:
            sim = Sim(directory, seed=1)
            start = sim.minute
            founders = set(sim.agents)
            self.assertTrue(founders)
            self.assertFalse(sim.llm.available())
            ate = set()
            for day in range(1, 4):
                for _ in range(MIN_PER_DAY):
                    before = {key: a.hunger for key, a in sim.agents.items()}
                    sim.tick()
                    for key, hunger in before.items():
                        if key in sim.agents and sim.agents[key].hunger < hunger:
                            ate.add(key)
                with self.subTest(day=day):
                    self.assertEqual(sim.minute, start + day * MIN_PER_DAY)
                    for key in founders:
                        self.assertIn(key, sim.agents)
                        self.assertTrue(sim.agents[key].alive, key)
            self.assertFalse(founders - ate, "Some founders never reduced their hunger")
            self.assertEqual(sim.llm.calls, 0)

    def test_save_reload_and_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            sim = Sim(directory, seed=1)
            # Save between hourly autosaves to detect a stale checkpoint.
            for _ in range(75):
                sim.tick()
            sim.world.res["berries"] = 7
            sim.save()

            restored = Sim(directory, seed=2)
            self.assertEqual(restored.minute, sim.minute)
            self.assertEqual(restored.world.res, sim.world.res)
            self.assertEqual(restored.agents.keys(), sim.agents.keys())
            for key, original in sim.agents.items():
                with self.subTest(agent=key):
                    loaded = restored.agents[key]
                    self.assertEqual(loaded.pos, original.pos)
                    self.assertEqual(loaded.inv, original.inv)
                    self.assertEqual(loaded.hunger, original.hunger)
                    self.assertEqual(loaded.known_places, original.known_places)

            restored.tick()
            self.assertEqual(restored.minute, sim.minute + 1)
