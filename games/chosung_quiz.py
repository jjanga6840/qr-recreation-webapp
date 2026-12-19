"""🔤 초성 스피드 퀴즈 — 초성과 힌트를 보고 가장 먼저 정답을 입력!

문제는 games/data/chosung_quiz.json 에서 쉽게 수정할 수 있다.
먼저 맞힌 순서대로 차등 점수: 1등 100, 2등 80, 3등 60, 4등 50, 5등 40 … (JSON의 rankPoints)
"""
from __future__ import annotations

import os
import re
from collections import deque

from games.base import GameBase, load_json_data, ms


def _norm_answer(text: str) -> str:
    return re.sub(r"[\s]+", "", str(text or "")).lower()


class ChosungQuizGame(GameBase):
    id = "chosung_quiz"
    name = "초성 퀴즈"
    emoji = "🔤"
    description = "초성+힌트를 보고 먼저 맞히면 점수! 1등 100점, 2등 80점, 차등 지급"
    order = 3
    color = "#60a5fa"

    DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "chosung_quiz.json")

    def __init__(self, room):
        super().__init__(room)
        data = load_json_data(self.DATA_FILE)
        self.questions = data.get("questions", [])
        self.question_time = float(data.get("questionTime", 20))
        self.rank_points = list(data.get("rankPoints", [100, 80, 60, 50, 40, 30, 20, 10]))
        self.total_rounds = len(self.questions)

        self.status = "idle"
        self.round = 0
        self.q_started_at = None
        self.q_ends_at = None
        self.correct_order: list[dict] = []       # [{token, at, answer}]
        self.gain_by_token: dict[str, dict] = {}   # token -> {rank, points, answer}
        self._guess_times: dict[str, deque] = {}
        self.history: list[dict] = []

    # ------------------------------------------------------------------ MC
    def start(self, now):
        if self.status in ("question", "reveal"):
            return {"ok": False, "message": "이미 게임이 진행 중이에요"}
        if not self.questions:
            return {"ok": False, "message": "문제가 없어요. games/data/chosung_quiz.json 을 확인하세요"}
        self.round = 1
        self.status = "question"
        self.q_started_at = now
        self.q_ends_at = now + self.question_time
        self.correct_order = []
        self.gain_by_token = {}
        self._guess_times = {}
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
                    self.correct_order = []
                    self.gain_by_token = {}
                    self._guess_times = {}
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
        self.touch()
        return {"ok": True}

    # -------------------------------------------------------------- player
    def handle_input(self, player, data, now):
        if self.status != "question":
            return {"ok": False, "error": "not_question", "message": "지금은 답할 수 없어요"}
        if data.get("type") != "guess":
            return {"ok": False, "error": "unknown_input"}
        if player.token in self.gain_by_token:
            return {"ok": True, "correct": True, "already": True,
                    "rank": self.gain_by_token[player.token]["rank"],
                    "points": self.gain_by_token[player.token]["points"]}

        text = " ".join(str(data.get("text") or "").split())
        if not text:
            return {"ok": False, "error": "empty", "message": "답을 입력해 주세요"}
        if len(text) > 20:
            return {"ok": False, "error": "too_long", "message": "너무 길어요! 20자 이내로"}

        times = self._guess_times.setdefault(player.token, deque())
        while times and now - times[0] > 1.0:
            times.popleft()
        if len(times) >= 5:
            return {"ok": False, "error": "too_fast", "message": "잠깐! 천천히 입력해 주세요"}
        times.append(now)

        q = self.questions[self.round - 1]
        accepted = {_norm_answer(a) for a in q.get("answers", [])}
        if _norm_answer(text) in accepted:
            idx = len(self.correct_order)
            pts = self.rank_points[min(idx, len(self.rank_points) - 1)]
            self.correct_order.append({"token": player.token, "at": now, "answer": text})
            self.gain_by_token[player.token] = {"rank": idx + 1, "points": pts, "answer": text}
            self.room.add_score(player, pts, f"초성 {self.round}번 {idx + 1}등 정답", now)
            self.touch()
            return {"ok": True, "correct": True, "rank": idx + 1, "points": pts}

        return {"ok": True, "correct": False, "message": "땡! 다시 도전!"}

    # ------------------------------------------------------------ internal
    def _solvers(self):
        out = []
        for item in self.correct_order:
            p = self.room.participants.get(item["token"])
            g = self.gain_by_token.get(item["token"], {})
            out.append({
                "nickname": p.nickname if p else "?",
                "rank": g.get("rank"),
                "points": g.get("points"),
                "answer": item.get("answer", ""),
            })
        return out

    def _reveal(self, now):
        if self.status != "question":
            return
        self.status = "reveal"
        q = self.questions[self.round - 1]
        solvers = self._solvers()
        self.history.append({
            "round": self.round,
            "chosung": q.get("chosung", ""),
            "answer": (q.get("answers") or [""])[0],
            "solvedCount": len(solvers),
            "first": solvers[0]["nickname"] if solvers else None,
        })
        self.touch()

    # -------------------------------------------------------------- states
    def _public(self, now):
        base = {
            "status": self.status,
            "round": self.round,
            "totalRounds": self.total_rounds,
            "questionTime": self.question_time,
            "rankPoints": self.rank_points,
            "endsAt": None,
            "startedAt": ms(self.q_started_at),
        }
        if self.status in ("question", "reveal") and 1 <= self.round <= self.total_rounds:
            q = self.questions[self.round - 1]
            solvers = self._solvers()
            base.update({
                "chosung": q.get("chosung", ""),
                "hint": q.get("hint", ""),
                "solvedCount": len(solvers),
                "topSolvers": solvers[:5],
            })
            if self.status == "question":
                base["endsAt"] = ms(self.q_ends_at)
            else:
                answers = q.get("answers") or [""]
                base["answer"] = answers[0]
                base["solvers"] = solvers[:15]
        return base

    def get_host_state(self, now):
        st = self._public(now)
        st["history"] = self.history[-5:]
        return st

    def get_player_public(self, now):
        return self._public(now)

    def get_player_state(self, player, now):
        g = self.gain_by_token.get(player.token)
        return {
            "solved": g is not None and self.status in ("question", "reveal"),
            "myRank": g["rank"] if g else None,
            "points": g["points"] if g else None,
            "myAnswer": g["answer"] if g else None,
        }

    def get_controls(self, now):
        if self.status == "idle":
            return [{"id": "start", "label": "▶ 초성 퀴즈 시작", "action": "start", "style": "primary"}]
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
