import unittest

from engine.practice import Practice
from games.index import list_games


class PracticeTest(unittest.TestCase):
    def test_full_catalog(self):
        for meta in list_games():
            with self.subTest(game=meta["id"]):
                demo = Practice(meta["id"], 1000)
                statuses = set()
                for frame in range(1500):
                    now = 1000 + frame * .08
                    demo.step(now)
                    state = demo.room.host_payload(now)
                    statuses.add(state["game"]["status"] if state["game"] else "lobby")
                    if demo.finished:
                        break
                self.assertTrue(demo.finished, statuses)
                self.assertTrue({"lobby", "idle"} <= statuses)
                self.assertIn(state["game"]["status"], ("result", "done"))
                self.assertEqual(state["onlineCount"], demo.count)
                self.assertTrue(any(p.score for p in demo.players))
                if meta["id"] == "tap_rush":
                    self.assertEqual(len(demo.room.game.finish_ms), 12)

    def test_restart_is_independent(self):
        first = Practice("bowling", 1000)
        first.step(1005)
        second = Practice("ox_quiz", 1006)
        second.step(1006)
        self.assertEqual(len(second.room.participants), 1)
        self.assertIsNone(second.room.game)
        self.assertEqual(first.room.game.id, "bowling")

