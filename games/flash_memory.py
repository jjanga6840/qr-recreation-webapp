"""🧠 반짝 기억 — 반짝이는 컬러 순서를 기억했다가 그대로 따라 누르세요!

- 단계가 올라갈수록 순서가 하나씩 길어진다 (1단계 = 2개, 2단계 = 3개 …)
- 순서를 다 따라 누르면 +1단계 · 틀리거나 시간이 지나면 탈락 (실패 전까지 누적 단계)
- 기본 60초 · 최대 12단계 · 팀전은 팀원 평균 단계로 겨룬다
- 점수: 도달 단계 × 10점 + 순위 보너스
"""
from __future__ import annotations

import random

from games.base import GameBase, ms

COLORS = ["red", "yellow", "green", "blue"]
MAX_LEVEL = 12
DURATION_DEFAULT = 60
ITEM_MS = 520
LEAD = 0.35
RANK_POINTS = [150, 110, 80, 60, 50, 40, 30, 25, 20, 15, 12, 10, 8, 6, 4, 2]
CARD_COLORS = [
    "#ff5c8a", "#22d3ee", "#ffd166", "#34d399", "#a78bfa", "#fb923c",
    "#60a5fa", "#f472b6", "#bef264", "#f87171", "#2dd4bf", "#facc15",
    "#e879f9", "#4ade80", "#38bdf8", "#fbbf24",
]


class FlashMemoryGame(GameBase):
    id = "flash_memory"
    name = "반짝 기억"
    emoji = "🧠"
    description = "반짝이는 컬러 순서를 기억했다가 그대로 따라 눌러라 — 틀리기 전까지 단계 상승!"
    order = 15
    color = "#f472b6"
    COLORS = COLORS

    default_options = {"duration": 60}
    option_defs = [
        {"key": "duration", "label": "경기 시간", "choices": [
            {"value": 45, "label": "45초"}, {"value": 60, "label": "60초"}, {"value": 90, "label": "90초"},
        ]},
    ]

    def __init__(self, room):
        super().__init__(room)
        self.status = "idle"          # idle | running | result
        self.phase = "idle"           # idle | show | input | result
        self.round = 0                # 현재 단계(1..MAX_LEVEL)
        self.total_rounds = MAX_LEVEL
        self._rng = random.Random()
        self.entities: list[dict] = []
        self.seq: list[str] = []
        self.alive: dict[str, bool] = {}
        self.progress: dict[str, int] = {}
        self.reached: dict[str, int] = {}
        self.pop_at: dict[str, int] = {}
        self.results: list[dict] = []
        self.started_at = None
        self.ends_at = None
        self.show_starts_at = None
        self.show_ends_at = None
        self.input_ends_at = None

    # ---------------------------------------------------------------- helpers
    def _online(self):
        return sorted(
            [p for p in self.room.participants.values() if p.online and p.sids],
            key=lambda p: p.order,
        )

    @property
    def duration(self) -> float:
        try:
            return float(self.options.get("duration", 60))
        except (TypeError, ValueError):
            return 60.0

    def _entity_mode(self) -> str:
        return "team" if self.room.team_mode else "solo"

    def _entity_of(self, token: str) -> dict | None:
        return next((e for e in self.entities if token in e["members"]), None)

    def _seq_len(self) -> int:
        return self.round + 1

    def _make_seq(self) -> list[str]:
        n = self._seq_len()
        seq = [self._rng.choice(COLORS) for _ in range(n)]
        # 같은 색이 3번 연속 나오지 않게만 살짝 정리
        for i in range(2, len(seq)):
            if seq[i] == seq[i - 1] == seq[i - 2]:
                seq[i] = next(c for c in COLORS if c != seq[i])
        return seq

    def _show_duration(self) -> float:
        return LEAD + ITEM_MS / 1000.0 * len(self.seq)

    def _input_duration(self) -> float:
        return max(3.5, 7.0 - 0.3 * self.round)

    def expected_next(self, token: str) -> str | None:
        e = self._entity_of(token)
        if e is None or not self.alive.get(token):
            return None
        p = self.progress.get(token, 0)
        if p >= len(self.seq):
            return None
        return self.seq[p]

    def _entity_level(self, e: dict) -> float:
        if e["isTeam"]:
            toks = e["members"]
            return sum(self.reached.get(t, 0) for t in toks) / max(1, len(toks))
        return float(self.reached.get(e["members"][0], 0))

    def _entity_alive(self, e: dict) -> bool:
        return any(self.alive.get(t, False) for t in e["members"])

    def _entity_done(self, e: dict) -> bool:
        toks = [t for t in e["members"] if self.alive.get(t)]
        return bool(toks) and all(self.progress.get(t, 0) >= len(self.seq) for t in toks)

    def _entity_pop(self, e: dict) -> int:
        return max((self.pop_at.get(t, 0) for t in e["members"]), default=0)

    def _live_ordered(self) -> list[dict]:
        def key(e):
            level = self._entity_level(e)
            alive = self._entity_alive(e)
            prog = max((self.progress.get(t, 0) for t in e["members"]), default=0)
            return (0 if alive else 1, -level, -prog, e["order"])
        return sorted(self.entities, key=key)

    def _advance_level(self, now: float) -> bool:
        if now >= (self.ends_at or now) or self.round >= MAX_LEVEL or not any(self.alive.values()):
            self._finish(now)
            return True
        self.round += 1
        self.seq = self._make_seq()
        for t in self.progress:
            self.progress[t] = 0
        self.phase = "show"
        self.show_starts_at = now
        self.show_ends_at = now + self._show_duration()
        self.input_ends_at = None
        self.touch()
        return False

    # -------------------------------------------------------------------- MC
    def start(self, now):
        if self.status == "running":
            return {"ok": False, "message": "이미 반짝 기억이 진행 중이에요"}
        online = self._online()
        if not online:
            return {"ok": False, "message": "접속 중인 참가자가 없어요"}
        entities: list[dict] = []
        if self.room.team_mode:
            for t in self.room.teams:
                members = [p for p in online if p.team_id == t["id"]]
                if not members:
                    continue
                entities.append({
                    "eid": f"t_{t['id']}", "name": t["name"], "color": t["color"],
                    "team": self.room.public_team(t), "isTeam": True,
                    "members": [p.token for p in members], "order": len(entities),
                })
            if not entities:
                return {"ok": False, "message": "팀에 배정된 접속 참가자가 없어요. 폰에서 내 팀을 먼저 골라 주세요!"}
            entities = entities[:6]
        else:
            for i, p in enumerate(online[:16]):
                entities.append({
                    "eid": f"p_{p.token[:8]}", "name": p.nickname,
                    "color": CARD_COLORS[i % len(CARD_COLORS)], "team": None, "isTeam": False,
                    "members": [p.token], "order": i,
                })
        self.round = 1
        self.entities = entities
        self.seq = self._make_seq()
        self.alive = {t: True for e in entities for t in e["members"]}
        self.progress = {t: 0 for e in entities for t in e["members"]}
        self.reached = {t: 0 for e in entities for t in e["members"]}
        self.pop_at = {}
        self.results = []
        self.started_at = now
        self.ends_at = now + self.duration
        self.phase = "show"
        self.show_starts_at = now
        self.show_ends_at = now + self._show_duration()
        self.input_ends_at = None
        self.status = "running"
        self.touch()
        return {"ok": True, "round": 1, "entities": len(entities), "mode": self._entity_mode(), "duration": self.duration}

    def tick(self, now) -> bool:
        if self.status != "running":
            return False
        if self.ends_at and now >= self.ends_at:
            self._finish(now)
            return True
        if self.phase == "show" and self.show_ends_at and now >= self.show_ends_at:
            self.phase = "input"
            self.input_ends_at = min(self.ends_at or now, now + self._input_duration())
            self.touch()
        elif self.phase == "input" and self.input_ends_at and now >= self.input_ends_at:
            for t in self.alive:
                if self.alive[t] and self.progress.get(t, 0) < len(self.seq):
                    self.alive[t] = False
            if self._advance_level(now):
                return True
            return True
        return False

    def end(self, now):
        if self.status == "running":
            self._finish(now)
            return {"ok": True}
        return super().end(now)

    def _finish(self, now: float):
        if self.status == "result":
            return
        ordered = self._live_ordered()
        self.results = []
        for idx, e in enumerate(ordered):
            level = self._entity_level(e)
            base = int(round(level * 10))
            bonus = (RANK_POINTS[idx] if idx < len(RANK_POINTS) else 0) if base > 0 else 0
            pts = base + bonus if (base + bonus) > 0 else 10
            if self.room.team_mode and e["isTeam"]:
                recipients = e["members"]
            else:
                recipients = e["members"][:1]
            reason = f"반짝 기억 {idx + 1}등" + (f" ({e['name']})" if e["isTeam"] else "")
            for tok in recipients:
                p = self.room.participants.get(tok)
                if p is not None:
                    self.room.add_score(p, pts, reason, now)
            self.results.append({
                "rank": idx + 1, "eid": e["eid"], "name": e["name"], "color": e["color"],
                "isTeam": e["isTeam"], "team": e["team"], "level": round(level, 1),
                "points": pts, "memberCount": len(e["members"]),
                "memberLevels": [self.reached.get(t, 0) for t in e["members"]],
            })
        self.status = "result"
        self.phase = "result"
        self.show_ends_at = None
        self.input_ends_at = None
        self.touch()

    # ---------------------------------------------------------------- player
    def handle_input(self, player, data, now):
        typ = data.get("type")
        if typ != "press":
            return {"ok": False, "error": "unknown_input"}
        if self.status != "running":
            return {"ok": False, "error": "not_running", "message": "지금은 누를 수 없어요"}
        if self.phase != "input":
            return {"ok": False, "error": "not_input", "message": "반짝이는 순서를 잘 기억해 두세요 👀"}
        e = self._entity_of(player.token)
        if e is None:
            return {"ok": False, "error": "not_in_race", "message": "이번 게임에 참여하지 않았어요"}
        if not self.alive.get(player.token, False):
            return {"ok": False, "error": "out", "message": "아쉽지만 탈락했어요! 다른 참가자를 응원해요"}
        color = str(data.get("color") or "")
        if color not in COLORS:
            return {"ok": False, "error": "bad_color"}
        p = self.progress.get(player.token, 0)
        if p >= len(self.seq):
            return {"ok": True, "waiting": True, "level": self.reached.get(player.token, 0)}
        if color != self.seq[p]:
            self.alive[player.token] = False
            self.touch()
            if not any(self.alive.values()):
                self._finish(now)
            return {"ok": False, "error": "wrong", "color": color, "level": self.reached.get(player.token, 0),
                    "message": "아쉽다! 순서가 틀렸어요"}
        p += 1
        self.progress[player.token] = p
        done_now = p >= len(self.seq)
        if done_now:
            self.reached[player.token] = self.round
            self.pop_at[player.token] = ms(now) or 0
        self.touch()
        if done_now and all((not self.alive.get(t)) or self.progress.get(t, 0) >= len(self.seq) for t in self.alive):
            self._advance_level(now)
        return {"ok": True, "correct": True, "progress": p, "length": len(self.seq),
                "done": done_now, "level": self.reached.get(player.token, 0)}

    # ---------------------------------------------------------------- states
    def _entity_public(self, e: dict, rank: int) -> dict:
        return {
            "eid": e["eid"], "name": e["name"], "color": e["color"], "team": e["team"],
            "isTeam": e["isTeam"], "level": round(self._entity_level(e), 1), "rank": rank,
            "alive": self._entity_alive(e), "done": self._entity_done(e),
            "progress": max((self.progress.get(t, 0) for t in e["members"]), default=0),
            "popAt": self._entity_pop(e), "memberCount": len(e["members"]),
        }

    def _base_state(self):
        show_starts = ms(self.show_starts_at) if self.phase == "show" else None
        return {
            "status": self.status, "phase": self.phase, "round": self.round, "totalRounds": MAX_LEVEL,
            "seqLen": len(self.seq), "seq": list(self.seq) if self.status != "idle" else [],
            "itemMs": ITEM_MS, "duration": self.duration, "mode": self._entity_mode(),
            "startedAt": ms(self.started_at),
            "endsAt": ms(self.ends_at) if self.status == "running" else None,
            "showStartsAt": show_starts,
            "showEndsAt": ms(self.show_ends_at) if self.phase == "show" else None,
            "inputEndsAt": ms(self.input_ends_at) if self.phase == "input" else None,
            "liveTotal": len(self.entities),
        }

    def get_host_state(self, now):
        st = self._base_state()
        if self.status == "idle":
            st["board"] = []
            st["results"] = []
            st["message"] = "접속 중인 참가자가 없어요." if not self._online() else None
            return st
        ordered = self._live_ordered()
        st["board"] = [self._entity_public(e, i + 1) for i, e in enumerate(ordered[:12])]
        st["results"] = self.results
        return st

    def get_player_public(self, now):
        st = self._base_state()
        st["top"] = [{"rank": i + 1, "name": e["name"], "color": e["color"],
                      "level": round(self._entity_level(e), 1)}
                     for i, e in enumerate(self._live_ordered()[:5])]
        return st

    def get_player_state(self, player, now):
        e = self._entity_of(player.token)
        me = {
            "inRace": e is not None, "alive": False, "reached": 0, "progress": 0,
            "doneNow": False, "rank": None, "result": None,
        }
        if e is None:
            return me
        p = self.progress.get(player.token, 0)
        me.update({
            "alive": bool(self.alive.get(player.token, False)),
            "reached": self.reached.get(player.token, 0),
            "progress": p, "doneNow": p >= len(self.seq) and bool(self.alive.get(player.token, False)),
            "rank": next((i + 1 for i, x in enumerate(self._live_ordered()) if x["eid"] == e["eid"]), None),
        })
        if self.status == "result":
            row = next((r for r in self.results if r["eid"] == e["eid"]), None)
            if row:
                me["result"] = {"rank": row["rank"], "points": row["points"], "level": row["level"]}
        return me

    def get_controls(self, now):
        if self.status == "idle":
            return [{"id": "start", "label": "🧠 반짝 기억 시작!", "action": "start", "style": "primary"}]
        if self.status == "running":
            return [{"id": "end", "label": "⏹ 지금 마감", "action": "end", "style": "ghost"}]
        return [{"id": "start", "label": "🔁 다시 하기", "action": "start", "style": "primary"}]
