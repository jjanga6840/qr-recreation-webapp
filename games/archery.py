"""🏹 양궁 — 꾹 눌러 당긴 뒤 옆으로 밀어 조준하고, 손을 떼어 발사!

- 3세트 × 세트당 2발 (기본 90초 · 세트당 30초)
- 세트마다 바람이 세지고 방향이 바뀐다(2 → 3 → 4 m/s). 바람 1 m/s = 과녁 1칸 밀림.
  → 바람이 오른쪽으로 불면(→) 왼쪽으로 그 칸 수만큼 겨눠 쏘면 정중앙!
- 점수: 과녁 중심에서 벗어난 칸 수만큼 10점에서 깎임 (정중앙 = 10점 · **X10!**)
- 단체전(기본): 팀원 모두가 각자 쏘고 팀 점수 = 팀원 평균 / 대표자: 팀에서 먼저 쏜 1명
"""
from __future__ import annotations

import random

from games.base import GameBase, ms

SETS = 3
ARROWS_PER_SET = 2
DURATION_DEFAULT = 90
WIND_BY_SET = [2, 3, 4]
MAX_AIM = 9
RANK_POINTS = [150, 110, 80, 60, 50, 40, 30, 25, 20, 15, 12, 10, 8, 6, 4, 2]
SHOT_COLORS = [
    "#ff5c8a", "#22d3ee", "#ffd166", "#34d399", "#a78bfa", "#fb923c",
    "#60a5fa", "#f472b6", "#bef264", "#f87171", "#2dd4bf", "#facc15",
    "#e879f9", "#4ade80", "#38bdf8", "#fbbf24",
]


class ArcheryGame(GameBase):
    id = "archery"
    name = "양궁"
    emoji = "🏹"
    description = "꾹 눌러 당기고 옆으로 밀어 조준! 바람 칸만큼 보정해서 3세트 합계로 승부"
    order = 14
    color = "#ffd166"

    default_options = {"duration": 90, "mode": "team"}
    option_defs = [
        {"key": "duration", "label": "경기 시간", "choices": [
            {"value": 60, "label": "60초"}, {"value": 90, "label": "90초"}, {"value": 120, "label": "120초"},
        ]},
        {"key": "mode", "label": "경기 방식", "choices": [
            {"value": "team", "label": "단체전 · 팀원 평균"}, {"value": "rep", "label": "대표자 · 1명"},
        ]},
    ]

    def __init__(self, room):
        super().__init__(room)
        self.status = "idle"          # idle | running | result
        self.phase = "idle"
        self.round = 0                # 현재 세트(1..3)
        self.total_rounds = SETS
        self._rng = random.Random()
        self.winds: list[dict] = []
        self.entities: list[dict] = []      # 팀전이면 팀, 개인전이면 선수
        self.total: dict[str, int] = {}     # token -> 누적 점수
        self.shots: dict[str, list] = {}    # token -> [{set, aim, x, score, x10, ts}]
        self.arrows: list[dict] = []        # 전광판에 꽂힌 화살들
        self.pops: list[dict] = []          # X10! 팝업 이벤트
        self._seq = 0
        self.started_at = None
        self.ends_at = None
        self.set_ends_at = None
        self.results: list[dict] = []

    # ---------------------------------------------------------------- helpers
    def _online(self):
        return sorted(
            [p for p in self.room.participants.values() if p.online and p.sids],
            key=lambda p: p.order,
        )

    @property
    def duration(self) -> float:
        try:
            return float(self.options.get("duration", 90))
        except (TypeError, ValueError):
            return 90.0

    def _rep_mode(self) -> bool:
        return bool(self.room.team_mode) and self.options.get("mode", "team") == "rep"

    def _entity_mode(self) -> str:
        if not self.room.team_mode:
            return "solo"
        return "rep" if self._rep_mode() else "team"

    def _entity_of(self, token: str) -> dict | None:
        return next((e for e in self.entities if token in e["members"]), None)

    def _wind_public(self, set_no: int | None = None) -> dict:
        s = set_no if set_no is not None else self.round
        if not self.winds or s < 1 or s > len(self.winds):
            s = 1
        if not self.winds:
            return {"speed": 0, "dir": 1, "cells": 0, "label": "바람 없음", "correctLabel": "바람 없음", "arrow": "•"}
        w = self.winds[s - 1]
        arrow = "→" if w["dir"] > 0 else "←"
        side = "왼쪽" if w["dir"] > 0 else "오른쪽"
        return {
            "speed": w["speed"], "dir": w["dir"], "cells": w["cells"],
            "label": f"{arrow} {w['speed']} m/s",
            "correctLabel": f"{side}으로 {w['speed']}칸 보정",
            "arrow": arrow,
        }

    def _entity_score(self, e: dict) -> float:
        if e["isTeam"] and not self._rep_mode():
            shooters = [t for t in e["members"] if self.shots.get(t)]
            if not shooters:
                return 0.0
            return sum(self.total.get(t, 0) for t in shooters) / len(shooters)
        if e["isTeam"] and self._rep_mode():
            rep = e.get("rep")
            return float(self.total.get(rep, 0)) if rep else 0.0
        return float(self.total.get(e["members"][0], 0))

    def _live_ordered(self) -> list[dict]:
        return sorted(self.entities, key=lambda e: (-self._entity_score(e), e["order"]))

    def _arrows_left(self, token: str) -> int:
        used = sum(1 for s in self.shots.get(token, []) if s["set"] == self.round)
        return max(0, ARROWS_PER_SET - used)

    def _shots_total(self, e: dict) -> int:
        if e["isTeam"] and not self._rep_mode():
            return sum(len(self.shots.get(t, [])) for t in e["members"])
        if e["isTeam"] and self._rep_mode():
            return len(self.shots.get(e.get("rep") or "", []))
        return len(self.shots.get(e["members"][0], []))

    def _all_shot_set(self) -> bool:
        if not self.entities:
            return False
        any_shot = False
        for e in self.entities:
            if e["isTeam"] and not self._rep_mode():
                toks = e["members"]
            elif e["isTeam"] and self._rep_mode():
                rep = e.get("rep")
                if rep is None:
                    continue
                toks = [rep]
            else:
                toks = e["members"][:1]
            for t in toks:
                if self.shots.get(t):
                    any_shot = True
                if self._arrows_left(t) > 0:
                    return False
        return any_shot

    # -------------------------------------------------------------------- MC
    def start(self, now):
        if self.status == "running":
            return {"ok": False, "message": "이미 양궁이 진행 중이에요"}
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
                    "members": [p.token for p in members], "rep": None, "order": len(entities),
                })
            if not entities:
                return {"ok": False, "message": "팀에 배정된 접속 참가자가 없어요. 폰에서 내 팀을 먼저 골라 주세요!"}
            entities = entities[:6]
        else:
            for i, p in enumerate(online[:16]):
                entities.append({
                    "eid": f"p_{p.token[:8]}", "name": p.nickname,
                    "color": SHOT_COLORS[i % len(SHOT_COLORS)], "team": None, "isTeam": False,
                    "members": [p.token], "rep": p.token, "order": i,
                })
        winds = []
        for i in range(SETS):
            speed = WIND_BY_SET[min(i, len(WIND_BY_SET) - 1)]
            direction = self._rng.choice([-1, 1])
            winds.append({"speed": speed, "dir": direction, "cells": direction * speed})
        self.round = 1
        self.winds = winds
        self.entities = entities
        self.total = {t: 0 for e in entities for t in e["members"]}
        self.shots = {}
        self.arrows = []
        self.pops = []
        self.results = []
        self._seq = 0
        self.started_at = now
        self.ends_at = now + self.duration
        self.set_ends_at = now + self.duration / SETS
        self.status = "running"
        self.phase = "set1"
        self.touch()
        return {"ok": True, "round": 1, "entities": len(entities), "mode": self._entity_mode(), "duration": self.duration}

    def tick(self, now) -> bool:
        if self.status != "running":
            return False
        if self.ends_at and now >= self.ends_at:
            self._finish(now)
            return True
        if self.set_ends_at and now >= self.set_ends_at:
            self._advance_set(now)
            return True
        if self._all_shot_set():
            self._advance_set(now)
            return True
        return False

    def _advance_set(self, now: float):
        if self.status != "running":
            return
        if self.round >= SETS:
            self._finish(now)
            return
        self.round += 1
        self.phase = f"set{self.round}"
        remaining_sets = SETS - self.round + 1
        self.set_ends_at = min(self.ends_at or now, now + (self.ends_at - now) / remaining_sets)
        self.touch()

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
            sc = self._entity_score(e)
            pts = int(round(sc)) + (RANK_POINTS[idx] if idx < len(RANK_POINTS) else 0)
            breakdown = []
            for s in range(1, SETS + 1):
                if e["isTeam"] and not self._rep_mode():
                    vals = [sum(x["score"] for x in self.shots.get(t, []) if x["set"] == s) for t in e["members"]]
                    vals = [v for v, t in zip(vals, e["members"]) if self.shots.get(t)]
                    breakdown.append(int(round(sum(vals) / len(vals))) if vals else 0)
                else:
                    tok = e.get("rep") if e["isTeam"] else e["members"][0]
                    breakdown.append(sum(x["score"] for x in self.shots.get(tok or "", []) if x["set"] == s))
            if pts:
                if e["isTeam"] and not self._rep_mode():
                    recipients = [t for t in e["members"] if self.shots.get(t)]
                elif e["isTeam"] and self._rep_mode():
                    recipients = [e["rep"]] if e.get("rep") else []
                else:
                    recipients = e["members"][:1]
                reason = f"양궁 {idx + 1}등" + (f" ({e['name']})" if e["isTeam"] else "")
                for tok in recipients:
                    p = self.room.participants.get(tok)
                    if p is not None:
                        self.room.add_score(p, pts, reason, now)
            rep = self.room.participants.get(e.get("rep") or "")
            self.results.append({
                "rank": idx + 1, "eid": e["eid"], "name": e["name"], "color": e["color"],
                "isTeam": e["isTeam"], "team": e["team"], "score": round(sc, 1),
                "breakdown": breakdown, "points": pts, "memberCount": len(e["members"]),
                "repName": rep.nickname if (e["isTeam"] and rep) else None,
                "shots": self._shots_total(e),
            })
        self.status = "result"
        self.phase = "result"
        self.touch()

    # ---------------------------------------------------------------- player
    def handle_input(self, player, data, now):
        typ = data.get("type")
        if typ != "shoot":
            return {"ok": False, "error": "unknown_input"}
        if self.status != "running":
            return {"ok": False, "error": "not_running", "message": "지금은 쏠 수 없어요"}
        e = self._entity_of(player.token)
        if e is None:
            return {"ok": False, "error": "not_in_race", "message": "이번 양궁에 출전하지 않았어요"}
        if self._rep_mode() and e.get("rep") is None:
            e["rep"] = player.token
        if self._rep_mode() and e.get("rep") != player.token:
            rep = self.room.participants.get(e.get("rep") or "")
            return {"ok": False, "error": "not_rep", "message": f"이미 {(rep.nickname if rep else '팀원')}님이 대표로 쏘고 있어요!"}
        try:
            pull = float(data.get("pull", 1.0))
            aim = float(data.get("aim", 0))
        except (TypeError, ValueError):
            return {"ok": False, "error": "bad_input"}
        if pull < 0.25:
            return {"ok": False, "error": "too_weak", "message": "화면을 더 꾹 눌러 활시위를 당겨 주세요!"}
        if self._arrows_left(player.token) <= 0:
            return {"ok": False, "error": "no_arrows", "message": "이번 세트 화살을 다 쐈어요! 다음 세트를 기다려요"}
        aim_cells = max(-MAX_AIM, min(MAX_AIM, int(round(aim))))
        wind = self._wind_public()
        final_x = aim_cells + wind["cells"]
        score = max(0, 10 - abs(final_x))
        x10 = score == 10 and final_x == 0
        self._seq += 1
        shot = {"set": self.round, "aim": aim_cells, "x": final_x, "score": score, "x10": x10, "ts": ms(now)}
        self.shots.setdefault(player.token, []).append(shot)
        self.total[player.token] = self.total.get(player.token, 0) + score
        color = e["color"]
        arrow = {
            "id": self._seq, "name": player.nickname, "teamName": e["name"] if e["isTeam"] else None,
            "color": color, "x": final_x, "aim": aim_cells, "score": score, "x10": x10, "set": self.round,
            "ts": ms(now),
        }
        self.arrows.append(arrow)
        if len(self.arrows) > 160:
            self.arrows = self.arrows[-160:]
        if score >= 10 or x10:
            self.pops.append({"id": self._seq, "name": e["name"] if e["isTeam"] else player.nickname,
                              "color": color, "x10": x10, "score": score, "ts": ms(now)})
            if len(self.pops) > 30:
                self.pops = self.pops[-30:]
        self.touch()
        return {
            "ok": True, "score": score, "x": final_x, "aim": aim_cells, "x10": x10,
            "wind": wind["cells"], "setTotal": self._set_score(player.token),
            "total": self.total[player.token], "arrowsLeft": self._arrows_left(player.token),
            "set": self.round,
        }

    def _set_score(self, token: str) -> int:
        return sum(s["score"] for s in self.shots.get(token, []) if s["set"] == self.round)

    # ---------------------------------------------------------------- states
    def _entity_public(self, e: dict, rank: int) -> dict:
        rep = self.room.participants.get(e.get("rep") or "")
        return {
            "eid": e["eid"], "name": e["name"], "color": e["color"], "team": e["team"],
            "isTeam": e["isTeam"], "score": round(self._entity_score(e), 1), "rank": rank,
            "shots": self._shots_total(e), "memberCount": len(e["members"]),
            "repName": rep.nickname if (e["isTeam"] and rep) else None,
        }

    def _base_state(self):
        return {
            "status": self.status, "phase": self.phase, "round": self.round, "totalRounds": SETS,
            "sets": SETS, "arrowsPerSet": ARROWS_PER_SET, "duration": self.duration,
            "mode": self._entity_mode(), "rep": self._rep_mode(),
            "startedAt": ms(self.started_at),
            "endsAt": ms(self.ends_at) if self.status == "running" else None,
            "setEndsAt": ms(self.set_ends_at) if self.status == "running" else None,
            "wind": self._wind_public() if self.winds else None,
            "liveTotal": len(self.entities),
        }

    def get_host_state(self, now):
        st = self._base_state()
        if self.status == "idle":
            st["live"] = []
            st["arrows"] = []
            st["pops"] = []
            st["results"] = []
            st["message"] = "접속 중인 참가자가 없어요." if not self._online() else None
            return st
        ordered = self._live_ordered()
        st["live"] = [self._entity_public(e, i + 1) for i, e in enumerate(ordered[:10])]
        st["arrows"] = [{"id": a["id"], "color": a["color"], "x": a["x"], "score": a["score"],
                         "x10": a["x10"], "set": a["set"], "ts": a["ts"], "name": a["name"]} for a in self.arrows[-80:]]
        st["pops"] = [p for p in self.pops if now * 1000 - (p["ts"] or 0) < 3200][-5:]
        st["results"] = self.results
        return st

    def get_player_public(self, now):
        st = self._base_state()
        ordered = self._live_ordered()
        st["live"] = [{"rank": i + 1, "name": e["name"], "color": e["color"],
                       "score": round(self._entity_score(e), 1)} for i, e in enumerate(ordered[:10])]
        return st

    def get_player_state(self, player, now):
        e = self._entity_of(player.token)
        me = {
            "inRace": e is not None, "score": 0, "setScore": 0, "arrowsLeft": ARROWS_PER_SET,
            "rank": None, "isRep": True, "repName": None, "canShoot": False,
            "shots": [], "result": None,
        }
        if e is None:
            return me
        rep = self.room.participants.get(e.get("rep") or "")
        is_rep = (not self._rep_mode()) or e.get("rep") in (None, player.token)
        rank = next((i + 1 for i, x in enumerate(self._live_ordered()) if x["eid"] == e["eid"]), None)
        me.update({
            "score": self.total.get(player.token, 0), "setScore": self._set_score(player.token),
            "arrowsLeft": self._arrows_left(player.token),
            "rank": rank if self.status == "running" else (next((r["rank"] for r in self.results if r["eid"] == e["eid"]), rank) if self.status == "result" else None),
            "isRep": is_rep, "repName": rep.nickname if rep else None,
            "canShoot": self.status == "running" and self._arrows_left(player.token) > 0 and is_rep,
            "shots": self.shots.get(player.token, [])[-12:],
        })
        if self.status == "result":
            row = next((r for r in self.results if r["eid"] == e["eid"]), None)
            if row:
                me["result"] = {"rank": row["rank"], "points": row["points"], "score": row["score"],
                                "breakdown": row["breakdown"]}
        return me

    def get_controls(self, now):
        if self.status == "idle":
            return [{"id": "start", "label": "🏹 양궁 시작!", "action": "start", "style": "primary"}]
        if self.status == "running":
            return [{"id": "end", "label": "⏹ 지금 마감", "action": "end", "style": "ghost"}]
        return [{"id": "start", "label": "🔁 다시 하기", "action": "start", "style": "primary"}]
