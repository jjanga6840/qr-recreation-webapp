"""⭕❌ OX 퀴즈 — 5문항, 빠르게 맞힐수록 스피드 보너스!

문제는 games/data/ox_quiz.json 에서 easily 수정할 수 있다.
정답: 100점 + 스피드 보너스(최대 50점, 남은 시간 비례)
"""
from __future__ import annotations

import os

from games.base import GameBase, load_json_data, ms


class OxQuizGame(GameBase):
    id = "ox_quiz"
    name = "OX 퀴즈"
    emoji = "⭕❌"
    description = "O냐 X냐! 빠를수록 점수가 커져요 · 정답 100점 + 최대 50점 보너스"
    order = 2
    color = "#34d399"

    DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "ox_quiz.json")

    def __init__(self, room):
        super().__init__(room)
        data = load_json_data(self.DATA_FILE)
        self.questions = data.get("questions", [])
        self.question_time = float(data.get("questionTime", 15))
        self.base_points = int(data.get("basePoints", 100))
        self.speed_bonus_max = int(data.get("speedBonusMax", 50))
        self.total_rounds = len(self.questions)

        self.status = "idle"
        self.round = 0
        self.q_started_at = None
        self.q_ends_at = None
        self.answers: dict[str, dict] = {}
        self.reveal = None
        self.history: list[dict] = []

    # ------------------------------------------------------------------ MC
    def start(self, now):
        if self.status in ("question", "reveal"):
            return {"ok": False, "message": "이미 게임이 진행 중이에요"}
        if not self.questions:
            return {"ok": False, "message": "문제가 없어요. games/data/ox_quiz.json 을 확인하세요"}
        self.round = 1
        self.status = "question"
        self.q_started_at = now
        self.q_ends_at = now + self.question_time
        self.answers = {}
        self.reveal = None
        self.history = []
        self.touch()
        return {"ok": True}

    def tick(self, now) -> bool:
        if self.status == "question" and self.q_ends_at and now >= self.q_ends_at:
            self._reveal(now)
            return True
        return False

    def handle_action(self, action, payload, now):
        if action == "next":
            if self.status == "question":
                self._reveal(now)
                return {"ok": True}
            if self.status == "reveal":
                if self.round < self.total_rounds:
                    self.round += 1
                    self.status = "question"
                    self.q_started_at = now
                    self.q_ends_at = now + self.question_time
                    self.answers = {}
                    self.reveal = None
                    self.touch()
                    return {"ok": True}
                self.status = "result"
                self.touch()
                return {"ok": True}
            return {"ok": False, "message": "지금은 넘길 단계가 없어요"}
        return super().handle_action(action, payload, now)

    def end(self, now):
        if self.status == "result":
            return {"ok": True}
        self.status = "result"
        self.reveal = None
        self.touch()
        return {"ok": True}

    # -------------------------------------------------------------- player
    def handle_input(self, player, data, now):
        if self.status != "question":
            return {"ok": False, "error": "not_question", "message": "지금은 답할 수 없어요"}
        if data.get("type") != "answer":
            return {"ok": False, "error": "unknown_input"}
        value = data.get("value")
        if isinstance(value, str):
            value = value.strip().upper() in ("O", "TRUE", "1", "T")
        if value is None:
            return {"ok": False, "error": "bad_value"}
        if player.token in self.answers:
            return {"ok": False, "error": "already", "message": "이미 답했어요!"}
        self.answers[player.token] = {"answer": bool(value), "at": now}
        self.touch()
        return {"ok": True, "recorded": True}

    # ------------------------------------------------------------ internal
    def _reveal(self, now):
        if self.status != "question":
            return
        q = self.questions[self.round - 1]
        correct = bool(q.get("answer"))
        self.status = "reveal"

        gains = []
        o_count = 0
        x_count = 0
        for token, a in self.answers.items():
            p = self.room.participants.get(token)
            ans = bool(a["answer"])
            if ans:
                o_count += 1
            else:
                x_count += 1
            if p is None:
                continue
            elapsed = max(0.0, a["at"] - (self.q_started_at or a["at"]))
            if ans == correct:
                remaining = max(0.0, (self.q_ends_at or a["at"]) - a["at"])
                bonus = int(round(self.speed_bonus_max * remaining / self.question_time)) if self.question_time else 0
                bonus = max(0, min(self.speed_bonus_max, bonus))
                pts = self.base_points + bonus
                self.room.add_score(p, pts, f"OX {self.round}번 정답", now)
                gains.append({
                    "token": token, "nickname": p.nickname, "correct": True, "answer": ans,
                    "base": self.base_points, "bonus": bonus, "gained": pts,
                    "elapsed": round(elapsed, 2),
                })
            else:
                gains.append({
                    "token": token, "nickname": p.nickname, "correct": False, "answer": ans,
                    "base": 0, "bonus": 0, "gained": 0,
                    "elapsed": round(elapsed, 2),
                })

        gains.sort(key=lambda g: (0 if g["correct"] else 1, -g["gained"], g["elapsed"], g["nickname"]))
        fastest = None
        correct_gains = [g for g in gains if g["correct"]]
        if correct_gains:
            fastest = min(correct_gains, key=lambda g: g["elapsed"])["nickname"]

        self.reveal = {
            "answer": correct,
            "explain": q.get("explain", ""),
            "counts": {"O": o_count, "X": x_count},
            "correctCount": len(correct_gains),
            "answeredCount": len(self.answers),
            "gains": gains,
            "gainByToken": {g["token"]: g for g in gains},
            "fastest": fastest,
        }
        self.history.append({
            "round": self.round,
            "question": q.get("q", ""),
            "answer": correct,
            "correctCount": len(correct_gains),
            "answeredCount": len(self.answers),
            "fastest": fastest,
        })
        self.touch()

    # -------------------------------------------------------------- states
    def _public(self, now):
        base = {
            "status": self.status,
            "round": self.round,
            "totalRounds": self.total_rounds,
            "questionTime": self.question_time,
            "basePoints": self.base_points,
            "speedBonusMax": self.speed_bonus_max,
            "answeredCount": len(self.answers) if self.status == "question" else (self.reveal or {}).get("answeredCount", 0),
            "endsAt": None,
            "startedAt": ms(self.q_started_at),
        }
        if self.status == "question" and 1 <= self.round <= self.total_rounds:
            q = self.questions[self.round - 1]
            base["question"] = q.get("q", "")
            base["endsAt"] = ms(self.q_ends_at)
        elif self.status == "reveal" and self.reveal and 1 <= self.round <= self.total_rounds:
            q = self.questions[self.round - 1]
            r = self.reveal
            base.update({
                "question": q.get("q", ""),
                "answer": r["answer"],
                "explain": r["explain"],
                "counts": r["counts"],
                "correctCount": r["correctCount"],
                "fastest": r["fastest"],
                "gains": [
                    {k: g[k] for k in ("nickname", "correct", "bonus", "gained", "elapsed")}
                    for g in r["gains"][:12]
                ],
            })
        return base

    def get_host_state(self, now):
        st = self._public(now)
        st["history"] = self.history[-5:]
        if self.status == "reveal" and self.reveal:
            st["gains"] = [
                {k: g[k] for k in ("nickname", "correct", "bonus", "gained", "elapsed")}
                for g in self.reveal["gains"][:12]
            ]
        return st

    def get_player_public(self, now):
        return self._public(now)

    def get_player_state(self, player, now):
        me = {
            "answered": player.token in self.answers,
            "myAnswer": (self.answers.get(player.token) or {}).get("answer"),
            "correct": None,
            "gained": 0,
            "bonus": 0,
        }
        if self.status == "reveal" and self.reveal:
            g = self.reveal["gainByToken"].get(player.token)
            if g:
                me.update({
                    "answered": True,
                    "myAnswer": g["answer"],
                    "correct": g["correct"],
                    "gained": g["gained"],
                    "bonus": g["bonus"],
                })
            else:
                me["correct"] = False
        return me

    def get_controls(self, now):
        if self.status == "idle":
            return [{"id": "start", "label": "▶ OX 퀴즈 시작", "action": "start", "style": "primary"}]
        if self.status == "question":
            return [
                {"id": "next", "label": "⏭ 정답 공개", "action": "next", "style": "primary"},
                {"id": "end", "label": "⏹ 게임 종료", "action": "end", "style": "ghost"},
            ]
        if self.status == "reveal":
            label = f"➡ 다음 문제 ({self.round + 1}/{self.total_rounds})" if self.round < self.total_rounds else "🏆 결과 보기"
            return [
                {"id": "next", "label": label, "action": "next", "style": "primary"},
                {"id": "end", "label": "⏹ 게임 종료", "action": "end", "style": "ghost"},
            ]
        return [{"id": "start", "label": "🔁 다시 시작", "action": "start", "style": "primary"}]
