"""⚡ 광클 배틀 (Tap Rush) — 제한 시간 동안 버튼을 가장 많이 연타!

- 3·2·1 카운트다운 뒤 15초/30초 동안 연타
- 탭 1회 = 1점, 순위 보너스: 1위 +100, 2위 +70, 3위 +50, 4위 +30, 5위 +20
"""
from __future__ import annotations

from collections import deque

from games.base import GameBase, ms


class TapRushGame(GameBase):
    id = "tap_rush"
    name = "광클 배틀"
    emoji = "⚡"
    description = "15~30초 동안 버튼을 가장 많이 연타! 탭 1회 = 1점 + 순위 보너스"
    order = 1
    color = "#ffd166"

    default_options = {"duration": 15}
    option_defs = [
        {"key": "duration", "label": "게임 시간", "choices": [
            {"value": 15, "label": "15초"},
            {"value": 30, "label": "30초"},
        ]},
    ]

    COUNTDOWN = 3.0
    BONUS = [100, 70, 50, 30, 20]
    MAX_TAPS_PER_SEC = 25  # 비정상적인 오토클릭 방지

    def __init__(self, room):
        super().__init__(room)
        self.status = "idle"
        self.round = 0
        self.total_rounds = 1
        self.countdown_ends_at = None
        self.started_at = None
        self.ends_at = None
        self.taps: dict[str, int] = {}
        self._tap_times: dict[str, deque] = {}
        self.results: list[dict] = []
        self.result_by_token: dict[str, dict] = {}

    # ------------------------------------------------------------------ MC
    def start(self, now):
        if self.status in ("countdown", "running"):
            return {"ok": False, "message": "이미 게임이 진행 중이에요"}
        self.taps = {}
        self._tap_times = {}
        self.results = []
        self.result_by_token = {}
        self.round = 1
        self.status = "countdown"
        self.countdown_ends_at = now + self.COUNTDOWN
        self.started_at = None
        self.ends_at = None
        self.touch()
        return {"ok": True}

    def tick(self, now) -> bool:
        changed = False
        if self.status == "countdown" and self.countdown_ends_at and now >= self.countdown_ends_at:
            self.status = "running"
            self.started_at = now
            self.ends_at = now + float(self.options.get("duration", 15))
            changed = True
        if self.status == "running" and self.ends_at and now >= self.ends_at:
            self._finish(now)
            changed = True
        return changed

    def handle_action(self, action, payload, now):
        if action == "next":
            if self.status == "running":
                self._finish(now)
                return {"ok": True}
            return {"ok": False, "message": "지금은 넘길 단계가 없어요"}
        return super().handle_action(action, payload, now)

    def end(self, now):
        if self.status == "result":
            return {"ok": True}
        if self.status in ("countdown", "running"):
            if self.taps:
                self._finish(now)
            else:
                self.status = "result"
                self.touch()
            return {"ok": True}
        return super().end(now)

    # ------------------------------------------------------------- player
    def handle_input(self, player, data, now):
        if self.status != "running":
            return {"ok": False, "error": "not_running"}
        if data.get("type") not in (None, "tap"):
            return {"ok": False, "error": "unknown_input"}

        times = self._tap_times.setdefault(player.token, deque())
        while times and now - times[0] > 1.0:
            times.popleft()
        if len(times) >= self.MAX_TAPS_PER_SEC:
            return {"ok": False, "error": "too_fast"}
        times.append(now)

        self.taps[player.token] = self.taps.get(player.token, 0) + 1
        self.touch()
        return {"ok": True, "taps": self.taps[player.token]}

    # ------------------------------------------------------------ internal
    def _live_ranked(self):
        # 무대·폰의 실시간 순위에는 탭 0회 참가자까지 전원 포함한다.
        items = [(t, self.taps.get(t, 0)) for t in self.room.participants]
        items.sort(key=lambda kv: (-kv[1], self.room.participants[kv[0]].order))
        out = []
        last_count = None
        last_rank = 0
        for i, (token, count) in enumerate(items, 1):
            rank = last_rank if count == last_count else i
            last_count, last_rank = count, rank
            out.append({
                "token": token,
                "nickname": self.room.participants[token].nickname,
                "taps": count,
                "rank": rank,
            })
        return out

    def _finish(self, now):
        self.status = "result"
        # 점수·보너스·결과는 탭 1회 이상인 참가자만 기존과 동일하게 계산한다.
        ranked = [x for x in self._live_ranked() if x["taps"] > 0]
        self.results = []
        self.result_by_token = {}
        for item in ranked:
            p = self.room.participants.get(item["token"])
            if p is None:
                continue
            rank = item["rank"]
            bonus = self.BONUS[rank - 1] if 1 <= rank <= len(self.BONUS) else 0
            points = item["taps"] + bonus
            self.room.add_score(p, points, f"광클 {item['taps']}탭" + (f" + 보너스 {bonus}" if bonus else ""), now)
            r = {
                "token": item["token"],
                "nickname": p.nickname,
                "taps": item["taps"],
                "rank": rank,
                "bonus": bonus,
                "points": points,
            }
            self.results.append(r)
            self.result_by_token[item["token"]] = r
        self.touch()

    # -------------------------------------------------------------- states
    def get_host_state(self, now):
        ranked = self._live_ranked()
        live = [{"nickname": x["nickname"], "taps": x["taps"], "rank": x["rank"]} for x in ranked]
        return {
            "status": self.status,
            "duration": self.options.get("duration", 15),
            "countdown": self.COUNTDOWN,
            "countdownEndsAt": ms(self.countdown_ends_at),
            "startedAt": ms(self.started_at),
            "endsAt": ms(self.ends_at),
            "totalTaps": sum(self.taps.values()),
            "live": live,
            "liveTotal": len(ranked),
            "tappingCount": sum(1 for x in ranked if x["taps"] > 0),
            "bonusTable": self.BONUS,
            "results": [{k: r[k] for k in ("nickname", "taps", "rank", "bonus", "points")} for r in self.results],
        }

    def get_player_public(self, now):
        ranked = self._live_ranked()
        return {
            "status": self.status,
            "duration": self.options.get("duration", 15),
            "countdown": self.COUNTDOWN,
            "countdownEndsAt": ms(self.countdown_ends_at),
            "startedAt": ms(self.started_at),
            "endsAt": ms(self.ends_at),
            "totalTaps": sum(self.taps.values()),
            "live": [{"nickname": x["nickname"], "taps": x["taps"], "rank": x["rank"]} for x in ranked],
            "liveTotal": len(ranked),
            "bonusTable": self.BONUS,
        }

    def get_player_state(self, player, now):
        # competition rank: 나보다 탭이 많은 참가자 수 + 1 (0탭 참가자도 숫자 등수)
        live_rank = None
        if player.token in self.room.participants:
            my_taps = self.taps.get(player.token, 0)
            live_rank = 1 + sum(
                1 for tok in self.room.participants if self.taps.get(tok, 0) > my_taps
            )
        r = self.result_by_token.get(player.token)
        return {
            "taps": self.taps.get(player.token, 0),
            "liveRank": live_rank,
            "result": (
                {"taps": r["taps"], "rank": r["rank"], "bonus": r["bonus"], "points": r["points"]}
                if r else None
            ),
        }

    def get_controls(self, now):
        if self.status == "idle":
            return [{"id": "start", "label": "▶ 시작하기 (3·2·1 뒤 시작)", "action": "start", "style": "primary"}]
        if self.status == "countdown":
            return [{"id": "end", "label": "⏹ 취소", "action": "end", "style": "ghost"}]
        if self.status == "running":
            return [{"id": "end", "label": "⏹ 지금 끝내기", "action": "end", "style": "ghost"}]
        return [{"id": "start", "label": "🔁 한 번 더!", "action": "start", "style": "primary"}]
