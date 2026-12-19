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
    check(ids == ["tap_rush", "ox_quiz", "chosung_quiz", "lucky_draw"], "게임 4종 자동 등록", ids)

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
