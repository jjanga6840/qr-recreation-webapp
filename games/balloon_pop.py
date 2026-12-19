"""🎈 풍선 터뜨리기 (Balloon Pop) — 다 같이 펌프질해서 풍선을 터뜨려라!

- 3·2·1 카운트다운 뒤 관객 모두가 폰의 `펌프! 💨` 버튼을 연타해 풍선을 부풀린다
- 목표 압력은 시작 시 접속 인원에 맞춰 자동 조절: 인당 20회, 최소 30회
- 압력 100%가 되는 순간 팡! 💥 (마지막으로 누른 사람이 '터뜨린 주인공')
- 점수: 펌프 1회 = 1점(즉시 지급) + 기여 TOP 3 보너스(50·30·20)
        + 터뜨린 주인공 특별 보너스(+30)
- 팀전 ON이면 팀별 기여 막대(teamContrib)와 팀 총점(room.add_score)이 자동 반영
- 치팅 방지: 1인 초당 최대 15회 펌프
"""
from __future__ import annotations

from collections import deque

from games.base import GameBase, ms


class BalloonPopGame(GameBase):
    id = "balloon_pop"
    name = "풍선 터뜨리기"
    emoji = "🎈"
    description = "다 같이 펌프질! 압력 100%에서 팡! · 펌프 1회 = 1점 + 기여·터뜨린 보너스"
    order = 5
    color = "#fb7185"

    COUNTDOWN = 3.0
    PER_PERSON = 20          # 인당 필요 펌프 횟수
    MIN_TARGET = 30          # 최소 목표 펌프
    MAX_PUMPS_PER_SEC = 15   # 초당 최대 펌프 횟수 (오토클릭 방지)
    RANK_BONUS = [50, 30, 20]
    POP_BONUS = 30

    default_options = {}
    option_defs = []

    def __init__(self, room):
        super().__init__(room)
        self.status = "idle"
        self.round = 0
        self.total_rounds = 1
        self.countdown_ends_at = None
        self.started_at = None
        self.popped_at = None
        self.target = self.MIN_TARGET
        self.participants_at_start = 0
        self.pumps: dict[str, int] = {}
        self._pump_times: dict[str, deque] = {}
        self.last_popper_token: str | None = None
        self.results: list[dict] = []
        self.result_by_token: dict[str, dict] = {}
        self.history: list[dict] = []

    # ---------------------------------------------------------------- helpers
    def _total_pumps(self) -> int:
        return sum(self.pumps.values())

    def _pressure(self) -> float:
        if self.target <= 0:
            return 0.0
        return round(min(100.0, self._total_pumps() / self.target * 100.0), 1)

    def _live_ranked(self) -> list[dict]:
        """펌프 횟수 내림차순(동점이면 같은 등수, 표시 순서는 먼저 입장한 순)."""
        items = [(t, c) for t, c in self.pumps.items() if c > 0 and t in self.room.participants]
        items.sort(key=lambda kv: (-kv[1], self.room.participants[kv[0]].order))
        out: list[dict] = []
        last_count = None
        last_rank = 0
        for i, (token, count) in enumerate(items, 1):
            rank = last_rank if count == last_count else i
            last_count, last_rank = count, rank
            out.append({
                "token": token,
                "nickname": self.room.participants[token].nickname,
                "pumps": count,
                "rank": rank,
            })
        return out

    def _team_contrib(self) -> list[dict]:
        """팀전 ON일 때 팀별 기여 펌프 합계 (펌프 많은 순)."""
        if not self.room.team_mode:
            return []
        totals: dict[str, int] = {t["id"]: 0 for t in self.room.teams}
        for token, count in self.pumps.items():
            p = self.room.participants.get(token)
            if p is not None and p.team_id in totals:
                totals[p.team_id] += count
        grand = max(1, sum(totals.values()))
        rows: list[dict] = []
        for idx, t in enumerate(self.room.teams):
            rows.append({
                **self.room.public_team(t),
                "pumps": totals[t["id"]],
                "pct": round(totals[t["id"]] / grand * 100.0, 1),
                "_order": idx,
            })
        rows.sort(key=lambda r: (-r["pumps"], r["_order"]))
        for r in rows:
            r.pop("_order", None)
        return rows

    # ------------------------------------------------------------------ MC
    def start(self, now):
        if self.status in ("countdown", "running"):
            return {"ok": False, "message": "이미 게임이 진행 중이에요"}
        self.round = self.round + 1 if (self.status in ("popped", "result") and self.round) else 1
        n = sum(1 for p in self.room.participants.values() if p.online)
        self.participants_at_start = n
        self.target = max(self.MIN_TARGET, n * self.PER_PERSON)
        self.pumps = {}
        self._pump_times = {}
        self.last_popper_token = None
        self.results = []
        self.result_by_token = {}
        self.started_at = None
        self.popped_at = None
        self.status = "countdown"
        self.countdown_ends_at = now + self.COUNTDOWN
        self.touch()
        return {"ok": True, "target": self.target, "round": self.round}

    def tick(self, now) -> bool:
        if self.status == "countdown" and self.countdown_ends_at and now >= self.countdown_ends_at:
            self.status = "running"
            self.started_at = now
            self.countdown_ends_at = None
            self.touch()
            return True
        return False

    def end(self, now):
        if self.status == "result":
            return {"ok": True}
        if self.status in ("countdown", "running", "popped"):
            self.status = "result"
            self.countdown_ends_at = None
            self.touch()
            return {"ok": True}
        return super().end(now)

    # -------------------------------------------------------------- player
    def handle_input(self, player, data, now):
        if self.status != "running":
            msg = "아직 시작 전이에요! 3·2·1 뒤에 펌프질!" if self.status == "countdown" else "지금은 펌프질할 수 없어요"
            return {"ok": False, "error": "not_running", "message": msg}
        if data.get("type") not in (None, "pump"):
            return {"ok": False, "error": "unknown_input"}

        times = self._pump_times.setdefault(player.token, deque())
        while times and now - times[0] > 1.0:
            times.popleft()
        if len(times) >= self.MAX_PUMPS_PER_SEC:
            return {"ok": False, "error": "too_fast", "message": "펌프가 너무 빨라요! 😅"}
        times.append(now)

        count = self.pumps.get(player.token, 0) + 1
        self.pumps[player.token] = count
        self.room.add_score(player, 1, "풍선 펌프", now)

        if self._total_pumps() >= self.target:
            self._pop(now, player)
            return {"ok": True, "pumps": count, "popped": True, "pressure": 100.0}
        self.touch()
        return {"ok": True, "pumps": count, "pressure": self._pressure()}

    # ------------------------------------------------------------ internal
    def _pop(self, now, popper):
        self.status = "popped"
        self.popped_at = now
        self.last_popper_token = popper.token
        ranked = self._live_ranked()
        self.results = []
        self.result_by_token = {}
        for item in ranked:
            p = self.room.participants.get(item["token"])
            if p is None:
                continue
            rank = item["rank"]
            bonus = self.RANK_BONUS[rank - 1] if 1 <= rank <= len(self.RANK_BONUS) else 0
            pop_bonus = self.POP_BONUS if item["token"] == popper.token else 0
            extra = bonus + pop_bonus
            if extra:
                parts = []
                if bonus:
                    parts.append(f"기여 {rank}위 +{bonus}")
                if pop_bonus:
                    parts.append(f"터뜨린 주인공 +{pop_bonus}")
                self.room.add_score(p, extra, "풍선 " + " · ".join(parts), now)
            r = {
                "token": item["token"],
                "nickname": p.nickname,
                "pumps": item["pumps"],
                "rank": rank,
                "bonus": bonus,
                "popBonus": pop_bonus,
                "popper": bool(pop_bonus),
                "points": item["pumps"] + extra,
            }
            self.results.append(r)
            self.result_by_token[item["token"]] = r
        popper_p = self.room.participants.get(popper.token)
        self.history.append({
            "round": self.round,
            "target": self.target,
            "popper": popper_p.nickname if popper_p else "?",
            "top": [{"nickname": r["nickname"], "pumps": r["pumps"]} for r in self.results[:3]],
        })
        self.touch()

    # -------------------------------------------------------------- states
    def _base_state(self):
        return {
            "status": self.status,
            "round": self.round,
            "countdown": self.COUNTDOWN,
            "countdownEndsAt": ms(self.countdown_ends_at),
            "startedAt": ms(self.started_at),
            "poppedAt": ms(self.popped_at),
            "target": self.target,
            "totalPumps": self._total_pumps(),
            "pressure": self._pressure(),
            "participantsAtStart": self.participants_at_start,
            "rankBonus": self.RANK_BONUS,
            "popBonus": self.POP_BONUS,
        }

    def _popper_public(self):
        if self.last_popper_token and self.status in ("popped", "result"):
            p = self.room.participants.get(self.last_popper_token)
            if p is not None:
                return {"nickname": p.nickname, "popBonus": self.POP_BONUS}
        return None

    def get_host_state(self, now):
        st = self._base_state()
        ranked = self._live_ranked()
        st["live"] = [{"nickname": x["nickname"], "pumps": x["pumps"], "rank": x["rank"]} for x in ranked[:12]]
        st["liveTotal"] = len(ranked)
        st["teamContrib"] = self._team_contrib()
        st["popper"] = self._popper_public()
        st["results"] = [
            {k: r[k] for k in ("nickname", "pumps", "rank", "bonus", "popBonus", "popper", "points")}
            for r in self.results[:20]
        ]
        st["history"] = self.history[-5:]
        return st

    def get_player_public(self, now):
        st = self._base_state()
        ranked = self._live_ranked()
        st["live"] = [{"nickname": x["nickname"], "pumps": x["pumps"]} for x in ranked[:5]]
        st["liveTotal"] = len(ranked)
        st["teamContrib"] = self._team_contrib()
        st["popper"] = self._popper_public()
        st["results"] = [
            {k: r[k] for k in ("nickname", "pumps", "rank", "bonus", "popBonus", "popper", "points")}
            for r in self.results[:10]
        ]
        return st

    def get_player_state(self, player, now):
        live_rank = None
        for x in self._live_ranked():
            if x["token"] == player.token:
                live_rank = x["rank"]
                break
        r = self.result_by_token.get(player.token)
        team_pumps = None
        team_name = None
        if self.room.team_mode and player.team_id:
            t = self.room.find_team(player.team_id)
            if t is not None:
                team_name = t["name"]
                team_pumps = sum(
                    c for tok, c in self.pumps.items()
                    if (pp := self.room.participants.get(tok)) is not None and pp.team_id == player.team_id
                )
        return {
            "pumps": self.pumps.get(player.token, 0),
            "liveRank": live_rank,
            "popper": self.status in ("popped", "result") and self.last_popper_token == player.token,
            "teamPumps": team_pumps,
            "teamName": team_name,
            "result": (
                {"pumps": r["pumps"], "rank": r["rank"], "bonus": r["bonus"],
                 "popBonus": r["popBonus"], "popper": r["popper"], "points": r["points"]}
                if r else None
            ),
        }

    def get_controls(self, now):
        if self.status == "idle":
            return [{"id": "start", "label": "▶ 게임 시작 (3·2·1 뒤 펌프질!)", "action": "start", "style": "primary"}]
        if self.status == "countdown":
            return [{"id": "end", "label": "⏹ 취소", "action": "end", "style": "ghost"}]
        if self.status == "running":
            return [{"id": "end", "label": "⏹ 지금 끝내기", "action": "end", "style": "ghost"}]
        if self.status == "popped":
            return [
                {"id": "start", "label": "🔁 한 번 더!", "action": "start", "style": "primary"},
                {"id": "end", "label": "🏆 결과 보기", "action": "end", "style": "ghost"},
            ]
        return [{"id": "start", "label": "🔁 다시 하기", "action": "start", "style": "primary"}]
