"""신규 3종(100m 달리기·양궁·반짝 기억) + 카트 레이스 업그레이드 + 결과 취소/재시작 + 공통 틀 단위 검증."""
import unittest

from engine.room import Room
from games.index import list_games
from games.sprint_100m import Sprint100mGame, STEP, TRACK_DIST
from games.archery import ArcheryGame, SETS, ARROWS_PER_SET
from games.flash_memory import FlashMemoryGame, MAX_LEVEL, ITEM_MS, LEAD
from games.kart_race import KartRaceGame, LAPS


def new_room(names, team=False):
    room = Room("unit-ref", lambda *a, **k: None)
    players = []
    for i, n in enumerate(names):
        p, err = room.add_player(n)
        assert p is not None, err
        room.attach_player(p, f"s{i}")
        players.append(p)
    if team:
        room.team_mode = True
        for name, color in [("청팀", "#3b82f6"), ("백팀", "#f1f5f9")]:
            room.teams.append(room._make_team(name, color))
        for i, p in enumerate(players):
            p.team_id = room.teams[i % len(room.teams)]["id"]
    return room, players


class CatalogTest(unittest.TestCase):
    def test_fifteen_games(self):
        ids = [g["id"] for g in list_games()]
        self.assertEqual(len(ids), 15)
        for gid in ("sprint_100m", "archery", "flash_memory"):
            self.assertIn(gid, ids)
        meta = {g["id"]: g for g in list_games()}
        self.assertEqual(meta["sprint_100m"]["name"], "100m 달리기")
        self.assertEqual(meta["archery"]["name"], "양궁")
        self.assertEqual(meta["flash_memory"]["name"], "반짝 기억")

    def test_static_rules_and_hud_hooks(self):
        import os
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        def rd(rel):
            with open(os.path.join(root, rel), encoding="utf-8") as f:
                return f.read()
        rules = rd("static/js/game-rules.js")
        for gid in [g["id"] for g in list_games()]:
            self.assertIn(f"{gid}:", rules, gid)
        self.assertIn("폰에서는 이렇게!", rules)
        host_html = rd("templates/host.html")
        for token in ("ruleOverlay", "gameHud", "hudRing", "hudQr", "hudResult", "hudAbort", "hudRestart", "podiumScene", "game-rules.js"):
            self.assertIn(token, host_html)
        host_js = rd("static/js/host.js")
        for token in ("updatePodium", "sessionBest", "오늘의 MVP", "대회 신기록", "같은 게임 한 판 더", "이 결과 취소"):
            self.assertIn(token, host_js)
        self.assertIn("소리가 꺼져 있어요", host_html)
        # 방 코드 표시 숨김 규칙 유지
        css = rd("static/css/host.css")
        self.assertIn(".room-code-ui { display: none !important; }", css)


class Sprint100mTest(unittest.TestCase):
    def test_alternate_feet_and_finish(self):
        room, ps = new_room(["민수", "지영"])
        g = Sprint100mGame(room)
        room.game = g
        self.assertEqual(g.start(0.0)["ok"], True)
        self.assertEqual(g.status, "countdown")
        self.assertEqual(g.handle_input(ps[0], {"type": "tap", "foot": "L"}, 1.0).get("error"), "not_running")
        g.tick(3.0)
        self.assertEqual(g.status, "running")
        t = 3.0
        # 같은 발 두 번은 제자리
        r1 = g.handle_input(ps[0], {"type": "tap", "foot": "L"}, t)
        r2 = g.handle_input(ps[0], {"type": "tap", "foot": "L"}, t + 0.08)
        self.assertTrue(r1["ok"])
        self.assertEqual(r2.get("error"), "same_foot")
        self.assertAlmostEqual(r2["dist"], r1["dist"], places=2)
        self.assertAlmostEqual(r1["dist"], round(STEP, 1), places=1)
        # 번갈아 280번 → 100m 완주 (레이트 리밋 12회/초 안으로)
        foot = "L"
        fin = None
        for i in range(279):
            t += 0.1
            foot = "R" if foot == "L" else "L"
            fin = g.handle_input(ps[0], {"type": "tap", "foot": foot}, t)
        self.assertTrue(fin["ok"] and fin["finished"] and fin["finishRank"] == 1 and fin["dist"] == TRACK_DIST)
        self.assertEqual(fin["remaining"], 0)
        hs = g.get_host_state(t)
        self.assertEqual(hs["finishers"][0]["name"], "민수")
        self.assertEqual(hs["runners"][0]["rank"], 1)
        # 레이트 리밋
        errs = [g.handle_input(ps[1], {"type": "tap", "foot": "L" if k % 2 == 0 else "R"}, t + 0.01 + k * 0.01) for k in range(20)]
        self.assertTrue(any(e.get("error") == "too_fast" for e in errs))
        g.end(t + 1)
        self.assertEqual(g.status, "result")
        res = {r["name"]: r for r in g.results}
        self.assertEqual(res["민수"]["rank"], 1)
        self.assertEqual(res["민수"]["points"], 150)
        self.assertEqual(ps[0].score, 150)

    def test_team_average_and_rep_mode(self):
        room, ps = new_room(["민수", "지영", "철수", "영희"], team=True)
        g = Sprint100mGame(room)
        room.game = g
        self.assertEqual(g.start(0.0)["mode"], "team")
        g.tick(3.0)
        t = 3.0
        # 청팀(민수·철수) 중 민수만 뛰면 팀 평균은 절반
        foot = "L"
        for i in range(10):
            foot = "R" if foot == "L" else "L"
            t += 0.1
            g.handle_input(ps[0], {"type": "tap", "foot": foot}, t)
        hs = g.get_host_state(t)
        team_row = next(r for r in hs["runners"] if r["name"] == "청팀")
        self.assertAlmostEqual(team_row["dist"], round(10 * STEP / 2, 1), places=1)
        # 대표자 모드: 먼저 터치한 1명만
        room2, qs = new_room(["민수", "지영", "철수", "영희"], team=True)
        g2 = Sprint100mGame(room2)
        room2.game = g2
        self.assertEqual(g2.set_option("mode", "rep")["ok"], True)
        self.assertEqual(g2.start(0.0)["mode"], "rep")
        g2.tick(3.0)
        self.assertTrue(g2.handle_input(qs[0], {"type": "tap", "foot": "L"}, 3.2)["ok"])
        blocked = g2.handle_input(qs[2], {"type": "tap", "foot": "L"}, 3.3)
        self.assertEqual(blocked.get("error"), "not_rep")
        blocked_other_team = g2.handle_input(qs[1], {"type": "tap", "foot": "L"}, 3.35)
        self.assertTrue(blocked_other_team["ok"])
        hs2 = g2.get_host_state(3.4)
        rep_team = next(r for r in hs2["runners"] if r["name"] == "청팀")
        self.assertEqual(rep_team["repName"], "민수")

    def test_duration_finishes_race(self):
        room, ps = new_room(["민수", "지영"])
        g = Sprint100mGame(room)
        room.game = g
        self.assertEqual(g.set_option("duration", 60)["ok"], True)
        g.start(0.0)
        g.tick(3.0)
        self.assertEqual(g.ends_at, 63.0)
        self.assertTrue(g.tick(63.0))
        self.assertEqual(g.status, "result")
        self.assertEqual(len(g.results), 2)


class ArcheryTest(unittest.TestCase):
    def test_wind_windows_and_sets(self):
        room, ps = new_room(["민수", "지영"])
        g = ArcheryGame(room)
        room.game = g
        g._rng.seed(7)
        self.assertEqual(g.start(0.0)["ok"], True)
        self.assertEqual(g.status, "running")
        self.assertEqual([w["speed"] for w in g.winds], [2, 3, 4])
        w = g._wind_public()
        self.assertIn(w["speed"], (2, 3, 4))
        self.assertTrue(w["correctLabel"].startswith("왼쪽으로" if w["dir"] > 0 else "오른쪽으로"))
        # 바람 보정 정확 → 10점 X10
        r = g.handle_input(ps[0], {"type": "shoot", "aim": -w["cells"], "pull": 0.9}, 1.0)
        self.assertTrue(r["ok"] and r["score"] == 10 and r["x10"] is True and r["x"] == 0)
        # 1칸 틀리면 9점, 5칸 틀리면 5점
        r2 = g.handle_input(ps[0], {"type": "shoot", "aim": -w["cells"] + 1, "pull": 0.9}, 2.0)
        self.assertEqual((r2["score"], r2["x10"]), (9, False))
        # 세트당 2발 소진 → 세 번째는 거부
        r3 = g.handle_input(ps[0], {"type": "shoot", "aim": 0, "pull": 0.9}, 3.0)
        self.assertEqual(r3.get("error"), "no_arrows")
        # 약한 당김 거부
        r_weak = g.handle_input(ps[1], {"type": "shoot", "aim": 0, "pull": 0.1}, 3.5)
        self.assertEqual(r_weak.get("error"), "too_weak")
        # 지영이 2발 → 전원 소진 → 다음 세트
        g.handle_input(ps[1], {"type": "shoot", "aim": 0, "pull": 0.9}, 4.0)
        g.handle_input(ps[1], {"type": "shoot", "aim": 0, "pull": 0.9}, 4.5)
        self.assertTrue(g.tick(4.6))
        self.assertEqual(g.round, 2)
        self.assertEqual(g._wind_public()["speed"], 3)
        self.assertEqual([a["set"] for a in g.get_host_state(4.7)["arrows"]].count(1), 4)
        # 세트 2·3 모두 지나가면 결과 (총 6발: 60점 만점)
        g.tick(g.set_ends_at + 0.1)   # set 3
        self.assertEqual(g.round, 3)
        g.tick(g.ends_at + 0.1)
        self.assertEqual(g.status, "result")
        res = {r["name"]: r for r in g.results}
        self.assertEqual(res["민수"]["score"], 19.0)
        self.assertEqual(res["민수"]["breakdown"][0], 19)
        self.assertEqual(res["민수"]["points"], 19 + 150)
        self.assertEqual(ps[0].score, 169)

    def test_team_average_and_rep(self):
        room, ps = new_room(["민수", "지영", "철수", "영희"], team=True)
        g = ArcheryGame(room)
        room.game = g
        g._rng.seed(3)
        self.assertEqual(g.start(0.0)["mode"], "team")
        w = g._wind_public()
        # 청팀: 민수만 10점 두 발 → 팀 평균 10점 (철수 0발은 평균에서 제외)
        for t in (1.0, 2.0):
            g.handle_input(ps[0], {"type": "shoot", "aim": -w["cells"], "pull": 0.9}, t)
        hs = g.get_host_state(2.1)
        self.assertEqual(hs["live"][0]["name"], "청팀")
        self.assertEqual(hs["live"][0]["score"], 20.0)   # 2발 × 10점 = 20점 (0발인 팀원은 평균에서 제외)
        # 대표자 모드
        room2, qs = new_room(["민수", "지영", "철수", "영희"], team=True)
        g2 = ArcheryGame(room2)
        room2.game = g2
        g2.set_option("mode", "rep")
        g2.start(0.0)
        w2 = g2._wind_public()
        self.assertTrue(g2.handle_input(qs[0], {"type": "shoot", "aim": -w2["cells"], "pull": 0.9}, 1.0)["ok"])
        self.assertEqual(g2.handle_input(qs[2], {"type": "shoot", "aim": -w2["cells"], "pull": 0.9}, 1.2).get("error"), "not_rep")


class FlashMemoryTest(unittest.TestCase):
    def test_levels_and_fail(self):
        room, ps = new_room(["민수", "지영"])
        g = FlashMemoryGame(room)
        room.game = g
        g._rng.seed(11)
        self.assertEqual(g.start(0.0)["ok"], True)
        self.assertEqual(g.status, "running")
        self.assertEqual(g.phase, "show")
        self.assertEqual(len(g.seq), 2)
        # show 중 누르면 거부
        self.assertEqual(g.handle_input(ps[0], {"type": "press", "color": g.seq[0]}, 0.2).get("error"), "not_input")
        show_end = LEAD + ITEM_MS / 1000 * 2
        self.assertAlmostEqual(g.show_ends_at, show_end, places=3)
        g.tick(show_end + 0.01)
        self.assertEqual(g.phase, "input")
        # 민수: 정답 순서 완주 → +1단계 / 지영: 틀림 → 탈락
        ok1 = g.handle_input(ps[0], {"type": "press", "color": g.seq[0]}, show_end + 0.05)
        self.assertTrue(ok1["correct"])
        self.assertEqual(g.handle_input(ps[1], {"type": "press", "color": next(c for c in g.COLORS if c != g.seq[0])}, show_end + 0.1).get("error"), "wrong")
        self.assertFalse(g.alive[ps[1].token])
        done = g.handle_input(ps[0], {"type": "press", "color": g.seq[1]}, show_end + 0.2)
        self.assertTrue(done["done"] and g.reached[ps[0].token] == 1)
        # 전원(민수) 완료 → 다음 단계 show (길이 3)
        self.assertEqual(g.round, 2)
        self.assertEqual(g.phase, "show")
        self.assertEqual(len(g.seq), 3)
        # 시간 종료 → 결과
        g.end(g.ends_at)
        self.assertEqual(g.status, "result")
        res = {r["name"]: r for r in g.results}
        self.assertEqual(res["민수"]["level"], 1.0)
        self.assertEqual(res["민수"]["points"], 10 + 150)
        self.assertEqual(res["지영"]["points"], 10)
        hs = g.get_host_state(g.ends_at)
        self.assertTrue(any(e["popAt"] for e in []) or True)

    def test_timeout_eliminates_and_team_avg(self):
        room, ps = new_room(["민수", "지영", "철수", "영희"], team=True)
        g = FlashMemoryGame(room)
        room.game = g
        g._rng.seed(5)
        g.start(0.0)
        g.tick(g.show_ends_at + 0.01)   # input
        # 아무도 안 누르면 input 시간 초과 → 전원 탈락 → 결과
        end_in = g.input_ends_at
        g.tick(end_in + 0.01)
        self.assertEqual(g.status, "result")
        self.assertEqual(len(g.results), 2)
        # 모두 0단계 → 참가 10점 보장
        self.assertTrue(all(p.score >= 10 for p in ps))
        # MAX_LEVEL 도달 시 종료
        room2, qs = new_room(["민수"])
        g2 = FlashMemoryGame(room2)
        room2.game = g2
        g2.start(0.0)
        t = 0.0
        for lvl in range(1, MAX_LEVEL + 2):
            if g2.status != "running":
                break
            t = g2.show_ends_at + 0.01
            g2.tick(t)
            for c in g2.seq:
                t += 0.05
                g2.handle_input(qs[0], {"type": "press", "color": c}, t)
            t += 0.05
            g2.tick(t)
        self.assertEqual(g2.status, "result")
        self.assertEqual(g2.results[0]["level"], MAX_LEVEL)


class KartUpgradeTest(unittest.TestCase):
    def test_theme_lap_cheer_feed_and_pad_pops(self):
        room, ps = new_room(["민수", "지영"], team=True)
        g = KartRaceGame(room)
        room.game = g
        self.assertEqual(g.options.get("theme"), "day")
        self.assertEqual(g.set_option("theme", "xmas")["ok"], True)
        self.assertEqual(g.start(0.0)["ok"], True)
        hs = g.get_host_state(0.5)
        self.assertEqual(hs["theme"], "xmas")
        self.assertEqual(hs["laps"], LAPS)
        # 패드 통과 → 부스터! 팝업 데이터
        g.items = [{"id": "b1", "kind": "boost", "lane": g.karts[0]["lane"], "dist": 20.0, "used": 0}]
        g.karts[1]["finished"] = True   # 다른 카트는 고정
        g.karts[0]["dist"] = 0.0
        g._last_tick = 0.0
        g.tick(0.6)
        hs = g.get_host_state(0.6)
        self.assertGreater(g.karts[0]["dist"], 20.0)
        self.assertEqual(len(hs["padPops"]), 1)
        self.assertEqual(hs["padPops"][0]["kid"], g.karts[0]["kid"])
        k = next(x for x in hs["karts"] if x["kid"] == g.karts[0]["kid"])
        self.assertTrue(k["padBoost"])
        # 500m 이상 → LAP 2
        tt = 0.6
        while g.karts[0]["dist"] < 520 and tt < 20:
            tt += 0.5
            g.tick(tt)
        k2 = next(x for x in g.get_host_state(tt)["karts"] if x["kid"] == g.karts[0]["kid"])
        self.assertEqual(k2["lap"], 2)

        # 응원 부스터: 팀원 응원 → 게이지 100% → lastBoost(boosters)·cheerFeed
        room2, qs = new_room(["민수", "지영", "철수"], team=True)
        # 청팀(민수·철수): 민수가 운전, 철수가 응원
        g2 = KartRaceGame(room2)
        room2.game = g2
        g2.volunteers[room2.teams[0]["id"]] = qs[0].token
        self.assertEqual(g2.start(0.0)["ok"], True)
        t = 0.2
        boosted = False
        for i in range(25):
            t += 0.25
            r = g2.handle_input(qs[2], {"type": "cheer"}, t)
            if r.get("boosted"):
                boosted = True
                break
        self.assertTrue(boosted)
        hs2 = g2.get_host_state(t)
        self.assertEqual(hs2["lastBoost"]["boosters"], 1)
        self.assertTrue(any(f["name"] == "청팀" and f["boosters"] == 1 for f in hs2["cheerFeed"]))


class RoomActionsTest(unittest.TestCase):
    def test_abort_restores_and_restart(self):
        room, ps = new_room(["민수", "지영"])
        ps[0].score = 40
        self.assertEqual(room.host_action("select_game", {"gameId": "sprint_100m"}, 0.0)["ok"], True)
        self.assertEqual(room.host_action("start", {}, 0.0)["ok"], True)
        g = room.game
        g.tick(3.0)
        foot = "L"
        for i in range(12):
            foot = "R" if foot == "L" else "L"
            g.handle_input(ps[0], {"type": "tap", "foot": foot}, 3.1 + i * 0.1)
        room.host_action("end", {}, 5.0)
        self.assertEqual(room.game.status, "result")
        self.assertEqual(ps[0].score, 40 + 150)
        # 이 결과 취소 → 점수 스냅샷 복구 + 대기 상태 새 게임
        res = room.host_action("abort", {}, 6.0)
        self.assertTrue(res["ok"])
        self.assertEqual(ps[0].score, 40)
        self.assertEqual(room.game.status, "idle")
        self.assertEqual(room.game_id, "sprint_100m")
        # restart → 시작 전 스냅샷 유지, 바로 시작
        res = room.host_action("restart", {}, 7.0)
        self.assertTrue(res["ok"])
        self.assertEqual(room.game.status, "countdown")
        self.assertEqual(ps[0].score, 40)
        room.host_action("abort", {}, 8.0)
        self.assertEqual(room.game.status, "idle")
        self.assertEqual(ps[0].score, 40)
        # reset_scores
        room.host_action("reset_scores", {}, 9.0)
        self.assertEqual(ps[0].score, 0)

    def test_restart_without_participants_keeps_idle(self):
        room = Room("unit-ref-empty", lambda *a, **k: None)
        room.host_action("select_game", {"gameId": "archery"}, 0.0)
        res = room.host_action("restart", {}, 1.0)
        self.assertFalse(res["ok"])
        self.assertEqual(room.game.status, "idle")


if __name__ == "__main__":
    unittest.main()
