"""❄️ 눈싸움 (Snowball Fight) — 꾹~ 충전했다 떼면 눈덩이가 날아간다!

- 20초(MC 옵션 15/20/30초, 또는 MC '지금 마감') 동안 팀전(팀 대 팀) 또는 개인전(전원 난전)
- 폰의 `❄️ 꾹~ 충전 후 떼기!` 버튼을 누르고 있는 시간(chargeMs)으로 파워가 차오른다.
  · 게이지 0~100% = 0~1.5초 / 0.2초 미만 = 너무 약한 눈덩이
  · 골든존 65~90% (0.975~1.35초)에서 떼면 ⚡ 슈퍼 눈덩이(명중률 97% · +25점)
  · 그냥(13~65%) = 일반 눈덩이(명중률 60→90% · +10점)
  · 90~100% = 과충전 약한 눈덩이(명중률 35% · +5점) / 100% 초과(>1.5초) = 손에서 뭉개짐(0점)
- 서버가 chargeMs를 0~2000ms로 클램핑하고 1인 0.35초 쿨타임을 적용, 명중 판정은 서버 RNG.
- 전광판: 눈송이 배경 + 참가자/팀 아바타, 던질 때마다 포물선 눈덩이 → 팡! + 점수 팝업(+10, 슈퍼 +25!)
- 결과: 개인전 TOP 3 / 팀전 승리 팀 + MVP + 최다 명중 + 슈퍼 눈덩이 왕
"""
from __future__ import annotations

import random
from collections import deque

from games.base import GameBase, ms

CHARGE_FULL_MS = 1500          # 게이지 100%까지 차는 시간
CHARGE_MAX_MS = 2000           # 서버 클램핑 상한
WEAK_SHORT_MS = 200            # 0.2초 미만 = 약한 눈덩이
GOLD_MIN_PCT = 65.0
GOLD_MAX_PCT = 90.0
COOLDOWN = 0.35                # 1인 발사 쿨타임(초)
NORMAL_POINTS = 10
SUPER_POINTS = 25
WEAK_POINTS = 5
NORMAL_ACC_MIN = 0.60
NORMAL_ACC_MAX = 0.90
SUPER_ACC = 0.97
WEAK_ACC = 0.30
OVERCHARGE_ACC = 0.35

SB_COLORS = [
    "#38bdf8", "#a78bfa", "#f472b6", "#34d399", "#fbbf24", "#fb7185",
    "#60a5fa", "#2dd4bf", "#c084fc", "#f97316", "#4ade80", "#e879f9",
]
SB_AVATARS = ["🧣", "🧤", "⛄", "🦊", "🐻", "🐰", "🐼", "🐨", "🐯", "🦁", "🐺", "🐧", "🐸", "🦄", "🐙", "🦉"]


def evaluate_charge(charge_ms: int):
    """(종류, 명중 시 점수, 명중 확률) — 종류: crumble | weak | normal | super."""
    pct = charge_ms / CHARGE_FULL_MS * 100.0
    if charge_ms > CHARGE_FULL_MS:
        return "crumble", 0, 0.0
    if charge_ms < WEAK_SHORT_MS:
        return "weak", WEAK_POINTS, WEAK_ACC
    if pct < GOLD_MIN_PCT:
        frac = (pct - WEAK_SHORT_MS / CHARGE_FULL_MS * 100.0) / (GOLD_MIN_PCT - WEAK_SHORT_MS / CHARGE_FULL_MS * 100.0)
        acc = NORMAL_ACC_MIN + (NORMAL_ACC_MAX - NORMAL_ACC_MIN) * max(0.0, min(1.0, frac))
        return "normal", NORMAL_POINTS, round(acc, 3)
    if pct <= GOLD_MAX_PCT:
        return "super", SUPER_POINTS, SUPER_ACC
    return "weak", WEAK_POINTS, OVERCHARGE_ACC


class SnowballFightGame(GameBase):
    id = "snowball_fight"
    name = "눈싸움"
    emoji = "❄️"
    description = "꾹~ 충전했다 떼면 눈덩이 발사! 골든존에서 떼면 ⚡ 슈퍼 눈덩이!"
    order = 11
    color = "#38bdf8"

    default_options = {"duration": 20}
    option_defs = [
        {"key": "duration", "label": "게임 시간", "choices": [
            {"value": 15, "label": "15초"},
            {"value": 20, "label": "20초"},
            {"value": 30, "label": "30초"},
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
        self.duration = int(self.options.get("duration", 20))
        self.stats: dict[str, dict] = {}
        self._throw_times: dict[str, float] = {}
        self.throw_seq = 0
        self.recent_throws: deque = deque(maxlen=16)
        self.results: list[dict] = []
        self.team_standings: list[dict] = []
        self.winner_team: dict | None = None
        self.mvp: dict | None = None
        self.awards: dict = {"mostHits": None, "superKing": None}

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

    def _blank_stat(self):
        return {"throws": 0, "hits": 0, "misses": 0, "supers": 0, "superHits": 0,
                "weak": 0, "crumble": 0, "points": 0}

    def _stat(self, p):
        st = self.stats.get(p.token)
        if st is None:
            st = self._blank_stat()
            self.stats[p.token] = st
        return st

    def _pick_target(self, player):
        online = self._online()
        if not self.room.team_mode:
            cands = [p for p in online if p.token != player.token]
        else:
            cands = [p for p in online if p.team_id != player.team_id]
            if not cands:
                cands = [p for p in online if p.token != player.token]
        if not cands:
            cands = [p for p in online if p.token != player.token] or [player]
        return self._rng.choice(cands)

    def _actor_public(self, p, idx):
        team = self._team_for(p)
        st = self.stats.get(p.token) or self._blank_stat()
        return {
            "token": p.token,
            "nickname": p.nickname,
            "team": team,
            "color": team["color"] if team else SB_COLORS[idx % len(SB_COLORS)],
            "textColor": team["textColor"] if team else "#08122a",
            "avatar": SB_AVATARS[idx % len(SB_AVATARS)],
            "points": st["points"],
            "hits": st["hits"],
            "throws": st["throws"],
        }

    def _ranked_stats(self):
        rows = []
        for tok, st in self.stats.items():
            p = self.room.participants.get(tok)
            if p is None or st["throws"] <= 0:
                continue
            rows.append((p, st))
        rows.sort(key=lambda x: (-x[1]["points"], -x[1]["hits"], -x[1]["superHits"], x[0].order))
        return rows

    # -------------------------------------------------------------------- MC
    def start(self, now):
        if self.status == "running":
            return {"ok": False, "message": "이미 눈싸움이 진행 중이에요"}
        online = self._online()
        if not online:
            return {"ok": False, "message": "접속 중인 참가자가 없어요"}
        self.round += 1
        self.duration = int(self.options.get("duration", 20))
        self.started_at = now
        self.ends_at = now + self.duration
        self.finished_at = None
        self.stats = {}
        self._throw_times = {}
        self.throw_seq = 0
        self.recent_throws.clear()
        self.results = []
        self.team_standings = []
        self.winner_team = None
        self.mvp = None
        self.awards = {"mostHits": None, "superKing": None}
        self.status = "running"
        self.touch()
        return {"ok": True, "round": self.round, "duration": self.duration,
                "mode": "team" if self.room.team_mode else "solo"}

    def tick(self, now) -> bool:
        if self.status == "running" and self.ends_at is not None and now >= self.ends_at:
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
        if action == "finish" and self.status == "running":
            self._finish(now)
            return {"ok": True}
        if action == "next" and self.status == "done":
            return self.start(now)
        return super().handle_action(action, payload, now)

    def _look_of(self, p, idx_of):
        i = idx_of.get(p.token, 0)
        team = self._team_for(p)
        return {
            "avatar": SB_AVATARS[i % len(SB_AVATARS)],
            "color": team["color"] if team else SB_COLORS[i % len(SB_COLORS)],
        }

    def _finish(self, now):
        if self.status != "running":
            return
        self.finished_at = now
        ranked = self._ranked_stats()
        idx_of = {p.token: i for i, p in enumerate(self._online())}
        self.results = []
        for i, (p, st) in enumerate(ranked):
            self.results.append({
                "rank": i + 1,
                "token": p.token,
                "nickname": p.nickname,
                "team": self._team_for(p),
                "points": st["points"],
                "hits": st["hits"],
                "throws": st["throws"],
                "supers": st["supers"],
                "superHits": st["superHits"],
                **self._look_of(p, idx_of),
            })

        # 최다 명중 / 슈퍼 눈덩이 왕
        most_hits = None
        for p, st in ranked:
            if st["hits"] > 0 and (most_hits is None or st["hits"] > most_hits[1]["hits"]):
                most_hits = (p, st)
        if most_hits is not None:
            self.awards["mostHits"] = {
                "token": most_hits[0].token, "nickname": most_hits[0].nickname,
                "team": self._team_for(most_hits[0]), "value": most_hits[1]["hits"],
                **self._look_of(most_hits[0], idx_of),
            }
        super_king = None
        for p, st in ranked:
            if st["superHits"] > 0 and (super_king is None or st["superHits"] > super_king[1]["superHits"]):
                super_king = (p, st, "hits")
        if super_king is None:
            for p, st in ranked:
                if st["supers"] > 0 and (super_king is None or st["supers"] > super_king[1]["supers"]):
                    super_king = (p, st, "throws")
        if super_king is not None:
            self.awards["superKing"] = {
                "token": super_king[0].token, "nickname": super_king[0].nickname,
                "team": self._team_for(super_king[0]),
                "value": super_king[1]["superHits"] if super_king[2] == "hits" else super_king[1]["supers"],
                "basis": "superHits" if super_king[2] == "hits" else "supers",
                **self._look_of(super_king[0], idx_of),
            }

        self.mvp = self.results[0] if self.results and self.results[0]["points"] > 0 else None

        # 팀 순위 (팀전일 때만 의미 있음 — 개인전에서도 팀이 있으면 합산해 둔다)
        standings = []
        for idx, t in enumerate(self.room.teams):
            members = [p for p in self.room.participants.values() if p.team_id == t["id"]]
            pts = sum((self.stats.get(p.token) or self._blank_stat())["points"] for p in members)
            hits = sum((self.stats.get(p.token) or self._blank_stat())["hits"] for p in members)
            throws = sum((self.stats.get(p.token) or self._blank_stat())["throws"] for p in members)
            if not members:
                continue
            standings.append({
                **self.room.public_team(t), "total": pts, "hits": hits, "throws": throws,
                "count": len(members), "_order": idx,
            })
        if not standings:
            for idx, t in enumerate(self.room.teams):
                standings.append({
                    **self.room.public_team(t), "total": 0, "hits": 0, "throws": 0,
                    "count": 0, "_order": idx,
                })
        standings.sort(key=lambda r: (-r["total"], -r["hits"], r["_order"]))
        for i, r in enumerate(standings, 1):
            r["rank"] = i
            r.pop("_order", None)
        self.team_standings = standings
        self.winner_team = standings[0] if (self.room.team_mode and standings) else None

        self.status = "done"
        self.touch()

    # ---------------------------------------------------------------- player
    def handle_input(self, player, data, now):
        typ = data.get("type")
        if typ != "throw":
            return {"ok": False, "error": "unknown_input"}
        if self.status != "running":
            return {"ok": False, "error": "not_running", "message": "지금은 던질 수 없어요"}
        raw = data.get("chargeMs")
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            return {"ok": False, "error": "bad_charge", "message": "충전 시간이 올바르지 않아요"}
        charge = max(0, min(CHARGE_MAX_MS, int(round(float(raw)))))
        last = self._throw_times.get(player.token, -1e9)
        if now - last < COOLDOWN:
            return {"ok": False, "error": "too_fast",
                    "message": "눈덩이를 조금 천천히 던져 주세요!",
                    "retryIn": round(COOLDOWN - (now - last), 2)}
        self._throw_times[player.token] = now

        kind, pts, acc = evaluate_charge(charge)
        pct = min(150.0, charge / CHARGE_FULL_MS * 100.0)
        st = self._stat(player)
        st["throws"] += 1
        target = None
        hit = False
        gained = 0
        if kind == "crumble":
            st["crumble"] += 1
            st["misses"] += 1
        else:
            target = self._pick_target(player)
            hit = self._rng.random() < acc
            if kind == "weak":
                st["weak"] += 1
            if kind == "super":
                st["supers"] += 1
            if hit:
                st["hits"] += 1
                st["points"] += pts
                gained = pts
                if kind == "super":
                    st["superHits"] += 1
                reason = "눈싸움 슈퍼 눈덩이 명중" if kind == "super" else "눈싸움 눈덩이 명중"
                self.room.add_score(player, pts, reason, now)
            else:
                st["misses"] += 1

        self.throw_seq += 1
        team = self._team_for(player)
        target_public = None
        if target is not None:
            target_public = {"token": target.token, "nickname": target.nickname, "team": self._team_for(target)}
        event = {
            "seq": self.throw_seq,
            "ts": ms(now),
            "token": player.token,
            "nickname": player.nickname,
            "team": team,
            "color": team["color"] if team else None,
            "target": target_public,
            "kind": kind,
            "pct": round(pct, 1),
            "chargeMs": charge,
            "hit": hit,
            "points": gained,
            "miss": bool(kind != "crumble" and not hit),
        }
        self.recent_throws.append(event)
        self.touch()
        return {
            "ok": True, "kind": kind, "hit": hit, "points": gained, "chargeMs": charge,
            "pct": round(pct, 1), "seq": self.throw_seq,
            "targetNickname": target.nickname if target else None,
            "points_total": st["points"], "hits": st["hits"], "throws": st["throws"],
            "supers": st["supers"], "superHits": st["superHits"], "cooldownMs": int(COOLDOWN * 1000),
        }

    # ---------------------------------------------------------------- states
    def _base_state(self):
        return {
            "status": self.status,
            "round": self.round,
            "duration": self.duration,
            "mode": "team" if self.room.team_mode else "solo",
            "startedAt": ms(self.started_at),
            "endsAt": ms(self.ends_at) if self.status == "running" else None,
            "goldMin": GOLD_MIN_PCT,
            "goldMax": GOLD_MAX_PCT,
            "chargeFullMs": CHARGE_FULL_MS,
            "chargeMaxMs": CHARGE_MAX_MS,
            "cooldownMs": int(COOLDOWN * 1000),
            "normalPoints": NORMAL_POINTS,
            "superPoints": SUPER_POINTS,
            "weakPoints": WEAK_POINTS,
            "seq": self.throw_seq,
        }

    def get_host_state(self, now):
        st = self._base_state()
        online = self._online()
        st["actors"] = [self._actor_public(p, i) for i, p in enumerate(online[:16])]
        st["actorCount"] = len(online)
        st["recentThrows"] = list(self.recent_throws)[-12:]
        st["totalThrows"] = self.throw_seq
        st["teams"] = [self.room.public_team(t) for t in self.room.teams] if self.room.team_mode else []
        if self.status == "done":
            st["results"] = self.results[:12]
            st["resultsTotal"] = len(self.results)
            st["teamStandings"] = self.team_standings
            st["winnerTeam"] = self.winner_team
            st["mvp"] = self.mvp
            st["awards"] = self.awards
        else:
            st["results"] = []
            st["teamStandings"] = []
            st["winnerTeam"] = None
            st["mvp"] = None
            st["awards"] = {"mostHits": None, "superKing": None}
        return st

    def get_player_public(self, now):
        st = self._base_state()
        if self.status == "done":
            st["results"] = [
                {"rank": r["rank"], "nickname": r["nickname"], "points": r["points"],
                 "hits": r["hits"], "team": r["team"]}
                for r in self.results[:8]
            ]
            st["winnerTeam"] = self.winner_team
            st["mvp"] = self.mvp
            st["awards"] = self.awards
            st["teamStandings"] = [
                {"rank": t["rank"], "id": t["id"], "name": t["name"], "color": t["color"],
                 "textColor": t["textColor"], "total": t["total"], "hits": t["hits"]}
                for t in self.team_standings
            ]
        return st

    def get_player_state(self, player, now):
        st = self.stats.get(player.token) or self._blank_stat()
        ranked = self._ranked_stats()
        rank_now = None
        for i, (p, s) in enumerate(ranked, 1):
            if p.token == player.token:
                rank_now = i
                break
        me = {
            "throws": st["throws"],
            "hits": st["hits"],
            "misses": st["misses"],
            "supers": st["supers"],
            "superHits": st["superHits"],
            "weak": st["weak"],
            "crumble": st["crumble"],
            "points": st["points"],
            "score": st["points"],
            "rankNow": rank_now,
            "rank": None,
            "won": False,
            "mePoints": st["points"],
        }
        if self.status == "done":
            res = next((r for r in self.results if r["token"] == player.token), None)
            me["rank"] = res["rank"] if res else None
            me["rankNow"] = me["rank"]
            me["mePoints"] = res["points"] if res else 0
            if self.room.team_mode and self.winner_team is not None:
                me["won"] = bool(player.team_id == self.winner_team["id"] and self.winner_team["total"] > 0)
                me["teamWon"] = bool(player.team_id == self.winner_team["id"])
            else:
                me["won"] = bool(me["rank"] == 1 and me["mePoints"] > 0)
        return me

    def get_controls(self, now):
        if self.status == "idle":
            return [{"id": "start", "label": "❄️ 눈싸움 시작!", "action": "start", "style": "primary"}]
        if self.status == "running":
            return [{"id": "finish", "label": "⏹ 지금 마감", "action": "finish", "style": "ghost"}]
        if self.status == "done":
            return [{"id": "start", "label": "🔁 다시 하기", "action": "start", "style": "primary"}]
        return [{"id": "start", "label": "❄️ 눈싸움 시작!", "action": "start", "style": "primary"}]
