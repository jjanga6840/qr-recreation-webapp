"""One private, unregistered room per rehearsing host. No real socket recipients."""
import math
import random

from engine.room import Room


class Practice:
    def __init__(self, game_id, now):
        self.room = Room("연습", lambda *args, **kwargs: None)
        self.game_id = game_id
        self.created = self.phase_since = now
        self.players = []
        self.due = []
        self.phase = None
        self.finished = False
        self.rng = random.Random()
        self.count = 12 if game_id == "tap_rush" else 10

    def step(self, now):
        room = self.room
        age = now - self.created
        while len(self.players) < min(self.count, int(age * 5) + 1):
            name = f"연습{len(self.players) + 1}"
            p, error = room.add_player(name)
            if error:
                raise ValueError(error)
            room.attach_player(p, name)
            self.players.append(p)
        if age >= 3 and not room.game:
            room.host_action("select_game", {"gameId": self.game_id}, now)
        g = room.game
        if not g:
            return
        if age >= 5 and g.status == "idle":
            result = room.host_action("start", {}, now)
            if not result["ok"]:
                raise ValueError(result.get("message"))
        g.tick(now)
        phase = (g.status, getattr(g, "phase", None), getattr(g, "round", None))
        if self.phase != phase:
            self.phase, self.phase_since = phase, now
            self.due = [now + self.delay(i) for i in range(self.count)]
        elapsed = now - self.phase_since
        if g.status in ("done", "result"):
            self.finished = True
        elif g.status == "popped" and elapsed >= 3:
            room.host_action("end", {}, now)
        elif ((g.status == "question" and elapsed >= 6)
              or (g.status == "reveal" and elapsed >= 3)):
            room.host_action("next", {}, now)
        elif g.status not in ("idle", "countdown", "waiting", "reveal", "rolling", "popped"):
            for i, player in enumerate(self.players):
                if now >= self.due[i]:
                    data, interval = self.input_for(g, i, elapsed)
                    if data:
                        room.player_input(player, data, now)
                    self.due[i] = now + interval

    def delay(self, i):
        if self.game_id == "blind_timer":
            return self.room.game.TARGET + self.rng.uniform(-1.6, 1.6)
        if self.game_id in ("ox_quiz", "chosung_quiz"):
            return .8 + .43 * i
        if self.game_id == "bowling":
            return .6 + .25 * i
        return self.rng.uniform(.12, .68)

    def input_for(self, g, i, elapsed):
        gid, rng = self.game_id, self.rng
        once = float("inf")
        if gid == "ox_quiz":
            return {"type": "answer", "value": (i + g.round) % 3 != 0}, once
        if gid == "chosung_quiz":
            answer = g.questions[g.round - 1]["answers"][0]
            return {"type": "guess", "text": answer if i % 4 else "모르겠어요"}, once
        if gid == "color_reflex":
            color = g._current()["color"] if i % 5 else rng.choice(g.COLOR_KEYS)
            return {"type": "tap", "color": color}, once
        if gid == "blind_timer":
            return {"type": "stop"}, once
        if gid == "bowling" and g.phase == "play":
            return {"type": "throw", "power": rng.uniform(.45, 1),
                    "spin": rng.uniform(-.8, .8)}, 1.9
        if gid == "snowball_fight":
            return {"type": "throw", "chargeMs": rng.randint(380, 1300)}, rng.uniform(1, 2)
        if gid == "kart_race":
            return {"type": "move", "dir": rng.choice([-1, 1])}, rng.uniform(.5, 1.3)
        if gid == "lucky_run":
            return {"type": "cheer"}, rng.uniform(.35, .9)
        if gid == "balloon_pop":
            return {"type": "pump"}, rng.uniform(.16, .34)
        if gid == "call_puppy":
            return {"type": "tap"}, rng.uniform(.09, .3)
        if gid == "tap_rush":
            return {"type": "stroke"}, .095 + .002 * i + .04 * math.sin(elapsed + i) + rng.uniform(-.025, .025)
        if gid == "sprint_100m":
            # 왼발·오른발 번갈아 — 같은 발이면 제자리
            last = g.last_foot.get(self.players[i].token)
            return {"type": "tap", "foot": "R" if last == "L" else "L"}, .15 + .012 * i + rng.uniform(-.02, .02)
        if gid == "archery":
            tok = self.players[i].token
            if g.winds and g._arrows_left(tok) > 0:
                w = g._wind_public()
                err = rng.choice([0, 0, 0, 0, 0, 0, 0, 1, -1])
                return {"type": "shoot", "aim": -w["cells"] + err, "pull": .85}, rng.uniform(1.0, 1.6)
            return None, .4
        if gid == "flash_memory":
            if g.phase == "input":
                exp = g.expected_next(self.players[i].token)
                if exp:
                    bad = g.round >= 2 and rng.random() < .025
                    color = rng.choice([c for c in g.COLORS if c != exp]) if bad else exp
                    return {"type": "press", "color": color}, rng.uniform(.32, .58)
            return None, .3
        # Lucky draw rolls automatically. Bowling pauses between frames.
        return None, .2
