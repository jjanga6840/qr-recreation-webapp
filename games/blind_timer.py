"""⏱️ 눈감고 정확히 10초 (Blind Timer) — 타이머가 사라진 뒤 머릿속으로 10.00초를 세어 '지금!' 한 번 탭!

- MC 시작 → 3·2·1 카운트다운 → 출발!
- 출발 후 3초 동안만 경과 시간이 보이고, 그 뒤에는 전광판·폰 모두 `??.??`로 가려진다
- 참가자는 정확히 10.00초라고 느껴질 때 폰의 `지금! ✋` 버튼을 딱 한 번 탭
- 기록은 서버 기준 시간(started_at ~ 입력 시각)으로만 계산 (클라이언트 시각 무시)
- 제한시간 18초가 지나거나 접속 중인 전원이 제출하면 자동 마감
- 점수: 오차가 가장 작은 1등 150 · 2등 120 · 3등 100,
        그 밖에 오차 1초 이내 60 · 2초 이내 30 · 그 외 참가 10
"""
from __future__ import annotations

from games.base import GameBase, ms


class BlindTimerGame(GameBase):
    id = "blind_timer"
    name = "눈감고 10초"
    emoji = "⏱️"
    description = "타이머가 3초 뒤 사라져요! 정확히 10.00초에 '지금!' 한 번 탭 · 오차가 가장 작은 1~3등"
    order = 6
    color = "#22d3ee"

    COUNTDOWN = 3.0
    TARGET = 10.0
    TARGET_MS = 10000
    SHOW_TIME = 3.0      # 타이머가 보이는 시간
    LIMIT = 18.0         # 제한 시간 (출발 후)
    RANK_POINTS = [150, 120, 100]
    WITHIN_1S = 60
    WITHIN_2S = 30
    PARTICIPATION = 10

    default_options = {}
    option_defs = []

    def __init__(self, room):
        super().__init__(room)
        self.status = "idle"
        self.round = 0
        self.total_rounds = 1
        self.countdown_ends_at = None
        self.started_at = None
        self.ends_at = None
        self.submits: dict[str, int] = {}     # token -> 경과 시간(ms)
        self.submit_order: list[str] = []
        self.results: list[dict] = []
        self.result_by_token: dict[str, dict] = {}
        self.history: list[dict] = []

    # ---------------------------------------------------------------- helpers
    def _online_tokens(self) -> list[str]:
        return [p.token for p in self.room.participants.values() if p.online]

    def _all_submitted(self) -> bool:
        online = self._online_tokens()
        return bool(online) and all(t in self.submits for t in online)

    # ------------------------------------------------------------------ MC
    def start(self, now):
        if self.status in ("countdown", "running"):
            return {"ok": False, "message": "이미 게임이 진행 중이에요"}
        self.round = self.round + 1 if (self.status == "result" and self.round) else 1
        self.countdown_ends_at = now + self.COUNTDOWN
        self.started_at = None
        self.ends_at = None
        self.submits = {}
        self.submit_order = []
        self.results = []
        self.result_by_token = {}
        self.status = "countdown"
        self.touch()
        return {"ok": True, "round": self.round}

    def tick(self, now) -> bool:
        changed = False
        if self.status == "countdown" and self.countdown_ends_at and now >= self.countdown_ends_at:
            self.status = "running"
            self.started_at = now
            self.ends_at = now + self.LIMIT
            self.countdown_ends_at = None
            changed = True
        if self.status == "running":
            if self.ends_at and now >= self.ends_at:
                self._finish(now)
                changed = True
            elif self._all_submitted():
                self._finish(now)
                changed = True
        return changed

    def end(self, now):
        if self.status == "result":
            return {"ok": True}
        if self.status == "countdown":
            self.status = "result"
            self.countdown_ends_at = None
            self.touch()
            return {"ok": True}
        if self.status == "running":
            self._finish(now)
            return {"ok": True}
        return super().end(now)

    # -------------------------------------------------------------- player
    def handle_input(self, player, data, now):
        if self.status != "running":
            return {
                "ok": False,
                "error": "not_running",
                "message": "아직 시작 전이에요! 3·2·1 뒤에 누르세요" if self.status == "countdown" else "지금은 누를 수 없어요",
            }
        if data.get("type") not in (None, "stop"):
            return {"ok": False, "error": "unknown_input"}
        if player.token in self.submits:
            return {"ok": True, "already": True, "submitted": True, "submittedCount": len(self.submits)}
        if self.started_at is None:
            return {"ok": False, "error": "not_running"}

        # 서버 시각만 사용 — 클라이언트가 보낸 시간 값은 무시한다
        elapsed_ms = int(round(max(0.0, now - self.started_at) * 1000))
        self.submits[player.token] = elapsed_ms
        self.submit_order.append(player.token)
        self.touch()
        if self._all_submitted():
            self._finish(now)
        return {"ok": True, "submitted": True, "submittedCount": len(self.submits)}

    # ------------------------------------------------------------ internal
    def _finish(self, now):
        if self.status != "running":
            return
        self.status = "result"
        self.ends_at = None
        order_idx = {t: i for i, t in enumerate(self.submit_order)}
        entries: list[dict] = []
        for token, elapsed_ms in self.submits.items():
            p = self.room.participants.get(token)
            if p is None:
                continue
            entries.append({
                "token": token,
                "nickname": p.nickname,
                "elapsedMs": elapsed_ms,
                "errorMs": abs(elapsed_ms - self.TARGET_MS),
                "_i": order_idx.get(token, 0),
            })
        entries.sort(key=lambda e: (e["errorMs"], e["elapsedMs"], e["_i"]))

        self.results = []
        self.result_by_token = {}
        last_err = None
        last_rank = 0
        for i, e in enumerate(entries, 1):
            rank = last_rank if e["errorMs"] == last_err else i
            last_err, last_rank = e["errorMs"], rank
            if rank <= len(self.RANK_POINTS):
                pts = self.RANK_POINTS[rank - 1]
            elif e["errorMs"] <= 1000:
                pts = self.WITHIN_1S
            elif e["errorMs"] <= 2000:
                pts = self.WITHIN_2S
            else:
                pts = self.PARTICIPATION
            p = self.room.participants[e["token"]]
            self.room.add_score(
                p, pts,
                f"눈감고 10초 {e['elapsedMs'] / 1000:.2f}초 (오차 {e['errorMs'] / 1000:.2f}초)",
                now,
            )
            r = {
                "token": e["token"],
                "nickname": e["nickname"],
                "elapsedMs": e["elapsedMs"],
                "errorMs": e["errorMs"],
                "rank": rank,
                "points": pts,
            }
            self.results.append(r)
            self.result_by_token[e["token"]] = r
        best = None
        if self.results:
            b = self.results[0]
            best = {"nickname": b["nickname"], "elapsedMs": b["elapsedMs"], "errorMs": b["errorMs"]}
        self.history.append({"round": self.round, "submitted": len(self.results), "best": best})
        self.touch()

    # -------------------------------------------------------------- states
    def _base_state(self):
        return {
            "status": self.status,
            "round": self.round,
            "countdown": self.COUNTDOWN,
            "countdownEndsAt": ms(self.countdown_ends_at),
            "startedAt": ms(self.started_at),
            "showTime": self.SHOW_TIME,
            "showUntil": ms(self.started_at + self.SHOW_TIME) if self.started_at else None,
            "endsAt": ms(self.ends_at),
            "limit": self.LIMIT,
            "target": self.TARGET,
            "submittedCount": len(self.submits),
            "onlineCount": len(self._online_tokens()),
            "rankPoints": self.RANK_POINTS,
            "within1s": self.WITHIN_1S,
            "within2s": self.WITHIN_2S,
            "participation": self.PARTICIPATION,
        }

    def _submitted_names(self, limit=20):
        return [self.room.participants[t].nickname for t in self.submit_order if t in self.room.participants][:limit]

    def get_host_state(self, now):
        st = self._base_state()
        st["submittedNames"] = self._submitted_names()
        st["results"] = [
            {k: r[k] for k in ("nickname", "elapsedMs", "errorMs", "rank", "points")}
            for r in self.results[:20]
        ]
        st["history"] = self.history[-5:]
        return st

    def get_player_public(self, now):
        st = self._base_state()
        st["submittedNames"] = self._submitted_names(8)
        st["results"] = [
            {k: r[k] for k in ("nickname", "elapsedMs", "errorMs", "rank", "points")}
            for r in self.results[:5]
        ]
        return st

    def get_player_state(self, player, now):
        submitted = player.token in self.submits
        r = self.result_by_token.get(player.token)
        return {
            "submitted": submitted,
            "result": (
                {"elapsedMs": r["elapsedMs"], "errorMs": r["errorMs"], "rank": r["rank"], "points": r["points"]}
                if r else None
            ),
        }

    def get_controls(self, now):
        if self.status == "idle":
            return [{"id": "start", "label": "▶ 게임 시작 (3·2·1 뒤 타이머 사라짐!)", "action": "start", "style": "primary"}]
        if self.status == "countdown":
            return [{"id": "end", "label": "⏹ 취소", "action": "end", "style": "ghost"}]
        if self.status == "running":
            return [{"id": "end", "label": "⏹ 지금 마감", "action": "end", "style": "ghost"}]
        return [{"id": "start", "label": "🔁 다시 하기", "action": "start", "style": "primary"}]
