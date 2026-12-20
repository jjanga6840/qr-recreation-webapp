"""Run via python -m unittest discover -s tests -p test_stage.py."""
import unittest
from engine.room import Room
from games.call_puppy import CallPuppyGame
from games.lucky_run import LuckyRunGame


class StageTest(unittest.TestCase):
    def setUp(self):
        self.room = Room("TEST", lambda *a, **k: None)
        self.players = []
        for n in range(100):
            p, error = self.room.add_player(f"선수{n+1}")
            self.assertIsNotNone(p, error)
            self.room.attach_player(p, f"u{n}")
            self.players.append(p)

    def test_all_lanes(self):
        game = LuckyRunGame(self.room)
        game._rng.seed(103)
        game.start(0)
        rows = game.get_host_state(0)["runners"]
        self.assertEqual(len(rows), 100)
        self.assertEqual(len({x["finishMs"] for x in rows}), 100)
        winners = sorted(rows, key=lambda x: x["finishMs"])[:3]
        game.tick(game.ends_at)
        self.assertEqual([x["nickname"] for x in winners], [x["nickname"] for x in game.winners])

    def test_recent_caller(self):
        game = CallPuppyGame(self.room)
        game.start(0)
        for p in self.players:
            game.handle_input(p, {"type":"sound", "level":70}, .1)
        game.tick(.8)
        self.assertFalse(any(x["level"] for x in game.get_host_state(.8)["live"]))
        p = self.players[-1]
        game.handle_input(p, {"type":"sound", "level":94}, 1)
        self.assertEqual(max(game.get_host_state(1)["live"], key=lambda x:x["level"])["nickname"], p.nickname)
        game.tick(9)
        self.assertEqual(game.results[0]["nickname"], p.nickname)
