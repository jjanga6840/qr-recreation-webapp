"""🎨 색깔 눈치 게임 (Color Reflex) — 화면에 뜬 글자 '색'과 같은 색 버튼을 가장 먼저!

- 5라운드 턴제: 짧은 랜덤 대기(0.8~2.2초) 뒤 색 신호가 '깜빡' 나타난다
- 신호 전(대기 중)에 미리 누르면 헛손질 → 그 라운드는 잠김(0점)
- 신호가 뜨면 4가지 고대비 색 버튼(🔴 빨강 · 🔵 파랑 · 🟡 노랑 · 🟢 초록) 중
  글자의 '색(잉크)'과 같은 색을 가장 먼저 누른다
- 가끔 글자 뜻과 잉크 색이 다른 스트룹 함정(예: '빨강'이라는 글자를 파란색으로)이 섞인다 — 정답은 잉크 색!
- 라운드별 점수(정답 속도순): 1등 100 · 2등 80 · 3등 60 · 나머지 정답 30 · 오답/헛손질 0
- 라운드가 끝나면 최속 반응 시간(ms)을 공개, MC가 '다음 라운드'로 진행
"""
from __future__ import annotations

import random

from games.base import GameBase, ms


class ColorReflexGame(GameBase):
    id = "color_reflex"
    name = "색깔 눈치 게임"
    emoji = "🎨"
    description = "글자 '색'과 같은 색 버튼을 가장 먼저! 스트룹 함정 주의 · 라운드별 반응속도 점수"
    order = 7
    color = "#a78bfa"

    COLORS = (
        {"key": "red", "name": "빨강", "icon": "🔴", "hex": "#ef4444", "text": "#ffffff"},
        {"key": "blue", "name": "파랑", "icon": "🔵", "hex": "#3b82f6", "text": "#ffffff"},
        {"key": "yellow", "name": "노랑", "icon": "🟡", "hex": "#facc15", "text": "#1f2937"},
        {"key": "green", "name": "초록", "icon": "🟢", "hex": "#22c55e", "text": "#ffffff"},
    )
    COLOR_KEYS = ("red", "blue", "yellow", "green")

    TOTAL_ROUNDS = 5
    DELAY_MIN = 0.8
    DELAY_MAX = 2.2
    SIGNAL_TIME = 4.0     # 색 신호가 떠 있는 최대 시간
    TRAP_CHANCE = 0.4     # 2라운드부터 스트룹 함정 등장 확률
    RANK_POINTS = [100, 80, 60]
    REST_POINTS = 30

    default_options = {}
    option_defs = []

    def __init__(self, room):
        super().__init__(room)
        self.status = "idle"
        self.total_rounds = self.TOTAL_ROUNDS
        self.round = 0
        self._rng = random.Random()
        self.rounds: list[dict] = []
        self.round_started_at = None
        self.next_signal_at = None
        self.signal_at = None
        self.signal_ends_at = None
        self.answers: dict[str, dict] = {}
        self.early: list[str] = []
        self._early_set: set[str] = set()
        self.reveal: dict | None = None
        self.history: list[dict] = []
        self.game_points: dict[str, int] = {}
        self.best_ms: dict[str, int] = {}

    # ---------------------------------------------------------------- helpers
    def _make_rounds(self) -> list[dict]:
        rng = self._rng
        rounds: list[dict] = []
        for idx in range(self.TOTAL_ROUNDS):
            color = rng.choice(self.COLOR_KEYS)
            trap = idx >= 1 and rng.random() < self.TRAP_CHANCE
            word = rng.choice([k for k in self.COLOR_KEYS if k != color]) if trap else color
            delay = round(rng.uniform(self.DELAY_MIN, self.DELAY_MAX), 2)
            rounds.append({"color": color, "word": word, "trap": trap, "delay": delay})
        return rounds

    def _online(self):
        return [p for p in self.room.participants.values() if p.online]

    def _all_done(self) -> bool:
        online = self._online()
        return bool(online) and all(p.token in self.answers or p.token in self._early_set for p in online)

    def _current(self) -> dict | None:
        if 1 <= self.round <= len(self.rounds):
            return self.rounds[self.round - 1]
        return None

    # ------------------------------------------------------------------ MC
    def start(self, now):
        if self.status in ("waiting", "signal", "reveal"):
            return {"ok": False, "message": "이미 게임이 진행 중이에요"}
        self.rounds = self._make_rounds()
        self.total_rounds = len(self.rounds)
        self.round = 1
        self.status = "waiting"
        self.round_started_at = now
        self.next_signal_at = now + self.rounds[0]["delay"]
        self.signal_at = None
        self.signal_ends_at = None
        self.answers = {}
        self.early = []
        self._early_set = set()
        self.reveal = None
        self.history = []
        self.game_points = {}
        self.best_ms = {}
        self.touch()
        return {"ok": True, "rounds": self.total_rounds}

    def tick(self, now) -> bool:
        if self.status == "waiting" and self.next_signal_at and now >= self.next_signal_at:
            self._show_signal(now)
            return True
        if self.status == "signal" and self.signal_ends_at and now >= self.signal_ends_at:
            self._reveal(now)
            return True
        return False

    def _show_signal(self, now):
        self.status = "signal"
        self.signal_at = now
        self.signal_ends_at = now + self.SIGNAL_TIME
        self.next_signal_at = None
        self.touch()

    def handle_action(self, action, payload, now):
        if action == "next":
            if self.status == "signal":
                self._reveal(now)
                return {"ok": True}
            if self.status == "reveal":
                if self.round < self.total_rounds:
                    self.round += 1
                    self.status = "waiting"
                    self.round_started_at = now
                    self.next_signal_at = now + self._current()["delay"]
                    self.signal_at = None
                    self.signal_ends_at = None
                    self.answers = {}
                    self.early = []
                    self._early_set = set()
                    self.reveal = None
                    self.touch()
                    return {"ok": True, "round": self.round}
                self.status = "result"
                self.reveal = None
                self.touch()
                return {"ok": True}
            if self.status == "waiting":
                return {"ok": False, "message": "아직 색이 나오기 전이에요! 잠시 후 자동으로 나와요"}
            return {"ok": False, "message": "지금은 넘길 단계가 없어요"}
        return super().handle_action(action, payload, now)

    def end(self, now):
        if self.status == "result":
            return {"ok": True}
        if self.status in ("waiting", "signal", "reveal"):
            self.status = "result"
            self.reveal = None
            self.signal_ends_at = None
            self.next_signal_at = None
            self.touch()
            return {"ok": True}
        return super().end(now)

    # -------------------------------------------------------------- player
    def handle_input(self, player, data, now):
        if data.get("type") not in (None, "tap"):
            return {"ok": False, "error": "unknown_input"}
        if self.status == "waiting":
            if player.token in self._early_set:
                return {"ok": True, "early": True, "locked": True, "already": True}
            self._early_set.add(player.token)
            self.early.append(player.token)
            self.touch()
            return {"ok": True, "early": True, "locked": True, "message": "헛손질! 😵 이번 라운드는 잠겼어요"}
        if self.status != "signal":
            return {"ok": False, "error": "not_signal", "message": "지금은 누를 수 없어요"}
        if player.token in self._early_set:
            return {"ok": False, "error": "locked", "message": "헛손질! 이번 라운드는 잠겼어요 😵"}
        if player.token in self.answers:
            return {"ok": True, "already": True, "recorded": True}
        color = str(data.get("color") or "")
        if color not in self.COLOR_KEYS:
            return {"ok": False, "error": "bad_color"}
        cur = self._current()
        if cur is None or self.signal_at is None:
            return {"ok": False, "error": "not_signal"}
        react_ms = max(0, int(round((now - self.signal_at) * 1000)))
        self.answers[player.token] = {
            "color": color,
            "at": now,
            "ms": react_ms,
            "correct": color == cur["color"],
            "seq": len(self.answers),
        }
        self.touch()
        if self._all_done():
            self._reveal(now)
        return {"ok": True, "recorded": True}

    # ------------------------------------------------------------ internal
    def _reveal(self, now):
        if self.status != "signal":
            return
        cur = self._current()
        if cur is None:
            return
        correct_entries: list[dict] = []
        wrong_entries: list[dict] = []
        for token, a in self.answers.items():
            p = self.room.participants.get(token)
            if p is None:
                continue
            item = {"token": token, "nickname": p.nickname, "ms": a["ms"], "color": a["color"], "seq": a["seq"]}
            (correct_entries if a["correct"] else wrong_entries).append(item)
        correct_entries.sort(key=lambda x: (x["ms"], x["seq"]))
        wrong_entries.sort(key=lambda x: (x["ms"], x["seq"]))

        gain_by_token: dict[str, dict] = {}
        correct_public: list[dict] = []
        for idx, e in enumerate(correct_entries):
            rank = idx + 1
            pts = self.RANK_POINTS[idx] if idx < len(self.RANK_POINTS) else self.REST_POINTS
            p = self.room.participants[e["token"]]
            self.room.add_score(p, pts, f"색깔 {self.round}라운드 {rank}등 정답 ({e['ms']}ms)", now)
            self.game_points[e["token"]] = self.game_points.get(e["token"], 0) + pts
            prev_best = self.best_ms.get(e["token"])
            if prev_best is None or e["ms"] < prev_best:
                self.best_ms[e["token"]] = e["ms"]
            correct_public.append({
                "token": e["token"], "nickname": e["nickname"], "ms": e["ms"],
                "rank": rank, "points": pts, "color": e["color"],
            })
            gain_by_token[e["token"]] = {
                "correct": True, "ms": e["ms"], "rank": rank, "points": pts, "color": e["color"],
            }
        for e in wrong_entries:
            gain_by_token[e["token"]] = {
                "correct": False, "ms": e["ms"], "rank": None, "points": 0, "color": e["color"],
            }
        for token in self.early:
            gain_by_token[token] = {"correct": False, "early": True, "ms": None, "rank": None, "points": 0, "color": None}

        early_names = [self.room.participants[t].nickname for t in self.early if t in self.room.participants]
        fastest = None
        if correct_entries:
            f = correct_entries[0]
            fastest = {"nickname": f["nickname"], "ms": f["ms"]}
        self.reveal = {
            "color": cur["color"],
            "word": cur["word"],
            "trap": cur["trap"],
            "answeredCount": len(self.answers),
            "correctCount": len(correct_entries),
            "wrongCount": len(wrong_entries),
            "earlyCount": len(early_names),
            "fastest": fastest,
            "correct": correct_public,
            "wrong": [{"nickname": e["nickname"], "ms": e["ms"], "color": e["color"]} for e in wrong_entries],
            "early": early_names,
            "gainByToken": gain_by_token,
        }
        self.history.append({
            "round": self.round,
            "color": cur["color"],
            "word": cur["word"],
            "trap": cur["trap"],
            "correctCount": len(correct_entries),
            "fastest": fastest,
        })
        self.status = "reveal"
        self.signal_ends_at = None
        self.touch()

    # -------------------------------------------------------------- states
    def _base_state(self):
        cur = self._current()
        return {
            "status": self.status,
            "round": self.round,
            "totalRounds": self.total_rounds,
            "signalTime": self.SIGNAL_TIME,
            "delay": cur["delay"] if (cur and self.status == "waiting") else None,
            "nextSignalAt": ms(self.next_signal_at) if self.status == "waiting" else None,
            "signalAt": ms(self.signal_at),
            "signalEndsAt": ms(self.signal_ends_at),
            "colors": [dict(c) for c in self.COLORS],
            "rankPoints": self.RANK_POINTS,
            "restPoints": self.REST_POINTS,
            "answeredCount": len(self.answers),
            "earlyCount": len(self.early),
        }

    @staticmethod
    def _reveal_public(reveal: dict) -> dict:
        return {
            "color": reveal["color"],
            "word": reveal["word"],
            "trap": reveal["trap"],
            "answeredCount": reveal["answeredCount"],
            "correctCount": reveal["correctCount"],
            "wrongCount": reveal["wrongCount"],
            "earlyCount": reveal["earlyCount"],
            "fastest": reveal["fastest"],
            "correct": [{k: r[k] for k in ("nickname", "ms", "rank", "points")} for r in reveal["correct"][:15]],
            "wrong": reveal["wrong"][:15],
            "early": reveal["early"][:15],
        }

    def get_host_state(self, now):
        st = self._base_state()
        cur = self._current()
        if self.status == "signal" and cur:
            st["color"] = cur["color"]
            st["word"] = cur["word"]
            st["trap"] = cur["trap"]
        elif self.status == "reveal" and self.reveal:
            st.update(self._reveal_public(self.reveal))
        st["history"] = self.history[-5:]
        return st

    def get_player_public(self, now):
        st = self._base_state()
        cur = self._current()
        if self.status == "signal" and cur:
            st["color"] = cur["color"]
            st["word"] = cur["word"]
            st["trap"] = cur["trap"]
        elif self.status == "reveal" and self.reveal:
            st.update(self._reveal_public(self.reveal))
        return st

    def get_player_state(self, player, now):
        token = player.token
        a = self.answers.get(token)
        early = token in self._early_set
        me = {
            "early": early,
            "answered": a is not None,
            "chosen": a["color"] if a else None,
            "correct": None,
            "ms": None,
            "rank": None,
            "points": 0,
            "gamePoints": self.game_points.get(token, 0),
            "bestMs": self.best_ms.get(token),
        }
        if self.status == "reveal" and self.reveal:
            g = self.reveal["gainByToken"].get(token)
            if g:
                me.update({
                    "correct": bool(g.get("correct", False)),
                    "ms": g.get("ms"),
                    "rank": g.get("rank"),
                    "points": g.get("points", 0),
                    "early": bool(g.get("early", early)),
                    "chosen": g.get("color", me["chosen"]),
                })
            else:
                me["correct"] = False
        return me

    def get_controls(self, now):
        if self.status == "idle":
            return [{"id": "start", "label": "▶ 색깔 눈치 게임 시작", "action": "start", "style": "primary"}]
        if self.status == "waiting":
            return [{"id": "end", "label": "⏹ 게임 종료", "action": "end", "style": "ghost"}]
        if self.status == "signal":
            return [
                {"id": "next", "label": "⏭ 지금 공개", "action": "next", "style": "primary"},
                {"id": "end", "label": "⏹ 게임 종료", "action": "end", "style": "ghost"},
            ]
        if self.status == "reveal":
            label = f"➡ 다음 라운드 ({self.round + 1}/{self.total_rounds})" if self.round < self.total_rounds else "🏆 결과 보기"
            return [
                {"id": "next", "label": label, "action": "next", "style": "primary"},
                {"id": "end", "label": "⏹ 게임 종료", "action": "end", "style": "ghost"},
            ]
        return [{"id": "start", "label": "🔁 다시 시작", "action": "start", "style": "primary"}]
