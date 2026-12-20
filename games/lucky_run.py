"""🏃 경품 달리기 추첨 (Lucky Run) — 출발! 먼저 골인하는 1~3등 당첨!

- 입장한 참가자 전원이 트랙에 러너(트랙 번호 + 색상 + 닉네임, 팀전 ON이면 팀 배지)로 정렬
- MC가 '🏁 출발!'을 누르면 약 10~14초 동안 엎치락뒤치락 추월 · 가속 부스터(💨) · 삐끗(💫) 연출
- 공정한 서버 RNG 시뮬레이션: 서버가 각 러너의 구간별 진행률(0~1000)·부스터·삐끗·결승선 도착 시각을
  미리 결정해 브로드캐스트 → 치팅 불가 + 모든 관객 폰/전광판이 같은 순위를 동기화
- 골인 순서대로 1등(+100) · 2등(+70) · 3등(+50) 당첨자 포디움 + 색종이
- MC 옵션: 당첨 인원 1/2/3명 (기본 3명) · 이미 뽑힌 사람 제외 ON/OFF (기본 ON)
- '🧹 당첨자 목록 초기화'로 2차·3차 경품 추첨을 처음부터 다시 시작
- 관객 폰: 내 트랙 번호·색상·현재 등수 표시, '📣 응원하기!' (순위에 영향 없는 재미 연출만)
"""
from __future__ import annotations

import math
import random
from collections import deque

from games.base import GameBase, ms

RUNNER_COLORS = [
    "#ff5c8a", "#22d3ee", "#ffd166", "#34d399", "#a78bfa", "#fb923c",
    "#60a5fa", "#f472b6", "#bef264", "#f87171", "#2dd4bf", "#facc15",
]
SAMPLE_STEP = 0.2          # 트랙 샘플 간격(초) — 전광판이 보간해서 부드럽게 달린다


class LuckyRunGame(GameBase):
    id = "lucky_run"
    name = "경품 달리기 추첨"
    emoji = "🏃"
    description = "출발! 엎치락뒤치락 달리기 경주 — 먼저 골인한 1~3등 당첨!"
    order = 8
    color = "#fb7185"

    RANK_POINTS = [100, 70, 50]
    CHEERS_PER_SEC = 5

    default_options = {"winners": 3, "excludeWinners": True}
    option_defs = [
        {"key": "winners", "label": "당첨 인원", "choices": [
            {"value": 1, "label": "1명"},
            {"value": 2, "label": "2명"},
            {"value": 3, "label": "3명"},
        ]},
        {"key": "excludeWinners", "label": "이미 뽑힌 사람 제외", "choices": [
            {"value": True, "label": "제외 ON"},
            {"value": False, "label": "제외 OFF"},
        ]},
    ]

    def __init__(self, room):
        super().__init__(room)
        self.status = "idle"            # idle | running | done | result
        self.round = 0
        self.total_rounds = 1
        self._rng = random.Random()
        self.started_at = None
        self.ends_at = None
        self.finished_at = None
        self.race_duration = 0.0
        self.runners: list[dict] = []   # [{lane, token, nickname, color, team, samples, boosts, stumbles, finish_at, finish_rank}]
        self.candidate_count = 0
        self.winners: list[dict] = []   # [{rank, token, nickname, points, color, team}]
        self.finish_order: list[str] = []
        self.excluded: set[str] = set()          # 이미 뽑힌 사람 (token)
        self.excluded_names: list[str] = []
        self.winner_log: list[list[dict]] = []
        self.cheer_counts: dict[str, int] = {}
        self._cheer_times: dict[str, deque] = {}
        self.cheer_seq = 0
        self.last_cheer: dict | None = None

    # ---------------------------------------------------------------- helpers
    def _online(self):
        return sorted(
            [p for p in self.room.participants.values() if p.online and p.sids],
            key=lambda p: p.order,
        )

    def _candidates(self):
        online = self._online()
        if bool(self.options.get("excludeWinners", True)):
            return [p for p in online if p.token not in self.excluded]
        return online

    def _team_for(self, p):
        if not self.room.team_mode or not p.team_id:
            return None
        t = self.room.find_team(p.team_id)
        if t is None:
            return None
        return self.room.public_team(t)

    # ------------------------------------------------------- race simulation
    def _pick_finish_times(self, n: int) -> list[float]:
        rng = self._rng
        if n <= 1:
            return [round(rng.uniform(10.2, 12.6), 2)]
        gap = 0.05
        t_first = rng.uniform(10.0, 11.2)
        span = max(rng.uniform(1.6, 2.6), gap * (n - 1) + 0.2)
        t_last = min(13.9, t_first + span)
        slots = []
        for k in range(n):
            frac = k / (n - 1)
            slots.append(round(t_first + (t_last - t_first) * frac + rng.uniform(-0.05, 0.05), 2))
        slots.sort()
        # 동시 골인(동점)이 없도록 최소 간격 확보
        for i in range(1, n):
            if slots[i] - slots[i - 1] < 0.04:
                slots[i] = round(slots[i - 1] + 0.04, 2)
        rng.shuffle(slots)
        return slots

    def _build_trajectory(self, finish_time: float):
        """한 러너의 0~1000 진행률 샘플 + 부스터/삐끗 구간을 만든다."""
        rng = self._rng
        dt = SAMPLE_STEP
        nt = max(6, int(round(finish_time / dt)))
        times = [i * dt for i in range(nt + 1)]
        dur = times[-1]

        phases = [rng.uniform(0, math.tau) for _ in range(2)]
        freqs = [rng.uniform(0.45, 0.95), rng.uniform(1.1, 1.9)]
        v: list[float] = []
        walk = 0.0
        for t in times:
            ramp = min(1.0, 0.35 + t / 0.8)                       # 출발 가속
            kick = 1.0 + 0.28 * max(0.0, (t - (dur - 1.2)) / 1.2)  # 막판 스퍼트
            walk = max(-0.48, min(0.48, 0.72 * walk + rng.gauss(0, 0.16)))
            wave = 0.10 * math.sin(freqs[0] * t * 2 + phases[0]) + 0.06 * math.sin(freqs[1] * t + phases[1])
            v.append(max(0.22, ramp * kick * (1.0 + walk + wave)))

        def pick_window(lo, hi):
            d = rng.uniform(lo, hi)
            start = rng.uniform(0.14 * dur, max(0.15 * dur, dur - d - 0.5))
            return start, d

        boosts, stumbles = [], []
        for _ in range(rng.randint(0, 2)):
            at, d = pick_window(0.5, 1.0)
            boosts.append((at, d, rng.uniform(1.45, 1.95)))
        for _ in range(rng.randint(0, 2)):
            at, d = pick_window(0.35, 0.55)
            stumbles.append((at, d, rng.uniform(0.28, 0.48)))

        for at, d, mul in boosts:
            for i, t in enumerate(times):
                if at <= t <= at + d:
                    v[i] *= mul
        for at, d, mul in stumbles:
            for i, t in enumerate(times):
                if at <= t <= at + d:
                    v[i] *= mul

        cum = [0.0]
        for i in range(1, len(times)):
            cum.append(cum[-1] + (v[i - 1] + v[i]) * 0.5 * dt)
        total = cum[-1] or 1.0
        samples = [max(0, min(1000, int(round(c / total * 1000)))) for c in cum]
        samples[0] = 0
        samples[-1] = 1000
        for i in range(1, len(samples)):
            if samples[i] < samples[i - 1]:
                samples[i] = samples[i - 1]
        return (
            samples,
            [{"at": int(a * 1000), "dur": int(d * 1000)} for a, d, _ in boosts],
            [{"at": int(a * 1000), "dur": int(d * 1000)} for a, d, _ in stumbles],
            dur,
        )

    def _progress_at(self, runner: dict, now: float) -> float:
        """현재 시각 기준 러너의 진행률(0~1000)."""
        if self.started_at is None:
            return 0.0
        samples = runner.get("samples") or []
        if not samples:
            return 0.0
        elapsed = max(0.0, now - self.started_at)
        f = elapsed * (len(samples) - 1) / runner["finish_at"]
        i = min(len(samples) - 1, int(f))
        j = min(len(samples) - 1, i + 1)
        frac = max(0.0, min(1.0, f - i))
        return samples[i] + (samples[j] - samples[i]) * frac

    def _live_ranked(self, now: float):
        rows = []
        for r in self.runners:
            p = self.room.participants.get(r["token"])
            if p is None:
                continue
            rows.append({"runner": r, "progress": self._progress_at(r, now), "order": p.order})
        rows.sort(key=lambda x: (-x["progress"], x["runner"]["finish_at"] if x["progress"] >= 1000 else x["order"]))
        return rows

    # -------------------------------------------------------------------- MC
    def start(self, now):
        if self.status == "running":
            return {"ok": False, "message": "이미 경주가 진행 중이에요"}
        pool = self._candidates()
        if not pool:
            if bool(self.options.get("excludeWinners", True)) and self.excluded:
                return {"ok": False, "message": "후보가 없어요! '🧹 당첨자 목록 초기화'를 눌러 주세요"}
            return {"ok": False, "message": "접속 중인 참가자가 없어요"}

        self.round += 1
        self.candidate_count = len(pool)
        finish_times = self._pick_finish_times(len(pool))
        runners: list[dict] = []
        for idx, p in enumerate(pool):
            samples, boosts, stumbles, dur = self._build_trajectory(finish_times[idx])
            runners.append({
                "lane": idx + 1,
                "token": p.token,
                "nickname": p.nickname,
                "color": RUNNER_COLORS[idx % len(RUNNER_COLORS)],
                "team": self._team_for(p),
                "samples": samples,
                "boosts": boosts,
                "stumbles": stumbles,
                "finish_at": finish_times[idx],
                "finish_rank": None,
            })
        ranked = sorted(runners, key=lambda r: r["finish_at"])
        for rank, r in enumerate(ranked, 1):
            r["finish_rank"] = rank

        self.runners = runners
        self.race_duration = max(r["finish_at"] for r in runners)
        self.started_at = now
        self.ends_at = now + self.race_duration
        self.finished_at = None
        self.winners = []
        self.finish_order = []
        self.cheer_counts = {}
        self._cheer_times = {}
        self.cheer_seq = 0
        self.last_cheer = None
        self.status = "running"
        self.touch()
        return {"ok": True, "round": self.round, "runners": len(pool), "duration": round(self.race_duration, 2)}

    def tick(self, now) -> bool:
        if self.status == "running" and self.ends_at and now >= self.ends_at:
            self._finish(now)
            return True
        return False

    def end(self, now):
        if self.status == "running":
            self._finish(now)
            return {"ok": True}
        if self.status == "done":
            return {"ok": True}
        return super().end(now)

    def handle_action(self, action, payload, now):
        if action == "reset_winners":
            if self.status == "running":
                return {"ok": False, "message": "경주 중에는 초기화할 수 없어요"}
            cleared = len(self.excluded)
            self.excluded = set()
            self.excluded_names = []
            self.winner_log = []
            self.winners = []
            self.finish_order = []
            self.runners = []
            self.started_at = None
            self.ends_at = None
            self.finished_at = None
            self.race_duration = 0.0
            self.cheer_counts = {}
            self.last_cheer = None
            self.status = "idle"
            self.touch()
            return {"ok": True, "cleared": cleared}
        if action == "next" and self.status == "done":
            return self.start(now)
        return super().handle_action(action, payload, now)

    def _finish(self, now):
        self.status = "done"
        self.finished_at = now
        order = sorted(self.runners, key=lambda r: r["finish_at"])
        for idx, r in enumerate(order, 1):
            r["finish_rank"] = idx
        self.finish_order = [r["token"] for r in order]
        k = max(1, min(int(self.options.get("winners", 3)), len(order)))
        self.winners = []
        for idx, r in enumerate(order[:k]):
            pts = self.RANK_POINTS[idx] if idx < len(self.RANK_POINTS) else 0
            p = self.room.participants.get(r["token"])
            if p is None:
                continue
            if pts:
                self.room.add_score(p, pts, f"경품 달리기 {self.round}회 {idx + 1}등 골인", now)
            self.winners.append({
                "rank": idx + 1,
                "token": r["token"],
                "nickname": r["nickname"],
                "points": pts,
                "color": r["color"],
                "team": r.get("team"),
            })
        if bool(self.options.get("excludeWinners", True)):
            for w in self.winners:
                if w["token"] not in self.excluded:
                    self.excluded.add(w["token"])
                    self.excluded_names.append(w["nickname"])
        self.winner_log.append([
            {"rank": w["rank"], "nickname": w["nickname"], "points": w["points"]} for w in self.winners
        ])
        self.last_cheer = None
        self.touch()

    # ---------------------------------------------------------------- player
    def handle_input(self, player, data, now):
        typ = data.get("type")
        if typ not in (None, "cheer"):
            return {"ok": False, "error": "unknown_input"}
        if self.status != "running":
            return {"ok": False, "error": "not_running", "message": "지금은 응원할 수 없어요"}
        times = self._cheer_times.setdefault(player.token, deque())
        while times and now - times[0] > 1.0:
            times.popleft()
        if len(times) >= self.CHEERS_PER_SEC:
            return {"ok": False, "error": "too_fast", "message": "응원이 너무 빨라요! 😅"}
        times.append(now)
        count = self.cheer_counts.get(player.token, 0) + 1
        self.cheer_counts[player.token] = count
        lane = None
        for r in self.runners:
            if r["token"] == player.token:
                lane = r["lane"]
                break
        self.cheer_seq += 1
        self.last_cheer = {"seq": self.cheer_seq, "nickname": player.nickname, "lane": lane, "ts": ms(now)}
        self.touch()
        return {"ok": True, "cheers": count}

    # ---------------------------------------------------------------- states
    def _base_state(self):
        return {
            "status": self.status,
            "round": self.round,
            "winnersCount": int(self.options.get("winners", 3)),
            "excludeWinners": bool(self.options.get("excludeWinners", True)),
            "rankPoints": self.RANK_POINTS,
            "sampleStepMs": int(SAMPLE_STEP * 1000),
            "startedAt": ms(self.started_at),
            "endsAt": ms(self.ends_at) if self.status == "running" else None,
            "raceDurationMs": int(round(self.race_duration * 1000)),
            "totalRunners": len(self.runners),
            "cheerCount": sum(self.cheer_counts.values()),
        }

    def _runner_public(self, r, full: bool):
        out = {
            "lane": r["lane"],
            "nickname": r["nickname"],
            "color": r["color"],
            "team": r.get("team"),
            "finishRank": r.get("finish_rank"),
        }
        if full:
            out.update({
                "samples": r["samples"], "finishMs": round(r["finish_at"] * 1000),
                "boosts": r["boosts"],
                "stumbles": r["stumbles"],
            })
        return out

    def get_host_state(self, now):
        st = self._base_state()
        full = self.status in ("running", "done")
        if self.status == "idle":
            pool = self._candidates()
            st["runners"] = [{
                "lane": i + 1,
                "nickname": p.nickname,
                "color": RUNNER_COLORS[i % len(RUNNER_COLORS)],
                "team": self._team_for(p),
                "finishRank": None,
            } for i, p in enumerate(pool)]
        else:
            st["runners"] = [self._runner_public(r, full) for r in self.runners]
        st["excludedCount"] = len(self.excluded)
        st["excludedNames"] = self.excluded_names[-12:]
        st["candidateCount"] = len(self._candidates()) if self.status in ("idle", "done") else self.candidate_count
        st["winners"] = [
            {"rank": w["rank"], "nickname": w["nickname"], "points": w["points"],
             "color": w["color"], "team": w.get("team")}
            for w in self.winners
        ]
        st["winnerLog"] = self.winner_log[-5:]
        st["lastCheer"] = self.last_cheer if self.status == "running" else None
        if self.status in ("running", "done"):
            order = sorted(self.runners, key=lambda r: r["finish_at"])
            st["finishOrder"] = [
                {"rank": idx, "nickname": r["nickname"], "color": r["color"]}
                for idx, r in enumerate(order[:12], 1)
            ]
        if self.status == "idle" and st["candidateCount"] == 0:
            st["message"] = ("후보가 없어요! 이미 당첨된 사람을 모두 제외했어요. "
                             "'🧹 당첨자 목록 초기화'를 눌러 주세요.") if self.excluded else "접속 중인 참가자가 없어요."
        else:
            st["message"] = None
        return st

    def get_player_public(self, now):
        st = self._base_state()
        st["winnersCount"] = int(self.options.get("winners", 3))
        st["winners"] = [{"rank": w["rank"], "nickname": w["nickname"], "points": w["points"]} for w in self.winners]
        if self.status == "running":
            ranked = self._live_ranked(now)[:3]
            st["liveTop"] = [
                {"nickname": x["runner"]["nickname"], "progressPct": int(round(x["progress"] / 10))}
                for x in ranked
            ]
        return st

    def get_player_state(self, player, now):
        runner = next((r for r in self.runners if r["token"] == player.token), None)
        me = {
            "inRace": runner is not None,
            "lane": runner["lane"] if runner else None,
            "color": runner["color"] if runner else None,
            "team": runner.get("team") if runner else None,
            "progressPct": 0,
            "rankNow": None,
            "cheers": self.cheer_counts.get(player.token, 0),
            "won": None,
            "mePoints": 0,
        }
        if runner is None:
            if self.status in ("done", "result"):
                me["won"] = False
            return me
        if self.status == "running":
            ranked = self._live_ranked(now)
            prog = self._progress_at(runner, now)
            me["progressPct"] = int(round(prog / 10))
            for idx, x in enumerate(ranked, 1):
                if x["runner"]["token"] == player.token:
                    me["rankNow"] = idx
                    break
        elif self.status in ("done", "result"):
            w = next((w for w in self.winners if w["token"] == player.token), None)
            me["progressPct"] = 100
            me["rankNow"] = runner.get("finish_rank")
            me["won"] = w is not None
            me["mePoints"] = w["points"] if w else 0
            me["finishRank"] = runner.get("finish_rank")
            me["rank"] = runner.get("finish_rank")
            me["points"] = w["points"] if w else 0
        return me

    def get_controls(self, now):
        reset_btn = {
            "id": "reset_winners",
            "label": f"🧹 당첨자 목록 초기화 ({len(self.excluded)})" if self.excluded else "🧹 당첨자 목록 초기화",
            "action": "reset_winners",
            "style": "ghost",
        }
        if self.status == "idle":
            return [
                {"id": "start", "label": "🏁 출발!", "action": "start", "style": "primary"},
                reset_btn,
            ]
        if self.status == "running":
            return [{"id": "end", "label": "🏁 지금 마감", "action": "end", "style": "ghost"}]
        if self.status == "done":
            return [
                {"id": "start", "label": "🏁 다음 경주 출발!", "action": "start", "style": "primary"},
                reset_btn,
            ]
        return [{"id": "start", "label": "🏁 출발!", "action": "start", "style": "primary"}, reset_btn]
