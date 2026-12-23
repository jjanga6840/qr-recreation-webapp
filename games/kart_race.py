"""🏎️ 팀 카트 레이스 (Kart Race) — 좌·우 3레인, 부스터는 먹고 장애물은 피하라!

- 팀전 ON: 팀별 카트 1대(최대 6대)가 출발선에 선다. 팀에서 가장 먼저 `🙋 운전하기`를 누른
  1명(없으면 서버가 랜덤 자동 배정)이 대표 운전수로 ◀ ▶ 를 조작하고, 나머지 팀원은
  `🔥 응원 부스터!` 연타로 팀 게이지를 채워 100%가 되면 짧은 자동 부스트!
- 팀전 OFF(개인전): 입장한 참가자 전원(최대 12명)이 각자 카트를 몰고 달린다.
- 코스: 총 1000m · 3레인(0·1·2) · ⚡ 부스터 패드(먹으면 1.3초 가속) · 🚧 장애물(부딪히면 1.2초 감속)
- 서버 틱이 레인 이동·충돌·부스터·거리·골인을 계산 → 치팅 불가, 모든 화면이 같은 순위를 본다.
- 완주 포디움: 1등 +150 · 2등 +100 · 3등 +70 (팀전이면 운전수에게 지급 → 팀 총점에 합산)
"""
from __future__ import annotations

import random
from collections import deque

from games.base import GameBase, ms

TRACK_DIST = 1000.0
NUM_LANES = 3
MAX_KARTS = 12
BASE_SPEED = 50.0              # m/s — 클린 주행 약 20초
RACE_TIME_LIMIT = 24.0         # 안전 제한 시간(초) — 넘으면 남은 카트 거리순 마감
LANE_COOLDOWN = 0.05           # 레인 이동 연타 제한(초)
CHEER_PER_SEC = 6              # 1인 응원 초당 제한
CHEER_GAIN = 5.0               # 응원 1회 = 게이지 +5% (20회에 부스트 1회)
CHEER_BOOST_DUR = 1.0
CHEER_BOOST_MULT = 1.35
PAD_BOOST_DUR = 1.3
PAD_BOOST_MULT = 1.5
STUN_DUR = 1.2
STUN_MULT = 0.35
RANK_POINTS = [150, 100, 70]
LAPS = 2                       # 1000m 코스를 2바퀴로 나눠 LAP 1 → LAP 2 표시
THEMES = ["day", "xmas"]

KART_COLORS = [
    "#ff5c8a", "#22d3ee", "#ffd166", "#34d399", "#a78bfa", "#fb923c",
    "#60a5fa", "#f472b6", "#bef264", "#f87171", "#2dd4bf", "#facc15",
]
LANE_NAMES = ["왼쪽", "가운데", "오른쪽"]


class KartRaceGame(GameBase):
    id = "kart_race"
    name = "팀 카트 레이스"
    emoji = "🏎️"
    description = "좌·우 3레인! 부스터는 먹고 장애물은 피하라 — 팀 대표 운전 + 응원 부스트!"
    order = 10
    color = "#f97316"

    default_options = {"theme": "day"}
    option_defs = [
        {"key": "theme", "label": "트랙 테마", "choices": [
            {"value": "day", "label": "낮 서킷"}, {"value": "xmas", "label": "크리스마스 밤"},
        ]},
    ]

    def __init__(self, room):
        super().__init__(room)
        self.status = "idle"          # idle | running | done
        self.round = 0
        self.total_rounds = 1
        self._rng = random.Random()
        self.started_at = None
        self.ends_at = None
        self.finished_at = None
        self.karts: list[dict] = []
        self.items: list[dict] = []
        self.winners: list[dict] = []
        self.volunteers: dict[str, str] = {}      # teamId -> token (운전수 자원)
        self.cheer_counts: dict[str, int] = {}
        self._cheer_times: dict[str, deque] = {}
        self._lane_times: dict[str, float] = {}
        self.cheer_total = 0
        self.boost_seq = 0
        self.last_boost: dict | None = None
        self.cheer_feed: list[dict] = []
        self.pad_seq = 0
        self.pad_pops: list[dict] = []
        self._last_tick: float | None = None

    # ---------------------------------------------------------------- helpers
    def _online(self):
        return sorted(
            [p for p in self.room.participants.values() if p.online and p.sids],
            key=lambda p: p.order,
        )

    def _team_for(self, p):
        if not self.room.team_mode or not p.team_id:
            return None
        t = self.room.find_team(p.team_id)
        if t is None:
            return None
        return self.room.public_team(t)

    def _new_kart(self, kid, name, driver, color, team, is_team, lane, order, members, auto=False):
        return {
            "kid": kid,
            "name": name,
            "nickname": name,
            "driver": driver.token,
            "driverName": driver.nickname,
            "color": color,
            "team": team,
            "isTeam": is_team,
            "lane": lane,
            "bias": 0.0,
            "dist": 0.0,
            "speed": 0.0,
            "finished": False,
            "finished_at": None,
            "finish_rank": None,
            "rank": None,
            "points": 0,
            "hits": 0,
            "boosts": 0,
            "taken": set(),
            "stun_until": 0.0,
            "pad_boost_until": 0.0,
            "cheer_boost_until": 0.0,
            "cheerGauge": 0.0,
            "cheerBoosts": 0,
            "members": members,
            "auto": auto,
            "order": order,
            "lap": 1,
            "_boosters": set(),
        }

    def _preview_karts(self) -> list[dict]:
        """출발 전 미리보기용 카트 목록 (아직 레이스 시작 전)."""
        online = self._online()
        out: list[dict] = []
        if self.room.team_mode:
            for t in self.room.teams:
                members = [p for p in online if p.team_id == t["id"]]
                if not members:
                    continue
                vol = self.volunteers.get(t["id"])
                driver = next((p for p in members if p.token == vol), None)
                out.append({
                    "kid": f"t_{t['id']}",
                    "name": t["name"],
                    "nickname": t["name"],
                    "driver": driver.token if driver else None,
                    "driverName": driver.nickname if driver else None,
                    "auto": False,
                    "color": t["color"],
                    "team": self.room.public_team(t),
                    "isTeam": True,
                    "lane": len(out) % NUM_LANES,
                    "bias": 0.0,
                    "dist": 0.0,
                    "points": 0,
                    "members": [p.token for p in members],
                    "order": len(out),
                })
        else:
            for i, p in enumerate(online[:MAX_KARTS]):
                out.append({
                    "kid": f"p_{p.token[:6]}",
                    "name": p.nickname,
                    "nickname": p.nickname,
                    "driver": p.token,
                    "driverName": p.nickname,
                    "auto": False,
                    "color": KART_COLORS[i % len(KART_COLORS)],
                    "team": None,
                    "isTeam": False,
                    "lane": i % NUM_LANES,
                    "bias": 0.0,
                    "dist": 0.0,
                    "points": 0,
                    "members": [p.token],
                    "order": i,
                })
        # 같은 레인 안에서 살짝 좌우로 흩어 놓기
        for lane in range(NUM_LANES):
            same = [k for k in out if k["lane"] == lane]
            for j, k in enumerate(same):
                k["bias"] = 0.0 if len(same) == 1 else round((j - (len(same) - 1) / 2) * 5.5, 1)
        return out

    def _generate_items(self) -> list[dict]:
        """코스 위 ⚡ 부스터 / 🚧 장애물 배치 — 한 구간에 최대 2개(항상 지나갈 레인이 있음)."""
        rng = self._rng
        items: list[dict] = []
        d = rng.uniform(110.0, 150.0)
        seq = 0
        boosts = 0
        while d < 890.0:
            count = 1 if rng.random() < 0.5 else 2
            lanes = rng.sample([0, 1, 2], count)
            for lane in lanes:
                if boosts < 3:
                    kind = "boost" if rng.random() < 0.55 else "obstacle"
                else:
                    kind = "boost" if rng.random() < 0.42 else "obstacle"
                if kind == "boost":
                    boosts += 1
                seq += 1
                dist = max(80.0, min(920.0, d + rng.uniform(-8.0, 8.0)))
                items.append({
                    "id": f"i{seq}",
                    "kind": kind,
                    "lane": lane,
                    "dist": round(dist, 1),
                    "used": 0,
                })
            d += rng.uniform(64.0, 98.0)
        # 부스터가 너무 적으면 뒤쪽 장애물 하나를 부스터로 바꿔 최소 3개 보장
        if boosts < 3:
            for it in reversed(items):
                if it["kind"] == "obstacle" and boosts < 3:
                    it["kind"] = "boost"
                    boosts += 1
        items.sort(key=lambda x: x["dist"])
        return items

    def _speed_at(self, k: dict, now: float) -> float:
        if k["finished"]:
            return 0.0
        if k["stun_until"] > now:
            return BASE_SPEED * STUN_MULT
        mult = 1.0
        if k["pad_boost_until"] > now:
            mult = max(mult, PAD_BOOST_MULT)
        if k["cheer_boost_until"] > now:
            mult = max(mult, CHEER_BOOST_MULT)
        return BASE_SPEED * mult

    def _live_ranked(self) -> list[dict]:
        def key(k):
            if k["finished"]:
                return (0, k["finish_rank"] or 0, 0.0, k["order"])
            return (1, 0, -k["dist"], k["order"])

        return sorted(self.karts, key=key)

    def _kart_of(self, player) -> dict | None:
        return next((k for k in self.karts if k["driver"] == player.token), None)

    def _team_kart_of(self, player) -> dict | None:
        if not self.room.team_mode or not player.team_id:
            return None
        return next((k for k in self.karts if k["isTeam"] and k["team"] and k["team"]["id"] == player.team_id), None)

    # -------------------------------------------------------------------- MC
    def start(self, now):
        if self.status == "running":
            return {"ok": False, "message": "이미 레이스가 진행 중이에요"}
        online = self._online()
        if not online:
            return {"ok": False, "message": "접속 중인 참가자가 없어요"}

        karts: list[dict] = []
        team_mode = bool(self.room.team_mode)
        if team_mode:
            entries = []
            for t in self.room.teams:
                members = [p for p in online if p.team_id == t["id"]]
                if not members:
                    continue
                vol_tok = self.volunteers.get(t["id"])
                driver = next((p for p in members if p.token == vol_tok), None)
                auto = driver is None
                if driver is None:
                    driver = self._rng.choice(members)
                entries.append((t, members, driver, auto))
            if not entries:
                return {"ok": False, "message": "팀에 배정된 접속 참가자가 없어요. 폰에서 내 팀을 먼저 골라 주세요!"}
            for i, (t, members, driver, auto) in enumerate(entries[:6]):
                karts.append(self._new_kart(
                    kid=f"k{i + 1}", name=t["name"], driver=driver, color=t["color"],
                    team=self.room.public_team(t), is_team=True, lane=i % NUM_LANES,
                    order=i, members=[p.token for p in members], auto=auto,
                ))
        else:
            for i, p in enumerate(online[:MAX_KARTS]):
                karts.append(self._new_kart(
                    kid=f"k{i + 1}", name=p.nickname, driver=p, color=KART_COLORS[i % len(KART_COLORS)],
                    team=None, is_team=False, lane=i % NUM_LANES, order=i, members=[p.token],
                ))
        for lane in range(NUM_LANES):
            same = [k for k in karts if k["lane"] == lane]
            for j, k in enumerate(same):
                k["bias"] = 0.0 if len(same) == 1 else round((j - (len(same) - 1) / 2) * 5.5, 1)

        self.round += 1
        self.karts = karts
        self.items = self._generate_items()
        self.winners = []
        self.volunteers = {}
        self.cheer_counts = {}
        self._cheer_times = {}
        self._lane_times = {}
        self.cheer_total = 0
        self.boost_seq = 0
        self.last_boost = None
        self.cheer_feed = []
        self.pad_seq = 0
        self.pad_pops = []
        for k in self.karts:
            k["lap"] = 1
            k["_boosters"] = set()
        self.started_at = now
        self.ends_at = now + RACE_TIME_LIMIT
        self.finished_at = None
        self._last_tick = now
        for k in self.karts:
            k["speed"] = self._speed_at(k, now)
        self.status = "running"
        self.touch()
        return {
            "ok": True, "round": self.round, "karts": len(self.karts),
            "mode": "team" if team_mode else "solo", "duration": RACE_TIME_LIMIT,
        }

    def tick(self, now) -> bool:
        if self.status != "running":
            return False
        if self._last_tick is None:
            self._last_tick = now
        dt = now - self._last_tick
        if dt < 0:
            dt = 0.0
        if dt > 0.5:
            dt = 0.5
        self._last_tick = now

        for k in self.karts:
            if k["finished"]:
                continue
            prev = k["dist"]
            speed = self._speed_at(k, now)
            k["speed"] = speed
            new = min(TRACK_DIST, prev + speed * dt)
            k["dist"] = new
            k["lap"] = min(LAPS, 1 + int(new / (TRACK_DIST / LAPS)))
            for it in self.items:
                if it["id"] in k["taken"] or it["lane"] != k["lane"]:
                    continue
                if prev < it["dist"] <= new:
                    k["taken"].add(it["id"])
                    it["used"] += 1
                    if it["kind"] == "boost":
                        k["pad_boost_until"] = max(k["pad_boost_until"], now + PAD_BOOST_DUR)
                        k["boosts"] += 1
                        self.pad_seq += 1
                        self.pad_pops.append({
                            "seq": self.pad_seq, "kid": k["kid"], "name": k["name"],
                            "color": k["color"], "ts": ms(now) or 0,
                        })
                        if len(self.pad_pops) > 40:
                            self.pad_pops = self.pad_pops[-40:]
                    else:
                        k["stun_until"] = max(k["stun_until"], now + STUN_DUR)
                        k["hits"] += 1
            if new >= TRACK_DIST:
                over = max(0.0, new - TRACK_DIST)
                k["finished"] = True
                k["finished_at"] = now - (over / speed if speed > 0 else 0.0)
                k["dist"] = TRACK_DIST
                k["speed"] = 0.0

        newly = [k for k in self.karts if k["finished"] and k["finish_rank"] is None]
        if newly:
            newly.sort(key=lambda k: k["finished_at"])
            next_rank = 1 + sum(1 for k in self.karts if k["finish_rank"] is not None)
            for k in newly:
                k["finish_rank"] = next_rank
                next_rank += 1

        all_done = bool(self.karts) and all(k["finished"] for k in self.karts)
        if all_done or (self.ends_at is not None and now >= self.ends_at):
            self._finish(now)
            return True
        self.touch()
        return False

    def end(self, now):
        if self.status == "running":
            self._finish(now)
            return {"ok": True}
        if self.status == "done":
            return {"ok": True}
        return super().end(now)

    def handle_action(self, action, payload, now):
        if action == "next" and self.status == "done":
            return self.start(now)
        return super().handle_action(action, payload, now)

    def _finish(self, now):
        if self.status != "running":
            return
        self.finished_at = now
        unfinished = sorted([k for k in self.karts if not k["finished"]], key=lambda k: (-k["dist"], k["order"]))
        next_rank = 1 + sum(1 for k in self.karts if k["finish_rank"] is not None)
        for k in unfinished:
            k["finish_rank"] = next_rank
            k["speed"] = 0.0
            next_rank += 1
        ordered = sorted(self.karts, key=lambda k: (k["finish_rank"] or 999, k["order"]))
        self.winners = []
        for idx, k in enumerate(ordered):
            k["rank"] = idx + 1
            pts = RANK_POINTS[idx] if idx < len(RANK_POINTS) else 0
            k["points"] = pts
            if pts:
                driver = self.room.participants.get(k["driver"])
                if driver is not None:
                    reason = f"카트 레이스 {self.round}회 {idx + 1}등" + (f" ({k['name']})" if k["isTeam"] else "")
                    self.room.add_score(driver, pts, reason, now)
                self.winners.append({
                    "rank": idx + 1,
                    "kid": k["kid"],
                    "name": k["name"],
                    "nickname": k["driverName"],
                    "driverName": k["driverName"],
                    "points": pts,
                    "color": k["color"],
                    "team": k["team"],
                    "isTeam": k["isTeam"],
                })
        self.status = "done"
        self.touch()

    # ---------------------------------------------------------------- player
    def handle_input(self, player, data, now):
        typ = data.get("type")
        if typ == "volunteer":
            if self.status != "idle":
                return {"ok": False, "error": "not_idle", "message": "출발 전에만 운전수를 정할 수 있어요"}
            if not self.room.team_mode:
                return {"ok": False, "error": "solo_mode", "message": "개인전에서는 모두가 직접 운전해요!"}
            t = self._team_for(player)
            if t is None:
                return {"ok": False, "error": "no_team", "message": "먼저 내 팀을 골라 주세요"}
            cur = self.volunteers.get(t["id"])
            if cur and cur != player.token:
                other = self.room.participants.get(cur)
                return {"ok": False, "error": "taken",
                        "message": f"이미 {(other.nickname if other else '팀원')}님이 운전수로 나섰어요!"}
            self.volunteers[t["id"]] = player.token
            self.touch()
            return {"ok": True, "volunteered": True, "teamId": t["id"], "teamName": t["name"]}

        if self.status != "running":
            return {"ok": False, "error": "not_running", "message": "지금은 조작할 수 없어요"}

        if typ == "move":
            k = self._kart_of(player)
            if k is None:
                return {"ok": False, "error": "not_driver", "message": "운전수만 레인을 움직일 수 있어요"}
            if k["finished"]:
                return {"ok": False, "error": "finished", "message": "이미 골인했어요!"}
            try:
                d = int(data.get("dir"))
            except (TypeError, ValueError):
                return {"ok": False, "error": "bad_dir"}
            if d not in (-1, 1):
                return {"ok": False, "error": "bad_dir"}
            last = self._lane_times.get(k["kid"], -1e9)
            if now - last < LANE_COOLDOWN:
                return {"ok": False, "error": "too_fast", "lane": k["lane"]}
            self._lane_times[k["kid"]] = now
            nl = max(0, min(NUM_LANES - 1, k["lane"] + d))
            changed = nl != k["lane"]
            k["lane"] = nl
            if changed:
                self.touch()
            return {"ok": True, "lane": nl, "changed": changed}

        if typ == "cheer":
            if not self.room.team_mode:
                return {"ok": False, "error": "solo_mode", "message": "개인전에서는 모두가 직접 운전해요!"}
            t = self._team_for(player)
            kart = self._team_kart_of(player)
            if kart is None:
                return {"ok": False, "error": "no_team", "message": "이번 레이스에 출전한 팀이 아니에요"}
            if kart["driver"] == player.token:
                return {"ok": False, "error": "driver", "message": "운전수는 레인 조작에 집중!"}
            times = self._cheer_times.setdefault(player.token, deque())
            while times and now - times[0] > 1.0:
                times.popleft()
            if len(times) >= CHEER_PER_SEC:
                return {"ok": False, "error": "too_fast", "message": "응원이 너무 빨라요! 😅", "retryIn": 0.2}
            times.append(now)
            self.cheer_counts[player.token] = self.cheer_counts.get(player.token, 0) + 1
            self.cheer_total += 1
            kart["cheerGauge"] = min(100.0, kart["cheerGauge"] + CHEER_GAIN)
            boosted = False
            kart.setdefault("_boosters", set()).add(player.token)
            if kart["cheerGauge"] >= 100.0:
                kart["cheerGauge"] = 0.0
                kart["cheer_boost_until"] = max(kart["cheer_boost_until"], now + CHEER_BOOST_DUR)
                kart["cheerBoosts"] += 1
                self.boost_seq += 1
                boosters = len(kart.get("_boosters") or ())
                kart["_boosters"] = set()
                self.last_boost = {
                    "seq": self.boost_seq, "kid": kart["kid"], "name": kart["name"],
                    "team": kart["team"], "color": kart["color"], "ts": ms(now),
                    "boosters": boosters, "memberCount": max(0, len(kart["members"]) - 1),
                    "memberTotal": len(kart["members"]),
                }
                self.cheer_feed.append(dict(self.last_boost))
                if len(self.cheer_feed) > 30:
                    self.cheer_feed = self.cheer_feed[-30:]
                boosted = True
            self.touch()
            return {
                "ok": True, "cheers": self.cheer_counts[player.token],
                "gauge": int(round(kart["cheerGauge"])), "boosted": boosted,
                "teamBoosts": kart["cheerBoosts"], "teamId": t["id"] if t else None,
            }

        return {"ok": False, "error": "unknown_input"}

    # ---------------------------------------------------------------- states
    def _kart_public(self, k: dict, now: float, live_rank: int | None = None):
        running = self.status == "running"
        return {
            "kid": k["kid"],
            "name": k["name"],
            "nickname": k["driverName"],
            "driverName": k["driverName"],
            "color": k["color"],
            "team": k["team"],
            "isTeam": k["isTeam"],
            "lane": k["lane"],
            "bias": k["bias"],
            "dist": round(k["dist"], 1),
            "speed": round(self._speed_at(k, now) if running else 0.0, 1),
            "progressPct": round(min(100.0, k["dist"] / TRACK_DIST * 100.0), 1),
            "lap": k.get("lap", 1),
            "finished": k["finished"],
            "finishRank": k["finish_rank"],
            "rank": k["rank"] if self.status == "done" else (live_rank if live_rank is not None else k["rank"]),
            "points": k["points"],
            "hits": k["hits"],
            "boosts": k["boosts"],
            "cheerGauge": round(k["cheerGauge"], 1),
            "cheerBoosts": k["cheerBoosts"],
            "auto": k["auto"],
            "stun": running and k["stun_until"] > now,
            "padBoost": running and k["pad_boost_until"] > now,
            "cheerBoost": running and k["cheer_boost_until"] > now,
        }

    def _base_state(self):
        return {
            "status": self.status,
            "round": self.round,
            "mode": "team" if self.room.team_mode else "solo",
            "distance": TRACK_DIST,
            "lanes": NUM_LANES,
            "laps": LAPS,
            "theme": self.options.get("theme", "day"),
            "rankPoints": RANK_POINTS,
            "startedAt": ms(self.started_at),
            "endsAt": ms(self.ends_at) if self.status == "running" else None,
            "raceLimitMs": int(RACE_TIME_LIMIT * 1000),
            "cheerGaugeMax": 100,
            "cheerBoostGain": int(CHEER_GAIN),
            "cheerBoostDurMs": int(CHEER_BOOST_DUR * 1000),
            "totalKarts": len(self.karts),
        }

    def get_host_state(self, now):
        st = self._base_state()
        if self.status == "idle":
            preview = self._preview_karts()
            st["karts"] = [
                {
                    "kid": k["kid"], "name": k["name"], "nickname": k["nickname"],
                    "driverName": k["driverName"], "color": k["color"], "team": k["team"],
                    "isTeam": k["isTeam"], "lane": k["lane"], "bias": k["bias"],
                    "dist": 0, "speed": 0, "progressPct": 0, "finished": False,
                    "finishRank": None, "rank": None, "points": 0, "hits": 0, "boosts": 0,
                    "cheerGauge": 0, "cheerBoosts": 0, "auto": False,
                    "stun": False, "padBoost": False, "cheerBoost": False,
                }
                for k in preview
            ]
            st["items"] = []
            st["rankings"] = []
            st["winners"] = []
            st["results"] = []
            st["lastBoost"] = None
            st["cheerTotal"] = 0
            st["cheerFeed"] = []
            st["padPops"] = []
            if not preview:
                st["message"] = ("팀에 배정된 접속 참가자가 없어요. 관객이 QR로 입장해 팀을 고르면 카트가 나타나요!"
                                 if self.room.team_mode else "접속 중인 참가자가 없어요.")
            else:
                st["message"] = None
            return st

        ranked = self._live_ranked()
        rank_of = {k["kid"]: i + 1 for i, k in enumerate(ranked)}
        st["karts"] = [self._kart_public(k, now, rank_of.get(k["kid"])) for k in self.karts]
        st["items"] = [
            {"id": it["id"], "kind": it["kind"], "lane": it["lane"], "dist": it["dist"], "used": it["used"] > 0}
            for it in self.items
        ]
        st["rankings"] = [
            {
                "rank": i + 1, "kid": k["kid"], "name": k["name"], "driverName": k["driverName"],
                "color": k["color"], "team": k["team"], "isTeam": k["isTeam"],
                "dist": round(k["dist"], 1), "progressPct": round(min(100.0, k["dist"] / TRACK_DIST * 100.0), 1),
                "finished": k["finished"], "lane": k["lane"], "hits": k["hits"], "boosts": k["boosts"],
                "stun": now < k["stun_until"] if self.status == "running" else False,
                "cheerGauge": round(k["cheerGauge"], 1),
                "points": k["points"], "rank": k["rank"] if self.status == "done" else i + 1,
            }
            for i, k in enumerate(ranked)
        ]
        st["winners"] = self.winners
        st["results"] = [
            {
                "rank": k["rank"], "kid": k["kid"], "name": k["name"], "driverName": k["driverName"],
                "color": k["color"], "team": k["team"], "isTeam": k["isTeam"], "points": k["points"],
                "dist": round(k["dist"], 1), "finished": k["finished"], "hits": k["hits"], "boosts": k["boosts"],
                "finishTimeMs": ms(k["finished_at"]) if k["finished_at"] else None,
            }
            for k in sorted(self.karts, key=lambda x: (x["rank"] or 999))
        ]
        st["lastBoost"] = self.last_boost if self.status == "running" else None
        st["cheerTotal"] = self.cheer_total
        if self.status == "running" and now is not None:
            now_ms = now * 1000
            st["cheerFeed"] = [dict(x) for x in self.cheer_feed if now_ms - (x.get("ts") or 0) < 6000][-6:]
            st["padPops"] = [x for x in self.pad_pops if now_ms - (x.get("ts") or 0) < 2200][-6:]
        else:
            st["cheerFeed"] = []
            st["padPops"] = []
        st["message"] = None
        return st

    def get_player_public(self, now):
        st = self._base_state()
        if self.status == "running":
            ranked = self._live_ranked()
            st["items"] = [
                {"id": it["id"], "kind": it["kind"], "lane": it["lane"], "dist": it["dist"]}
                for it in self.items
            ]
            st["rankings"] = [
                {
                    "rank": i + 1, "name": k["name"], "driverName": k["driverName"],
                    "color": k["color"], "team": k["team"], "progressPct": round(min(100.0, k["dist"] / TRACK_DIST * 100.0), 1),
                    "finished": k["finished"], "isTeam": k["isTeam"], "lane": k["lane"],
                }
                for i, k in enumerate(ranked[:8])
            ]
            st["lastBoost"] = self.last_boost
        elif self.status == "done":
            st["winners"] = [
                {"rank": w["rank"], "name": w["name"], "driverName": w["driverName"], "points": w["points"],
                 "color": w["color"], "team": w["team"], "isTeam": w["isTeam"]}
                for w in self.winners
            ]
            st["results"] = [
                {"rank": k["rank"], "name": k["name"], "driverName": k["driverName"], "points": k["points"],
                 "color": k["color"], "team": k["team"], "isTeam": k["isTeam"]}
                for k in sorted(self.karts, key=lambda x: (x["rank"] or 999))[:8]
            ]
        else:
            st["items"] = []
            st["rankings"] = []
        return st

    def get_player_state(self, player, now):
        is_idle = self.status == "idle"
        karts = self._preview_karts() if is_idle else self.karts
        k = next((x for x in karts if x["driver"] == player.token), None)
        tk = None
        if self.room.team_mode and player.team_id:
            tk = next((x for x in karts if x["isTeam"] and x["team"] and x["team"]["id"] == player.team_id), None)
        shown = k or tk
        team = tk["team"] if tk else self._team_for(player)
        me = {
            "inRace": shown is not None,
            "isDriver": k is not None,
            "isTeam": tk is not None,
            "team": team,
            "kartId": shown["kid"] if shown else None,
            "name": shown["name"] if shown else None,
            "driverName": tk["driverName"] if tk else (k["driverName"] if k else None),
            "lane": shown["lane"] if shown else None,
            "dist": 0.0,
            "progressPct": 0.0,
            "rankNow": None,
            "rank": None,
            "points": 0,
            "mePoints": 0,
            "won": False,
            "cheerGauge": 0,
            "teamBoosts": 0,
            "cheers": self.cheer_counts.get(player.token, 0),
            "volunteered": bool(player.team_id and self.volunteers.get(player.team_id) == player.token),
            "volunteerName": None,
            "hits": 0,
            "boosts": 0,
            "finished": False,
        }
        if is_idle:
            if player.team_id and self.volunteers.get(player.team_id):
                vp = self.room.participants.get(self.volunteers[player.team_id])
                me["volunteerName"] = vp.nickname if vp else None
            me["canVolunteer"] = bool(self.room.team_mode and team and not me["volunteered"])
            return me

        me["canVolunteer"] = False
        if shown is None:
            return me
        me["cheerGauge"] = round(shown["cheerGauge"], 1)
        me["teamBoosts"] = shown["cheerBoosts"]
        me["hits"] = shown["hits"]
        me["boosts"] = shown["boosts"]
        me["dist"] = round(shown["dist"], 1)
        me["progressPct"] = round(min(100.0, shown["dist"] / TRACK_DIST * 100.0), 1)
        me["finished"] = shown["finished"]
        if self.status == "running":
            ranked = self._live_ranked()
            for i, x in enumerate(ranked, 1):
                if x["kid"] == shown["kid"]:
                    me["rankNow"] = i
                    break
        elif self.status == "done":
            me["rank"] = shown["rank"]
            me["rankNow"] = shown["rank"]
            me["points"] = shown["points"]
            me["won"] = bool(shown["points"] > 0)
            if k is not None:
                me["mePoints"] = k["points"]
            me["finishTimeMs"] = ms(shown["finished_at"]) if shown["finished_at"] else None
            me["finishScore"] = shown["points"]
        return me

    def get_controls(self, now):
        if self.status == "idle":
            return [{"id": "start", "label": "🏁 출발!", "action": "start", "style": "primary"}]
        if self.status == "running":
            return [{"id": "end", "label": "🏁 지금 마감", "action": "end", "style": "ghost"}]
        if self.status == "done":
            return [{"id": "start", "label": "🔁 다시 하기", "action": "start", "style": "primary"}]
        return [{"id": "start", "label": "🏁 출발!", "action": "start", "style": "primary"}]
