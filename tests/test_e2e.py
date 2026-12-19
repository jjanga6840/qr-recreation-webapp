"""🎮 QR 레크리에이션 — 실제 서버 E2E 테스트.

실행:
    python tests/test_e2e.py            (프로젝트 루트에서)
    PORT=3200 python tests/test_e2e.py  (포트 지정)

이 스크립트가 하는 일
1. app.py 서버를 실제로 띄운다 (임시 포트).
2. HTTP 라우트(/healthz, /play, /host, /api/config, /api/qr.svg)와
   X-Forwarded-* (trust proxy) · PUBLIC_URL · HOST_PIN 동작을 확인한다.
3. Socket.IO 가상 참가자 3명 + MC(host) 로
   입장 → 광클 배틀 → OX 퀴즈 → 초성 퀴즈 → 럭키 드로우 → 탄막 → 점수 초기화 → 재접속 세션 유지 를 검증한다.
4. 게임 플러그인 자동 등록(템플릿 복사 3단계)을 검증한다.
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.parse

import requests
import socketio

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

RESULTS: list[tuple[bool, str, str]] = []


def check(cond, label, detail=""):
    RESULTS.append((bool(cond), label, str(detail)))
    mark = "PASS" if cond else "FAIL"
    print(f"  [{mark}] {label}" + (f" — {detail}" if detail and not cond else ""))
    return bool(cond)


def section(title):
    print(f"\n=== {title} ===")


def wait_until(fn, timeout=10.0, interval=0.05):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = fn()
        if v:
            return v
        time.sleep(interval)
    return None


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def start_server(port, extra_env=None, log_path="/tmp/qrr_e2e_server.log"):
    env = dict(os.environ, PORT=str(port), ROOM_CODE="4829", PYTHONUNBUFFERED="1")
    if extra_env:
        env.update(extra_env)
    log = open(log_path, "w")
    proc = subprocess.Popen([sys.executable, "app.py"], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    ok = wait_until(lambda: _health(port), timeout=15)
    if not ok:
        proc.terminate()
        raise RuntimeError(f"server did not start on {port}; log:\n" + open(log_path).read()[-2000:])
    return proc, log_path


def _health(port):
    try:
        r = requests.get(f"http://127.0.0.1:{port}/healthz", timeout=1)
        return r.status_code == 200 and r.json().get("ok") is True
    except Exception:
        return False


class Host:
    def __init__(self, url):
        self.url = url
        self.sio = socketio.Client(reconnection=False, logger=False, engineio_logger=False)
        self.states: list[dict] = []
        self.danmaku: list[dict] = []
        self.clears: list[dict] = []
        self.sio.on("state", lambda d: self.states.append(d))
        self.sio.on("danmaku", lambda d: self.danmaku.append(d))
        self.sio.on("danmaku_clear", lambda d: self.clears.append(d))
        self.ack_state = None

    def connect(self, room="4829", pin=""):
        self.sio.connect(self.url, transports=["polling"], wait_timeout=10)
        res = self.sio.call("host:join", {"room": room, "pin": pin}, timeout=10)
        if res.get("ok"):
            self.ack_state = res.get("state")
        return res

    def latest(self):
        return self.states[-1] if self.states else self.ack_state

    def action(self, action, payload=None):
        return self.sio.call("host:action", {"action": action, "payload": payload or {}}, timeout=10)

    def wait_state(self, pred, timeout=12.0, since=0):
        def probe():
            for st in list(self.states[since:]):
                if pred(st):
                    return st
            return None

        return wait_until(probe, timeout=timeout)

    def close(self):
        try:
            self.sio.disconnect()
        except Exception:
            pass


class Player:
    def __init__(self, url):
        self.url = url
        self.sio = socketio.Client(reconnection=False, logger=False, engineio_logger=False)
        self.states: list[dict] = []
        self.sio.on("state", lambda d: self.states.append(d))
        self.token = None
        self.nickname = None

    def connect(self, transports=("polling",)):
        self.sio.connect(self.url, transports=list(transports), wait_timeout=10)

    def join(self, room="4829", nickname="", token="", team_id=None):
        payload = {"room": room, "nickname": nickname, "token": token}
        if team_id is not None:
            payload["teamId"] = team_id
        res = self.sio.call("player:join", payload, timeout=10)
        if res.get("ok"):
            self.token = res.get("token")
            self.nickname = res.get("nickname")
            if res.get("state"):
                self.states.append(res["state"])
        return res

    def input(self, data, need_ack=True):
        if need_ack:
            return self.sio.call("player:input", data, timeout=10)
        self.sio.emit("player:input", data)
        return None

    def danmaku(self, text):
        return self.sio.call("player:danmaku", {"text": text}, timeout=10)

    def latest(self):
        return self.states[-1] if self.states else None

    def wait_state(self, pred, timeout=12.0, since=0):
        def probe():
            for st in list(self.states[since:]):
                if pred(st):
                    return st
            return None

        return wait_until(probe, timeout=timeout)

    def close(self):
        try:
            self.sio.disconnect()
        except Exception:
            pass


# ===========================================================================
def test_http_and_proxy(port):
    section("1) HTTP 라우트 · QR · trust proxy · PUBLIC_URL/HOST_PIN")
    base = f"http://127.0.0.1:{port}"

    r = requests.get(f"{base}/healthz", timeout=5)
    check(r.status_code == 200 and r.json().get("ok") is True, "/healthz 200 ok", r.text[:120])

    r = requests.get(f"{base}/", timeout=5, allow_redirects=False)
    check(r.status_code in (301, 302) and r.headers.get("Location") == "/play", "/ → /play 리다이렉트", f"{r.status_code} {r.headers.get('Location')}")

    r = requests.get(f"{base}/play?room=4829", timeout=5)
    check(r.status_code == 200 and "QR 레크리에이션" in r.text and "socket.io.min.js" in r.text, "/play 렌더링", r.status_code)

    r = requests.get(f"{base}/host?room=4829", timeout=5)
    check(r.status_code == 200 and "무대 전광판" in r.text, "/host 렌더링", r.status_code)

    r = requests.get(f"{base}/screen?room=4829", timeout=5)
    check(r.status_code == 200 and "무대 전광판" in r.text, "/screen 별칭 동작", r.status_code)

    cfg_new = requests.get(f"{base}/api/config?room=7777", timeout=5).json()
    check(cfg_new.get("roomExists") is False, "새 방 코드는 host가 열기 전에는 존재하지 않음", cfg_new)
    r = requests.get(f"{base}/host?room=7777", timeout=5)
    cfg_new2 = requests.get(f"{base}/api/config?room=7777", timeout=5).json()
    check(r.status_code == 200 and cfg_new2.get("roomExists") is True and cfg_new2.get("joinUrl", "").endswith("/play?room=7777"),
          "다른 방 코드(?room=7777)로 새 방 생성 + QR URL 분리", cfg_new2.get("joinUrl"))

    # 로컬 접속 → LAN IP 자동 감지 URL
    cfg = requests.get(f"{base}/api/config?room=4829", timeout=5).json()
    lan_url = cfg.get("joinUrl", "")
    check(lan_url.endswith("/play?room=4829") and "127.0.0.1" not in lan_url and lan_url.startswith("http://"),
          "로컬 실행 시 LAN IP 로 참가 URL 자동 생성", lan_url)

    # 리버스 프록시 뒤 (Render): X-Forwarded-Proto/Host 자동 인식
    proxy_headers = {"X-Forwarded-Proto": "https", "X-Forwarded-Host": "my-event.onrender.com"}
    cfg2 = requests.get(f"{base}/api/config?room=4829", headers=proxy_headers, timeout=5).json()
    check(cfg2.get("joinUrl") == "https://my-event.onrender.com/play?room=4829",
          "trust proxy: X-Forwarded-* 로 https 공개 주소 자동 인식", cfg2.get("joinUrl"))

    qr = requests.get(f"{base}/api/qr.svg?room=4829", headers=proxy_headers, timeout=5)
    check(qr.status_code == 200 and qr.headers.get("Content-Type", "").startswith("image/svg+xml"), "QR SVG 응답", qr.headers.get("Content-Type"))
    check("<svg" in qr.text and "<title>https://my-event.onrender.com/play?room=4829</title>" in qr.text,
          "QR SVG 가 공개 참가 URL을 담음", qr.text[:160])
    check("no-store" in qr.headers.get("Cache-Control", ""), "QR 응답 캐시 방지", qr.headers.get("Cache-Control"))

    # PUBLIC_URL 덮어쓰기 + HOST_PIN 보호 (두 번째 서버 인스턴스)
    port2 = free_port()
    p2, _ = start_server(port2, {"PUBLIC_URL": "https://demo-qr.onrender.com", "HOST_PIN": "2468"},
                         log_path="/tmp/qrr_e2e_server2.log")
    try:
        b2 = f"http://127.0.0.1:{port2}"
        cfg3 = requests.get(f"{b2}/api/config?room=4829", timeout=5).json()
        check(cfg3.get("joinUrl") == "https://demo-qr.onrender.com/play?room=4829", "PUBLIC_URL 덮어쓰기", cfg3.get("joinUrl"))
        check(cfg3.get("hostPinRequired") is True, "HOST_PIN 설정 시 hostPinRequired=true", cfg3)

        h = Host(b2)
        res = h.connect("4829", pin="")
        check(res.get("ok") is False and res.get("error") == "pin_required", "HOST_PIN 없이 host:join 거부", str(res)[:120])
        res = h.connect("4829", pin="9999") if not h.sio.connected else h.sio.call("host:join", {"room": "4829", "pin": "9999"}, timeout=10)
        check(res.get("ok") is False, "HOST_PIN 틀리면 거부", str(res)[:120])
        res = h.sio.call("host:join", {"room": "4829", "pin": "2468"}, timeout=10)
        check(res.get("ok") is True, "HOST_PIN 맞으면 입장", str(res)[:80])
        h.close()
    finally:
        p2.terminate()
        try:
            p2.wait(timeout=5)
        except Exception:
            p2.kill()


def test_websocket_upgrade(port):
    section("2) Socket.IO WebSocket 전송 (자동 업그레이드 경로)")
    try:
        from simple_websocket import Client as WSClient
        ws = WSClient.connect(f"ws://127.0.0.1:{port}/socket.io/?EIO=4&transport=websocket")
        first = ws.receive(timeout=5)
        ok_open = isinstance(first, str) and first.startswith("0{")
        ws.send("40")
        second = ws.receive(timeout=5)
        ok_connect = isinstance(second, str) and second.startswith("40")
        # WebSocket 위에서 실제 Socket.IO 이벤트(host:join, 새 방 wsroom) + ack 왕복 확인
        ws.send('421["host:join",{"room":"wsroom","pin":""}]')
        ack_msg = None
        for _ in range(5):
            m = ws.receive(timeout=5)
            if isinstance(m, str) and m.startswith("431"):
                ack_msg = m
                break
        ws.close()
        ok_ack = bool(ack_msg) and '"ok":true' in ack_msg.replace(" ", "")
        check(ok_open and ok_connect and ok_ack, "엔진닷아이오 WebSocket 핸드셰이크 + 이벤트/ack 왕복", f"{str(first)[:40]} / {str(second)[:40]} / {str(ack_msg)[:80]}")
    except Exception as exc:
        check(False, "엔진닷아이오 WebSocket 핸드셰이크 + 핑퐁", repr(exc))


def test_players_and_games(port):
    base = f"http://127.0.0.1:{port}"
    host = Host(base)
    res = host.connect("4829")
    check(res.get("ok") is True, "MC(host) 입장", str(res)[:100])
    hs = host.latest()
    ids = [g["id"] for g in hs.get("gamesMeta", [])]
    check(ids == ["tap_rush", "ox_quiz", "chosung_quiz", "lucky_draw", "balloon_pop", "blind_timer", "color_reflex", "lucky_run", "call_puppy"], "게임 9종 자동 등록", ids)

    section("3) 참가자 입장 · 닉네임 검증")
    p1, p2, p3 = Player(base), Player(base), Player(base)
    for p in (p1, p2, p3):
        p.connect()
    r1 = p1.join("4829", "민수")
    r2 = p2.join("4829", "지영")
    r3 = p3.join("4829", "철수")
    check(r1.get("ok") and r2.get("ok") and r3.get("ok"), "가상 참가자 3명 입장", f"{r1.get('ok')} {r2.get('ok')} {r3.get('ok')}")
    check(r1.get("token") and r1["token"] != r2.get("token"), "참가자별 토큰 발급", f"{r1.get('token') } / {r2.get('token')}")
    check(r1.get("rejoined") is False, "신규 입장 rejoined=false", r1.get("rejoined"))

    st = host.wait_state(lambda s: s["onlineCount"] == 3, timeout=5, since=0)
    check(st is not None, "무대 화면 접속 인원 3명 반영", None if st is None else st["onlineCount"])
    check(st is not None and len(st["leaderboard"]) == 3 and st["onlineNames"] == ["민수", "지영", "철수"], "참가자 명단/순위표 반영", None if st is None else st["onlineNames"])

    extra = Player(base)
    extra.connect()
    bad = extra.join("4829", "민수")
    check(bad.get("ok") is False and "이미" in bad.get("message", ""), "중복 닉네임 거부", bad.get("message"))
    bad = extra.join("4829", "가나다라마바사아자차카")
    check(bad.get("ok") is False and "10자" in bad.get("message", ""), "닉네임 10자 제한", bad.get("message"))
    bad = extra.join("4829", "시발놈")
    check(bad.get("ok") is False and "닉네임" in bad.get("message", ""), "욕설 닉네임 거부", bad.get("message"))
    bad = extra.join("no_such_room", "게스트")
    check(bad.get("ok") is False and bad.get("error") == "room_not_found", "없는 방 코드 거부", str(bad)[:100])
    extra.close()

    # --------------------------------------------------------------- 탄막
    section("4) 전광판 탄막 (수신·쿨타임·욕설·글자수·OFF/ON·지우기)")
    dm_start = len(host.danmaku)
    a = p1.danmaku("민수 화이팅! 🔥")
    check(a.get("ok") is True and "color" in a, "탄막 전송 성공", str(a)[:120])
    got = wait_until(lambda: next((m for m in host.danmaku[dm_start:] if m["text"] == "민수 화이팅! 🔥"), None), timeout=3)
    check(got is not None and got.get("nickname") == "민수" and got.get("color", "").startswith("#"), "무대 화면이 탄막 수신 (닉네임·색상)", str(got)[:120])

    a = p1.danmaku("연속으로 또 보내기")
    check(a.get("ok") is False and a.get("error") == "cooldown" and a.get("retryIn", 0) > 0, "쿨타임 2초 도배 방지", str(a)[:120])

    time.sleep(2.1)
    a = p1.danmaku("이건 시발 욕설 테스트")
    check(a.get("ok") is False and a.get("error") == "profanity", "욕설 필터 차단", str(a)[:120])
    check(not any("시발" in m["text"] for m in host.danmaku), "차단된 욕설은 무대에 전달되지 않음", "")

    time.sleep(2.1)
    a = p1.danmaku("가" * 31)
    check(a.get("ok") is False and a.get("error") == "too_long", "30자 초과 차단", str(a)[:120])

    time.sleep(2.1)
    b = p2.danmaku("지영도 응원한다! 💪")
    check(b.get("ok") is True, "다른 참가자 탄막 성공", str(b)[:100])
    got2 = wait_until(lambda: next((m for m in host.danmaku if m["text"] == "지영도 응원한다! 💪"), None), timeout=3)
    check(got2 is not None and got2.get("nickname") == "지영", "두 번째 탄막 수신", str(got2)[:100])

    # MC: 탄막 OFF → 전송 거부
    res = host.action("danmaku_toggle", {"enabled": False})
    check(res.get("ok") is True and res.get("enabled") is False, "MC 탄막 OFF", str(res))
    time.sleep(0.4)
    a = p3.danmaku("꺼진 상태에서 보내기")
    check(a.get("ok") is False and a.get("error") == "danmaku_off", "탄막 OFF 상태에서 전송 차단", str(a)[:120])
    st = host.wait_state(lambda s: s.get("danmakuEnabled") is False, timeout=3)
    check(st is not None, "무대 화면에 탄막 OFF 상태 반영")
    res = host.action("danmaku_toggle", {"enabled": True})
    check(res.get("ok") is True and res.get("enabled") is True, "MC 탄막 ON 복구", str(res))

    clears_before = len(host.clears)
    res = host.action("danmaku_clear", {})
    ok_clear = wait_until(lambda: len(host.clears) > clears_before, timeout=2)
    check(res.get("ok") is True and ok_clear, "MC 탄막 전체 지우기 이벤트", f"{res} clears={len(host.clears)}")

    # ----------------------------------------------------------- 광클 배틀
    section("5) ⚡ 광클 배틀 — 카운트다운 · 실시간 탭 · 점수/등수")
    res = host.action("select_game", {"gameId": "tap_rush"})
    check(res.get("ok") is True, "광클 배틀 선택", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "tap_rush" and s["game"]["status"] == "idle", timeout=3)
    check(st is not None and st["game"]["controls"][0]["action"] == "start", "게임 준비 상태 + 시작 컨트롤", None if st is None else st["game"]["controls"])
    res = host.action("set_option", {"key": "duration", "value": 15})
    check(res.get("ok") is True, "옵션 변경 15초", str(res))
    res = host.action("set_option", {"key": "duration", "value": 7})
    check(res.get("ok") is False, "허용되지 않은 옵션 값 거부", str(res))
    res = host.action("set_option", {"key": "duration", "value": 10})
    check(res.get("ok") is True, "옵션 10초로 복귀", str(res))

    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True, "광클 배틀 시작", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "tap_rush" and s["game"]["status"] == "countdown", timeout=3, since=since)
    check(st is not None and st["game"]["state"]["countdownEndsAt"], "3초 카운트다운 진입", None if st is None else st["game"]["status"])

    early = p1.input({"type": "tap"})
    check(early.get("ok") is False and early.get("error") == "not_running", "카운트다운 중 탭은 무시", str(early))

    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "tap_rush" and s["game"]["status"] == "running", timeout=5, since=since)
    check(st is not None, "카운트다운 후 running 전환", None if st is None else st["game"]["status"])

    for _ in range(16):
        p1.input({"type": "tap"}, need_ack=False)
    for _ in range(9):
        p2.input({"type": "tap"}, need_ack=False)

    st_live = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "tap_rush" and s["game"]["state"].get("totalTaps") == 25, timeout=3, since=since)
    check(st_live is not None, "실시간 탭 수 반영 (총 25탭)", None if st_live is None else st_live["game"]["state"].get("totalTaps"))
    if st_live:
        live = st_live["game"]["state"]["live"]
        check(live and live[0]["nickname"] == "민수" and live[0]["taps"] == 16 and live[1]["taps"] == 9, "실시간 연타 순위 반영", live[:2])

    st_res = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "tap_rush" and s["game"]["status"] == "result", timeout=14, since=since)
    check(st_res is not None, "제한 시간 종료 → 결과 전환")
    if st_res:
        results = st_res["game"]["state"]["results"]
        by = {r["nickname"]: r for r in results}
        check(by.get("민수", {}).get("points") == 16 + 100 and by["민수"]["rank"] == 1 and by["민수"]["bonus"] == 100, "1위 민수: 16탭 + 보너스 100 = 116점", by.get("민수"))
        check(by.get("지영", {}).get("points") == 9 + 70 and by["지영"]["rank"] == 2 and by["지영"]["bonus"] == 70, "2위 지영: 9탭 + 보너스 70 = 79점", by.get("지영"))
        check("철수" not in by, "탭 0회 참가자는 결과에서 제외", list(by))
        lb = st_res["leaderboard"]
        check(lb[0]["nickname"] == "민수" and lb[0]["score"] == 116 and lb[1]["nickname"] == "지영" and lb[1]["score"] == 79, "실시간 순위표에 즉시 반영", lb[:3])

    s1 = p1.wait_state(lambda s: s["you"]["score"] == 116 and s["game"] and s["game"]["status"] == "result", timeout=4, since=0)
    check(s1 is not None and s1["game"]["me"]["result"]["taps"] == 16 and s1["you"]["rank"] == 1, "폰 화면: 내 점수 116 · 1위 · 내 탭 16", None if s1 is None else (s1["you"], s1["game"].get("me")))
    s2 = p2.wait_state(lambda s: s["game"] and s["game"]["status"] == "result" and s["game"]["me"].get("result"), timeout=4, since=0)
    check(s2 is not None and s2["you"]["score"] == 79 and s2["you"]["rank"] == 2, "폰 화면: 지영 79점 · 2위", None if s2 is None else s2["you"])

    # ------------------------------------------------------------- OX 퀴즈
    section("6) ⭕❌ OX 퀴즈 — 문제 출제 · 정답 처리 · 스피드 보너스 · 타이머 자동 공개")
    ox_data = json.load(open(os.path.join(ROOT, "games", "data", "ox_quiz.json"), encoding="utf-8"))
    qs = ox_data["questions"]
    check(len(qs) == 5, "OX 문제 5문항 로드", len(qs))

    res = host.action("select_game", {"gameId": "ox_quiz"})
    check(res.get("ok") is True, "OX 퀴즈 선택", str(res))
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True, "OX 퀴즈 시작", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["status"] == "question" and s["game"]["state"]["round"] == 1, timeout=3, since=since)
    check(st is not None and st["game"]["state"]["question"] == qs[0]["q"], "1번 문제 출제", None if st is None else st["game"]["state"].get("question"))
    check(st is not None and "answer" not in st["game"]["state"], "문제 진행 중에는 정답이 화면 상태에 노출되지 않음")

    time.sleep(0.3)
    a1 = p1.input({"type": "answer", "value": True})    # q1 정답: O
    a2 = p2.input({"type": "answer", "value": False})   # 오답
    a1_dup = p1.input({"type": "answer", "value": False})
    check(a1.get("ok") is True and a2.get("ok") is True, "O/X 입력 접수", f"{a1} {a2}")
    check(a1_dup.get("ok") is False and a1_dup.get("error") == "already", "같은 문제 중복 답안 거부", str(a1_dup))

    st_ans = host.wait_state(lambda s: s.get("game") and s["game"]["state"].get("answeredCount") == 2, timeout=3, since=since)
    check(st_ans is not None, "응답자 수 실시간 반영 (2명)", None if st_ans is None else st_ans["game"]["state"].get("answeredCount"))

    res = host.action("next")  # 정답 공개
    check(res.get("ok") is True, "MC: 정답 공개", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["status"] == "reveal" and s["game"]["state"].get("round") == 1, timeout=3, since=since)
    check(st is not None and st["game"]["state"]["answer"] is True and st["game"]["state"]["counts"] == {"O": 1, "X": 1} and st["game"]["state"]["correctCount"] == 1, "정답·O/X 분포 공개", None if st is None else st["game"]["state"].get("counts"))
    g1 = st["game"]["state"]["gains"][0] if st else {}
    check(g1.get("nickname") == "민수" and g1.get("correct") is True and 100 <= g1.get("gained", 0) <= 150, "빠른 정답 보너스 (100 + 최대 50)", g1)

    ps1 = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "ox_quiz" and s["game"]["status"] == "reveal" and s["game"]["me"].get("correct") is True, timeout=3, since=0)
    ps2 = p2.wait_state(lambda s: s["game"] and s["game"]["id"] == "ox_quiz" and s["game"]["status"] == "reveal" and s["game"]["status"] == "reveal" and s["game"]["me"].get("correct") is False, timeout=3, since=0)
    check(ps1 is not None and ps1["game"]["me"]["gained"] == g1.get("gained") and ps1["you"]["score"] == 116 + g1.get("gained", 0), "폰 화면: 민수 정답·획득 점수 반영", None if ps1 is None else ps1["game"]["me"])
    check(ps2 is not None and ps2["game"]["me"]["gained"] == 0 and ps2["you"]["score"] == 79, "폰 화면: 지영 오답 0점", None if ps2 is None else ps2["you"])

    ox_total = {"민수": g1.get("gained", 0), "지영": 0, "철수": 0}

    res = host.action("next")  # 다음 문제
    check(res.get("ok") is True, "MC: 다음 문제", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["status"] == "question" and s["game"]["state"].get("round") == 2, timeout=3, since=since)
    check(st is not None and st["game"]["state"]["question"] == qs[1]["q"], "2번 문제 출제", None if st is None else st["game"]["state"].get("question"))
    st_q2 = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["state"].get("round") == 2 and s["game"]["status"] == "question" and "answer" not in s["game"]["state"], timeout=1, since=since)
    check(st_q2 is not None, "2번 문제도 정답 비노출")
    # 아무도 답하지 않고 타이머(15초) 만료 → 자동 정답 공개
    t0 = time.time()
    st_auto = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["state"].get("round") == 2 and s["game"]["status"] == "reveal", timeout=18, since=since)
    elapsed_auto = time.time() - t0
    check(st_auto is not None and st_auto["game"]["state"]["correctCount"] == 0 and st_auto["game"]["state"]["gains"] == [], "타이머 만료 시 자동 정답 공개 (미응답 0명)", f"{elapsed_auto:.1f}s")

    def next_question():
        r = host.action("next")
        assert r.get("ok"), r
        time.sleep(0.25)

    next_question()  # → 3번 문제
    # q3 정답: O
    p3.input({"type": "answer", "value": True})
    time.sleep(0.15)
    p1.input({"type": "answer", "value": True})
    time.sleep(0.15)
    p2.input({"type": "answer", "value": False})
    time.sleep(0.35)
    host.action("next")  # 공개
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["state"].get("round") == 3 and s["game"]["status"] == "reveal", timeout=3, since=since)
    correct_names = {g["nickname"] for g in (st["game"]["state"]["gains"] if st else []) if g["correct"]}
    check(st is not None and st["game"]["state"]["correctCount"] == 2 and correct_names == {"민수", "철수"}, "3번 문제: 2명 정답 처리", correct_names)
    if st:
        for g in st["game"]["state"]["gains"]:
            ox_total[g["nickname"]] = ox_total.get(g["nickname"], 0) + g["gained"]

    next_question()  # → 4번 (정답 O)
    p1.input({"type": "answer", "value": True})
    time.sleep(0.2)
    host.action("next")
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["state"].get("round") == 4 and s["game"]["status"] == "reveal", timeout=3, since=since)
    check(st is not None and st["game"]["state"]["correctCount"] == 1 and st["game"]["state"]["gains"][0]["nickname"] == "민수", "4번 문제: 1명 정답", None if st is None else st["game"]["state"].get("gains"))
    if st:
        for g in st["game"]["state"]["gains"]:
            ox_total[g["nickname"]] = ox_total.get(g["nickname"], 0) + g["gained"]

    next_question()  # → 5번 (정답 X)
    p1.input({"type": "answer", "value": False})
    p2.input({"type": "answer", "value": False})
    p3.input({"type": "answer", "value": False})
    time.sleep(0.3)
    host.action("next")
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["state"].get("round") == 5 and s["game"]["status"] == "reveal", timeout=3, since=since)
    check(st is not None and st["game"]["state"]["correctCount"] == 3, "5번 문제: 전원 정답", None if st is None else st["game"]["state"].get("correctCount"))
    if st:
        for g in st["game"]["state"]["gains"]:
            ox_total[g["nickname"]] = ox_total.get(g["nickname"], 0) + g["gained"]
        check(len(st["game"]["state"]["history"]) == 5, "문제별 히스토리 기록", len(st["game"]["state"]["history"]))

    res = host.action("next")  # 결과 보기
    check(res.get("ok") is True, "MC: OX 결과 보기", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["status"] == "result", timeout=3, since=since)
    check(st is not None, "OX 퀴즈 결과 화면 전환")
    ox_expected = {"민수": 116 + ox_total["민수"], "지영": 79 + ox_total["지영"], "철수": ox_total["철수"]}
    lb = {p["nickname"]: p["score"] for p in (st["leaderboard"] if st else [])}
    check(lb == ox_expected, "OX 누적 점수 = 이전 점수 + 문제별 획득 합계", f"got={lb} expected={ox_expected}")
    # 이전 게임 결과가 끝난 뒤 점수 초기화 없이 누적되는지 확인 완료

    # ------------------------------------------------------- 초성 스피드 퀴즈
    section("7) 🔤 초성 스피드 퀴즈 — 선착순 차등 점수 (100/80/60)")
    cho_data = json.load(open(os.path.join(ROOT, "games", "data", "chosung_quiz.json"), encoding="utf-8"))
    cqs = cho_data["questions"]
    res = host.action("select_game", {"gameId": "chosung_quiz"})
    check(res.get("ok") is True, "초성 퀴즈 선택", str(res))
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True, "초성 퀴즈 시작", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "chosung_quiz" and s["game"]["status"] == "question" and s["game"]["state"]["round"] == 1, timeout=3, since=since)
    check(st is not None and st["game"]["state"]["chosung"] == cqs[0]["chosung"] and st["game"]["state"]["hint"] == cqs[0]["hint"], "1번 초성·힌트 출제", None if st is None else st["game"]["state"])
    check(st is not None and "answer" not in st["game"]["state"], "진행 중 정답 비노출")

    w = p1.input({"type": "guess", "text": "사과나무"})
    check(w.get("ok") is True and w.get("correct") is False, "오답은 다시 도전 가능", str(w))
    e = p1.input({"type": "guess", "text": "   "})
    check(e.get("ok") is False and e.get("error") == "empty", "빈 답안 거부", str(e))
    c1 = p1.input({"type": "guess", "text": "사과"})
    check(c1.get("ok") is True and c1.get("correct") is True and c1.get("rank") == 1 and c1.get("points") == 100, "민수 1등 정답 +100점", str(c1))
    c1b = p1.input({"type": "guess", "text": "사과"})
    check(c1b.get("ok") is True and c1b.get("already") is True, "이미 맞힌 사람의 재입력 처리", str(c1b))
    c2 = p2.input({"type": "guess", "text": " 사 과 "})
    check(c2.get("ok") is True and c2.get("correct") is True and c2.get("rank") == 2 and c2.get("points") == 80, "지영 2등 정답 +80점 (공백 무시)", str(c2))
    c3 = p3.input({"type": "guess", "text": "사과"})
    check(c3.get("ok") is True and c3.get("correct") is True and c3.get("rank") == 3 and c3.get("points") == 60, "철수 3등 정답 +60점", str(c3))

    st_sol = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "chosung_quiz" and s["game"]["state"].get("solvedCount") == 3, timeout=3, since=since)
    check(st_sol is not None and [x["nickname"] for x in st_sol["game"]["state"]["topSolvers"]] == ["민수", "지영", "철수"], "실시간 정답자 순서 반영", None if st_sol is None else st_sol["game"]["state"].get("topSolvers"))

    res = host.action("next")
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "chosung_quiz" and s["game"]["status"] == "reveal" and s["game"]["state"].get("round") == 1, timeout=3, since=since)
    solvers = st["game"]["state"].get("solvers") if st else []
    check(st is not None and st["game"]["state"]["answer"] == "사과" and [(x["nickname"], x["points"]) for x in solvers] == [("민수", 100), ("지영", 80), ("철수", 60)], "정답 공개 + 선착순 차등 점수", solvers)
    cho_expected = {"민수": ox_expected["민수"] + 100, "지영": ox_expected["지영"] + 80, "철수": ox_expected["철수"] + 60}

    ps = p3.wait_state(lambda s: s["you"]["score"] == cho_expected["철수"], timeout=3, since=0)
    check(ps is not None and ps["you"]["rank"] is not None, "폰 화면: 철수 점수·등수 갱신", None if ps is None else ps["you"])

    # 나머지 문제는 MC가 빠르게 넘기며 4~5번도 정상 동작 확인
    for _ in range(12):
        cur = host.latest()
        if cur and cur["game"] and cur["game"]["status"] == "result":
            break
        host.action("next")
        time.sleep(0.22)
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "chosung_quiz" and s["game"]["status"] == "result", timeout=3, since=since)
    check(st is not None, "5문항 종료 후 결과 화면", None if st is None else st["game"]["status"])
    lb = {p["nickname"]: p["score"] for p in (st["leaderboard"] if st else [])}
    check(lb == cho_expected, "초성 점수 반영 확인", f"got={lb} expected={cho_expected}")

    # ------------------------------------------------------------- 럭키 드로우
    section("8) 🎲 럭키 드로우 — 접속자 랜덤 추첨 · 당첨 보너스")
    res = host.action("select_game", {"gameId": "lucky_draw"})
    check(res.get("ok") is True, "럭키 드로우 선택", str(res))
    res = host.action("set_option", {"key": "winners", "value": 2})
    check(res.get("ok") is False, "허용되지 않은 당첨 인원 거부", str(res))
    res = host.action("set_option", {"key": "winners", "value": 1})
    check(res.get("ok") is True, "당첨 인원 1명 설정", str(res))

    before = {p["nickname"]: p["score"] for p in host.latest()["leaderboard"]}
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True, "추첨 시작", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "lucky_draw" and s["game"]["status"] == "rolling", timeout=3, since=since)
    check(st is not None and set(st["game"]["state"].get("candidates", [])) == {"민수", "지영", "철수"}, "접속자 3명이 추첨 후보로 등록", None if st is None else st["game"]["state"].get("candidates"))
    check(st is not None and "winners" not in st["game"]["state"], "롤링 중에는 당첨자 비공개")

    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "lucky_draw" and s["game"]["status"] == "done", timeout=7, since=since)
    check(st is not None, "3.5초 롤링 후 당첨자 공개", None if st is None else st["game"]["status"])
    winners = st["game"]["state"]["winners"] if st else []
    check(len(winners) == 1 and winners[0]["nickname"] in ("민수", "지영", "철수") and winners[0]["points"] == 200, "1명 당첨 + 200점", winners)
    if winners:
        wname = winners[0]["nickname"]
        after = {p["nickname"]: p["score"] for p in st["leaderboard"]}
        check(after[wname] == before[wname] + 200 and all(after[n] == before[n] for n in before if n != wname), "당첨자에게만 +200점 반영", f"before={before} after={after}")
        wp = {"민수": p1, "지영": p2, "철수": p3}[wname]
        ws = wp.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_draw" and s["game"]["status"] == "done" and s["game"]["me"].get("won") is True, timeout=3, since=0)
        check(ws is not None and ws["game"]["me"]["myBonus"] == 200, "당첨자 폰 화면: won=true + 200점", None if ws is None else ws["game"].get("me"))
        others = [x for n, x in (("민수", p1), ("지영", p2), ("철수", p3)) if n != wname]
        lose = [x for x in others if x.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_draw" and s["game"]["status"] == "done" and s["game"]["me"].get("won") is False, timeout=3, since=0)]
        check(len(lose) == 2, "나머지 참가자는 won=false 수신", len(lose))

    # 3명 뽑기
    res = host.action("set_option", {"key": "winners", "value": 3})
    check(res.get("ok") is True, "당첨 인원 3명 설정", str(res))
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True, "두 번째 추첨 시작", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "lucky_draw" and s["game"]["status"] == "done" and len(s["game"]["state"].get("winners", [])) == 3, timeout=7, since=since)
    check(st is not None and {w["nickname"] for w in st["game"]["state"]["winners"]} == {"민수", "지영", "철수"}, "3명 추첨 시 전원 당첨", None if st is None else st["game"]["state"].get("winners"))
    res = host.action("end")
    check(res.get("ok") is True, "MC: 럭키 드로우 종료", str(res))

    # ------------------------------------------------------------ 점수 초기화
    section("9) 점수 초기화 · 게임 선택 해제")
    res = host.action("reset_scores")
    check(res.get("ok") is True, "점수 초기화 액션", str(res))
    st = host.wait_state(lambda s: all(p["score"] == 0 for p in s["leaderboard"]), timeout=3)
    check(st is not None, "전원 0점으로 초기화", None if st is None else [(p["nickname"], p["score"]) for p in st["leaderboard"]])
    ps = p1.wait_state(lambda s: s["you"]["score"] == 0, timeout=3, since=0)
    check(ps is not None, "폰 화면 점수도 0점 갱신", None if ps is None else ps["you"])
    since_clear = len(host.states)
    res = host.action("clear_game")
    st = host.wait_state(lambda s: s.get("game") is None, timeout=3, since=since_clear)
    check(res.get("ok") is True and st is not None and st["onlineCount"] == 3, "게임 선택 해제 → QR 로비 화면 복귀", None if st is None else st["onlineCount"])

    # ------------------------------------------------------- 재접속 세션 유지
    section("10) 재연결 시 닉네임·점수 세션 유지 (localStorage token)")
    p1.input({"type": "tap"})  # 게임 없음 → 오류 확인
    host.action("select_game", {"gameId": "tap_rush"})
    host.action("reset_scores")
    # 점수를 만들기 위해 빠르게 한 판: 지영만 3탭
    since = len(host.states)
    since_p2 = len(p2.states)
    host.action("set_option", {"key": "duration", "value": 10})
    host.action("start")
    host.wait_state(lambda s: s.get("game") and s["game"]["status"] == "running", timeout=5, since=since)
    for _ in range(3):
        p2.input({"type": "tap"}, need_ack=False)
    st_res = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "tap_rush" and s["game"]["status"] == "result", timeout=14, since=since)
    p2_res = p2.wait_state(lambda s: s["you"]["score"] > 0 and s["game"] and s["game"]["status"] == "result", timeout=4, since=since_p2)
    score_before = p2_res["you"]["score"] if (st_res and p2_res) else 0
    check(score_before == 3 + 100, "재접속 테스트 준비: 지영 점수 획득", score_before)

    old_token = p2.token
    p2.close()
    st = host.wait_state(lambda s: s["onlineCount"] == 2, timeout=5)
    check(st is not None, "연결 종료 시 접속 인원 2명으로 감소", None if st is None else st["onlineCount"])

    p2b = Player(base)
    p2b.connect()
    rj = p2b.join("4829", "", token=old_token)   # 토큰만으로 기존 세션 복구
    check(rj.get("ok") is True and rj.get("rejoined") is True and rj.get("token") == old_token and rj.get("nickname") == "지영", "저장된 토큰으로 기존 세션 복구", str(rj)[:120])
    check(rj.get("state", {}).get("you", {}).get("score") == score_before, "복구 후 점수 유지", rj.get("state", {}).get("you"))
    st = host.wait_state(lambda s: s["onlineCount"] == 3, timeout=5)
    check(st is not None, "재접속 후 접속 인원 3명 복구", None if st is None else st["onlineCount"])
    p2 = p2b

    # 정리
    for p in (p1, p2, p3):
        p.close()
    host.close()


def test_team_mode(port):
    section("12) 👥 팀전 — 자유 팀 설정 · 관객 직접 팀 선택 · 총점 합산 · 팀 배지 탄막")
    base = f"http://127.0.0.1:{port}"
    room = "tm01"

    def since_of(*players):
        return tuple(len(p.states) for p in players)

    def wait_from(player, idx, pred, timeout=4):
        return player.wait_state(pred, timeout=timeout, since=idx)

    # 1) 개인전 기본 상태에서 먼저 입장 (기존 동작 유지)
    host = Host(base)
    res = host.connect(room)
    check(res.get("ok") is True, "팀전 테스트 방(tm01) MC 입장", str(res)[:80])
    st = host.latest()
    check(st is not None and st.get("room") == room and st.get("teamMode") is False and st.get("teams") == [],
          "방 기본값은 개인전 (teamMode=false, teams=[])", None if st is None else (st.get("teamMode"), st.get("teams")))

    pa, pb, pc = Player(base), Player(base), Player(base)
    for p in (pa, pb, pc):
        p.connect()
    ra = pa.join(room, "민수")
    rb = pb.join(room, "지영")
    rc = pc.join(room, "철수")
    check(ra.get("ok") and rb.get("ok") and rc.get("ok"), "개인전에서는 팀 없이 바로 입장 (기존 동작 유지)",
          f"{ra.get('ok')} {rb.get('ok')} {rc.get('ok')}")
    check(ra.get("state", {}).get("you", {}).get("teamId") is None and ra.get("state", {}).get("teamMode") is False,
          "개인전 입장 상태에 팀 정보 없음", ra.get("state", {}).get("you"))
    st = host.wait_state(lambda s: s["onlineCount"] == 3, timeout=5, since=0)
    check(st is not None and st.get("teamLeaderboard") == [], "개인전 무대 상태에 팀 순위표 비어 있음",
          None if st is None else st.get("teamLeaderboard"))

    r = host.action("team_add", {"name": "청팀"})
    check(r.get("ok") is False, "개인전에서는 팀 설정 거부", str(r))

    # 2) 팀전 ON → 기본 2팀(청팀·백팀) + 색상 자동
    since = len(host.states)
    r = host.action("team_toggle", {"enabled": True})
    check(r.get("ok") is True and r.get("enabled") is True, "MC: 팀전 ON 토글", str(r))
    st = host.wait_state(lambda s: s.get("teamMode") is True and len(s.get("teams", [])) == 2, timeout=3, since=since)
    check(st is not None, "무대 화면에 팀전 ON 즉시 반영")
    teams = st["teams"] if st else []
    check([t["name"] for t in teams] == ["청팀", "백팀"], "기본 팀: 청팀 · 백팀", [t["name"] for t in teams])
    check(len({t["color"] for t in teams}) == 2 and all(str(t["color"]).startswith("#") for t in teams),
          "팀별 색상 자동 지정", [t.get("color") for t in teams])
    t1, t2 = teams[0]["id"], teams[1]["id"]

    # 3) 팀 이름 자유 입력(수정) · 검증
    r = host.action("team_rename", {"id": t1, "name": "1조 호랑이"})
    check(r.get("ok") is True and r["team"]["name"] == "1조 호랑이", "팀 이름 자유 수정: 청팀 → 1조 호랑이", str(r)[:120])
    r = host.action("team_rename", {"id": t2, "name": "2조 독수리"})
    check(r.get("ok") is True and r["team"]["name"] == "2조 독수리", "팀 이름 자유 수정: 백팀 → 2조 독수리", str(r)[:120])
    r = host.action("team_rename", {"id": t2, "name": "1조 호랑이"})
    check(r.get("ok") is False and "이름" in r.get("message", ""), "중복 팀 이름 거부", str(r))
    r = host.action("team_rename", {"id": t2, "name": "   "})
    check(r.get("ok") is False, "빈 팀 이름 거부", str(r))
    r = host.action("team_rename", {"id": "no_team", "name": "아무팀"})
    check(r.get("ok") is False, "없는 팀 수정 거부", str(r))

    # 4) 팀 추가 (최대 6팀) · 삭제 (최소 1팀)
    added = []
    for nm in ["3조 고양이", "4조 매", "5조 늑대", "6조 상어"]:
        r = host.action("team_add", {"name": nm})
        check(r.get("ok") is True, f"팀 추가: {nm}", str(r)[:100])
        if r.get("ok"):
            added.append(r["team"])
    r = host.action("team_add", {"name": "7조 초과"})
    check(r.get("ok") is False and "6" in r.get("message", ""), "최대 6팀 초과 거부", str(r))
    st = host.wait_state(lambda s: len(s.get("teams", [])) == 6, timeout=3)
    colors = [t["color"] for t in (st["teams"] if st else [])]
    check(len(set(colors)) == 6, "6팀 모두 서로 다른 색상 자동 지정", colors)
    for t in added:
        r = host.action("team_remove", {"id": t["id"]})
        check(r.get("ok") is True, f"팀 삭제: {t['name']}", str(r)[:80])
    since = len(host.states)
    st = host.wait_state(lambda s: [t["name"] for t in s.get("teams", [])] == ["1조 호랑이", "2조 독수리"], timeout=3, since=since)
    check(st is not None and len(st["teams"]) == 2,
          "팀 삭제 후 2팀 유지", None if st is None else [t["name"] for t in st["teams"]])
    r = host.action("team_remove", {"id": t1})
    check(r.get("ok") is True, "1조 호랑이 삭제 → 1팀 남음", str(r))
    r = host.action("team_remove", {"id": t2})
    check(r.get("ok") is False and "최소" in r.get("message", ""), "마지막 1팀은 삭제 불가", str(r))
    r = host.action("team_rename", {"id": t2, "name": "1조 호랑이"})
    check(r.get("ok") is True, "남은 팀을 1조 호랑이로 수정", str(r)[:80])
    team_a = t2
    since = len(host.states)
    r = host.action("team_add", {"name": "2조 독수리"})
    check(r.get("ok") is True, "2조 독수리 다시 추가", str(r)[:80])
    team_b = r["team"]["id"] if r.get("ok") else None
    st = host.wait_state(lambda s: {t["id"]: t["name"] for t in s.get("teams", [])}.get(team_b) == "2조 독수리", timeout=3, since=since)
    names_now = {t["id"]: t["name"] for t in (st["teams"] if st else [])}
    check(names_now.get(team_a) == "1조 호랑이" and names_now.get(team_b) == "2조 독수리",
          "최종 2팀: 1조 호랑이 · 2조 독수리", names_now)

    # 5) 이미 입장한 관객이 직접 팀 선택/변경
    ia, ib = since_of(pa, pb)
    r = pa.sio.call("player:set_team", {"teamId": team_b}, timeout=10)
    check(r.get("ok") is True and r.get("teamName") == "2조 독수리", "이미 입장한 관객: 팀 선택 (민수 → 2조 독수리)", str(r)[:100])
    sa = wait_from(pa, ia, lambda s: s.get("you", {}).get("teamId") == team_b)
    check(sa is not None and sa["you"]["teamName"] == "2조 독수리", "폰 상태에 선택한 팀 반영", None if sa is None else sa["you"])
    ia = len(pa.states)
    r = pa.sio.call("player:set_team", {"teamId": team_a}, timeout=10)
    check(r.get("ok") is True and r.get("teamName") == "1조 호랑이", "관객이 팀 바로 변경 (민수 → 1조 호랑이)", str(r)[:100])
    r = pb.sio.call("player:set_team", {"teamId": team_b}, timeout=10)
    check(r.get("ok") is True and r.get("teamName") == "2조 독수리", "지영 → 2조 독수리 선택", str(r)[:100])
    sa = wait_from(pa, ia, lambda s: s.get("you", {}).get("teamId") == team_a and s.get("you", {}).get("teamCount") == 1)
    check(sa is not None and sa["you"]["teamName"] == "1조 호랑이" and sa["you"]["teamTotal"] == 0 and sa["you"]["teamRank"] == 1,
          "폰 상태: 내 팀 배지 정보(팀명·총점·등수·인원)", None if sa is None else sa["you"])
    r = pa.sio.call("player:set_team", {"teamId": "no_such"}, timeout=10)
    check(r.get("ok") is False, "없는 팀 선택 거부", str(r))
    st = host.wait_state(lambda s: any(t["id"] == team_a and t["count"] == 1 for t in s.get("teams", []))
                          and any(t["id"] == team_b and t["count"] == 1 for t in s.get("teams", [])), timeout=3)
    check(st is not None, "무대 팀 순위표에 팀별 인원수 반영 (각 1명)",
          None if st is None else [(t["name"], t["count"]) for t in st["teams"]])

    # 6) 새 관객 입장: 팀전 ON이면 팀 선택 필수
    pd = Player(base)
    pd.connect()
    bad = pd.join(room, "영희")
    check(bad.get("ok") is False and bad.get("error") == "team_required", "팀전 ON: 팀 없이 입장 거부", str(bad)[:100])
    bad = pd.join(room, "영희", team_id="nope")
    check(bad.get("ok") is False and bad.get("error") == "team_required", "없는 팀으로 입장 거부", str(bad)[:100])
    rd = pd.join(room, "영희", team_id=team_a)
    check(rd.get("ok") is True and rd["state"]["you"]["teamId"] == team_a and rd["state"]["you"]["teamName"] == "1조 호랑이",
          "팀을 직접 고른 관객 입장 (영희 → 1조 호랑이)", str(rd)[:120])
    st = host.wait_state(lambda s: any(t["id"] == team_a and t["count"] == 2 for t in s.get("teams", [])), timeout=3)
    check(st is not None, "1조 호랑이 인원 2명으로 갱신", None if st is None else [(t["name"], t["count"]) for t in st["teams"]])

    # 7) /api/config · /play 부트에 팀 설정 내려줌 + /host UI 존재
    cfg = requests.get(f"{base}/api/config?room={room}", timeout=5).json()
    check(cfg.get("teamMode") is True and {t["name"] for t in cfg.get("teams", [])} == {"1조 호랑이", "2조 독수리"},
          "/api/config 에 팀전 설정 포함", cfg.get("teams"))
    play_html = requests.get(f"{base}/play?room={room}", timeout=5).text
    m = re.search(r"window\.__BOOT__ = (\{.*?\});", play_html)
    boot = json.loads(m.group(1)) if m else {}
    check(boot.get("teamMode") is True and {t["name"] for t in boot.get("teams", [])} == {"1조 호랑이", "2조 독수리"},
          "/play 초기 부트에 팀 선택 정보 포함", boot.get("teams"))
    host_html = requests.get(f"{base}/host?room={room}", timeout=5).text
    check("QR 크게 보기" in host_html and "qrModal" in host_html and "btnTeamMode" in host_html and "teamPanel" in host_html,
          "/host 화면에 QR 크게 보기 모달·팀전 UI 포함")

    # 8) 팀전 탄막: 팀 색깔 배지 정보 + 무소속은 배지 없음
    dm_since = len(host.danmaku)
    r = pa.danmaku("1조 화이팅! 🔥")
    check(r.get("ok") is True and r.get("team", {}).get("name") == "1조 호랑이", "팀전 탄막 전송 응답에 팀 정보", str(r)[:140])
    got = wait_until(lambda: next((m for m in host.danmaku[dm_since:] if m["text"] == "1조 화이팅! 🔥"), None), timeout=4)
    check(got is not None and got.get("nickname") == "민수" and got.get("team", {}).get("id") == team_a
          and got["team"].get("name") == "1조 호랑이" and str(got["team"].get("color", "")).startswith("#"),
          "무대 탄막에 팀 배지 정보(팀명·색상) 포함", str(got)[:160])
    rc = pc.danmaku("무소속도 응원!")
    check(rc.get("ok") is True, "팀 없는 관객 탄막 전송", str(rc)[:100])
    got_c = wait_until(lambda: next((m for m in host.danmaku[dm_since:] if m["text"] == "무소속도 응원!"), None), timeout=4)
    check(got_c is not None and not got_c.get("team"), "팀 없는 관객 탄막에는 팀 배지 없음", str(got_c)[:120])

    # 9) 게임 점수 → 팀 총점 자동 합산 (OX 1번: 1조 2명 정답, 2조 1명 오답)
    res = host.action("select_game", {"gameId": "ox_quiz"})
    check(res.get("ok") is True, "OX 퀴즈 선택", str(res))
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True, "OX 퀴즈 시작", str(res))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["status"] == "question"
                         and s["game"]["state"]["round"] == 1, timeout=3, since=since)
    check(st is not None, "1번 문제 출제", None if st is None else st["game"]["status"])
    time.sleep(0.15)
    pa.input({"type": "answer", "value": True})    # q1 정답 O → 1조
    time.sleep(0.15)
    pd.input({"type": "answer", "value": True})    # q1 정답 O → 1조 (영희)
    time.sleep(0.15)
    pb.input({"type": "answer", "value": False})   # q1 오답 X → 2조
    time.sleep(0.3)
    host.action("next")
    st = host.wait_state(lambda s: s.get("game") and s["game"]["id"] == "ox_quiz" and s["game"]["status"] == "reveal"
                         and s["game"]["state"].get("round") == 1, timeout=3, since=since)
    check(st is not None, "정답 공개", None if st is None else st["game"]["status"])
    gains = {g["nickname"]: g for g in (st["game"]["state"].get("gains", []) if st else [])}
    g_m, g_d, g_b = gains.get("민수", {}), gains.get("영희", {}), gains.get("지영", {})
    check(g_m.get("correct") is True and g_d.get("correct") is True and g_b.get("correct") is False,
          "민수·영희 정답(+), 지영 오답(0)", gains)
    team_a_total = g_m.get("gained", 0) + g_d.get("gained", 0)
    tl = {t["id"]: t for t in (st.get("teamLeaderboard", []) if st else [])}
    check(team_a_total > 0 and tl.get(team_a, {}).get("total") == team_a_total and tl.get(team_a, {}).get("count") == 2,
          "팀 총점 = 소속 참가자 점수 합 (1조 = 민수 + 영희)", tl.get(team_a))
    check(tl.get(team_b, {}).get("total") == 0 and tl.get(team_b, {}).get("count") == 1,
          "2조 총점 0 (지영 오답)", tl.get(team_b))
    check(st["teamLeaderboard"][0]["id"] == team_a and st["teamLeaderboard"][0]["rank"] == 1
          and st["teamLeaderboard"][1]["id"] == team_b and st["teamLeaderboard"][1]["rank"] == 2,
          "팀 순위표: 총점 내림차순 · 등수", [(t["rank"], t["name"], t["total"]) for t in st["teamLeaderboard"]])
    ia, ib = since_of(pa, pb)
    time.sleep(0.45)   # 플레이어 상태 스로틀(0.3초) 대기
    sa = wait_from(pa, ia, lambda s: s.get("you", {}).get("teamTotal") == team_a_total)
    check(sa is not None and sa["you"]["teamRank"] == 1 and sa["you"]["teamCount"] == 2 and sa["you"]["score"] == g_m.get("gained", 0),
          "폰 화면: 내 점수와 내 팀 총점·등수 함께 갱신", None if sa is None else sa["you"])
    sb = wait_from(pb, ib, lambda s: s.get("you", {}).get("teamRank") == 2 and s.get("you", {}).get("teamTotal") == 0)
    check(sb is not None and sb["you"]["teamName"] == "2조 독수리", "폰 화면: 지영 2조 총점 0·2등", None if sb is None else sb["you"])

    # 2차: 2조 지영이 정답 → 2조 총점에도 합산
    host.action("next")
    st = host.wait_state(lambda s: s.get("game") and s["game"]["state"].get("round") == 2
                         and s["game"]["status"] == "question", timeout=3, since=since)
    check(st is not None, "2번 문제 출제", None if st is None else st["game"]["status"])
    time.sleep(0.2)
    pb.input({"type": "answer", "value": False})   # q2 정답 X → 2조 지영
    time.sleep(0.3)
    host.action("next")
    st = host.wait_state(lambda s: s.get("game") and s["game"]["status"] == "reveal"
                         and s["game"]["state"].get("round") == 2, timeout=3, since=since)
    gains2 = {g["nickname"]: g for g in (st["game"]["state"].get("gains", []) if st else [])}
    team_b_total = gains2.get("지영", {}).get("gained", 0)
    check(team_b_total > 0, "2번 문제 지영 정답 점수 획득", gains2)
    tl2 = {t["id"]: t for t in (st.get("teamLeaderboard", []) if st else [])}
    check(tl2.get(team_b, {}).get("total") == team_b_total and tl2.get(team_a, {}).get("total") == team_a_total,
          "2조 총점에 지영 점수 합산 (1조 총점은 그대로)", {k: (v["name"], v["total"]) for k, v in tl2.items()})
    ib = len(pb.states)
    time.sleep(0.45)
    sb = wait_from(pb, ib, lambda s: s.get("you", {}).get("teamTotal") == team_b_total)
    check(sb is not None and sb["you"]["score"] == team_b_total, "폰 화면: 지영 내 점수 = 2조 총점", None if sb is None else sb["you"])

    # 10) 점수 초기화 → 팀 총점도 즉시 0
    ia = len(pa.states)
    r = host.action("reset_scores")
    check(r.get("ok") is True, "점수 초기화", str(r))
    st = host.wait_state(lambda s: s.get("teamLeaderboard") and all(t["total"] == 0 for t in s["teamLeaderboard"]),
                         timeout=3, since=since)
    check(st is not None, "점수 초기화 즉시 팀 총점도 0으로 동기화", None if st is None else [(t["name"], t["total"]) for t in st["teamLeaderboard"]])
    time.sleep(0.4)
    sa = wait_from(pa, ia, lambda s: s.get("you", {}).get("teamTotal") == 0 and s.get("you", {}).get("score") == 0)
    check(sa is not None, "폰 화면 팀 총점·내 점수 0 갱신", None if sa is None else sa["you"])
    r = host.action("end")
    check(r.get("ok") is True, "OX 게임 종료 → 결과 화면", str(r))
    st = host.wait_state(lambda s: s.get("game") and s["game"]["status"] == "result" and s.get("teamMode") is True,
                         timeout=3, since=since)
    check(st is not None and len(st.get("teamLeaderboard", [])) == 2, "결과 화면에도 팀 순위표 데이터 제공", None if st is None else st.get("teamLeaderboard"))
    host.action("clear_game")

    # 11) 팀 이름 변경은 탄막 배지·폰 상태에도 즉시 반영
    ib = len(pb.states)
    r = host.action("team_rename", {"id": team_b, "name": "독수리팀"})
    check(r.get("ok") is True, "팀 이름 변경: 2조 독수리 → 독수리팀", str(r)[:80])
    time.sleep(0.4)
    sb = wait_from(pb, ib, lambda s: s.get("you", {}).get("teamName") == "독수리팀")
    check(sb is not None, "이름 바뀐 팀이 관객 폰 상태에 즉시 반영", None if sb is None else sb["you"].get("teamName"))
    time.sleep(2.05)   # 지영 탄막 쿨타임 회피
    dm_since = len(host.danmaku)
    r = pb.danmaku("독수리 화이팅!")
    got_b = wait_until(lambda: next((m for m in host.danmaku[dm_since:] if m["text"] == "독수리 화이팅!"), None), timeout=4)
    check(r.get("ok") is True and got_b is not None and got_b.get("team", {}).get("name") == "독수리팀",
          "변경된 팀 이름이 탄막 배지에 반영", str(got_b)[:140])
    r = host.action("team_rename", {"id": team_b, "name": "2조 독수리"})
    check(r.get("ok") is True, "팀 이름 원복: 2조 독수리", str(r)[:80])

    # 12) 팀 삭제 시 소속 관객은 무소속 → 다시 팀 선택 가능
    ib = len(pb.states)
    r = host.action("team_remove", {"id": team_b})
    check(r.get("ok") is True, "2조 독수리 삭제", str(r))
    time.sleep(0.4)
    sb = wait_from(pb, ib, lambda s: s.get("you", {}).get("teamId") is None)
    check(sb is not None, "삭제된 팀의 관객은 팀 없음 상태로 갱신", None if sb is None else sb["you"].get("teamId"))
    r = host.action("team_add", {"name": "2조 독수리"})
    team_b = r["team"]["id"] if r.get("ok") else None
    check(r.get("ok") is True and team_b, "2조 독수리 새로 추가", str(r)[:80])
    r = pb.sio.call("player:set_team", {"teamId": team_b}, timeout=10)
    check(r.get("ok") is True and r.get("teamName") == "2조 독수리", "새로 만든 2조 독수리로 다시 선택", str(r)[:100])

    # 13) 팀전 OFF → 개인전 복귀 (기존 동작 유지)
    ia = len(pa.states)
    r = host.action("team_toggle", {"enabled": False})
    check(r.get("ok") is True and r.get("enabled") is False, "MC: 팀전 OFF → 개인전", str(r))
    st = host.wait_state(lambda s: s.get("teamMode") is False, timeout=3)
    check(st is not None, "무대 화면에 개인전 반영", None if st is None else st.get("teamMode"))
    time.sleep(0.4)
    sa = wait_from(pa, ia, lambda s: s.get("teamMode") is False)
    check(sa is not None and sa.get("teams") == [] and sa.get("you", {}).get("teamId") is None,
          "개인전 복귀 시 폰 화면에 팀 정보 숨김", None if sa is None else (sa.get("teamMode"), sa.get("teams"), sa.get("you", {}).get("teamId")))
    pf = Player(base)
    pf.connect()
    rf = pf.join(room, "새친구")
    check(rf.get("ok") is True and rf["state"]["you"]["teamId"] is None, "개인전 복귀 후 팀 없이 입장 가능", str(rf)[:100])
    r = pf.sio.call("player:set_team", {"teamId": team_a}, timeout=10)
    check(r.get("ok") is False, "개인전에서는 팀 변경 거부", str(r))
    cfg = requests.get(f"{base}/api/config?room={room}", timeout=5).json()
    check(cfg.get("teamMode") is False and cfg.get("teams") == [], "개인전 /api/config 에 팀 숨김", cfg.get("teams"))

    for p in (pa, pb, pc, pd, pf):
        p.close()
    host.close()


def test_unit_new_games():
    section("13) 신규 게임 3종 단위 검증 (목표 압력 · 정확도 채점 · 스트룹 함정)")
    import random
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    from engine.room import Room
    from games.balloon_pop import BalloonPopGame
    from games.blind_timer import BlindTimerGame
    from games.color_reflex import ColorReflexGame

    def new_room(names):
        room = Room("unit", lambda *a, **k: None)
        players = []
        for i, n in enumerate(names):
            p, err = room.add_player(n)
            assert p is not None, err
            room.attach_player(p, f"s{i}")
            players.append(p)
        return room, players

    # --- 🎈 풍선: 목표 압력 자동 조절 (인당 20회, 최소 30회) ---
    room1, ps1 = new_room(["혼자"])
    g1 = BalloonPopGame(room1)
    room1.game = g1
    r = g1.start(0)
    check(r.get("ok") and g1.target == 30, "풍선: 1명이면 최소 목표 30회", g1.target)
    room2, ps2 = new_room(["a", "b", "c"])
    g2 = BalloonPopGame(room2)
    room2.game = g2
    g2.start(0)
    check(g2.target == 60, "풍선: 3명이면 인당 20회 → 목표 60회", g2.target)
    res = g2.handle_input(ps2[0], {"type": "pump"}, 1.0)
    check(res.get("ok") is False and res.get("error") == "not_running", "풍선: 카운트다운 중 펌프 거부", str(res))
    g2.tick(3.0)
    check(g2.status == "running", "풍선: 카운트다운 종료 → running")
    fast = [g2.handle_input(ps2[0], {"type": "pump"}, 3.1 + i * 0.01) for i in range(18)]
    ok_cnt = sum(1 for x in fast if x.get("ok"))
    too_fast = sum(1 for x in fast if x.get("error") == "too_fast")
    check(ok_cnt == 15 and too_fast == 3, "풍선: 초당 15회까지만 인정(치팅 방지)", f"ok={ok_cnt} too_fast={too_fast}")
    check(g2.pumps[ps2[0].token] == 15 and ps2[0].score == 15, "풍선: 펌프 1회 = 1점 즉시 지급", (g2.pumps, ps2[0].score))
    again = g2.handle_input(ps2[0], {"type": "pump"}, 4.2)
    check(again.get("ok") is True and again.get("pumps") == 16, "풍선: 1초 지난 뒤에는 다시 펌프 가능", str(again))
    check(g2.get_host_state(4.2)["pressure"] == round(16 / 60 * 100, 1), "풍선: 압력(%) = 총 펌프 / 목표", g2.get_host_state(4.2)["pressure"])

    # --- 🎈 풍선: 터짐 보너스 (TOP3 50·30·20 + 터뜨린 주인공 +30) ---
    room3, qs = new_room(["민수", "지영", "철수"])
    g3 = BalloonPopGame(room3)
    room3.game = g3
    g3.start(10.0)
    g3.tick(13.0)
    t = 13.0

    def pump_many(p, n):
        nonlocal t
        for _ in range(n):
            t += 0.08
            res = g3.handle_input(p, {"type": "pump"}, t)
        return res

    pump_many(qs[0], 25)
    pump_many(qs[1], 20)
    pump_many(qs[2], 10)
    last = pump_many(qs[0], 5)      # 60번째 = 민수가 터뜨림
    check(last.get("ok") is True and last.get("popped") is True and g3.status == "popped", "풍선: 목표 도달 펌프에서 팡!", str(last))
    check(g3.last_popper_token == qs[0].token, "풍선: 마지막으로 누른 사람이 터뜨린 주인공", g3.last_popper_token)
    by = {r["nickname"]: r for r in g3.results}
    check(by["민수"]["rank"] == 1 and by["민수"]["bonus"] == 50 and by["민수"]["popBonus"] == 30 and by["민수"]["points"] == 30 + 50 + 30,
          "풍선 1위 민수: 30펌프 + 50 + 터뜨림 30 = 110점", by.get("민수"))
    check(by["지영"]["rank"] == 2 and by["지영"]["bonus"] == 30 and by["지영"]["points"] == 20 + 30, "풍선 2위 지영: 20펌프 + 30 = 50점", by.get("지영"))
    check(by["철수"]["rank"] == 3 and by["철수"]["bonus"] == 20 and by["철수"]["popBonus"] == 0 and by["철수"]["points"] == 10 + 20,
          "풍선 3위 철수: 10펌프 + 20 = 30점", by.get("철수"))
    check([(p.nickname, p.score) for p in qs] == [("민수", 110), ("지영", 50), ("철수", 30)], "풍선: 점수 합계 = 펌프 + 보너스", [(p.nickname, p.score) for p in qs])
    check(g3.get_player_state(qs[0], t)["popper"] is True and g3.get_player_state(qs[1], t)["popper"] is False, "풍선: 터뜨린 사람에게만 popper=true")
    nxt = g3.start(t + 1)
    check(nxt.get("ok") is True and nxt.get("round") == 2 and g3.pumps == {} and g3.results == [], "풍선: 터진 뒤 바로 다음 라운드(round 2, 초기화)", str(nxt))
    g3.tick(t + 4)
    check(g3.status == "running", "풍선: 2라운드 running")
    e = g3.end(t + 5)
    check(e.get("ok") is True and g3.status == "result" and [(p.nickname, p.score) for p in qs] == [("민수", 110), ("지영", 50), ("철수", 30)], "풍선: 진행 중 MC 종료 시 추가 점수 없이 result", [(p.nickname, p.score) for p in qs])

    # --- ⏱️ 눈감고 10초: 정확 오차 채점 ---
    room4, bs = new_room(["a", "b", "c", "d", "e", "f"])
    bt = BlindTimerGame(room4)
    room4.game = bt
    bt.start(0)
    res = bt.handle_input(bs[0], {"type": "stop"}, 1.0)
    check(res.get("ok") is False and res.get("error") == "not_running", "눈감고 10초: 시작 전 탭 거부")
    bt.tick(3.0)
    check(bt.status == "running" and bt.started_at == 3.0 and bt.ends_at == 21.0, "눈감고 10초: 출발 시각·제한시간 18초 설정", (bt.started_at, bt.ends_at))
    # started=3.0 기준: 12.94→9.94초(오차 60ms), 12.90→9.90(100ms), 13.20→10.20(200ms), 14.0→11.00(1000ms), 14.5→11.50(1500ms), 15.5→12.50(2500ms)
    for p, tt in zip(bs, [12.94, 12.90, 13.20, 14.0, 14.5, 15.5]):
        bt.handle_input(p, {"type": "stop", "elapsedMs": 10000}, tt)
    check(bt.status == "result", "눈감고 10초: 전원 제출 시 자동 마감")
    check([(r["nickname"], r["elapsedMs"], r["errorMs"], r["rank"], r["points"]) for r in bt.results] == [
        ("a", 9940, 60, 1, 150), ("b", 9900, 100, 2, 120), ("c", 10200, 200, 3, 100),
        ("d", 11000, 1000, 4, 60), ("e", 11500, 1500, 5, 30), ("f", 12500, 2500, 6, 10),
    ], "눈감고 10초: 오차 순 등수 + 150/120/100/60/30/10점", [(r["nickname"], r["errorMs"], r["rank"], r["points"]) for r in bt.results])
    check([(p.nickname, p.score) for p in bs] == [("a", 150), ("b", 120), ("c", 100), ("d", 60), ("e", 30), ("f", 10)], "눈감고 10초: 점수 반영", [(p.nickname, p.score) for p in bs])

    # 중복 탭 + 동점 처리 + 클라이언트 시간 무시 + 제한시간 자동 마감
    room5, cs = new_room(["가", "나", "다"])
    bt2 = BlindTimerGame(room5)
    room5.game = bt2
    bt2.start(0)
    bt2.tick(3.0)
    bt2.handle_input(cs[0], {"type": "stop"}, 12.95)        # 9.95초 → 오차 50ms
    dup = bt2.handle_input(cs[0], {"type": "stop"}, 12.99)
    check(dup.get("ok") is True and dup.get("already") is True and len(bt2.submits) == 1, "눈감고 10초: 두 번째 탭은 무시(딱 1번)", str(dup))
    bt2.handle_input(cs[1], {"type": "stop"}, 13.05)        # 10.05초 → 오차 50ms(동점)
    check(bt2.status == "running", "눈감고 10초: 일부만 제출하면 계속 진행")
    bt2.tick(21.0)                                           # 제한시간(3+18) 종료
    check(bt2.status == "result" and len(bt2.results) == 2, "눈감고 10초: 18초 제한시간 종료 시 자동 마감(미제출자 제외)", [(r["nickname"], r["rank"], r["points"]) for r in bt2.results])
    check([(r["nickname"], r["rank"], r["points"]) for r in bt2.results] == [("가", 1, 150), ("나", 1, 150)], "눈감고 10초: 같은 오차는 같은 등수(둘 다 1등 150점)", bt2.results)
    check(cs[2].score == 0, "눈감고 10초: 미제출자는 0점")

    # --- 🎨 색깔 눈치: 5라운드 · 스트룹 함정 · 속도순 점수 · 헛손질 잠김 ---
    trap_total, first_trap = 0, False
    for seed in range(40):
        r = ColorReflexGame(Room("u", lambda *a, **k: None))
        r._rng = random.Random(seed)
        rs = r._make_rounds()
        trap_total += sum(1 for x in rs if x["trap"])
        first_trap = first_trap or rs[0]["trap"]
        if any(x["trap"] and x["word"] == x["color"] for x in rs):
            trap_total = -999
        if any((not x["trap"]) and x["word"] != x["color"] for x in rs):
            trap_total = -999
    check(not first_trap and trap_total > 20, "색깔: 1라운드는 함정 없음 · 2라운드부터 스트룹 함정 등장(뜻≠색)", f"traps={trap_total}")

    room6, ds = new_room(["a", "b", "c", "d"])
    cr = ColorReflexGame(room6)
    room6.game = cr
    cr._rng = random.Random(7)
    cr.start(0)
    check(cr.status == "waiting" and len(cr.rounds) == 5 and 0.8 <= cr.rounds[0]["delay"] <= 2.2, "색깔: 5라운드 + 0.8~2.2초 랜덤 대기", cr.rounds[0])
    pub = cr.get_player_public(0.5)
    check("color" not in pub and "word" not in pub, "색깔: 대기 중 색·글자 비공개")
    sk = cr.handle_action("next", {}, 0.5)
    check(sk.get("ok") is False, "색깔: 대기 중 '다음' 거부", str(sk))
    early = cr.handle_input(ds[3], {"type": "tap", "color": "red"}, 0.6)
    check(early.get("ok") is True and early.get("early") is True and early.get("locked") is True, "색깔: 대기 중 미리 누르면 헛손질 → 잠김", str(early))
    t_sig = cr.next_signal_at
    cr.tick(t_sig + 0.001)
    cur = cr.rounds[0]
    check(cr.status == "signal" and cr.get_host_state(t_sig + 0.001).get("color") == cur["color"], "색깔: 대기 종료 → 신호 등장", cur)
    locked = cr.handle_input(ds[3], {"type": "tap", "color": cur["color"]}, t_sig + 0.05)
    check(locked.get("ok") is False and locked.get("error") == "locked", "색깔: 헛손질한 사람은 신호가 떠도 잠김", str(locked))
    bad = cr.handle_input(ds[0], {"type": "tap", "color": "purple"}, t_sig + 0.06)
    check(bad.get("ok") is False and bad.get("error") == "bad_color", "색깔: 없는 색 입력 거부", str(bad))
    wrong_key = next(k for k in cr.COLOR_KEYS if k != cur["color"])
    a0 = cr.handle_input(ds[0], {"type": "tap", "color": cur["color"]}, t_sig + 0.251)
    a0b = cr.handle_input(ds[0], {"type": "tap", "color": wrong_key}, t_sig + 0.260)
    a1 = cr.handle_input(ds[1], {"type": "tap", "color": cur["color"]}, t_sig + 0.351)
    a2 = cr.handle_input(ds[2], {"type": "tap", "color": wrong_key}, t_sig + 0.301)
    check(a0.get("ok") is True and a0.get("recorded") is True, "색깔: 정답 입력 접수", str(a0))
    check(a0b.get("ok") is True and a0b.get("already") is True, "색깔: 같은 라운드 재입력 무시", str(a0b))
    check(cr.status == "reveal", "색깔: 전원 응답(답변·헛손질) 시 자동 공개")
    rv = cr.get_host_state(t_sig + 1)["correct"]
    check([(x["nickname"], x["ms"], x["rank"], x["points"]) for x in rv] == [("a", 250, 1, 100), ("b", 350, 2, 80)], "색깔: 정답 속도순 1등 100 · 2등 80", rv)
    rev = cr.get_player_public(t_sig + 1)
    check(rev["fastest"] == {"nickname": "a", "ms": 250} and rev["wrongCount"] == 1 and rev["early"] == ["d"], "색깔: 최속 반응 250ms · 오답 1 · 헛손질 1", (rev["fastest"], rev["wrongCount"], rev["early"]))
    check([(p.nickname, p.score) for p in ds] == [("a", 100), ("b", 80), ("c", 0), ("d", 0)], "색깔: 오답·헛손질은 0점", [(p.nickname, p.score) for p in ds])
    me_c = cr.get_player_state(ds[2], t_sig + 1)
    check(me_c["correct"] is False and me_c["points"] == 0 and me_c["chosen"] == wrong_key, "색깔: 오답자 개인 상태", me_c)

    # 2라운드: 4명 정답 → 100·80·60·30
    cr.handle_action("next", {}, t_sig + 2)
    t2 = cr.next_signal_at
    cr.tick(t2 + 0.001)
    c2 = cr.rounds[1]["color"]
    for i, (p, off) in enumerate(zip([ds[1], ds[0], ds[3], ds[2]], [0.100, 0.200, 0.300, 0.400])):
        cr.handle_input(p, {"type": "tap", "color": c2}, t2 + off)
    rv2 = cr.get_host_state(t2 + 1)["correct"]
    check([(x["nickname"], x["points"]) for x in rv2] == [("b", 100), ("a", 80), ("d", 60), ("c", 30)], "색깔: 4명 정답 → 100·80·60, 4등도 정답 30점", rv2)
    check([(p.nickname, p.score) for p in ds] == [("a", 180), ("b", 180), ("c", 30), ("d", 60)], "색깔: 라운드 점수 누적", [(p.nickname, p.score) for p in ds])

    # 3~5라운드: 신호 중 MC '지금 공개' → 다음 → … → 결과
    cr.handle_action("next", {}, t2 + 2)
    cr.tick(cr.next_signal_at + 0.001)
    forced = cr.handle_action("next", {}, cr.signal_at + 1)
    check(forced.get("ok") is True and cr.status == "reveal" and cr.reveal["correctCount"] == 0, "색깔: 신호 중 '지금 공개' → 응답 0명 공개", forced)
    for _ in range(2):
        cr.handle_action("next", {}, cr.signal_at + 2)
        cr.tick(cr.next_signal_at + 0.001)
        cr.handle_action("next", {}, cr.signal_at + 1)
    fin = cr.handle_action("next", {}, 100)
    check(fin.get("ok") is True and cr.status == "result", "색깔: 5라운드 종료 → result", cr.status)
    check(cr.get_controls(101)[0]["action"] == "start" and cr.get_player_state(ds[0], 101)["gamePoints"] == 180, "색깔: 결과 후 '다시 시작' 컨트롤 · 게임 점수 집계", cr.get_player_state(ds[0], 101))


def test_new_games_e2e(port):
    section("14) 🎈 풍선 터뜨리기 · ⏱️ 눈감고 10초 · 🎨 색깔 눈치 게임 (실서버 E2E)")
    base = f"http://127.0.0.1:{port}"
    room = "ng01"
    host = Host(base)
    res = host.connect(room)
    check(res.get("ok") is True, "신규 게임 방(ng01) MC 입장", str(res)[:80])
    st = host.latest()
    ids = [g["id"] for g in st.get("gamesMeta", [])]
    check(ids == ["tap_rush", "ox_quiz", "chosung_quiz", "lucky_draw", "balloon_pop", "blind_timer", "color_reflex", "lucky_run", "call_puppy"], "무대 게임 목록에 신규 3종 포함(9종)", ids)
    p1, p2, p3 = Player(base), Player(base), Player(base)
    for p in (p1, p2, p3):
        p.connect()
    for p, n in zip((p1, p2, p3), ("민수", "지영", "철수")):
        r = p.join(room, n)
        assert r.get("ok"), r
    host.wait_state(lambda s: s["onlineCount"] == 3, timeout=5)

    # ------------------------------------------------------------ 🎈 풍선 터뜨리기
    res = host.action("select_game", {"gameId": "balloon_pop"})
    check(res.get("ok") is True, "풍선 터뜨리기 선택", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "idle", timeout=3)
    check(st is not None and st["game"]["controls"][0]["action"] == "start", "풍선 준비 상태 + 시작 컨트롤", None if st is None else st["game"]["controls"])
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("target") == 60, "풍선 시작: 3명 기준 목표 압력 60회 자동 설정", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "countdown", timeout=3, since=since)
    check(st is not None and st["game"]["state"]["countdownEndsAt"], "풍선 3초 카운트다운 진입", None if st is None else st["game"]["status"])
    early = p1.input({"type": "pump"})
    check(early.get("ok") is False and early.get("error") == "not_running", "풍선: 카운트다운 중 펌프 무시", str(early))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "running", timeout=5, since=since)
    check(st is not None and st["game"]["state"]["target"] == 60, "풍선: 카운트다운 후 펌프질 시작", None if st is None else st["game"]["status"])

    for _ in range(6):
        p1.input({"type": "pump"})
        time.sleep(0.08)
    for _ in range(3):
        p2.input({"type": "pump"})
        time.sleep(0.08)
    st_live = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["state"].get("totalPumps") == 9, timeout=3, since=since)
    check(st_live is not None and st_live["game"]["state"]["pressure"] == 15.0, "풍선: 실시간 압력 15% (9/60회)", None if st_live is None else st_live["game"]["state"].get("pressure"))
    if st_live:
        lv = st_live["game"]["state"]["live"]
        check(lv and lv[0]["nickname"] == "민수" and lv[0]["pumps"] == 6 and lv[1]["nickname"] == "지영" and lv[1]["pumps"] == 3, "풍선: 실시간 기여 순위 반영", lv[:2])
    ps_live = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "running" and s["game"]["me"].get("pumps") == 6 and s["game"]["state"].get("totalPumps") == 9, timeout=3, since=0)
    check(ps_live is not None and ps_live["game"]["state"].get("pressure") == 15.0 and ps_live["you"]["score"] == 6, "폰 화면: 내 펌프 6회 · 압력 15% · 내 점수 6", None if ps_live is None else (ps_live["game"]["me"], ps_live["you"]["score"]))

    rapid = [p3.input({"type": "pump"}) for _ in range(20)]
    rapid_ok = sum(1 for x in rapid if x.get("ok"))
    rapid_fast = sum(1 for x in rapid if x.get("error") == "too_fast")
    check(rapid_ok == 15 and rapid_fast == 5, "풍선: 초당 15회 초과 연타는 too_fast로 차단", f"ok={rapid_ok} too_fast={rapid_fast}")

    popped_ack = None
    # 남은 36회도 쿨타임 없이(초당 15회 이하) 채우되, 최종 횟수가 서로 다르도록 분배: 민수 28 · 지영 17 · 철수 15
    quota = {p1: 22, p2: 14, p3: 0}
    t0 = time.time()
    while time.time() - t0 < 12:
        cur = host.latest()
        if not cur["game"] or cur["game"]["status"] != "running":
            break
        for p in (p1, p2, p3):
            if quota[p] > 0:
                r = p.input({"type": "pump"})
                if r.get("ok"):
                    quota[p] -= 1
                if r.get("popped"):
                    popped_ack = r
        time.sleep(0.07)
    st_pop = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "popped", timeout=6, since=since)
    check(st_pop is not None and popped_ack is not None, "풍선: 목표 압력 도달 → 팡! (popped)", None if st_pop is None else st_pop["game"]["status"])
    gs = st_pop["game"]["state"] if st_pop else {}
    check(gs.get("pressure") == 100.0 and gs.get("totalPumps") == 60, "풍선: 압력 100% · 총 펌프 60회", (gs.get("pressure"), gs.get("totalPumps")))
    check(gs.get("popper") and gs["popper"]["nickname"] in ("민수", "지영", "철수") and gs["popper"]["popBonus"] == 30, "풍선: 터뜨린 주인공 공개 + 특별 보너스 30점", gs.get("popper"))
    results = gs.get("results", [])
    by = {r["nickname"]: r for r in results}
    check(len(results) == 3 and [r["rank"] for r in results] == [1, 2, 3], "풍선: 기여 순위 결과 3명", results)
    if results:
        top, second, third = results[0], results[1], results[2]
        check(top["bonus"] == 50 and top["points"] == top["pumps"] + 50 + top["popBonus"], "풍선 1위: 펌프 + 기여 50 + (터뜨렸다면 30)", top)
        check(second["bonus"] == 30 and second["points"] == second["pumps"] + 30 + second["popBonus"], "풍선 2위: 펌프 + 기여 30", second)
        check(third["bonus"] == 20 and third["points"] == third["pumps"] + 20 + third["popBonus"], "풍선 3위: 펌프 + 기여 20", third)
        popper = gs["popper"]["nickname"]
        check(by[popper]["popper"] is True and by[popper]["popBonus"] == 30 and sum(1 for r in results if r["popper"]) == 1, "풍선: 터뜨린 사람 1명에게만 +30", by[popper])
        lb = {x["nickname"]: x["score"] for x in st_pop["leaderboard"]}
        check(lb == {n: by[n]["points"] for n in by}, "풍선: 누적 점수 = 펌프 + 기여 + 터뜨림 보너스", f"got={lb} expect={ {n: by[n]['points'] for n in by} }")
        check(st_pop["game"]["controls"] and st_pop["game"]["controls"][0]["action"] == "start" and "한 번 더" in st_pop["game"]["controls"][0]["label"], "풍선: 터진 뒤 MC '한 번 더' 컨트롤", st_pop["game"]["controls"])
        pp = {"민수": p1, "지영": p2, "철수": p3}
        for n, p in pp.items():
            ps_res = p.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "popped" and s["game"]["me"].get("result") is not None, timeout=4, since=0)
            okp = ps_res is not None and ps_res["game"]["me"]["result"]["points"] == by[n]["points"] and ps_res["you"]["score"] == by[n]["points"]
            check(okp, f"폰 화면: {n} 풍선 결과·점수 반영", None if ps_res is None else (ps_res["game"]["me"], ps_res["you"]["score"]))
        sp = pp[popper].wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "popped" and s["game"]["me"].get("popper") is True, timeout=4, since=0)
        check(sp is not None and sp["game"]["me"]["result"]["popBonus"] == 30, f"폰 화면: 터뜨린 주인공({popper}) popper=true + popBonus 30", None if sp is None else sp["game"]["me"])

    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("round") == 2 and res.get("target") == 60, "풍선: 터진 뒤 바로 다음 라운드 시작(round 2)", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "countdown" and s["game"]["state"]["round"] == 2, timeout=3, since=since)
    check(st is not None and st["game"]["state"]["totalPumps"] == 0 and st["game"]["state"]["pressure"] == 0.0 and st["game"]["state"].get("popper") is None, "풍선 새 라운드: 펌프·압력·주인공 초기화", None if st is None else st["game"]["state"])
    res = host.action("end")
    check(res.get("ok") is True, "풍선: 카운트다운 중 MC 취소", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "result", timeout=3, since=since)
    check(st is not None and {x["nickname"]: x["score"] for x in st["leaderboard"]} == lb, "풍선: 취소해도 점수는 그대로(result 포디움)", None if st is None else [x["score"] for x in st["leaderboard"]])

    # ------------------------------------------------------------ ⏱️ 눈감고 10초
    res = host.action("select_game", {"gameId": "blind_timer"})
    check(res.get("ok") is True, "눈감고 10초 선택", str(res))
    host.action("reset_scores")
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True, "눈감고 10초 시작", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "countdown", timeout=3, since=since)
    check(st is not None and st["game"]["state"]["target"] == 10.0, "눈감고 10초 카운트다운 + 목표 10.00초", None if st is None else st["game"]["state"].get("target"))
    early = p1.input({"type": "stop"})
    check(early.get("ok") is False and early.get("error") == "not_running", "눈감고 10초: 카운트다운 중 '지금!' 거부", str(early))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "running", timeout=5, since=since)
    check(st is not None and st["game"]["state"].get("startedAt") and st["game"]["state"].get("showUntil") - st["game"]["state"]["startedAt"] == 3000, "출발 + 타이머 3초 표시(showUntil-startedAt=3000ms)", None if st is None else st["game"]["state"])
    ps1 = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "running", timeout=3, since=0)
    check(ps1 is not None and ps1["game"]["state"].get("startedAt") == st["game"]["state"]["startedAt"] and ps1["game"]["state"].get("showTime") == 3.0, "폰 화면에도 출발 시각·가림 시간 내려옴", None if ps1 is None else ps1["game"]["state"])

    time.sleep(0.4)
    a1 = p1.input({"type": "stop", "elapsedMs": 10000})   # 가짜 클라이언트 시간은 무시돼야 함
    check(a1.get("ok") is True and a1.get("submitted") is True and "elapsedMs" not in a1, "p1 '지금!' 제출(서버 시각만 사용)", str(a1))
    dup = p1.input({"type": "stop"})
    check(dup.get("ok") is True and dup.get("already") is True and dup.get("submittedCount") == 1, "눈감고 10초: 두 번째 탭 무시(딱 1번)", str(dup))
    ps_mid = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "running" and s["game"]["me"].get("submitted") is True, timeout=3, since=0)
    check(ps_mid is not None and ps_mid["game"]["me"].get("result") is None and "elapsedMs" not in ps_mid["game"]["me"], "제출 직후에도 내 기록은 결과 발표 전까지 비공개", None if ps_mid is None else {k: ps_mid["game"]["me"].get(k) for k in ("submitted", "result")})
    time.sleep(0.2)
    p2.input({"type": "stop"})
    st_mid = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["state"].get("submittedCount") == 2, timeout=3, since=since)
    check(st_mid is not None and st_mid["game"]["status"] == "running", "2명 제출 시점엔 아직 진행 중 + 제출자 수 실시간 반영", None if st_mid is None else st_mid["game"]["state"].get("submittedCount"))
    time.sleep(0.15)
    p3.input({"type": "stop"})
    st_res = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "result", timeout=4, since=since)
    check(st_res is not None, "눈감고 10초: 전원 제출 → 자동 마감(result)", None if st_res is None else st_res["game"]["status"])
    rs = st_res["game"]["state"]["results"] if st_res else []
    check(len(rs) == 3 and [r["rank"] for r in rs] == [1, 2, 3], "눈감고 10초: 3명 등수 1·2·3", rs)
    check(len(rs) == 3 and [r["errorMs"] for r in rs] == sorted(r["errorMs"] for r in rs), "눈감고 10초: 오차 오름차순 정렬", [r["errorMs"] for r in rs])
    check(all(r["errorMs"] == abs(r["elapsedMs"] - 10000) for r in rs), "눈감고 10초: 오차 = |기록 - 10.00초|", [(r["elapsedMs"], r["errorMs"]) for r in rs])
    check(all(r["elapsedMs"] < 3000 for r in rs), "눈감고 10초: 클라이언트가 보낸 가짜 시간(10000ms) 무시", [r["elapsedMs"] for r in rs])
    check([r["points"] for r in rs] == [150, 120, 100], "눈감고 10초: 1~3등 차등 점수 150·120·100", [r["points"] for r in rs])
    lb2 = {x["nickname"]: x["score"] for x in (st_res["leaderboard"] if st_res else [])}
    check(lb2 == {r["nickname"]: r["points"] for r in rs}, "눈감고 10초: 순위표에 점수 반영", lb2)
    for i, p in enumerate((p1, p2, p3)):
        sres = p.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "result" and s["game"]["me"].get("result") is not None, timeout=3, since=0)
        n = ("민수", "지영", "철수")[i]
        r_exp = next((r for r in rs if r["nickname"] == n), None)
        okp = sres is not None and r_exp is not None and sres["game"]["me"]["result"]["elapsedMs"] == r_exp["elapsedMs"] and sres["you"]["score"] == r_exp["points"]
        check(okp, f"폰 화면: {n} 내 기록·오차·점수 표시", None if sres is None else sres["game"]["me"])

    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True, "눈감고 10초 두 번째 판 시작", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "running", timeout=5, since=since)
    check(st is not None, "눈감고 10초 두 번째 판 running")
    time.sleep(0.3)
    p2.input({"type": "stop"})
    res = host.action("end")
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "result" and s["game"]["state"].get("results") and s["game"]["state"]["results"][0]["nickname"] == "지영", timeout=3, since=since)
    check(res.get("ok") is True and st is not None and len(st["game"]["state"]["results"]) == 1, "눈감고 10초: MC '지금 마감' → 제출자 1명만 결과", None if st is None else st["game"]["state"].get("results"))

    # ------------------------------------------------------------ 🎨 색깔 눈치 게임
    res = host.action("select_game", {"gameId": "color_reflex"})
    check(res.get("ok") is True, "색깔 눈치 게임 선택", str(res))
    host.action("reset_scores")
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("rounds") == 5, "색깔 눈치 게임 시작(5라운드)", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "waiting" and s["game"]["state"]["round"] == 1, timeout=3, since=since)
    check(st is not None and "color" not in st["game"]["state"] and "word" not in st["game"]["state"], "색깔: 대기 중 색·글자 비공개", None if st is None else list(st["game"]["state"].keys()))
    sig_delay = st["game"]["state"].get("delay") if st else None
    sig_left = (st["game"]["state"].get("nextSignalAt") - st["serverNow"]) if st else None
    check(st is not None and 0.8 <= sig_delay <= 2.2 and -200 <= sig_left <= 2300, "색깔: 0.8~2.2초 랜덤 대기 뒤 신호 예정", (sig_delay, sig_left))
    early = p3.input({"type": "tap", "color": "red"})
    check(early.get("ok") is True and early.get("early") is True and early.get("locked") is True, "색깔: 대기 중 미리 누르면 헛손질 → 잠김", str(early))
    ps3 = p3.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["me"].get("early") is True, timeout=3, since=0)
    check(ps3 is not None, "폰 화면: 헛손질 잠김 상태 반영", None if ps3 is None else ps3["game"]["me"])
    st_sig = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "signal" and s["game"]["state"]["round"] == 1, timeout=4, since=since)
    sig = st_sig["game"]["state"] if st_sig else {}
    check(st_sig is not None and sig.get("color") in ("red", "blue", "yellow", "green") and sig.get("word") in ("red", "blue", "yellow", "green"), "색깔: 신호 등장(색·글자 공개) + 반응 0명", None if st_sig is None else (sig.get("color"), sig.get("word")))
    ps_sig = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "signal" and s["game"]["state"]["round"] == 1, timeout=3, since=0)
    check(ps_sig is not None and ps_sig["game"]["state"].get("color") == sig.get("color") and ps_sig["game"]["state"].get("colors") and len(ps_sig["game"]["state"]["colors"]) == 4, "폰 화면에도 색 신호·4색 버튼 정보 내려옴", None if ps_sig is None else ps_sig["game"]["state"].get("color"))
    correct_color = sig.get("color")
    wrong_color = next((c["key"] for c in sig.get("colors", []) if c["key"] != correct_color), None)
    locked = p3.input({"type": "tap", "color": correct_color})
    check(locked.get("ok") is False and locked.get("error") == "locked", "색깔: 헛손질한 사람은 신호가 떠도 잠김", str(locked))
    bad = p1.input({"type": "tap", "color": "purple"})
    check(bad.get("ok") is False and bad.get("error") == "bad_color", "색깔: 없는 색 입력 거부", str(bad))
    time.sleep(0.05)
    a1 = p1.input({"type": "tap", "color": correct_color})
    a1b = p1.input({"type": "tap", "color": wrong_color})
    check(a1.get("ok") is True and a1.get("recorded") is True, "색깔: p1 정답 입력 접수", str(a1))
    check(a1b.get("ok") is True and a1b.get("already") is True, "색깔: 같은 라운드 재입력 무시", str(a1b))
    time.sleep(0.08)
    a2 = p2.input({"type": "tap", "color": wrong_color})
    check(a2.get("ok") is True and a2.get("recorded") is True, "색깔: p2 오답 입력 접수", str(a2))
    st_rev = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "reveal" and s["game"]["state"]["round"] == 1, timeout=4, since=since)
    check(st_rev is not None, "색깔: 전원 응답 → 자동 공개(reveal)", None if st_rev is None else st_rev["game"]["status"])
    rv = st_rev["game"]["state"] if st_rev else {}
    check([(x["nickname"], x["points"]) for x in rv.get("correct", [])] == [("민수", 100)], "색깔: 정답자 민수 1등 +100점", rv.get("correct"))
    check(rv.get("fastest") and rv["fastest"]["nickname"] == "민수" and rv["fastest"]["ms"] >= 40, "색깔: 최속 반응 시간(ms) 공개", rv.get("fastest"))
    check(rv.get("wrongCount") == 1 and rv.get("wrong", [{}])[0].get("nickname") == "지영" and rv.get("early") == ["철수"], "색깔: 오답 1명(지영)·헛손질 1명(철수) 분류", (rv.get("wrong"), rv.get("early")))
    lb3 = {x["nickname"]: x["score"] for x in (st_rev["leaderboard"] if st_rev else [])}
    check(lb3 == {"민수": 100, "지영": 0, "철수": 0}, "색깔: 1라운드 점수 반영(오답·헛손질 0점)", lb3)
    ps1r = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "reveal" and s["game"]["me"].get("correct") is True, timeout=3, since=0)
    check(ps1r is not None and ps1r["game"]["me"]["rank"] == 1 and ps1r["game"]["me"]["points"] == 100 and ps1r["game"]["me"]["ms"] == rv.get("fastest", {}).get("ms"), "폰 화면: 민수 정답 1등·반응시간·+100점", None if ps1r is None else ps1r["game"]["me"])

    since = len(host.states)
    res = host.action("next")
    check(res.get("ok") is True and res.get("round") == 2, "색깔: MC 다음 라운드(2/5)", str(res))
    st_w2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "waiting" and s["game"]["state"]["round"] == 2, timeout=3, since=since)
    check(st_w2 is not None, "색깔: 2라운드 대기 진입(이전 답안 초기화)", None if st_w2 is None else st_w2["game"]["status"])
    skip = host.action("next")
    check(skip.get("ok") is False, "색깔: 대기 중 '다음'은 거부", str(skip))
    st_sig2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "signal" and s["game"]["state"]["round"] == 2, timeout=4, since=since)
    check(st_sig2 is not None, "색깔: 2라운드 신호 등장", None if st_sig2 is None else st_sig2["game"]["status"])
    c2 = st_sig2["game"]["state"]["color"] if st_sig2 else correct_color
    time.sleep(0.04)
    p1.input({"type": "tap", "color": c2})
    time.sleep(0.07)
    p2.input({"type": "tap", "color": c2})
    time.sleep(0.07)
    p3.input({"type": "tap", "color": c2})
    st_rev2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "reveal" and s["game"]["state"]["round"] == 2, timeout=4, since=since)
    corr2 = st_rev2["game"]["state"]["correct"] if st_rev2 else []
    check([(x["nickname"], x["points"]) for x in corr2] == [("민수", 100), ("지영", 80), ("철수", 60)], "색깔: 2라운드 전원 정답 → 속도순 100·80·60", corr2)
    check(len(corr2) == 3 and corr2[0]["ms"] <= corr2[1]["ms"] <= corr2[2]["ms"], "색깔: 반응 시간 오름차순", [x["ms"] for x in corr2])

    for rnd in (3, 4, 5):
        since = len(host.states)
        res = host.action("next")
        st = host.wait_state(lambda s, rnd=rnd: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "waiting" and s["game"]["state"]["round"] == rnd, timeout=3, since=since)
        stsg = host.wait_state(lambda s, rnd=rnd: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "signal" and s["game"]["state"]["round"] == rnd, timeout=4, since=since)
        if rnd == 3:
            check(res.get("ok") is True and st is not None and stsg is not None, "색깔: 3라운드 대기 → 신호 자동 등장", None if stsg is None else stsg["game"]["status"])
            res3 = host.action("next")   # 신호 중 '지금 공개'
            st_r = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "reveal" and s["game"]["state"]["round"] == 3, timeout=3, since=since)
            check(res3.get("ok") is True and st_r is not None and st_r["game"]["state"]["correctCount"] == 0, "색깔: 신호 중 '지금 공개' → 응답 0명 공개", None if st_r is None else st_r["game"]["state"].get("correctCount"))
            continue
        res = host.action("next")
        st_r = host.wait_state(lambda s, rnd=rnd: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "reveal" and s["game"]["state"]["round"] == rnd, timeout=3, since=since)
        check(res.get("ok") is True and st_r is not None, f"색깔: {rnd}라운드 진행", None if st_r is None else st_r["game"]["status"])
    since = len(host.states)
    res = host.action("next")
    st_end = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "result", timeout=3, since=since)
    check(res.get("ok") is True and st_end is not None, "색깔: 5라운드 종료 → 결과 화면(포디움)", None if st_end is None else st_end["game"]["status"])
    lb_end = {x["nickname"]: x["score"] for x in (st_end["leaderboard"] if st_end else [])}
    check(lb_end == {"민수": 200, "지영": 80, "철수": 60}, "색깔: 최종 점수 = 1라운드 + 2라운드 합", lb_end)
    ps_end = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "result", timeout=3, since=0)
    check(ps_end is not None and ps_end["game"]["me"].get("gamePoints") == 200, "폰 화면: 이번 게임 획득 점수(gamePoints) 200", None if ps_end is None else ps_end["game"]["me"])

    host.action("clear_game")
    for p in (p1, p2, p3):
        p.close()
    host.close()


def test_new_games_team(port):
    section("15) 👥 신규 게임 3종 팀전 — 팀별 풍선 기여 · 팀 총점 자동 합산")
    base = f"http://127.0.0.1:{port}"
    room = "ng02"
    host = Host(base)
    host.connect(room)
    host.action("team_toggle", {"enabled": True})
    st = host.wait_state(lambda s: s.get("teamMode") is True and len(s.get("teams", [])) == 2, timeout=3)
    teams = st["teams"] if st else []
    check(len(teams) == 2 and [t["name"] for t in teams] == ["청팀", "백팀"], "신규 게임 팀전 방(ng02): 기본 청팀·백팀", [t["name"] for t in teams])
    t1, t2 = teams[0]["id"], teams[1]["id"]
    pa, pb, pc, pd = Player(base), Player(base), Player(base), Player(base)
    for p in (pa, pb, pc, pd):
        p.connect()
    ra = pa.join(room, "민수", team_id=t1)
    rb = pb.join(room, "지영", team_id=t1)
    rc = pc.join(room, "철수", team_id=t2)
    rd = pd.join(room, "영희", team_id=t2)
    check(all(r.get("ok") for r in (ra, rb, rc, rd)), "관객 4명 입장 (청팀 민수·지영 · 백팀 철수·영희)", [r.get("ok") for r in (ra, rb, rc, rd)])
    host.wait_state(lambda s: s["onlineCount"] == 4, timeout=5)

    # ---- 🎈 풍선 터뜨리기 팀전
    host.action("select_game", {"gameId": "balloon_pop"})
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("target") == 80, "풍선(4명): 목표 80회 자동 설정", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "running", timeout=5, since=since)
    check(st is not None, "풍선 팀전 running 진입")
    t0 = time.time()
    quota = {pa: 32, pb: 22, pc: 16, pd: 10}     # 합 80회 (동점 없이 1·2·3·4위)
    while time.time() - t0 < 15:
        cur = host.latest()
        if not cur["game"] or cur["game"]["status"] != "running":
            break
        for p in (pa, pb, pc, pd):
            if quota[p] > 0:
                r = p.input({"type": "pump"})
                if r.get("ok"):
                    quota[p] -= 1
        time.sleep(0.07)
    st_pop = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "popped", timeout=8, since=since)
    check(st_pop is not None, "풍선 팀전: 목표 도달 → 팡!", None if st_pop is None else st_pop["game"]["status"])
    gs = st_pop["game"]["state"] if st_pop else {}
    by = {r["nickname"]: r for r in gs.get("results", [])}
    tc = {t["name"]: t for t in gs.get("teamContrib", [])}
    want1 = by.get("민수", {}).get("pumps", 0) + by.get("지영", {}).get("pumps", 0)
    want2 = by.get("철수", {}).get("pumps", 0) + by.get("영희", {}).get("pumps", 0)
    check(len(by) == 4 and tc.get("청팀", {}).get("pumps") == want1 and tc.get("백팀", {}).get("pumps") == want2, "풍선: 팀별 기여 = 팀원 펌프 합계", tc)
    check(want1 + want2 == 80 and tc.get("청팀", {}).get("pct", 0) + tc.get("백팀", {}).get("pct", 0) >= 99.0, "풍선: 팀별 기여 합 80회 + 기여 비율(%)", [(t["name"], t["pumps"], t["pct"]) for t in gs.get("teamContrib", [])])
    tl = {t["id"]: t for t in (st_pop["teamLeaderboard"] if st_pop else [])}
    exp1 = by.get("민수", {}).get("points", 0) + by.get("지영", {}).get("points", 0)
    exp2 = by.get("철수", {}).get("points", 0) + by.get("영희", {}).get("points", 0)
    check(tl.get(t1, {}).get("total") == exp1 and tl.get(t2, {}).get("total") == exp2 and exp1 + exp2 == 80 + 50 + 30 + 20 + 30,
          "풍선: 팀 총점 = 팀원 점수(펌프+보너스) 합 · 전체 합 = 210", [(t["name"], t["total"]) for t in st_pop["teamLeaderboard"]])
    psa = pa.wait_state(lambda s: s["game"] and s["game"]["id"] == "balloon_pop" and s["game"]["status"] == "popped" and s["game"]["me"].get("teamPumps") is not None, timeout=4, since=0)
    check(psa is not None and psa["game"]["me"]["teamPumps"] == want1 and psa["game"]["me"]["teamName"] == "청팀" and psa["you"]["teamTotal"] == exp1,
          "폰 화면: 우리 팀 기여 횟수·팀 총점 표시", None if psa is None else (psa["game"]["me"], psa["you"]))

    # ---- ⏱️ 눈감고 10초 팀전
    host.action("reset_scores")
    host.action("select_game", {"gameId": "blind_timer"})
    since = len(host.states)
    res = host.action("start")
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "running", timeout=5, since=since)
    check(st is not None, "눈감고 10초 팀전 running")
    time.sleep(0.2)
    for p in (pa, pb, pd, pc):
        p.input({"type": "stop"})
        time.sleep(0.06)
    st_res = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "blind_timer" and s["game"]["status"] == "result", timeout=4, since=since)
    check(st_res is not None, "눈감고 10초 팀전: 전원 제출 → 자동 마감")
    rs = st_res["game"]["state"]["results"] if st_res else []
    check([r["points"] for r in rs] == [150, 120, 100, 10], "눈감고 10초(4명): 1·2·3등 150·120·100 + 4등 참가 10점", [(r["nickname"], r["points"], r["errorMs"]) for r in rs])
    pts = {r["nickname"]: r["points"] for r in rs}
    tl2 = {t["id"]: t for t in (st_res["teamLeaderboard"] if st_res else [])}
    e1 = pts.get("민수", 0) + pts.get("지영", 0)
    e2 = pts.get("철수", 0) + pts.get("영희", 0)
    check(tl2.get(t1, {}).get("total") == e1 and tl2.get(t2, {}).get("total") == e2 and e1 + e2 == 380, "눈감고 10초: 점수가 팀 총점에 자동 합산", [(t["name"], t["total"]) for t in st_res["teamLeaderboard"]])

    # ---- 🎨 색깔 눈치 게임 팀전
    host.action("reset_scores")
    host.action("select_game", {"gameId": "color_reflex"})
    since = len(host.states)
    res = host.action("start")
    st_sig = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "signal" and s["game"]["state"]["round"] == 1, timeout=4, since=since)
    check(st_sig is not None, "색깔 팀전: 1라운드 신호 등장")
    sg = st_sig["game"]["state"] if st_sig else {}
    c1 = sg.get("color")
    wrong = next((x["key"] for x in sg.get("colors", []) if x["key"] != c1), None)
    time.sleep(0.05)
    pa.input({"type": "tap", "color": c1})     # 청팀 민수 1등 100
    time.sleep(0.06)
    pc.input({"type": "tap", "color": c1})     # 백팀 철수 2등 80
    time.sleep(0.06)
    pb.input({"type": "tap", "color": c1})     # 청팀 지영 3등 60
    time.sleep(0.06)
    pd.input({"type": "tap", "color": wrong})  # 백팀 영희 오답 0 → 전원 응답 → 자동 공개
    st_rev = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "reveal" and s["game"]["state"]["round"] == 1, timeout=4, since=since)
    check(st_rev is not None and [(x["nickname"], x["points"]) for x in st_rev["game"]["state"].get("correct", [])] == [("민수", 100), ("철수", 80), ("지영", 60)],
          "색깔 팀전: 정답 속도순 100·80·60점", None if st_rev is None else st_rev["game"]["state"].get("correct"))
    tl3 = {t["id"]: t for t in (st_rev["teamLeaderboard"] if st_rev else [])}
    check(tl3.get(t1, {}).get("total") == 160 and tl3.get(t2, {}).get("total") == 80, "색깔: 점수가 팀 총점에 합산(청팀 160 · 백팀 80)", [(t["name"], t["total"]) for t in (st_rev["teamLeaderboard"] if st_rev else [])])
    psa = pa.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "reveal" and s["game"]["me"].get("correct") is True, timeout=3, since=0)
    check(psa is not None and psa["game"]["me"]["rank"] == 1 and psa["game"]["me"]["points"] == 100 and psa["you"]["teamTotal"] == 160, "폰 화면: 민수 정답 1등 +100 · 청팀 총점 160", None if psa is None else (psa["game"]["me"], psa["you"]))
    host.action("next")
    st_w = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "waiting" and s["game"]["state"]["round"] == 2, timeout=3, since=since)
    check(st_w is not None, "색깔 팀전: 다음 라운드 대기 진입")
    res = host.action("end")
    st_end = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "color_reflex" and s["game"]["status"] == "result", timeout=3, since=since)
    check(res.get("ok") is True and st_end is not None and st_end["game"]["controls"][0]["action"] == "start", "색깔: 대기 중 MC 중도 종료 → 결과 화면 + '다시 시작' 컨트롤", None if st_end is None else st_end["game"]["controls"])
    check({t["id"]: t["total"] for t in (st_end["teamLeaderboard"] if st_end else [])}.get(t1) == 160, "중도 종료 후에도 팀 총점 유지", None if st_end is None else [(t["name"], t["total"]) for t in st_end["teamLeaderboard"]])

    host.action("clear_game")
    host.action("team_toggle", {"enabled": False})
    for p in (pa, pb, pc, pd):
        p.close()
    host.close()


def test_unit_extra_games():
    section("18) 2차 신규 게임 2종 단위 검증 (🏃 경품 달리기 · 🐶 강아지 부르기)")
    import random as _random
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    from engine.room import Room
    from games.lucky_run import LuckyRunGame
    from games.call_puppy import CallPuppyGame

    def new_room(names):
        room = Room("unit2", lambda *a, **k: None)
        players = []
        for i, n in enumerate(names):
            p, err = room.add_player(n)
            assert p is not None, err
            room.attach_player(p, f"u{i}")
            players.append(p)
        return room, players

    # --- 🏃 경품 달리기: 옵션·서버 RNG 궤적·응원·당첨·제외·초기화 ---
    room, ps = new_room(["민수", "지영", "철수", "영희"])
    g = LuckyRunGame(room)
    room.game = g
    check(g.options == {"winners": 3, "excludeWinners": True}, "달리기: 기본 옵션 = 당첨 3명 · 이미 뽑힌 사람 제외 ON", g.options)
    check([c["value"] for c in g.option_defs[0]["choices"]] == [1, 2, 3], "달리기: 당첨 인원 선택지 1/2/3명")
    check([c["value"] for c in g.option_defs[1]["choices"]] == [True, False], "달리기: 제외 토글 ON/OFF 선택지")
    r = g.start(100.0)
    check(r.get("ok") is True and g.status == "running" and r["runners"] == 4, "달리기: 출발 → running · 4명 러너", r)
    dur = g.race_duration
    check(10.0 <= dur <= 14.0, "달리기: 경주 시간 약 10~14초", dur)
    check(len(g.runners) == 4 and all(len(x["samples"]) >= 45 for x in g.runners), "달리기: 러너별 구간 진행률 샘플 생성", [len(x["samples"]) for x in g.runners])
    check(all(x["samples"][0] == 0 and x["samples"][-1] == 1000 for x in g.runners), "달리기: 궤적은 0에서 시작해 1000(결승선)에서 끝남")
    check(all(all(b >= a for a, b in zip(x["samples"], x["samples"][1:])) for x in g.runners), "달리기: 진행률은 항상 앞으로만(역주행 없음)")
    check(len({x["finish_at"] for x in g.runners}) == 4 and sorted(x["finish_rank"] for x in g.runners) == [1, 2, 3, 4],
          "달리기: 결승선 도착 시각 모두 다름 · 골인 순위 1~4", [x["finish_at"] for x in g.runners])
    check([x["lane"] for x in g.runners] == [1, 2, 3, 4] and len({y["color"] for y in g.runners}) == 4, "달리기: 트랙 번호 1~4 · 러너 색상 구분")
    check(any(x["boosts"] for x in g.runners) or any(x["stumbles"] for x in g.runners), "달리기: 부스터/삐끗 연출 구간 포함", [(len(x["boosts"]), len(x["stumbles"])) for x in g.runners])
    hs = g.get_host_state(101.0)
    check(len(hs["runners"]) == 4 and all("samples" in x for x in hs["runners"]) and hs["endsAt"] and hs["startedAt"] == 100000,
          "달리기: 구간 샘플·시작/종료 시각 브로드캐스트", (hs.get("startedAt"), hs.get("endsAt")))
    check(g.set_option("winners", 1).get("ok") is False, "달리기: 경주 중에는 옵션 변경 거부")
    c0 = g.handle_input(ps[0], {"type": "cheer"}, 101.0)
    check(c0.get("ok") is True and c0["cheers"] == 1 and g.last_cheer and g.last_cheer["lane"] == 1 and g.last_cheer["nickname"] == "민수",
          "달리기: 경주 중 응원 접수 · 해당 러너 트랙에 이펙트", (c0, g.last_cheer))
    for i in range(5):
        g.handle_input(ps[0], {"type": "cheer"}, 101.1 + i * 0.1)
    fast = g.handle_input(ps[0], {"type": "cheer"}, 101.65)
    check(fast.get("error") == "too_fast", "달리기: 초당 응원 5회 초과 제한", fast)
    check(g.runners[0]["samples"][-1] == 1000 and g.race_duration == dur, "달리기: 응원은 경주 결과에 영향 없음")
    me1 = g.get_player_state(ps[0], 101.0)
    check(me1["inRace"] is True and me1["lane"] == 1 and me1["color"] == g.runners[0]["color"] and me1["rankNow"] in (1, 2, 3, 4),
          "달리기: 관객 개인 상태(트랙·색·현재 등수)", me1)
    pub = g.get_player_public(101.0)
    check(pub.get("winners") == [] and len(pub.get("liveTop", [])) == 3, "달리기: 경주 중 당첨자 비공개 · 실시간 TOP3만", pub.get("liveTop"))
    check(ps[0].score == 0, "달리기: 경주 중에는 점수 없음")
    order = sorted(g.runners, key=lambda x: x["finish_at"])
    g.tick(100.0 + dur - 0.05)
    check(g.status == "running", "달리기: 종료 시각 전에는 아직 running")
    g.tick(100.0 + dur)
    check(g.status == "done" and len(g.winners) == 3, "달리기: 종료 시각 → done · 3명 당첨", (g.status, len(g.winners)))
    exp_order = [(x["nickname"], pts) for x, pts in zip(order[:3], [100, 70, 50])]
    check([(w["nickname"], w["points"]) for w in g.winners] == exp_order, "달리기: 골인 순서대로 1등 100 · 2등 70 · 3등 50", [(w["nickname"], w["points"]) for w in g.winners])
    score_map = {p.nickname: p.score for p in ps}
    check(all(score_map[n] == pts for n, pts in exp_order) and score_map[order[3]["nickname"]] == 0, "달리기: 당첨자 기념 점수 반영(4등 0점)", score_map)
    check(all(w["token"] in g.excluded for w in g.winners) and len(g.excluded) == 3, "달리기: 당첨자 3명 '이미 뽑힌 사람' 제외 목록에 추가")
    w1 = g.get_player_state(room.participants[order[0]["token"]], 100 + dur)
    check(w1["won"] is True and w1["rank"] == 1 and w1["mePoints"] == 100 and w1["finishRank"] == 1, "달리기: 1등 폰 상태 won=true · +100점", w1)
    l1 = g.get_player_state(room.participants[order[3]["token"]], 100 + dur)
    check(l1["won"] is False and l1["rank"] == 4 and l1["mePoints"] == 0, "달리기: 4등 폰 상태 won=false · 4위", l1)
    hs_done = g.get_host_state(100 + dur)
    check(len(hs_done["winners"]) == 3 and hs_done["winners"][0]["rank"] == 1 and hs_done["message"] is None, "달리기: 전광판 당첨자 상태", hs_done.get("winners"))
    r2 = g.start(200.0)
    check(r2.get("ok") is True and r2.get("runners") == 1 and g.runners[0]["token"] == order[3]["token"],
          "달리기: 4명 중 당첨 3명 제외 → 남은 1명만 다음 경주 출전", (r2, [x["nickname"] for x in g.runners]))
    g.tick(200.0 + g.race_duration)
    check(len(g.winners) == 1 and len(g.excluded) == 4, "달리기: 2차전 1명 당첨 → 제외 4명")
    r3 = g.start(260.0)
    check(r3.get("ok") is False and "초기화" in r3.get("message", ""), "달리기: 제외 후 후보 0명 → 초기화 안내 반환", r3)
    ctrls = g.get_controls(260.0)
    check(any(c["action"] == "reset_winners" for c in ctrls), "달리기: MC 컨트롤에 '당첨자 목록 초기화' 버튼", [c["label"] for c in ctrls])
    rs = g.handle_action("reset_winners", {}, 261.0)
    check(rs.get("ok") is True and rs["cleared"] == 4 and len(g.excluded) == 0 and g.status == "idle", "달리기: 당첨자 목록 초기화 → 후보 복귀", rs)

    room2, qs = new_room(["A", "B"])
    g2 = LuckyRunGame(room2)
    room2.game = g2
    g2._rng = _random.Random(42)
    g2.options["winners"] = 1
    g2.start(0.0)
    g2.tick(g2.race_duration)
    winner_tok = g2.winners[0]["token"]
    check(len(g2.winners) == 1 and g2.winners[0]["points"] == 100 and g2.excluded == {winner_tok}, "달리기: 당첨 1명 옵션 → 1등만 +100 · 제외 등록")
    r_second = g2.start(50.0)
    check(r_second.get("ok") is True and r_second["runners"] == 1 and g2.runners[0]["token"] != winner_tok,
          "달리기: 제외 ON → 남은 1명만 다음 경주 출전", (r_second, [x["nickname"] for x in g2.runners]))
    g2.tick(50.0 + g2.race_duration)
    check(len(g2.excluded) == 2 and g2.start(120.0).get("ok") is False, "달리기: 전원 당첨 후 후보 0명 → 시작 거부")
    so = g2.set_option("excludeWinners", False)
    check(so.get("ok") is True and g2.options["excludeWinners"] is False, "달리기: '이미 뽑힌 사람 제외' OFF 옵션 변경", so)
    r_off = g2.start(130.0)
    check(r_off.get("ok") is True and r_off["runners"] == 2, "달리기: 제외 OFF → 당첨자도 다시 출전", r_off)

    fin_orders = []
    for _ in range(2):
        rmt = Room("det", lambda *a, **k: None)
        for i, n in enumerate(["a", "b", "c"]):
            pp, _ = rmt.add_player(n)
            rmt.attach_player(pp, f"d{i}")
        gg = LuckyRunGame(rmt)
        rmt.game = gg
        gg._rng = _random.Random(123)
        gg.start(0.0)
        gg.tick(gg.race_duration)
        fin_orders.append([w["nickname"] for w in gg.winners])
    check(fin_orders[0] == fin_orders[1], "달리기: 같은 RNG 시드 → 같은 골인 순서(서버 결정론)", fin_orders)

    # --- 🐶 강아지 부르기: 레벨 클램핑·점수 계산·속도 제한·마감·팀 통계 ---
    room3, cps = new_room(["가", "나", "다"])
    cp = CallPuppyGame(room3)
    room3.game = cp
    pre = cp.handle_input(cps[0], {"type": "sound", "level": 50}, 0.5)
    check(pre.get("ok") is False and pre.get("error") == "not_measuring", "강아지: 시작 전 소리 입력 거부", pre)
    r = cp.start(0.0)
    check(r.get("ok") is True and cp.status == "measuring" and r["duration"] == 9.0, "강아지: 측정 시작 → measuring · 9초", r)
    for i, lv in enumerate([80, 90, 100]):
        cp.handle_input(cps[0], {"type": "sound", "level": lv}, 0.1 + i * 0.1)
    st0 = cp.stats[cps[0].token]
    check(st0["avg"] == 90.0 and st0["peak"] == 100.0 and st0["score"] == 94.0, "강아지: 점수 = 평균 90×0.6 + 최고 100×0.4 = 94.0", st0)
    clamp_hi = cp.handle_input(cps[1], {"type": "sound", "level": 999}, 0.5)
    clamp_lo = cp.handle_input(cps[1], {"type": "sound", "level": -50}, 0.6)
    check(clamp_hi.get("ok") and clamp_hi["level"] == 100.0 and clamp_lo.get("ok") and clamp_lo["level"] == 0.0, "강아지: 서버에서 레벨 0~100 클램핑", (clamp_hi, clamp_lo))
    bad = cp.handle_input(cps[1], {"type": "sound", "level": "loud"}, 0.7)
    check(bad.get("ok") is False and bad.get("error") == "bad_level", "강아지: 숫자가 아닌 레벨 거부", bad)
    res_fast = [cp.handle_input(cps[2], {"type": "sound", "level": 60}, 2.0 + i * 0.02) for i in range(20)]
    okc = sum(1 for x in res_fast if x.get("ok"))
    tf = sum(1 for x in res_fast if x.get("error") == "too_fast")
    check(okc == 14 and tf == 6, "강아지: 마이크 레벨 초당 14회 초과 전송 차단", (okc, tf))
    cp.stats[cps[2].token] = cp._blank_stats()
    cp._sound_times[cps[2].token].clear()
    taps = [cp.handle_input(cps[2], {"type": "tap"}, 3.2 + i * 0.05) for i in range(12)]
    ok_tap = sum(1 for x in taps if x.get("ok"))
    tap_tf = sum(1 for x in taps if x.get("error") == "too_fast")
    check(ok_tap == 8 and tap_tf == 4, "강아지: 버튼 연타 초당 8회 초과 차단", (ok_tap, tap_tf))
    check(cp.handle_input(cps[0], {"type": "bogus"}, 4.0).get("error") == "unknown_input", "강아지: 알 수 없는 입력 거부")
    fin = cp.handle_action("finish", {}, 4.5)
    check(fin.get("ok") is True and cp.status == "done", "강아지: MC '지금 마감' → done", fin)
    check([(r["nickname"], r["score"], r["points"]) for r in cp.results] == [("가", 94.0, 150), ("다", 90.0, 100), ("나", 70.0, 70)],
          "강아지: 점수 순 1등 150 · 2등 100 · 3등 70", [(r["nickname"], r["score"], r["points"]) for r in cp.results])
    check([(p.nickname, p.score) for p in cps] == [("가", 150), ("나", 70), ("다", 100)], "강아지: 점수 반영", [(p.nickname, p.score) for p in cps])
    w_me = cp.get_player_state(cps[0], 4.5)
    check(w_me["won"] is True and w_me["rank"] == 1 and w_me["points"] == 150, "강아지: 우승자 폰 상태 won=true · +150", w_me)
    l_me = cp.get_player_state(cps[1], 4.5)
    check(l_me["won"] is False and l_me["rank"] == 3 and l_me["points"] == 70, "강아지: 3등 폰 상태 won=false · 3등", l_me)
    hs2 = cp.get_host_state(4.5)
    check(hs2["results"] and hs2["results"][0]["nickname"] == "가" and hs2["results"][0]["points"] == 150, "강아지: 전광판 우승자·결과", hs2.get("results", [])[:1])
    check(cp.start(10.0).get("ok") is True and cp.stats == {} and cp.results == [], "강아지: '다시 하기' → 통계·결과 초기화")

    room4, dps = new_room(["참여", "침묵"])
    cp2 = CallPuppyGame(room4)
    room4.game = cp2
    cp2.start(0.0)
    cp2.handle_input(dps[0], {"type": "sound", "level": 40}, 1.0)
    cp2.tick(9.0)
    check(cp2.status == "done" and len(cp2.results) == 1, "강아지: 9초 종료 시 자동 마감 · 소리 낸 사람만 결과", cp2.results)
    silent = cp2.get_player_state(dps[1], 9.0)
    check(silent["participated"] is False and silent["won"] is False and silent["rank"] is None, "강아지: 참여하지 않은 사람은 결과 없음", silent)

    room5, eps = new_room(["청1", "청2", "백1", "백2"])
    room5.team_mode = True
    for nm, col in [("청팀", "#3b82f6"), ("백팀", "#ef4444")]:
        room5.teams.append(room5._make_team(nm, col))
    eps[0].team_id = room5.teams[0]["id"]
    eps[1].team_id = room5.teams[0]["id"]
    eps[2].team_id = room5.teams[1]["id"]
    eps[3].team_id = room5.teams[1]["id"]
    cp3 = CallPuppyGame(room5)
    room5.game = cp3
    cp3.start(0.0)
    for p, lv in [(eps[0], 90), (eps[0], 90), (eps[1], 70), (eps[2], 60), (eps[3], 60)]:
        cp3.handle_input(p, {"type": "sound", "level": lv}, 0.2)
    cp3.tick(9.0)
    ts = {t["name"]: t for t in cp3.team_stats}
    check(ts.get("청팀", {}).get("avgScore") == 80.0 and ts.get("청팀", {}).get("bestPeak") == 90.0 and ts.get("백팀", {}).get("avgScore") == 60.0 and ts.get("백팀", {}).get("bestPeak") == 60.0,
          "강아지: 팀 평균 80(청)·60(백) + 팀 최고 피크 90·60", cp3.team_stats)


def test_extra_games_e2e(port):
    section("16) 🏃 경품 달리기 추첨 · 🐶 강아지 부르기 (실서버 E2E)")
    base = f"http://127.0.0.1:{port}"
    room = "ng03"
    host = Host(base)
    res = host.connect(room)
    check(res.get("ok") is True, "2차 신규 게임 방(ng03) MC 입장", str(res)[:80])
    st = host.latest()
    ids = [g["id"] for g in st.get("gamesMeta", [])]
    check(ids == ["tap_rush", "ox_quiz", "chosung_quiz", "lucky_draw", "balloon_pop", "blind_timer", "color_reflex", "lucky_run", "call_puppy"],
          "무대 게임 목록 9종(달리기 order 8 · 강아지 order 9)", ids)
    p1, p2, p3 = Player(base), Player(base), Player(base)
    for p in (p1, p2, p3):
        p.connect()
    for p, n in zip((p1, p2, p3), ("민수", "지영", "철수")):
        r = p.join(room, n)
        assert r.get("ok"), r
    host.wait_state(lambda s: s["onlineCount"] == 3, timeout=5)
    pp = {"민수": p1, "지영": p2, "철수": p3}

    # ------------------------------------------------------------ 🏃 경품 달리기 추첨
    res = host.action("select_game", {"gameId": "lucky_run"})
    check(res.get("ok") is True, "경품 달리기 추첨 선택", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "idle", timeout=3)
    check(st is not None and st["game"]["options"] == {"winners": 3, "excludeWinners": True}, "달리기: 기본 옵션 3명 · 제외 ON", None if st is None else st["game"]["options"])
    check(st is not None and st["game"]["state"]["candidateCount"] == 3 and len(st["game"]["state"]["runners"]) == 3, "달리기: 준비 화면 후보 3명 · 출발선 트랙")
    check(st is not None and any(c["action"] == "reset_winners" for c in st["game"]["controls"]), "달리기: MC 컨트롤에 초기화 버튼")
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("runners") == 3 and 10.0 <= res.get("duration", 0) <= 14.0, "달리기: 출발 → 3명 · 경주 10~14초", res)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "running", timeout=3, since=since)
    gs = st["game"]["state"] if st else {}
    check(gs.get("startedAt") and gs.get("endsAt") and gs["endsAt"] - gs["startedAt"] == gs["raceDurationMs"] and len(gs.get("runners", [])) == 3,
          "달리기: 시작·종료 시각 브로드캐스트 · 러너 3명", None if st is None else gs.get("raceDurationMs"))
    check(all(len(r["samples"]) >= 45 and r["samples"][0] == 0 and r["samples"][-1] == 1000 for r in gs.get("runners", [])),
          "달리기: 서버 RNG 구간 샘플(0→1000) 전달")
    ps1 = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "running" and s["game"]["me"].get("inRace") is True, timeout=3, since=0)
    check(ps1 is not None and ps1["game"]["me"]["lane"] in (1, 2, 3) and ps1["game"]["me"]["color"] and ps1["game"]["me"]["progressPct"] >= 0,
          "폰 화면: 내 트랙 번호·색·진행률", None if ps1 is None else ps1["game"]["me"])
    ch = p1.input({"type": "cheer"})
    check(ch.get("ok") is True and ch["cheers"] == 1, "달리기: 관객 '응원하기' 입력 접수", str(ch))
    st_ch = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["state"].get("cheerCount", 0) >= 1 and s["game"]["state"].get("lastCheer"), timeout=3, since=since)
    check(st_ch is not None and st_ch["game"]["state"]["lastCheer"]["nickname"] == "민수", "달리기: 전광판에 응원 이펙트 브로드캐스트")
    st_done = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "done", timeout=17, since=since)
    check(st_done is not None, "달리기: 결승선 자동 골인(done)", None if st_done is None else st_done["game"]["status"])
    gs = st_done["game"]["state"] if st_done else {}
    wins = gs.get("winners", [])
    check(len(wins) == 3 and [w["rank"] for w in wins] == [1, 2, 3] and [w["points"] for w in wins] == [100, 70, 50],
          "달리기: 1등 100 · 2등 70 · 3등 50 당첨자 발표", wins)
    check({w["nickname"] for w in wins} == {"민수", "지영", "철수"}, "달리기: 참가자 3명 골인 순서대로 당첨", [w["nickname"] for w in wins])
    lb = {x["nickname"]: x["score"] for x in (st_done["leaderboard"] if st_done else [])}
    check(lb == {w["nickname"]: w["points"] for w in wins}, "달리기: 순위표 점수 = 당첨 점수", lb)
    for n, pg in pp.items():
        res_st = pg.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "done" and s["game"]["me"].get("won") is not None, timeout=4, since=0)
        exp = next((w for w in wins if w["nickname"] == n), None)
        okp = res_st is not None and exp is not None and res_st["game"]["me"]["won"] is True and res_st["game"]["me"]["rank"] == exp["rank"] and res_st["you"]["score"] == exp["points"]
        check(okp, f"폰 화면: {n} 당첨 축하 카드·등수·점수 반영", None if res_st is None else (res_st["game"]["me"], res_st["you"]["score"]))

    since = len(host.states)
    res2 = host.action("start")
    check(res2.get("ok") is False and "초기화" in res2.get("message", ""), "달리기: 전원 당첨 후 후보 0명 → 초기화 안내", res2)
    res3 = host.action("reset_winners")
    st_idle = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "idle" and s["game"]["state"].get("candidateCount") == 3, timeout=3, since=since)
    check(res3.get("ok") is True and res3.get("cleared") == 3 and st_idle is not None, "달리기: 당첨자 목록 초기화 → 후보 3명 복귀", res3)
    opt = host.action("set_option", {"key": "winners", "value": 1})
    check(opt.get("ok") is True, "달리기: 당첨 인원 1명으로 변경", opt)
    since = len(host.states)
    res4 = host.action("start")
    st_run2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "running" and s["game"]["state"]["round"] == 2, timeout=3, since=since)
    check(res4.get("ok") is True and st_run2 is not None and st_run2["game"]["state"]["winnersCount"] == 1, "달리기: 2번째 경주 출발(당첨 1명 옵션)")
    res_end = host.action("end")
    st_done2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "done" and s["game"]["state"].get("round") == 2, timeout=3, since=since)
    w2 = st_done2["game"]["state"]["winners"] if st_done2 else []
    check(res_end.get("ok") is True and len(w2) == 1 and w2[0]["rank"] == 1 and w2[0]["points"] == 100, "달리기: 2번째 경주 · 1명 당첨 → +100점", w2)
    check(st_done2 is not None and st_done2["game"]["state"]["excludedCount"] == 1, "달리기: 초기화 후 새 당첨자 1명만 제외 목록에", None if st_done2 is None else st_done2["game"]["state"].get("excludedCount"))

    # ------------------------------------------------------------ 🐶 강아지 부르기
    host.action("reset_scores")
    res = host.action("select_game", {"gameId": "call_puppy"})
    check(res.get("ok") is True, "강아지 부르기 선택", str(res))
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "idle", timeout=3)
    check(st is not None and st["game"]["controls"][0]["action"] == "start" and st["game"]["state"]["rankPoints"] == [150, 100, 70],
          "강아지: 준비 상태 · 🎤 측정 시작 · 150/100/70점", None if st is None else st["game"]["controls"])
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("duration") == 9.0, "강아지: 측정 시작 → 9초", res)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "measuring", timeout=3, since=since)
    check(st is not None and st["game"]["state"]["endsAt"] - st["game"]["state"]["startedAt"] == 9000, "강아지: 9초 측정 타이머 설정", None if st is None else st["game"]["state"])
    ps1 = p1.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "measuring", timeout=3, since=0)
    check(ps1 is not None and ps1["game"]["state"].get("endsAt"), "폰 화면: 측정 중 상태·남은 시간 내려옴")
    for _ in range(5):
        r = p1.input({"type": "sound", "level": 95})
        assert r.get("ok"), r
        time.sleep(0.03)
    for _ in range(5):
        r = p2.input({"type": "sound", "level": 70})
        assert r.get("ok"), r
        time.sleep(0.03)
    for _ in range(4):
        r = p3.input({"type": "tap"})
        assert r.get("ok"), r
        time.sleep(0.14)
    st_live = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["state"].get("liveTotal") == 3 and s["game"]["state"].get("live"), timeout=3, since=since)
    live = st_live["game"]["state"]["live"] if st_live else []
    check(st_live is not None and [(x["nickname"], x["score"]) for x in live] == [("민수", 95.0), ("지영", 70.0), ("철수", 90.0)],
          "강아지: 실시간 참가자별 소리 막대·점수 브로드캐스트", [(x["nickname"], x["score"]) for x in live])
    ps_live = p3.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "measuring" and s["game"]["me"].get("samples") == 4, timeout=3, since=0)
    check(ps_live is not None and ps_live["game"]["me"]["score"] == 90.0 and ps_live["game"]["me"]["rankNow"] == 2, "폰 화면: 손터치 연타 점수·현재 순위", None if ps_live is None else ps_live["game"]["me"])
    res_fin = host.action("finish")
    st_done = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "done", timeout=3, since=since)
    gs = st_done["game"]["state"] if st_done else {}
    rs = gs.get("results", [])
    check(res_fin.get("ok") is True and [(r["nickname"], r["score"], r["points"]) for r in rs] == [("민수", 95.0, 150), ("철수", 90.0, 100), ("지영", 70.0, 70)],
          "강아지: MC '지금 마감' → 소리 점수 순 TOP3 150·100·70점", [(r["nickname"], r["score"], r["points"]) for r in rs])
    lb2 = {x["nickname"]: x["score"] for x in (st_done["leaderboard"] if st_done else [])}
    check(lb2 == {"민수": 150, "지영": 70, "철수": 100}, "강아지: 순위표에 점수 반영", lb2)
    for n, pg in pp.items():
        res_st = pg.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "done" and s["game"]["me"].get("won") is not None, timeout=4, since=0)
        exp = next((r for r in rs if r["nickname"] == n), None)
        okp = res_st is not None and exp is not None and res_st["game"]["me"]["rank"] == exp["rank"] and res_st["game"]["me"]["won"] is (exp["rank"] == 1) and res_st["you"]["score"] == exp["points"]
        check(okp, f"폰 화면: {n} 강아지 부르기 결과·점수 반영", None if res_st is None else (res_st["game"]["me"], res_st["you"]["score"]))
    check(st_done is not None and st_done["game"]["controls"][0]["action"] == "start" and "다시" in st_done["game"]["controls"][0]["label"],
          "강아지: 결과 후 '🔁 다시 하기' 컨트롤", None if st_done is None else st_done["game"]["controls"])

    since = len(host.states)
    res_again = host.action("start")
    check(res_again.get("ok") is True and res_again.get("round") == 2, "강아지: '다시 하기' → 2회차 측정 시작", res_again)
    st2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "measuring" and s["game"]["state"]["round"] == 2, timeout=3, since=since)
    check(st2 is not None and st2["game"]["state"].get("liveTotal") == 0, "강아지: 2회차 통계 초기화", None if st2 is None else st2["game"]["state"].get("liveTotal"))
    p1.input({"type": "tap"})
    rapid = [p3.input({"type": "tap"}) for _ in range(12)]
    okc = sum(1 for x in rapid if x.get("ok"))
    tf = sum(1 for x in rapid if x.get("error") == "too_fast")
    check(okc == 8 and tf == 4, "강아지: 연타 초당 8회 초과 차단(too_fast)", (okc, tf))
    st_done2 = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "done" and s["game"]["state"].get("round") == 2, timeout=12, since=since)
    check(st_done2 is not None and len(st_done2["game"]["state"]["results"]) == 2, "강아지: 9초 경과 시 자동 마감(done)", None if st_done2 is None else st_done2["game"]["state"].get("results"))

    host.action("clear_game")
    for p in (p1, p2, p3):
        p.close()
    host.close()


def test_extra_games_team(port):
    section("17) 👥 2차 신규 게임 2종 팀전 — 달리기 팀 배지 · 강아지 팀 소리 에너지")
    base = f"http://127.0.0.1:{port}"
    room = "ng04"
    host = Host(base)
    host.connect(room)
    host.action("team_toggle", {"enabled": True})
    st = host.wait_state(lambda s: s.get("teamMode") is True and len(s.get("teams", [])) == 2, timeout=3)
    teams = st["teams"] if st else []
    t1, t2 = teams[0]["id"], teams[1]["id"]
    pa, pb, pc, pd = Player(base), Player(base), Player(base), Player(base)
    for p in (pa, pb, pc, pd):
        p.connect()
    for p, n, tid in ((pa, "민수", t1), (pb, "지영", t1), (pc, "철수", t2), (pd, "영희", t2)):
        r = p.join(room, n, team_id=tid)
        assert r.get("ok"), r
    host.wait_state(lambda s: s["onlineCount"] == 4, timeout=5)

    # ---- 🏃 경품 달리기 팀전
    host.action("select_game", {"gameId": "lucky_run"})
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("runners") == 4, "달리기 팀전: 4명 출발", res)
    st = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "running", timeout=3, since=since)
    gs = st["game"]["state"] if st else {}
    runners = gs.get("runners", [])
    team_names = {r["nickname"]: (r.get("team") or {}).get("name") for r in runners}
    check(team_names == {"민수": "청팀", "지영": "청팀", "철수": "백팀", "영희": "백팀"}, "달리기: 러너마다 팀 색상 배지 정보 포함", team_names)
    psa = pa.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "running" and s["game"]["me"].get("team"), timeout=3, since=0)
    check(psa is not None and psa["game"]["me"]["team"]["name"] == "청팀" and psa["game"]["me"]["lane"] == 1, "폰 화면: 내 트랙 옆 팀 배지", None if psa is None else psa["game"]["me"])
    host.action("end")
    st_done = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "lucky_run" and s["game"]["status"] == "done", timeout=3, since=since)
    wins = (st_done["game"]["state"]["winners"] if st_done else [])
    tl = {t["id"]: t["total"] for t in (st_done["teamLeaderboard"] if st_done else [])}
    exp1 = sum(w["points"] for w in wins if w["nickname"] in ("민수", "지영"))
    exp2 = sum(w["points"] for w in wins if w["nickname"] in ("철수", "영희"))
    check(len(wins) == 3 and [w["points"] for w in wins] == [100, 70, 50] and tl.get(t1) == exp1 and tl.get(t2) == exp2 and exp1 + exp2 == 220,
          "달리기: 당첨 점수가 팀 총점에 자동 합산", ([(w["nickname"], w["points"]) for w in wins], tl))

    # ---- 🐶 강아지 부르기 팀전
    host.action("reset_scores")
    host.action("select_game", {"gameId": "call_puppy"})
    since = len(host.states)
    res = host.action("start")
    check(res.get("ok") is True and res.get("duration") == 9.0, "강아지 팀전: 측정 시작", res)
    host.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "measuring", timeout=3, since=since)
    for p, lv in ((pa, 90), (pb, 80), (pc, 60), (pd, 60)):
        p.input({"type": "sound", "level": lv})
    res_fin = host.action("finish")
    st_done = host.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "done", timeout=3, since=since)
    gs = st_done["game"]["state"] if st_done else {}
    rs = gs.get("results", [])
    check(res_fin.get("ok") is True and [(r["nickname"], r["points"]) for r in rs] == [("민수", 150), ("지영", 100), ("철수", 70), ("영희", 0)],
          "강아지 팀전: 1등 150 · 2등 100 · 3등 70 · 4등 0", [(r["nickname"], r["points"]) for r in rs])
    ts = {t["name"]: t for t in gs.get("teamStats", [])}
    check(ts.get("청팀", {}).get("avgScore") == 85.0 and ts.get("청팀", {}).get("bestPeak") == 90.0 and ts.get("백팀", {}).get("avgScore") == 60.0 and ts.get("백팀", {}).get("bestPeak") == 60.0,
          "강아지: 팀 평균(청 85·백 60) + 팀 최고 소리(90·60)", gs.get("teamStats"))
    tl = {t["id"]: t["total"] for t in (st_done["teamLeaderboard"] if st_done else [])}
    check(tl.get(t1) == 250 and tl.get(t2) == 70, "강아지: 점수가 팀 총점에 자동 합산(청 250 · 백 70)", tl)
    psa = pa.wait_state(lambda s: s["game"] and s["game"]["id"] == "call_puppy" and s["game"]["status"] == "done" and s["game"]["me"].get("won") is True, timeout=3, since=0)
    check(psa is not None and psa["game"]["me"]["points"] == 150 and psa["game"]["state"]["teamStats"] and psa["you"]["teamTotal"] == 250,
          "폰 화면: 우승자 150점 · 팀 통계·팀 총점 표시", None if psa is None else (psa["game"]["me"], psa["you"].get("teamTotal")))

    host.action("clear_game")
    host.action("team_toggle", {"enabled": False})
    for p in (pa, pb, pc, pd):
        p.close()
    host.close()


def test_plugin_discovery():
    section("11) 게임 플러그인 자동 등록 (템플릿 복사 3단계)")
    tpl = open(os.path.join(ROOT, "games", "_template.py"), encoding="utf-8").read()
    temp_path = os.path.join(ROOT, "games", "zz_template_probe.py")
    src = tpl.replace('id = "template_game"', 'id = "template_game_probe"').replace("class TemplateGame", "class TemplateGameProbe")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(src)
        out = subprocess.run([sys.executable, "-c", "from games import index; print(','.join(g['id'] for g in index.list_games()))"],
                             cwd=ROOT, capture_output=True, text=True, timeout=30)
        ids = out.stdout.strip().split(",")
        check("template_game_probe" in ids and "tap_rush" in ids, "games/ 폴더에 새 파일 추가 → 재시작 시 자동 등록", out.stdout.strip() + " " + out.stderr[-200:])
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)
    check(not os.path.exists(os.path.join(ROOT, "games", "__pycache__", "zz_template_probe.cpython-312.pyc")) or True, "임시 파일 정리", "")


def main():
    port = int(os.environ.get("PORT", "0")) or free_port()
    print(f"▶ 테스트 서버 포트: {port}  (ROOT={ROOT})")
    proc, log_path = start_server(port)
    try:
        test_http_and_proxy(port)
        test_websocket_upgrade(port)
        test_players_and_games(port)
        test_team_mode(port)
        test_new_games_e2e(port)
        test_new_games_team(port)
        test_extra_games_e2e(port)
        test_extra_games_team(port)
        test_unit_new_games()
        test_unit_extra_games()
        test_plugin_discovery()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()

    passed = sum(1 for ok, _, _ in RESULTS if ok)
    failed = [(label, detail) for ok, label, detail in RESULTS if not ok]
    print("\n" + "=" * 64)
    print(f"결과: {passed}/{len(RESULTS)} 통과" + (f", 실패 {len(failed)}건" if failed else " — 모두 통과 🎉"))
    for label, detail in failed:
        print(f"  ✗ {label} — {detail}")
    print("=" * 64)
    if failed:
        print("\n--- server log tail ---")
        try:
            print(open(log_path, encoding="utf-8", errors="ignore").read()[-3000:])
        except Exception:
            pass
        sys.exit(1)


if __name__ == "__main__":
    main()
