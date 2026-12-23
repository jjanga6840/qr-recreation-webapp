"""🏃 100m 달리기 — 왼발(L)·오른발(R) 번갈아 톡톡! 같은 발 두 번은 제자리.

- 팀전 ON + 단체전(기본): 팀원 모두가 각자 뛰고 팀 기록 = 팀원 평균 거리
- 팀전 ON + 대표자: 팀에서 가장 먼저 터치한 1명이 대표 선수로 뛴다
- 개인전: 입장한 참가자(최대 16명)가 각자 레인에서 뛴다
- 유효 터치 1회 ≈ 0.357m (1초에 8번 번갈아 치면 약 35초, 4번이면 약 70초에 100m)
- 기본 75초 · 먼저 100m 결승선을 통과한 순서로 골인 순위(1~16위) · 시간이 끝나면 남은 거리순 마감
"""
from __future__ import annotations

from collections import deque

from games.base import GameBase, ms

TRACK_DIST = 100.0
STEP = TRACK_DIST / 280.0          # 유효 터치 1회 = 0.357m
COUNTDOWN = 3.0
MAX_TAPS_PER_SEC = 12
MAX_RUNNERS = 16
RANK_POINTS = [150, 110, 80, 60, 50, 40, 30, 25, 20, 15, 12, 10, 8, 6, 4, 2]
RUNNER_COLORS = [
    "#ff5c8a", "#22d3ee", "#ffd166", "#34d399", "#a78bfa", "#fb923c",
    "#60a5fa", "#f472b6", "#bef264", "#f87171", "#2dd4bf", "#facc15",
    "#e879f9", "#4ade80", "#38bdf8", "#fbbf24",
]


class Sprint100mGame(GameBase):
    id = "sprint_100m"
    name = "100m 달리기"
    emoji = "🏃"
    description = "왼발·오른발 번갈아 톡톡! 같은 발 두 번은 제자리 — 먼저 100m 결승선을 통과하세요"
    order = 13
    color = "#ff5c8a"

    default_options = {"duration": 75, "mode": "team"}
    option_defs = [
        {"key": "duration", "label": "경기 시간", "choices": [
            {"value": 60, "label": "60초"}, {"value": 75, "label": "75초"}, {"value": 90, "label": "90초"},
        ]},
        {"key": "mode", "label": "경기 방식", "choices": [
            {"value": "team", "label": "단체전 · 팀원 평균"}, {"value": "rep", "label": "대표자 · 1명"},
        ]},
    ]

    def __init__(self, room):
        super().__init__(room)
        self.status = "idle"          # idle | countdown | running | result
        self.phase = "idle"
        self.round = 0
        self.total_rounds = 1
        self.runners: list[dict] = []
        self.dist: dict[str, float] = {}
        self.last_foot: dict[str, str] = {}
        self.taps: dict[str, int] = {}
        self._tap_times: dict[str, deque] = {}
        self.finish_order: list[str] = []
        self.results: list[dict] = []
        self.started_at = None
        self.countdown_ends_at = None
        self.ends_at = None

    # ---------------------------------------------------------------- helpers
    def _online(self):
        return sorted(
            [p for p in self.room.participants.values() if p.online and p.sids],
            key=lambda p: p.order,
        )

    @property
    def duration(self) -> float:
        try:
            return float(self.options.get("duration", 75))
        except (TypeError, ValueError):
            return 75.0

    def _rep_mode(self) -> bool:
        return bool(self.room.team_mode) and self.options.get("mode", "team") == "rep"

    def _runner_mode(self) -> str:
        if not self.room.team_mode:
            return "solo"
        return "rep" if self._rep_mode() else "team"

    def _runner_of(self, token: str) -> dict | None:
        return next((r for r in self.runners if token in r["members"]), None)

    def _runner_dist(self, r: dict) -> float:
        if r["isTeam"] and not self._rep_mode():
            toks = r["members"]
            return sum(self.dist.get(t, 0.0) for t in toks) / max(1, len(toks))
        if r["isTeam"] and self._rep_mode():
            rep = r.get("rep")
            return self.dist.get(rep, 0.0) if rep else 0.0
        return self.dist.get(r["members"][0], 0.0)

    def _live_ordered(self) -> list[dict]:
        done = sorted([r for r in self.runners if r["finished"]], key=lambda r: (r["finish_rank"] or 999, r["order"]))
        rest = sorted([r for r in self.runners if not r["finished"]], key=lambda r: (-self._runner_dist(r), r["order"]))
        return done + rest

    def _live_rank(self, runner: dict) -> int:
        for i, r in enumerate(self._live_ordered(), 1):
            if r["rid"] == runner["rid"]:
                return i
        return 0

    def _refresh(self, now: float):
        for r in self.runners:
            if r["finished"]:
                continue
            d = self._runner_dist(r)
            if d >= TRACK_DIST - 1e-9:
                r["finished"] = True
                r["finished_at"] = now
                r["finish_rank"] = len(self.finish_order) + 1
                self.finish_order.append(r["rid"])

    # -------------------------------------------------------------------- MC
    def start(self, now):
        if self.status in ("countdown", "running"):
            return {"ok": False, "message": "이미 달리고 있어요"}
        online = self._online()
        if not online:
            return {"ok": False, "message": "접속 중인 참가자가 없어요"}
        runners: list[dict] = []
        if self.room.team_mode:
            for t in self.room.teams:
                members = [p for p in online if p.team_id == t["id"]]
                if not members:
                    continue
                runners.append({
                    "rid": f"t_{t['id']}", "name": t["name"], "color": t["color"],
                    "team": self.room.public_team(t), "isTeam": True,
                    "members": [p.token for p in members], "rep": None,
                    "dist": 0.0, "finished": False, "finished_at": None, "finish_rank": None,
                    "rank": None, "points": 0, "order": len(runners),
                })
            if not runners:
                return {"ok": False, "message": "팀에 배정된 접속 참가자가 없어요. 폰에서 내 팀을 먼저 골라 주세요!"}
            runners = runners[:6]
        else:
            for i, p in enumerate(online[:MAX_RUNNERS]):
                runners.append({
                    "rid": f"p_{p.token[:8]}", "name": p.nickname,
                    "color": RUNNER_COLORS[i % len(RUNNER_COLORS)], "team": None, "isTeam": False,
                    "members": [p.token], "rep": p.token,
                    "dist": 0.0, "finished": False, "finished_at": None, "finish_rank": None,
                    "rank": None, "points": 0, "order": i,
                })

        self.round += 1
        self.runners = runners
        self.dist = {t: 0.0 for r in runners for t in r["members"]}
        self.last_foot = {}
        self.taps = {t: 0 for r in runners for t in r["members"]}
        self._tap_times = {}
        self.finish_order = []
        self.results = []
        self.started_at = None
        self.countdown_ends_at = now + COUNTDOWN
        self.ends_at = None
        self.status = "countdown"
        self.phase = "countdown"
        self.touch()
        return {"ok": True, "round": self.round, "runners": len(runners), "mode": self._runner_mode(), "duration": self.duration}

    def tick(self, now) -> bool:
        changed = False
        if self.status == "countdown" and self.countdown_ends_at and now >= self.countdown_ends_at:
            self.status = "running"
            self.phase = "running"
            self.started_at = self.countdown_ends_at
            self.ends_at = self.started_at + self.duration
            changed = True
            self.touch()
        if self.status == "running":
            if self.ends_at and now >= self.ends_at:
                self._finish(now)
                return True
            if self.runners and all(r["finished"] for r in self.runners):
                self._finish(now)
                return True
        return changed

    def end(self, now):
        if self.status in ("countdown", "running"):
            self._finish(now)
            return {"ok": True}
        return super().end(now)

    def _finish(self, now: float):
        if self.status == "result":
            return
        ordered = self._live_ordered()
        self.results = []
        for idx, r in enumerate(ordered):
            r["rank"] = idx + 1
            r["dist"] = round(self._runner_dist(r), 1)
            pts = RANK_POINTS[idx] if idx < len(RANK_POINTS) else 0
            r["points"] = pts
            if pts:
                if r["isTeam"] and not self._rep_mode():
                    recipients = [t for t in r["members"] if self.taps.get(t, 0) > 0]
                elif r["isTeam"] and self._rep_mode():
                    recipients = [r["rep"]] if r.get("rep") else []
                else:
                    recipients = r["members"][:1]
                reason = f"100m 달리기 {idx + 1}등" + (f" ({r['name']})" if r["isTeam"] else "")
                for tok in recipients:
                    p = self.room.participants.get(tok)
                    if p is not None:
                        self.room.add_score(p, pts, reason, now)
            ft = round(r["finished_at"] - self.started_at, 2) if (r["finished"] and r["finished_at"] and self.started_at) else None
            self.results.append({
                "rank": idx + 1, "rid": r["rid"], "name": r["name"], "color": r["color"],
                "isTeam": r["isTeam"], "team": r["team"], "dist": r["dist"],
                "finished": r["finished"], "finishRank": r["finish_rank"], "finishTime": ft,
                "points": pts, "memberCount": len(r["members"]),
                "repName": (self.room.participants[r["rep"]].nickname
                            if (r.get("rep") and r["rep"] in self.room.participants) else None),
            })
        self.status = "result"
        self.phase = "result"
        self.touch()

    # ---------------------------------------------------------------- player
    def handle_input(self, player, data, now):
        typ = data.get("type")
        if typ != "tap":
            return {"ok": False, "error": "unknown_input"}
        if self.status == "countdown":
            return {"ok": False, "error": "not_running", "message": "곧 출발! 잠시만요"}
        if self.status != "running":
            return {"ok": False, "error": "not_running", "message": "지금은 달릴 수 없어요"}
        foot = str(data.get("foot") or "").upper()
        if foot not in ("L", "R"):
            return {"ok": False, "error": "bad_foot"}
        runner = self._runner_of(player.token)
        if runner is None:
            return {"ok": False, "error": "not_in_race", "message": "이번 레이스에 출전하지 않았어요"}
        if self._rep_mode() and runner.get("rep") is None:
            runner["rep"] = player.token
        if self._rep_mode() and runner.get("rep") != player.token:
            rep = self.room.participants.get(runner.get("rep") or "")
            return {"ok": False, "error": "not_rep",
                    "message": f"이미 {(rep.nickname if rep else '팀원')}님이 대표로 뛰고 있어요!"}
        if runner["finished"]:
            return {"ok": False, "error": "finished", "message": "이미 골인했어요!", "dist": round(self._runner_dist(runner), 1)}
        times = self._tap_times.setdefault(player.token, deque())
        while times and now - times[0] > 1.0:
            times.popleft()
        if len(times) >= MAX_TAPS_PER_SEC:
            return {"ok": False, "error": "too_fast", "message": "너무 빨라요! 잠깐 숨 고르기 😅"}
        times.append(now)
        last = self.last_foot.get(player.token)
        if last == foot:
            return {"ok": False, "error": "same_foot", "jog": True, "foot": foot,
                    "dist": round(self._runner_dist(runner), 1)}
        self.last_foot[player.token] = foot
        cur = self.dist.get(player.token, 0.0)
        if cur < TRACK_DIST:
            self.dist[player.token] = min(TRACK_DIST, cur + STEP)
            self.taps[player.token] = self.taps.get(player.token, 0) + 1
        self._refresh(now)
        d = self._runner_dist(runner)
        self.touch()
        finished = runner["finished"]
        return {
            "ok": True, "foot": foot, "dist": round(d, 1), "remaining": round(max(0.0, TRACK_DIST - d), 1),
            "finished": finished, "rank": self._live_rank(runner),
            "finishRank": runner["finish_rank"],
            "finishTime": round(runner["finished_at"] - self.started_at, 2) if (finished and runner["finished_at"] and self.started_at) else None,
        }

    # ---------------------------------------------------------------- states
    def _runner_public(self, r: dict, live_rank: int) -> dict:
        d = self._runner_dist(r)
        rep = self.room.participants.get(r.get("rep") or "")
        return {
            "rid": r["rid"], "name": r["name"], "color": r["color"], "team": r["team"],
            "isTeam": r["isTeam"], "dist": round(d, 1), "pct": round(min(100.0, d / TRACK_DIST * 100.0), 1),
            "finished": r["finished"], "finishRank": r["finish_rank"],
            "finishTime": round(r["finished_at"] - self.started_at, 2) if (r["finished"] and r["finished_at"] and self.started_at) else None,
            "rank": live_rank, "points": r["points"], "memberCount": len(r["members"]),
            "repName": rep.nickname if rep else None,
        }

    def _finishers(self) -> list[dict]:
        out = []
        ordered = sorted([r for r in self.runners if r["finished"]], key=lambda r: r["finish_rank"] or 999)
        for r in ordered:
            out.append({
                "rank": r["finish_rank"], "name": r["name"], "color": r["color"], "isTeam": r["isTeam"],
                "time": round(r["finished_at"] - self.started_at, 2) if (r["finished_at"] and self.started_at) else None,
            })
        return out

    def _base_state(self):
        return {
            "status": self.status, "phase": self.phase, "round": 1, "totalRounds": 1,
            "mode": self._runner_mode(), "rep": self._rep_mode(), "track": TRACK_DIST,
            "duration": self.duration, "stepMs": 40,
            "countdownEndsAt": ms(self.countdown_ends_at) if self.status == "countdown" else None,
            "startedAt": ms(self.started_at), "endsAt": ms(self.ends_at) if self.status == "running" else None,
            "liveTotal": len(self.runners),
        }

    def get_host_state(self, now):
        st = self._base_state()
        if self.status == "idle":
            st["runners"] = []
            st["finishers"] = []
            st["results"] = []
            st["message"] = "접속 중인 참가자가 없어요." if not self._online() else None
            return st
        ordered = self._live_ordered()
        st["runners"] = [self._runner_public(r, i + 1) for i, r in enumerate(ordered)]
        st["finishers"] = self._finishers()
        st["finishedCount"] = sum(1 for r in self.runners if r["finished"])
        st["results"] = self.results
        return st

    def get_player_public(self, now):
        st = self._base_state()
        st["top"] = [
            {"rank": i + 1, "name": r["name"], "color": r["color"], "dist": round(self._runner_dist(r), 1), "finished": r["finished"]}
            for i, r in enumerate(self._live_ordered()[:5])
        ]
        st["finishers"] = self._finishers()[:5] if self.status != "idle" else []
        return st

    def get_player_state(self, player, now):
        runner = self._runner_of(player.token)
        me = {
            "inRace": runner is not None,
            "dist": 0.0, "remaining": TRACK_DIST, "rank": None, "finished": False,
            "finishTime": None, "lastFoot": self.last_foot.get(player.token),
            "taps": self.taps.get(player.token, 0), "isRep": True, "repName": None,
            "canTap": False, "result": None,
        }
        if runner is None:
            return me
        d = self._runner_dist(runner)
        rep = self.room.participants.get(runner.get("rep") or "")
        is_rep = (not self._rep_mode()) or runner.get("rep") in (None, player.token)
        me.update({
            "dist": round(d, 1), "remaining": round(max(0.0, TRACK_DIST - d), 1),
            "rank": self._live_rank(runner) if self.status in ("countdown", "running") else (runner["rank"] or None),
            "finished": runner["finished"],
            "finishTime": round(runner["finished_at"] - self.started_at, 2) if (runner["finished"] and runner["finished_at"] and self.started_at) else None,
            "isRep": is_rep, "repName": rep.nickname if rep else None,
            "canTap": self.status == "running" and not runner["finished"] and is_rep,
        })
        if self.status == "result":
            row = next((x for x in self.results if x["rid"] == runner["rid"]), None)
            if row:
                me["result"] = {"rank": row["rank"], "points": row["points"], "dist": row["dist"],
                                "finished": row["finished"], "finishTime": row["finishTime"]}
        return me

    def get_controls(self, now):
        if self.status == "idle":
            return [{"id": "start", "label": "🏃 출발!", "action": "start", "style": "primary"}]
        if self.status in ("countdown", "running"):
            return [{"id": "end", "label": "🏁 지금 마감", "action": "end", "style": "ghost"}]
        return [{"id": "start", "label": "🔁 다시 하기", "action": "start", "style": "primary"}]
