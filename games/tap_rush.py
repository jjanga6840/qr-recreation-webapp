"""🚣 200m 카약 레이스 (id: tap_rush) — 터치 1회 = 1m, 200번째 유효 터치로 완주!

- 3·2·1 카운트다운 뒤 출발. 터치 1회 = 1m 전진, 목표 거리 200m 고정(선택 옵션 없음).
- 200번째 유효 터치로 완주 — 서버가 결승 통과 순서(finish_order)와 기록(ms)을 확정한다.
- 우승 후에도 나머지 선수는 계속 경주하고, 완주한 선수의 순위·기록은 고정된다(추가 터치 무시).
- 순위: ① 완주자는 완주 순서(finish_order) 고정 ② 미완주자는 현재 거리 내림차순,
  동점은 먼저 그 거리에 도달한 시각 → 입장 순.
- 선수마다 고유 색상을 서버가 배정(황금각 분산 HSL) — 순위가 바뀌어도 색은 유지된다.
- 레이스 종료(전원 완주 또는 MC가 끝냄) 시 점수: 이동 거리(유효 터치 수) + 순위 보너스
  (1위 +100, 2위 +70, 3위 +50, 4위 +30, 5위 +20). 0m 참가자는 득점 없음.
"""
from __future__ import annotations

import colorsys
from collections import deque

from games.base import GameBase, ms


def golden_color(index: int) -> str:
    """겹치지 않는 고유 색 — 황금각(137.508°)으로 색상을 고르게 분산한다."""
    hue = ((index * 137.508) + 196.0) % 360.0
    sat = 0.78 + (index % 3) * 0.06
    lig = 0.58 + (index % 2) * 0.05
    r, g, b = colorsys.hls_to_rgb(hue / 360.0, lig, sat)
    return f"#{int(round(r * 255)):02x}{int(round(g * 255)):02x}{int(round(b * 255)):02x}"


class TapRushGame(GameBase):
    id = "tap_rush"
    name = "200m 카약 레이스"
    emoji = "🚣"
    description = "터치 1회 = 1m! 가장 먼저 200m 결승선을 통과하세요 (실시간 1~10위)"
    order = 1
    color = "#38bdf8"

    default_options = {}
    option_defs = []

    GOAL = 200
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
        self.strokes: dict[str, int] = {}
        self._tap_times: dict[str, deque] = {}
        self._progress_at: dict[str, float] = {}
        self._last_side: dict[str, str] = {}
        self._colors: dict[str, str] = {}
        self.finish_order: list[str] = []
        self.finish_ms: dict[str, int] = {}
        self.finished_at: dict[str, float] = {}
        self.results: list[dict] = []
        self.result_by_token: dict[str, dict] = {}
        self._rev = 0
        self._rank_cache: tuple[tuple, list[dict]] | None = None

    # ------------------------------------------------------------------ MC
    def start(self, now):
        if self.status in ("countdown", "running"):
            return {"ok": False, "message": "이미 레이스가 진행 중이에요"}
        self._reset()
        self.round = 1
        self.status = "countdown"
        self.countdown_ends_at = now + self.COUNTDOWN
        self.started_at = None
        self.touch()
        return {"ok": True, "goal": self.GOAL}

    def _reset(self):
        self.strokes = {}
        self._tap_times = {}
        self._progress_at = {}
        self._last_side = {}
        self._colors = {}
        self.finish_order = []
        self.finish_ms = {}
        self.finished_at = {}
        self.results = []
        self.result_by_token = {}
        self._rev += 1
        self._rank_cache = None
        self._sync_colors()

    def tick(self, now) -> bool:
        changed = False
        if self.status == "countdown" and self.countdown_ends_at and now >= self.countdown_ends_at:
            self.status = "running"
            self.started_at = now
            self._rev += 1
            self._rank_cache = None
            changed = True
        if self.status == "running":
            participants = self.room.participants
            if participants and all(tok in self.finish_ms for tok in participants):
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
        if self.status == "running":
            self._finish(now)
            return {"ok": True}
        if self.status == "countdown":
            self.status = "result"
            self.results = []
            self.result_by_token = {}
            self._rev += 1
            self._rank_cache = None
            self.touch()
            return {"ok": True}
        return super().end(now)

    # ------------------------------------------------------------- player
    def handle_input(self, player, data, now):
        if self.status != "running":
            return {"ok": False, "error": "not_running"}
        if data.get("type") not in (None, "tap", "stroke"):
            return {"ok": False, "error": "unknown_input"}

        token = player.token
        # 이미 완주한 선수: 순위·기록 고정, 추가 터치는 무시한다.
        if token in self.finish_ms:
            pos = self.finish_order.index(token) + 1
            return {
                "ok": False, "error": "finished", "ignored": True,
                "distance": self.GOAL, "remaining": 0, "finished": True,
                "finishTime": round(self.finish_ms[token] / 1000.0, 2),
                "finishOrder": pos, "rank": pos,
            }

        times = self._tap_times.setdefault(token, deque())
        while times and now - times[0] > 1.0:
            times.popleft()
        if len(times) >= self.MAX_TAPS_PER_SEC:
            return {
                "ok": False, "error": "too_fast",
                "distance": min(self.GOAL, self.strokes.get(token, 0)),
                "strokeRate": len(times),
            }
        times.append(now)

        self._ensure_color(token)
        n = min(self.GOAL, self.strokes.get(token, 0) + 1)
        self.strokes[token] = n
        self._progress_at[token] = now
        side = "right" if self._last_side.get(token) == "left" else "left"
        self._last_side[token] = side
        self._rev += 1
        self._rank_cache = None

        just_finished = False
        if n >= self.GOAL and token not in self.finish_ms:
            just_finished = True
            self.finish_order.append(token)
            elapsed = now - (self.started_at if self.started_at is not None else now)
            self.finish_ms[token] = max(1, int(round(elapsed * 1000)))
            self.finished_at[token] = now

        self.touch()
        finished = token in self.finish_ms
        return {
            "ok": True,
            "strokes": n,
            "distance": n,
            "remaining": self.GOAL - n,
            "finished": finished,
            "finishTime": round(self.finish_ms[token] / 1000.0, 2) if finished else None,
            "finishMs": self.finish_ms.get(token),
            "finishOrder": (self.finish_order.index(token) + 1) if finished else None,
            "justFinished": just_finished,
            "lastStrokeSide": side,
            "strokeRate": len(times),
            "color": self._colors.get(token, "#38bdf8"),
        }

    # ------------------------------------------------------------ internal
    def _sync_colors(self):
        for p in sorted(self.room.participants.values(), key=lambda x: x.order):
            self._ensure_color(p.token)

    def _ensure_color(self, token):
        c = self._colors.get(token)
        if c is None:
            c = golden_color(len(self._colors))
            self._colors[token] = c
        return c

    def _rate_for(self, token, now):
        times = self._tap_times.get(token)
        if not times:
            return 0
        return sum(1 for tt in times if now - tt <= 1.0)

    def _row(self, token, p, rank, now):
        dist = min(self.GOAL, self.strokes.get(token, 0))
        fms = self.finish_ms.get(token)
        finished = fms is not None
        last_at = self._progress_at.get(token)
        return {
            "token": token,
            "nickname": p.nickname,
            "distance": dist,
            "remaining": self.GOAL - dist,
            "rank": rank,
            "finished": finished,
            "finishTime": round(fms / 1000.0, 2) if fms is not None else None,
            "finishMs": fms,
            "finishOrder": (self.finish_order.index(token) + 1) if finished else None,
            "color": self._colors.get(token, "#38bdf8"),
            "strokes": dist,
            "strokeRate": self._rate_for(token, now),
            "lastStrokeSide": self._last_side.get(token),
            "lastStrokeAt": ms(last_at),
        }

    def _live_ranked(self, now):
        """완주자(완주 순서 고정) → 미완주자(거리↓, 먼저 도달한 시각↑, 입장 순) 전체 순위."""
        key = (tuple(sorted(p.order for p in self.room.participants.values())), self._rev)
        if self._rank_cache is not None and self._rank_cache[0] == key:
            return self._rank_cache[1]
        self._sync_colors()
        rows = []
        seen = set()
        for tok in self.finish_order:
            p = self.room.participants.get(tok)
            if p is None or tok in seen:
                continue
            seen.add(tok)
            rows.append(self._row(tok, p, self.finish_order.index(tok) + 1, now))
        rest = [(tok, p) for tok, p in self.room.participants.items() if tok not in seen]
        rest.sort(key=lambda tp: (
            -self.strokes.get(tp[0], 0),
            self._progress_at.get(tp[0], self.started_at if self.started_at is not None else 0.0),
            tp[1].order,
        ))
        rank = max(len(rows) + 1, len(self.finish_order) + 1)
        for tok, p in rest:
            rows.append(self._row(tok, p, rank, now))
            rank += 1
        self._rank_cache = (key, rows)
        return rows

    @staticmethod
    def _public_row(row):
        return {k: v for k, v in row.items() if k != "token"}

    def _winner(self):
        for tok in self.finish_order:
            p = self.room.participants.get(tok)
            if p is not None:
                return {
                    "nickname": p.nickname,
                    "finishTime": round(self.finish_ms[tok] / 1000.0, 2),
                    "finishMs": self.finish_ms[tok],
                    "color": self._colors.get(tok, "#38bdf8"),
                    "finishOrder": self.finish_order.index(tok) + 1,
                    "strokes": self.GOAL,
                }
        return None

    def _finish(self, now):
        if self.status == "result":
            return
        self.status = "result"
        ranked = self._live_ranked(now)
        self.results = []
        self.result_by_token = {}
        for item in ranked:
            tok = item["token"]
            p = self.room.participants.get(tok)
            if p is None:
                continue
            rank = item["rank"]
            dist = item["distance"]
            bonus = self.BONUS[rank - 1] if (dist > 0 and 1 <= rank <= len(self.BONUS)) else 0
            points = (dist + bonus) if dist > 0 else 0
            if points:
                reason = f"카약 {dist}m" + (f" + 보너스 {bonus}" if bonus else "")
                if item["finished"] and item["finishTime"] is not None:
                    reason += f" (완주 {item['finishTime']:.2f}초)"
                self.room.add_score(p, points, reason, now)
            r = {
                "token": tok,
                "nickname": p.nickname,
                "rank": rank,
                "distance": dist,
                "remaining": self.GOAL - dist,
                "finished": item["finished"],
                "finishTime": item["finishTime"],
                "finishMs": item["finishMs"],
                "finishOrder": item["finishOrder"],
                "color": item["color"],
                "strokes": dist,
                "bonus": bonus,
                "points": points,
            }
            self.results.append(r)
            self.result_by_token[tok] = r
        self._rev += 1
        self._rank_cache = None
        self.touch()

    # -------------------------------------------------------------- states
    def get_host_state(self, now):
        ranked = [self._public_row(r) for r in self._live_ranked(now)]
        winner = self._winner()
        if self.results:
            results = [
                {k: r[k] for k in (
                    "nickname", "rank", "distance", "remaining", "finished", "finishTime",
                    "finishMs", "finishOrder", "color", "strokes", "bonus", "points",
                )}
                for r in self.results
            ]
        else:
            results = [{**row, "bonus": 0, "points": 0} for row in ranked]
        return {
            "status": self.status,
            "round": self.round,
            "countdown": self.COUNTDOWN,
            "countdownEndsAt": ms(self.countdown_ends_at),
            "startedAt": ms(self.started_at),
            "goal": self.GOAL,
            "liveTotal": len(ranked),
            "totalStrokes": sum(self.strokes.values()),
            "finishedCount": sum(1 for x in ranked if x["finished"]),
            "winner": winner,
            "live": ranked,
            "top10": ranked[:10],
            "bonusTable": self.BONUS,
            "results": results,
        }

    def get_player_public(self, now):
        ranked = [self._public_row(r) for r in self._live_ranked(now)]
        return {
            "status": self.status,
            "round": self.round,
            "countdown": self.COUNTDOWN,
            "countdownEndsAt": ms(self.countdown_ends_at),
            "startedAt": ms(self.started_at),
            "goal": self.GOAL,
            "liveTotal": len(ranked),
            "totalStrokes": sum(self.strokes.values()),
            "finishedCount": sum(1 for x in ranked if x["finished"]),
            "winner": self._winner(),
            "live": ranked,
            "bonusTable": self.BONUS,
        }

    def get_player_state(self, player, now):
        tok = player.token
        dist = min(self.GOAL, self.strokes.get(tok, 0))
        finished = tok in self.finish_ms
        rank = None
        for x in self._live_ranked(now):
            if x["token"] == tok:
                rank = x["rank"]
                break
        r = self.result_by_token.get(tok)
        return {
            "distance": dist,
            "remaining": 0 if finished else self.GOAL - dist,
            "rank": rank,
            "finished": finished,
            "finishTime": round(self.finish_ms[tok] / 1000.0, 2) if finished else None,
            "finishMs": self.finish_ms.get(tok),
            "finishOrder": (self.finish_order.index(tok) + 1) if finished else None,
            "color": self._ensure_color(tok),
            "strokes": dist,
            "goal": self.GOAL,
            "lastStrokeSide": self._last_side.get(tok),
            "strokeRate": self._rate_for(tok, now),
            "progressPct": round(dist / self.GOAL * 100, 1),
            "result": (
                {k: r[k] for k in (
                    "rank", "distance", "remaining", "finished", "finishTime",
                    "finishOrder", "bonus", "points",
                )}
                if r else None
            ),
        }

    def get_controls(self, now):
        if self.status == "idle":
            return [{"id": "start", "label": "▶ 레이스 시작 (3·2·1 뒤 출발)", "action": "start", "style": "primary"}]
        if self.status == "countdown":
            return [{"id": "end", "label": "⏹ 취소", "action": "end", "style": "ghost"}]
        if self.status == "running":
            return [{"id": "end", "label": "⏹ 레이스 끝내기", "action": "end", "style": "ghost"}]
        return [{"id": "start", "label": "🔁 한 번 더!", "action": "start", "style": "primary"}]
