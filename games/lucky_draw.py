"""🎲 럭키 드로우 — 접속 중인 참가자 중에서 무작위로 당첨자를 뽑는다!

- 무대 화면에서 3.5초 동안 이름이 슬롯처럼 돌아간 뒤 당첨자가 공개된다.
- 당첨자에게는 보너스 점수(+200점)가 지급된다.
"""
from __future__ import annotations

import random

from games.base import GameBase, ms


class LuckyDrawGame(GameBase):
    id = "lucky_draw"
    name = "럭키 드로우"
    emoji = "🎲"
    description = "룰렛이 돌아가고 행운의 주인공을 뽑아요! 당첨되면 +200점"
    order = 4
    color = "#f472b6"

    BONUS = 200
    ROLL_TIME = 3.5

    default_options = {"winners": 1}
    option_defs = [
        {"key": "winners", "label": "당첨 인원", "choices": [
            {"value": 1, "label": "1명"},
            {"value": 3, "label": "3명"},
            {"value": 5, "label": "5명"},
        ]},
    ]

    def __init__(self, room):
        super().__init__(room)
        self.status = "idle"
        self.round = 0
        self.total_rounds = 1
        self.roll_started_at = None
        self.roll_ends_at = None
        self.candidates: list[str] = []     # token 목록
        self.candidate_names: list[str] = []
        self.winners: list[dict] = []       # [{token, nickname, points}]
        self.history: list[list[dict]] = []

    # ------------------------------------------------------------------ MC
    def start(self, now):
        if self.status == "rolling":
            return {"ok": False, "message": "이미 추첨 중이에요"}
        pool = [p for p in self.room.participants.values() if p.online and p.sids]
        if not pool:
            return {"ok": False, "message": "접속 중인 참가자가 없어요"}
        pool.sort(key=lambda p: p.order)
        self.candidates = [p.token for p in pool]
        self.candidate_names = [p.nickname for p in pool]
        self.winners = []
        self.round = self.round + 1 if self.status in ("done", "result") else 1
        self.status = "rolling"
        self.roll_started_at = now
        self.roll_ends_at = now + self.ROLL_TIME
        self.touch()
        return {"ok": True}

    def tick(self, now) -> bool:
        if self.status == "rolling" and self.roll_ends_at and now >= self.roll_ends_at:
            self._finish(now)
            return True
        return False

    def end(self, now):
        if self.status == "rolling":
            self._finish(now)
            return {"ok": True}
        if self.status == "done":
            self.status = "result"
            self.touch()
            return {"ok": True}
        return super().end(now)

    def handle_action(self, action, payload, now):
        if action == "next":
            if self.status == "done":
                return self.start(now)
            return {"ok": False, "message": "지금은 넘길 단계가 없어요"}
        return super().handle_action(action, payload, now)

    # ------------------------------------------------------------ internal
    def _finish(self, now):
        self.status = "done"
        pool = [t for t in self.candidates if t in self.room.participants]
        if not pool:
            pool = [p.token for p in self.room.participants.values() if p.online]
        k = min(int(self.options.get("winners", 1)), len(pool))
        chosen = random.SystemRandom().sample(pool, k) if k > 0 else []
        self.winners = []
        for token in chosen:
            p = self.room.participants[token]
            self.room.add_score(p, self.BONUS, f"럭키 드로우 {self.round}회 당첨", now)
            self.winners.append({"token": token, "nickname": p.nickname, "points": self.BONUS})
        self.history.append([{"nickname": w["nickname"], "points": w["points"]} for w in self.winners])
        self.touch()

    # -------------------------------------------------------------- states
    def get_host_state(self, now):
        st = {
            "status": self.status,
            "round": self.round,
            "winnersCount": int(self.options.get("winners", 1)),
            "bonus": self.BONUS,
            "rollEndsAt": ms(self.roll_ends_at) if self.status == "rolling" else None,
            "history": self.history[-5:],
        }
        if self.status == "rolling":
            st["candidates"] = self.candidate_names[:80]
        if self.status in ("done", "result"):
            st["winners"] = [{"nickname": w["nickname"], "points": w["points"]} for w in self.winners]
        return st

    def get_player_public(self, now):
        st = {
            "status": self.status,
            "round": self.round,
            "winnersCount": int(self.options.get("winners", 1)),
            "bonus": self.BONUS,
            "rollEndsAt": ms(self.roll_ends_at) if self.status == "rolling" else None,
        }
        if self.status in ("done", "result"):
            st["winners"] = [{"nickname": w["nickname"], "points": w["points"]} for w in self.winners]
        return st

    def get_player_state(self, player, now):
        if self.status in ("done", "result"):
            won = any(w["token"] == player.token for w in self.winners)
            return {"won": won, "myBonus": self.BONUS if won else 0}
        return {"won": None, "myBonus": 0}

    def get_controls(self, now):
        if self.status == "rolling":
            return [{"id": "roll", "label": "🎲 추첨 중...", "action": "noop", "style": "primary", "disabled": True}]
        if self.status in ("idle", "result"):
            return [{"id": "start", "label": "🎲 추첨 시작", "action": "start", "style": "primary"}]
        return [
            {"id": "start", "label": "🎲 다시 추첨", "action": "start", "style": "primary"},
            {"id": "end", "label": "🏆 결과 화면", "action": "end", "style": "ghost"},
        ]
