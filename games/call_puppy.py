"""🐶 강아지 부르기 (Call Puppy) — '일루와~!' 가장 크게 외친 사람에게 강아지가 달려간다!

- 전광판 중앙에 귀여운 🐶 강아지와 참가자별 소리 에너지 바가 보이고,
  MC가 '🎤 측정 시작'을 누르면 9초 동안 소리 크기를 잰다
- 관객 폰: HTTPS에서 Web Audio API RMS/dB로 마이크 소리 크기를 실시간 측정
  (100ms 간격, 원음은 저장·업로드하지 않고 **숫자 레벨 0~100만** 전송)
- 마이크 권한 거부·미지원 기기를 위한 fallback: '📣 손터치로 외치기!' 연타 버튼
- 공정성: 서버에서 레벨 0~100 클램핑 + 1인 초당 전송 횟수 제한(마이크 14회/초, 연타 8회/초)
- 점수 = 평균 레벨 × 0.6 + 최고 레벨(피크) × 0.4 → 가장 큰 소리 점수 순
- 결과: TOP 3 — 1등 +150 (🐶 강아지 선택 우승!) · 2등 +100 · 3등 +70
- 팀전 ON이면 팀별 평균 소리 에너지 + 최고 피크 표시
- MC 컨트롤: 측정 시작 · 지금 마감 · 다시 하기
"""
from __future__ import annotations

import math
from collections import deque

from games.base import GameBase, ms


class CallPuppyGame(GameBase):
    id = "call_puppy"
    name = "강아지 부르기"
    emoji = "🐶"
    description = "'일루와~!' 가장 크게 외친 사람에게 강아지가 달려간다! · 마이크 또는 버튼 연타"
    order = 9
    color = "#38bdf8"

    MEASURE_TIME = 9.0
    RANK_POINTS = [150, 100, 70]
    MAX_SOUNDS_PER_SEC = 14
    MAX_TAPS_PER_SEC = 8
    TAP_LEVEL = 90.0
    AVG_WEIGHT = 0.6
    PEAK_WEIGHT = 0.4

    default_options = {}
    option_defs = []

    def __init__(self, room):
        super().__init__(room)
        self.status = "idle"            # idle | measuring | done | result
        self.round = 0
        self.total_rounds = 1
        self.started_at = None
        self.ends_at = None
        self.finished_at = None
        self.stats: dict[str, dict] = {}     # token -> {sum, count, peak, level, avg, score, taps}
        self._sound_times: dict[str, deque] = {}
        self.results: list[dict] = []
        self.result_by_token: dict[str, dict] = {}
        self.team_stats: list[dict] = []
        self.history: list[dict] = []

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def _blank_stats() -> dict:
        return {"sum": 0.0, "count": 0, "peak": 0.0, "level": 0.0, "avg": 0.0, "score": 0.0, "taps": 0}

    @staticmethod
    def _calc(st: dict):
        if st["count"] <= 0:
            st["avg"] = 0.0
            st["score"] = 0.0
            return
        st["avg"] = round(st["sum"] / st["count"], 1)
        st["score"] = round(st["avg"] * CallPuppyGame.AVG_WEIGHT + st["peak"] * CallPuppyGame.PEAK_WEIGHT, 1)

    def _team_for(self, p):
        if not self.room.team_mode or not p.team_id:
            return None
        t = self.room.find_team(p.team_id)
        return self.room.public_team(t) if t is not None else None

    def _ranked(self) -> list[dict]:
        """소리 점수 내림차순(동점이면 피크, 그 다음 먼저 입장한 순)."""
        rows = []
        for token, st in self.stats.items():
            if st["count"] <= 0:
                continue
            p = self.room.participants.get(token)
            if p is None:
                continue
            rows.append({
                "token": token,
                "nickname": p.nickname,
                "order": p.order,
                "score": st["score"],
                "avg": st["avg"],
                "peak": st["peak"],
                "level": st["level"],
                "samples": st["count"],
                "team": self._team_for(p),
            })
        rows.sort(key=lambda x: (-x["score"], -x["peak"], x["order"]))
        for idx, r in enumerate(rows, 1):
            r["rank"] = idx
        return rows

    def _team_stats_calc(self, ranked: list[dict]) -> list[dict]:
        if not self.room.team_mode or not self.room.teams:
            return []
        by_team: dict[str, list[dict]] = {t["id"]: [] for t in self.room.teams}
        for r in ranked:
            team = r.get("team")
            if team and team["id"] in by_team:
                by_team[team["id"]].append(r)
        out = []
        for idx, t in enumerate(self.room.teams):
            items = by_team.get(t["id"], [])
            avg_score = round(sum(x["score"] for x in items) / len(items), 1) if items else 0.0
            best_peak = round(max((x["peak"] for x in items), default=0.0), 1)
            out.append({
                **self.room.public_team(t),
                "avgScore": avg_score,
                "bestPeak": best_peak,
                "count": len(items),
                "members": len(items),
                "_order": idx,
            })
        out.sort(key=lambda x: (-x["avgScore"], -x["bestPeak"], x["_order"]))
        for x in out:
            x.pop("_order", None)
        return out

    # -------------------------------------------------------------------- MC
    def start(self, now):
        if self.status == "measuring":
            return {"ok": False, "message": "이미 측정 중이에요"}
        pool = [p for p in self.room.participants.values() if p.online and p.sids]
        if not pool:
            return {"ok": False, "message": "접속 중인 참가자가 없어요"}
        self.round += 1
        self.stats = {}
        self._sound_times = {}
        self.results = []
        self.result_by_token = {}
        self.team_stats = []
        self.started_at = now
        self.ends_at = now + self.MEASURE_TIME
        self.finished_at = None
        self.status = "measuring"
        self.touch()
        return {"ok": True, "round": self.round, "duration": self.MEASURE_TIME}

    def tick(self, now) -> bool:
        if self.status == "measuring":
            for sample in self.stats.values():
                if sample["level"] and now - sample["last"] >= .55:
                    sample["level"] = 0
                    self.touch()
        if self.status == "measuring" and self.ends_at and now >= self.ends_at:
            self._finish(now)
            return True
        return False

    def end(self, now):
        if self.status == "measuring":
            self._finish(now)
            return {"ok": True}
        if self.status == "done":
            return {"ok": True}
        return super().end(now)

    def handle_action(self, action, payload, now):
        if action == "finish":
            if self.status == "measuring":
                self._finish(now)
                return {"ok": True, "results": len(self.results)}
            if self.status == "done":
                return {"ok": True}
            return {"ok": False, "message": "지금은 마감할 측정이 없어요"}
        return super().handle_action(action, payload, now)

    def _finish(self, now):
        self.status = "done"
        self.finished_at = now
        self.ends_at = None
        ranked = self._ranked()
        self.results = []
        self.result_by_token = {}
        for idx, x in enumerate(ranked):
            rank = idx + 1
            pts = self.RANK_POINTS[idx] if idx < len(self.RANK_POINTS) else 0
            p = self.room.participants.get(x["token"])
            if p is None:
                continue
            if pts:
                self.room.add_score(p, pts, f"강아지 부르기 {self.round}회 {rank}등", now)
            r = {
                "rank": rank,
                "token": x["token"],
                "nickname": x["nickname"],
                "score": x["score"],
                "avg": x["avg"],
                "peak": x["peak"],
                "points": pts,
                "team": x.get("team"),
            }
            self.results.append(r)
            self.result_by_token[x["token"]] = r
        self.team_stats = self._team_stats_calc(ranked)
        self.history.append({
            "round": self.round,
            "top": [{"nickname": r["nickname"], "score": r["score"], "points": r["points"]} for r in self.results[:3]],
        })
        self.touch()

    # ---------------------------------------------------------------- player
    def handle_input(self, player, data, now):
        if self.status != "measuring":
            msg = "아직 시작 전이에요! MC가 측정을 시작하면 외쳐 주세요" if self.status == "idle" else "지금은 소리 측정 시간이 아니에요"
            return {"ok": False, "error": "not_measuring", "message": msg}
        typ = data.get("type")
        if typ == "sound":
            try:
                lvl = float(data.get("level"))
            except (TypeError, ValueError):
                return {"ok": False, "error": "bad_level", "message": "소리 크기 값이 올바르지 않아요"}
            if math.isnan(lvl) or math.isinf(lvl):
                return {"ok": False, "error": "bad_level", "message": "소리 크기 값이 올바르지 않아요"}
            lvl = max(0.0, min(100.0, lvl))
            limit = self.MAX_SOUNDS_PER_SEC
        elif typ == "tap":
            lvl = self.TAP_LEVEL
            limit = self.MAX_TAPS_PER_SEC
        else:
            return {"ok": False, "error": "unknown_input"}

        times = self._sound_times.setdefault(player.token, deque())
        while times and now - times[0] > 1.0:
            times.popleft()
        if len(times) >= limit:
            return {"ok": False, "error": "too_fast", "message": "너무 빨라요! 조금만 천천히 😅"}
        times.append(now)

        st = self.stats.setdefault(player.token, self._blank_stats())
        st["sum"] += lvl
        st["count"] += 1
        st["peak"] = max(st["peak"], lvl)
        st["last"] = now
        st["level"] = lvl
        if typ == "tap":
            st["taps"] += 1
        self._calc(st)
        self.touch()
        ranked = self._ranked()
        rank_now = next((x["rank"] for x in ranked if x["token"] == player.token), None)
        return {
            "ok": True,
            "level": round(lvl, 1),
            "score": st["score"],
            "avg": st["avg"],
            "peak": st["peak"],
            "rank": rank_now,
        }

    # ---------------------------------------------------------------- states
    def _base_state(self):
        return {
            "status": self.status,
            "round": self.round,
            "duration": self.MEASURE_TIME,
            "startedAt": ms(self.started_at),
            "endsAt": ms(self.ends_at) if self.status == "measuring" else None,
            "rankPoints": self.RANK_POINTS,
            "tapLevel": self.TAP_LEVEL,
            "avgWeight": self.AVG_WEIGHT,
            "peakWeight": self.PEAK_WEIGHT,
            "liveCount": sum(1 for st in self.stats.values() if st["count"] > 0),
        }

    def _live_public(self, limit=None, now=None):
        ranked = self._ranked()
        rows = ranked if limit is None else ranked[:limit]
        return [{
            "slot": x["order"],
            "nickname": x["nickname"],
            "level": round(x["level"], 1) if now is None or now - self.stats[x["token"]]["last"] < .55 else 0,
            "avg": x["avg"],
            "peak": x["peak"],
            "score": x["score"],
            "rank": x["rank"],
            "team": x.get("team"),
        } for x in rows]

    def get_host_state(self, now):
        st = self._base_state()
        online = [p for p in self.room.participants.values() if p.online and p.sids]
        st["onlineCount"] = len(online)
        live = self._live_public(now=now)
        # 전광판은 참가자 입장 순으로 열을 고정해 강아지가 부드럽게 이동하도록 slot(=입장순) 정렬
        if len(live) > 12:
            loudest = max(live, key=lambda x: x["level"])
            live = live[:12]
            if loudest not in live:
                live[-1] = loudest
        live.sort(key=lambda x: x["slot"])
        st["live"] = live
        st["liveTotal"] = len(self.stats)
        st["results"] = [{
            "rank": r["rank"], "nickname": r["nickname"], "score": r["score"],
            "avg": r["avg"], "peak": r["peak"], "points": r["points"], "team": r.get("team"),
        } for r in self.results[:20]]
        st["winners"] = st["results"][:3]
        st["teamStats"] = self.team_stats
        st["history"] = self.history[-5:]
        return st

    def get_player_public(self, now):
        st = self._base_state()
        st["live"] = self._live_public(limit=5)
        st["liveTotal"] = sum(1 for x in self.stats.values() if x["count"] > 0)
        st["winners"] = [{
            "rank": r["rank"], "nickname": r["nickname"], "score": r["score"], "points": r["points"],
        } for r in self.results[:3]]
        st["teamStats"] = self.team_stats
        return st

    def get_player_state(self, player, now):
        s = self.stats.get(player.token)
        ranked = self._ranked() if self.status == "measuring" else []
        rank_now = next((x["rank"] for x in ranked if x["token"] == player.token), None)
        me = {
            "participated": bool(s and s["count"] > 0),
            "level": round(s["level"], 1) if (s and self.status == "measuring") else 0.0,
            "score": s["score"] if s else 0.0,
            "avg": s["avg"] if s else 0.0,
            "peak": s["peak"] if s else 0.0,
            "samples": s["count"] if s else 0,
            "taps": s["taps"] if s else 0,
            "rankNow": rank_now,
            "won": None,
            "points": 0,
            "rank": None,
        }
        if self.status in ("done", "result"):
            r = self.result_by_token.get(player.token)
            if r is not None:
                me.update({
                    "rank": r["rank"],
                    "won": r["rank"] == 1,
                    "points": r["points"],
                    "score": r["score"],
                    "avg": r["avg"],
                    "peak": r["peak"],
                })
            else:
                me["won"] = False
        return me

    def get_controls(self, now):
        if self.status == "idle":
            return [{"id": "start", "label": "🎤 측정 시작", "action": "start", "style": "primary"}]
        if self.status == "measuring":
            return [{"id": "finish", "label": "⏹ 지금 마감", "action": "finish", "style": "primary"}]
        if self.status == "done":
            return [{"id": "start", "label": "🔁 다시 하기", "action": "start", "style": "primary"}]
        return [{"id": "start", "label": "🔁 다시 하기", "action": "start", "style": "primary"}]
