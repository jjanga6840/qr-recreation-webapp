# 🎮 QR 레크리에이션 — 행사장 실시간 게임 웹앱

> 관객이 **QR 코드를 찍고 닉네임만 입력**하면 바로 참여!  
> 무대 전광판에는 실시간 순위표·게임 화면·**탄막(슉 지나가는 글자)**이 뜹니다.  
> 앱 설치 ❌ · 로그인 ❌ · 외부 CDN ❌ → **행사장 노트북(오프라인 와이파이)** 에서도, **인터넷 무료 서버(Render)** 에서도 그대로 동작합니다.

![무대 전광판 미리보기](preview-host.png)
<p>
  <img src="preview-play.png" width="300" alt="관객 스마트폰 화면 미리보기">
</p>

---

## ✨ 이런 걸 할 수 있어요

| 구분 | 내용 |
|---|---|
| 🖥 **무대 전광판** (`/host`) | 고대비 다크 UI · 자동 QR + 접속 URL + 방 코드 · 실시간 접속 인원·참가자 명단 · 게임 선택/진행 컨트롤 · **실시간 순위표(TOP 10 + 1·2·3위 포디움)** · **전광판 탄막**(오른쪽→왼쪽으로 슉!) |
| 📱 **관객 스마트폰** (`/play`) | 닉네임(최대 10자)만으로 즉시 입장 · 상단에 **내 점수·내 등수** 실시간 표시 · 진행 중인 게임 컨트롤러 자동 전환 · 하단에 **응원 메시지(탄막) 보내기** |
| ⚡ **광클 배틀** | 3·2·1 카운트다운 → 10초/15초 연타 · 탭 1회 = 1점 + 순위 보너스(1위 +100, 2위 +70, 3위 +50, 4위 +30, 5위 +20) · 실시간 연타 순위 |
| ⭕❌ **OX 퀴즈** | 5문항 내장(JSON 수정) · 정답 100점 + **빠른 정답 스피드 보너스**(최대 +50) · 정답 공개 시 O/X 분포·설명·가장 빠른 정답자 표시 |
| 🔤 **초성 퀴즈** | 5문항 내장(JSON 수정) · 초성+힌트를 보고 **먼저 맞힌 순서대로 차등 점수**(1등 100, 2등 80, 3등 60, 4등 50 …) |
| 🎲 **럭키 드로우** | 접속 중인 참가자 중 무작위 추첨 · 무대 슬롯 롤링 연출 + 색종이 · 당첨자 **+200점** · 1/3/5명 선택 |
| 🎈 **풍선 터뜨리기** | 다 같이 폰을 연타해 풍선을 부풀린다 · 목표 압력은 인당 20회(최소 30회) 자동 · 펌프 1회 = 1점 + 기여 TOP 3(50·30·20) + **터뜨린 주인공 +30** · 팀별 기여 막대 · 초당 15회 제한 |
| ⏱️ **눈감고 10초** | 타이머가 **3초만 보이고 `??.??`로 사라짐** → 정확히 10.00초에 `지금! ✋` 한 번 탭 · 서버 시간 기준 오차 채점(1등 150 · 2등 120 · 3등 100 · 1초 이내 60 · 2초 이내 30 · 참가 10) · 18초 제한 또는 전원 제출 시 자동 마감 |
| 🎨 **색깔 눈치 게임** | 5라운드 · 0.8~2.2초 랜덤 대기 뒤 색 신호(미리 누르면 헛손질 → 잠금) · 글자 **색**과 같은 색 버튼(🔴🔵🟡🟢)을 가장 먼저 · 가끔 **스트룹 함정**(뜻≠색) · 속도순 100·80·60·30점 + 최속 반응(ms) 공개 |
| 🏃 **경품 달리기 추첨** | 출발! 참가자 전원이 트랙에서 엎치락뒤치락 질주(약 10~14초) · 서버 RNG가 구간별 속도·부스터(💨)·삐끗(💫)·골인 시각을 공정하게 결정 · 먼저 골인한 1~3등 당첨(100·70·50점) + 포디움·색종이 · **이미 뽑힌 사람 제외 ON/OFF**·당첨 인원 1/2/3명·**당첨자 목록 초기화** · 폰에서 `📣 응원하기!`(재미 연출) |
| 🐶 **강아지 부르기** | `"일루와~!"` 가장 크게 외친 사람에게 강아지가 달려간다! · 9초 동안 폰 마이크(Web Audio RMS/dB, **숫자 레벨 0~100만** 전송·원음 저장/업로드 없음) 또는 **`📣 손터치로 외치기!` 버튼 연타** fallback · 점수 = 평균×0.6 + 최고×0.4 · TOP 3 150·100·70점(1등 🐶 강아지 선택 우승) · 팀 평균/최고 소리 표시 |
| 🏎️ **팀 카트 레이스** | 좌·우 **3레인(0·1·2)** 1000m 코스(약 20초) · ⚡ 부스터 패드(1.3초 가속)는 먹고 🚧 장애물(1.2초 감속)은 피하기 · **팀전 ON**: 팀별 카트 1대(최대 6대), 가장 먼저 `🙋 내가 운전할래!` 누른 대표 운전수(없으면 랜덤 자동 배정)가 `◀ 왼쪽 / 오른쪽 ▶` 운전 + 팀원은 `🔥 응원 부스터!` 연타로 게이지 100% → 자동 부스트 · **개인전 OFF**: 전원(최대 12명)이 각자 카트 운전 · 완주 **1등 +150 · 2등 +100 · 3등 +70** (팀전은 운전수에게 지급 → 팀 총점 합산) · 서버 틱이 레인·충돌·거리 계산(치팅 불가) · 폰에선 세로 화면에서도 편한 큰 버튼 + 가로 회전 팁 |
| ❄️ **눈싸움** | 20초(옵션 15/20/30초 · MC `⏹ 지금 마감`) 동안 **폰의 `❄️ 꾹~ 충전 후 떼기!` 버튼을 눌렀다 떼면 눈덩이 발사** · 0.2~1.5초 게이지(파랑→하늘→골드→빨강) · **골든존 65~90%**에서 떼면 **⚡ 슈퍼 눈덩이(명중률 97% · +25점)**, 그냥은 일반(60→90% · +10점), 0.2초 미만·90% 초과 과충전은 약한 눈덩이(+5점), 1.5초 초과는 손에서 뭉개짐(0점) · 서버가 `chargeMs` 0~2000ms 클램핑 · 0.35초 쿨타임 · `pointerdown→pointerup/pointercancel` 즉시 반응 · 전광판 눈송이 배경 + 아바타 + 포물선 눈덩이→팡!·점수 팝업(`+10`, `슈퍼 +25!`) · 결과: 개인전 TOP 3 / 팀전 **우승 팀 + MVP** + 🎯 최다 명중 + ⚡ 슈퍼 눈덩이 왕 |
| 💬 **전광판 탄막** | 글자 수 30자 제한 · 2초 쿨타임 · 전체 속도 제한(도배 방지) · 간단한 욕설 필터 · MC용 **탄막 ON/OFF · 전체 지우기** |
| 🔌 **플러그인 게임** | `games/` 폴더에 파일 하나만 추가하면 게임 선택 패널에 **자동 등록** (기본 공통 UI까지 자동) |
| 🌐 **배포 대응** | `PORT`·`0.0.0.0`·`trust proxy`(X-Forwarded-Proto/Host)·`PUBLIC_URL`·`/healthz`·`render.yaml`·`Dockerfile` · **Socket.IO 폴링→WebSocket 자동 업그레이드** · localStorage 토큰으로 재연결 시 **닉네임·점수 세션 유지** |

---

## 🚀 ① 내 노트북에서 1분 만에 켜기

### 준비물
- **Python 3.10 이상** (Windows라면 [python.org](https://www.python.org/downloads/) 에서 설치할 때 **“Add python.exe to PATH”** 꼭 체크)
- 최초 1회만 인터넷(파이썬 부품 설치용) → 그다음부터는 인터넷 없이도 OK

### 실행 (Windows)
1. 압축을 풀고 폴더 안의 **`start.bat` 을 더블클릭**
2. 검은 창에 주소가 뜨고, 잠시 뒤 브라우저에 **무대 화면**이 자동으로 열립니다
3. 무대 화면을 프로젝터/전광판으로 보내고(오른쪽 위 **⛶ 전체화면** 버튼 또는 F11), 관객은 QR을 찍습니다

### 실행 (Mac / Linux)
```bash
cd qr-recreation-webapp
chmod +x start.sh
./start.sh
```

### 직접 실행하고 싶다면
```bash
pip install -r requirements.txt
python app.py
# → 무대 화면:  http://localhost:3000/host
# → 관객 참가:  http://localhost:3000/play?room=4829
```
- 다른 포트를 쓰려면: `PORT=8080 python app.py` (Windows: `set PORT=8080 && python app.py`)
- 방 코드 변경: `ROOM_CODE=1234 python app.py`

### 📶 행사장 와이파이 팁 (로컬 실행)
- 노트북과 관객 폰이 **같은 와이파이(또는 노트북 핫스팟)** 에 연결되어 있어야 합니다.
- 서버가 시작될 때 **이 노트북의 LAN IP를 자동으로 찾아** QR에 넣습니다  
  (`http://192.168.x.x:3000/play?room=4829` — 화면에도 주소가 표시됨).
- **Windows 방화벽** 창이 뜨면 **“허용”**(개인 네트워크)을 눌러 주세요.
- 공유기에서 **“AP 격리/클라이언트 격리”** 가 켜져 있으면 폰끼리 서버에 못 붙습니다 → 끄거나, 아래 **② 인터넷 배포** 버전을 쓰세요.
- 노트북 **절전 모드 끄기**, 충전기 연결, 검은 서버 창 닫지 않기!
- 와이파이가 불안하면: MC 노트북은 핫스팟을 켜고, 관객은 각자 **모바일 데이터**로 인터넷 배포 주소(②)에 접속하는 방법이 가장 튼튼합니다.
- 접속이 안 될 때: 폰 브라우저 주소창에 화면에 뜬 `http://<IP>:3000/play?room=4829` 를 직접 입력해 보세요. 그래도 안 되면 방화벽/와이파이 격리를 확인하세요.

---

## 🌐 ② 인터넷에 무료로 올리기 (Render — 5단계)

인터넷에 올려 두면 관객이 **어디서든(모바일 데이터로도)** QR만 찍어 접속할 수 있습니다.  
무료 티어 기준으로 `render.yaml` + `Dockerfile` 이 이미 준비되어 있습니다.

### Render Blueprint 배포 (5단계)
> ⚡ **원클릭 배포 링크**: <https://render.com/deploy?repo=https://github.com/jjanga6840/qr-recreation-webapp>  
> (Render에 GitHub로 로그인한 뒤 위 링크를 열면 `render.yaml`을 읽어 Blueprint 화면이 바로 뜹니다.)

1. 이 폴더를 **GitHub 저장소**에 올립니다 ( github.com → New repository → 파일 업로드 또는 git push ).
2. [render.com](https://render.com) 가입( GitHub 계정으로 로그인 ) 후 대시보드 → **New +** → **Blueprint**.
3. 방금 만든 **저장소를 선택** → Render가 `render.yaml` 을 읽어 서비스(`qr-recreation`)를 미리 보여 줍니다 → **Apply / Deploy**.
4. 2~4분 기다리면 `https://qr-recreation-xxxx.onrender.com` 주소가 생깁니다.
5. 무대 화면은 **`https://<받은주소>/host`** 로 열고, QR은 자동으로 **`https://<받은주소>/play?room=4829`** 이 들어갑니다. 끝! 🎉

> **주소가 자동으로 잡히나요?** 네. Render가 보내는 `X-Forwarded-Proto/Host` 헤더를 읽어(`trust proxy`) https 공개 주소를 자동 사용합니다.  
> 특정 주소로 고정하고 싶으면 Render 대시보드 → 서비스 → **Environment** 에 `PUBLIC_URL=https://내주소.onrender.com` 를 추가하면 됩니다.

### 꼭 알아 두세요 (무료 티어)
- **슬립**: 무료 인스턴스는 15분간 아무도 접속하지 않으면 잠들고, 첫 접속 때 깨어나는 데 30초쯤 걸립니다.  
  → **행사 시작 5~10분 전에 `/host` 를 열어 미리 깨워 두세요.** 행사 중에는 접속이 계속 있어 잠들지 않습니다.
- 상태 확인 주소: **`/healthz`** (Render 헬스체크 + 슬립 방지용 핑에도 쓸 수 있음) — `{"ok":true,...}` 응답.
- **서버가 재시작되면 점수는 초기화**됩니다(메모리 저장). 행사 중에는 재배포하지 마세요.
- MC 화면을 잠그고 싶으면 Environment에 `HOST_PIN=네자리숫자` 를 추가하세요 → `/host` 에서 PIN을 물어봅니다.
- 방 코드 바꾸기: Environment의 `ROOM_CODE` 값 변경(또는 `/host?room=7777` 로 새 방을 열 수 있음 — 그 방의 QR에는 `?room=7777` 이 들어갑니다).

### Railway 로 올리기 (대안)
1. [railway.app](https://railway.app) 로그인 → **New Project** → **Deploy from GitHub repo** → 저장소 선택.
2. Railway가 `Dockerfile` 을 자동으로 찾아 빌드합니다.
3. **Settings → Networking → Generate Domain** 으로 공개 주소 생성 → `https://<주소>/host` 접속. (`PORT` 는 Railway가 자동 주입)
4. `HOST_PIN` / `PUBLIC_URL` / `ROOM_CODE` 는 **Variables** 탭에서 추가.

### Docker 로 직접 운영
```bash
docker build -t qr-recreation .
docker run -p 3000:3000 -e ROOM_CODE=4829 qr-recreation
# → http://localhost:3000/host
```
> ⚠️ 상태가 메모리에 있으므로 **워커는 1개**로 유지하세요(`Dockerfile` 에 이미 `--workers 1 --threads 128` 로 설정).  
> 직접 운영 서버에서 여러 워커가 필요하면 Redis 같은 외부 저장소로 상태를 옮겨야 합니다.

---

## 🎮 행사 당일 운영 가이드 (MC)

1. **무대 화면 열기** → `/host` (인터넷 배포면 `https://<주소>/host`)  
   → 화면 오른쪽 위 **⛶ 전체화면** 버튼(또는 F11)으로 프로젝터에 꽉 차게 띄우세요.
2. **QR 안내** → 로비 화면의 커다란 QR을 관객에게 보여 주세요.  
   하단에도 항상 작은 참가 QR이 있어 게임 중 늦게 온 사람도 입장할 수 있습니다.
3. **참가자 입장** → 상단 “접속 N명”과 아래 “참가자 명단 띠”로 확인하세요.
4. **게임 선택** → 오른쪽 **게임 선택** 패널(11개 카드)에서 게임 카드 클릭 → (필요하면 **진행 컨트롤**의 옵션 선택: 광클 10초/15초, 럭키드로우 1/3/5명, 경품 달리기 당첨 인원 1/2/3명·이미 뽑힌 사람 제외 ON/OFF, 눈싸움 15/20/30초)
5. **▶ 시작하기** → 진행 중에는 컨텍스트 버튼이 바뀝니다:
   - **OX / 초성**: `⏭ 정답 공개` → `➡ 다음 문제 (2/5)` … → `🏆 결과 보기`
   - **광클**: 카운트다운 뒤 자동 시작 → 시간 종료 시 자동 결과 (`⏹ 지금 끝내기`로 조기 종료 가능)
   - **럭키 드로우**: `🎲 추첨 시작` → 3.5초 롤링 → `🎲 다시 추첨` / `🏆 결과 화면`
   - **경품 달리기**: `🏁 출발!` → 10~14초 질주 → 자동 골인 포디움. `🏁 다음 경주 출발!`로 연속 추첨, `🧹 당첨자 목록 초기화`로 처음부터 다시
   - **강아지 부르기**: `🎤 측정 시작` → 9초 측정(자동 마감) 또는 `⏹ 지금 마감` → `🔁 다시 하기`
   - **팀 카트 레이스**: 출발 전 팀원 폰에서 `🙋 내가 운전할래!` 자원(없으면 랜덤 자동 배정) → `🏁 출발!` → 약 20초 질주(전원 골인 시 자동 결과, `🏁 지금 마감` 가능) → `🔁 다시 하기`
   - **눈싸움**: `❄️ 눈싸움 시작!` → 20초(자동 마감, `⏹ 지금 마감` 가능) → `🔁 다시 하기`
6. **점수 초기화** → 새 행사/새 조를 시작할 때 `점수 초기화` (확인 창이 뜹니다)
7. **탄막** → 상단 `💬 탄막 ON/OFF` · `🧹 탄막 지우기`. 관객이 보낸 응원 문구가 화면을 가로질러 갑니다(2초 쿨타임·30자·욕설 필터·전체 속도 제한 자동 적용).

### 점수 규칙 한눈에

| 게임 | 점수 |
|---|---|
| ⚡ 광클 배틀 | 탭 1회 = **1점** + 순위 보너스 **1위 +100 / 2위 +70 / 3위 +50 / 4위 +30 / 5위 +20** (탭 0회는 기록 없음) |
| ⭕❌ OX 퀴즈 | 정답 시 **100점 + 스피드 보너스**(남은 시간 비례, 최대 **+50**, 반올림) · 오답·미응답 0점 |
| 🔤 초성 퀴즈 | 먼저 맞힌 순서대로 **100 / 80 / 60 / 50 / 40 / 30 / 20 / 10점** (8명 이후는 10점) · 오답은 몇 번이든 다시 도전 가능 |
| 🎲 럭키 드로우 | 당첨자 **+200점** (당첨 인원 옵션 1/3/5명) |
| 🏃 경품 달리기 추첨 | 먼저 골인한 순서대로 **1등 +100 / 2등 +70 / 3등 +50점** (당첨 인원 옵션 1/2/3명 · 기본 3명 · 이미 뽑힌 사람 제외 기본 ON) |
| 🐶 강아지 부르기 | 소리 점수(= 평균×0.6 + 최고×0.4) 순 **1등 +150 / 2등 +100 / 3등 +70점** |
| 🏎️ 팀 카트 레이스 | 먼저 골인한 순서대로 **1등 +150 / 2등 +100 / 3등 +70점** (팀전은 그 팀 운전수에게 지급 → 팀 총점 합산 · 개인전은 전원 포디움) |
| ❄️ 눈싸움 | 명중할 때마다 점수: **일반 명중 +10 / ⚡ 슈퍼 명중 +25 / 약한 눈덩이 명중 +5 / 뭉개짐·빗나감 0** (골든존 65~90% = 슈퍼 · 팀전은 팀 합계 1위가 우승 팀 + MVP) |

- 점수는 **게임이 바뀌어도 누적**됩니다. 같은 조로 여러 게임을 해서 총점 순위를 내면 됩니다.
- 동점자는 같은 등수로 표시됩니다(순위표 표시 순서는 먼저 입장한 순).

---

## 📝 ③ 퀴즈 문제 바꾸는 법 (JSON만 고치면 끝)

문제 파일은 `games/data/` 폴더에 있습니다. 텍스트 편집기(메모장/VS Code)로 열어 수정하고 **서버를 껐다 켜세요.**

### OX 퀴즈 — `games/data/ox_quiz.json`
```json
{
  "title": "OX 퀴즈",
  "questionTime": 15,
  "basePoints": 100,
  "speedBonusMax": 50,
  "questions": [
    {
      "q": "지구에서 가장 큰 바다는 태평양이다.",
      "answer": true,
      "explain": "맞아요! 태평양이 가장 커요. 🌊"
    }
  ]
}
```
- `questions` 배열에 원하는 개수만큼 추가/삭제하면 문제 수가 그대로 반영됩니다.
- `answer`: `true` = **O(맞다)**, `false` = **X(아니다)**
- `questionTime`: 문제당 제한 시간(초) · `basePoints`: 정답 기본점 · `speedBonusMax`: 스피드 보너스 최대값

### 초성 퀴즈 — `games/data/chosung_quiz.json`
```json
{
  "title": "초성 스피드 퀴즈",
  "questionTime": 20,
  "rankPoints": [100, 80, 60, 50, 40, 30, 20, 10],
  "questions": [
    { "chosung": "ㅅㄱ", "hint": "🍎 빨간 과일", "answers": ["사과"] }
  ]
}
```
- `chosung`: 화면에 크게 보여 줄 초성 · `hint`: 힌트 문구
- `answers`: 정답 인정 목록(여러 개 가능). **띄어쓰기와 대소문자는 무시**하고 비교합니다.
- `rankPoints`: 1등부터 차례대로 지급할 점수

> ✏️ 저장할 때 **UTF-8** 인코딩으로 저장하세요. JSON은 큰따옴표(`"`)만 사용하고, 마지막 항목 뒤에 쉼표(`,`)를 남기면 안 됩니다.

---

## 🔌 ④ 새 게임 추가하는 법 (3단계)

게임은 **플러그인**입니다. `games/` 폴더 안의 `.py` 파일을 서버가 시작할 때 자동으로 찾아 등록합니다.

### 1️⃣ 템플릿 복사
`games/_template.py` 를 복사해서 **`_` 없는 영문 이름**으로 저장합니다. 예: `games/son_deulgi.py`  
(파일 이름이 `_` 로 시작하면 자동 등록에서 제외됩니다.)

### 2️⃣ 이름·로직 수정
```python
from games.base import GameBase, ms

class SonDeulgiGame(GameBase):
    id = "son_deulgi"              # 고유 영문 id
    name = "손들기"                # 화면에 보이는 이름
    emoji = "🙋"
    description = "버튼을 누르면 점수를 얻는 예제 게임"
    order = 99                     # 게임 선택 패널 순서

    def __init__(self, room):
        super().__init__(room)
        self.pressed = {}
        self.ends_at = None

    # MC가 ▶ 시작을 눌렀을 때
    def start(self, now):
        self.status = "running"
        self.pressed = {}
        self.ends_at = now + 10
        self.touch()
        return {"ok": True}

    # 타이머 (0.1초마다 서버가 호출)
    def tick(self, now):
        if self.status == "running" and self.ends_at and now >= self.ends_at:
            self.status = "result"
            self.touch()
            return True
        return False

    # 관객 폰에서 버튼을 눌렀을 때 (data = {"type": "poke"})
    def handle_input(self, player, data, now):
        if self.status != "running" or player.token in self.pressed:
            return {"ok": False, "message": "지금은 누를 수 없어요"}
        self.pressed[player.token] = now
        self.room.add_score(player, 50, "손들기 성공")   # ← 점수 주기!
        self.touch()
        return {"ok": True, "points": 50}

    # 무대 화면에 보여 줄 상태 (공통 필드만 채우면 기본 UI로 자동 표시)
    def get_host_state(self, now):
        return {
            "status": self.status, "endsAt": ms(self.ends_at),
            "headline": "🙋 버튼을 눌러라!",
            "big": f"{len(self.pressed)}명 성공",
            "sub": "10초 안에 누르면 50점",
            "rows": [{"label": "성공 인원", "value": f"{len(self.pressed)}명"}],
        }

    # 모든 관객에게 공통으로 보내는 상태 (정답 같은 비밀 정보는 넣지 말 것!)
    def get_player_public(self, now):
        return {"status": self.status, "headline": "🙋 손들기!",
                "message": "버튼을 눌러라!" if self.status == "running" else "기다리는 중..."}

    # 이 관객에게만 보여 줄 상태
    def get_player_state(self, player, now):
        done = player.token in self.pressed
        return {"actionLabel": "✅ 완료!" if done else "🙋 누르기",
                "actionType": "poke", "pressed": done}
```

### 3️⃣ 서버 재시작
`start.bat` / `start.sh` 로 다시 켜면 → 무대 화면 **게임 선택** 패널에 새 게임이 자동으로 나타납니다! 🎉  
(템플릿에 든 공통 필드 `headline·big·sub·rows·message·actionLabel·actionType` 만 채우면 **JS를 전혀 고치지 않아도** 무대·폰 양쪽 기본 화면이 동작합니다.)

### GameBase 메서드 요약

| 메서드 / 속성 | 언제 쓰나 | 반환 |
|---|---|---|
| `id`, `name`, `emoji`, `description`, `order`, `color` | 게임 정보 | — |
| `default_options` / `option_defs` | MC가 바꿀 옵션 (아래 예시) | — |
| `start(now)` | MC “▶ 시작” 클릭 | `{"ok": True}` 또는 `{"ok": False, "message": "..."}` |
| `tick(now)` | 0.1초마다 호출 — 타이머 처리 | 상태가 바뀌었으면 `True` |
| `handle_input(player, data, now)` | 관객 입력 처리 | ack로 전달될 dict (`{"ok": True, "correct": True, ...}`) |
| `handle_action(action, payload, now)` | MC 버튼(`next` 등) 처리 | dict |
| `end(now)` | 게임 종료 → 결과 화면 | dict |
| `get_host_state(now)` | 무대 화면 상태 | dict |
| `get_player_public(now)` | 전원 공통 상태 (비밀 금지) | dict |
| `get_player_state(player, now)` | 개인 상태 (내 답·내 점수) | dict |
| `get_controls(now)` | MC 컨트롤 버튼 목록 | `[{"id","label","action","style"}]` |
| `self.room.add_score(player, 점수, "이유")` | 점수 지급 | — |
| `self.touch()` | 화면 갱신 요청 | — |

옵션 예시:
```python
default_options = {"duration": 10}
option_defs = [{"key": "duration", "label": "게임 시간", "choices": [
    {"value": 10, "label": "10초"}, {"value": 15, "label": "15초"}]}]
# → self.options["duration"] 으로 사용, MC 화면에 버튼이 자동으로 그려짐
```

전용 연출을 더하고 싶다면 `static/js/host.js` 의 `mountStage/updateStage` 와 `static/js/play.js` 의 `mountPlayStage/updatePlayStage` 에 `case "내게임id":` 를 추가하면 됩니다(선택 사항).

---

## ⚙️ 환경변수 · 주소 정리

| 환경변수 | 기본값 | 설명 |
|---|---|---|
| `PORT` | `3000` | 서버 포트 (Render/Railway는 자동 주입) |
| `HOST` | `0.0.0.0` | 바인딩 주소 |
| `PUBLIC_URL` | (없음) | QR에 넣을 공개 주소를 강제 지정. 예: `https://my-app.onrender.com` |
| `ROOM_CODE` | `4829` | 기본 방 코드 |
| `HOST_PIN` | (없음) | 설정하면 `/host` 입장 시 PIN 요구 |
| `TRUST_PROXY` | `1` | 리버스 프록시의 `X-Forwarded-*` 헤더 신뢰 (끄려면 `0`) |

**QR에 들어가는 주소 결정 순서**
1. `PUBLIC_URL` 이 있으면 그 주소
2. 요청의 `X-Forwarded-Proto` / `X-Forwarded-Host`(프록시 뒤) 또는 `Host` 헤더 → 예: `https://xxx.onrender.com`
3. 로컬(`localhost`·`127.0.0.1`)로 접속 중이면 → **이 PC의 LAN IP 자동 감지** (`http://192.168.x.x:3000`)

| 주소 | 용도 |
|---|---|
| `/host` (또는 `/screen`) | 무대 전광판 (MC). `?room=1234` 로 새 방 만들기 |
| `/play` (또는 `/`) | 관객 참가 화면. QR에는 `/play?room=4829` 형태 |
| `/api/config?room=4829` | 방 정보·참가 URL(JSON) |
| `/api/qr.svg?room=4829` | QR 코드 SVG (외부 CDN 없이 서버가 직접 생성) |
| `/healthz` | 상태 확인(헬스체크) |

---

## 📁 폴더 구조

```
qr-recreation-webapp/
├── app.py                  # Flask + Socket.IO 서버 (라우트·이벤트·백그라운드 루프)
├── engine/
│   ├── room.py             # 방 상태: 참가자·점수·순위·탄막·게임 진행·브로드캐스트
│   ├── url_utils.py        # 참가 URL 계산 (PUBLIC_URL → X-Forwarded-* → LAN IP)
│   ├── qr_svg.py           # QR 코드 SVG 생성
│   └── profanity.py        # 간단한 욕설 필터
├── games/                  # 🔌 게임 플러그인 (자동 등록)
│   ├── index.py            # 자동 발견/등록
│   ├── base.py             # 공통 인터페이스 GameBase
│   ├── tap_rush.py         # ⚡ 광클 배틀
│   ├── ox_quiz.py          # ⭕❌ OX 퀴즈
│   ├── chosung_quiz.py     # 🔤 초성 퀴즈
│   ├── lucky_draw.py       # 🎲 럭키 드로우
│   ├── balloon_pop.py      # 🎈 풍선 터뜨리기
│   ├── blind_timer.py      # ⏱️ 눈감고 10초
│   ├── color_reflex.py     # 🎨 색깔 눈치 게임
│   ├── lucky_run.py        # 🏃 경품 달리기 추첨
│   ├── call_puppy.py       # 🐶 강아지 부르기
│   ├── kart_race.py        # 🏎️ 팀 카트 레이스
│   ├── snowball_fight.py   # ❄️ 눈싸움
│   ├── _template.py        # 새 게임용 템플릿 (자동 등록 제외)
│   └── data/
│       ├── ox_quiz.json        # OX 문제 (여기서 수정!)
│       └── chosung_quiz.json   # 초성 문제 (여기서 수정!)
├── templates/
│   ├── host.html           # 무대 전광판
│   └── play.html           # 관객 폰 화면
├── static/
│   ├── css/host.css, play.css
│   ├── js/host.js, play.js
│   └── vendor/socket.io.min.js   # 외부 CDN 없이 오프라인 동작용 (Socket.IO v4.8.1, MIT)
├── tests/
│   ├── test_e2e.py         # 실제 서버 E2E 테스트 (660여 개 체크, 브라우저 불필요)
│   └── ui_preview.py       # (선택) Playwright 브라우저 UI 검증 + 스크린샷
├── preview-host.png, preview-play.png   # 미리보기 스크린샷
├── requirements.txt
├── Dockerfile / .dockerignore / render.yaml / Procfile
├── start.bat (Windows) / start.sh (Mac·Linux)
└── README.md
```

---

## 🧪 테스트

### 자동 테스트 (브라우저 불필요, 약 1분)
```bash
python tests/test_e2e.py
```
> `requests`·`python-socketio`·`simple-websocket` 이 필요합니다. `requirements.txt` 에 모두 들어 있으니 `pip install -r requirements.txt` 후 실행하세요.
실제 서버를 띄워 가상 참가자 3명 + MC로 다음을 검증합니다:
- HTTP 라우트 · `/healthz` · QR SVG · `X-Forwarded-*`(https 공개 주소 자동 인식) · `PUBLIC_URL` · `HOST_PIN`
- WebSocket 핸드셰이크 · polling 입장
- 닉네임 검증(중복·길이·욕설·없는 방)
- 탄막 수신/쿨타임 2초/욕설·글자수 필터/OFF·ON/지우기
- 광클 배틀: 카운트다운 → 실시간 탭 → 점수 16+100=116 · 9+70=79 → 순위표/폰 반영
- OX 퀴즈: 정답 비노출 → O/X 분포 → 스피드 보너스 → **타이머 자동 공개** → 누적 점수
- 초성 퀴즈: 오답 재도전 → 1·2·3등 100/80/60 → 정답 공개
- 럭키 드로우: 후보 등록 → 롤링 중 비공개 → 당첨 +200점(1명/3명)
- 풍선 터뜨리기: 3·2·1 → 펌프 연타(초당 15회 제한) → 압력 100% 팡! → TOP3 보너스 + 터뜨린 주인공 +30 → 다음 라운드 · 팀별 기여
- 눈감고 10초: 3초만 표시 → `??.??` 마스킹 · 서버 시간 오차 채점(150/120/100/60/30/10) → 전원 제출 자동 마감 · MC 마감
- 색깔 눈치 게임: 5라운드 · 랜덤 대기 중 헛손질 잠금 · 속도순 100/80/60/30점 · 최속 반응(ms) · 팀 총점 합산
- 경품 달리기 추첨: 서버 RNG 구간 궤적(0→1000)·부스터/삐끗 · 골인 순서 1~3등 100/70/50점 · 제외 ON/OFF·당첨자 초기화 · 응원 이펙트(순위 무관) · 팀 배지·팀 총점 합산
- 강아지 부르기: 마이크 RMS/dB → 레벨 0~100(클램핑·초당 제한) · 버튼 연타 fallback · 점수 평균×0.6+최고×0.4 · 150/100/70점 · 팀 평균/최고 소리
- 팀 카트 레이스: 개인전 전원 카트 · 3레인(0·1·2) 레인 이동·연타 제한 · ⚡ 부스터 패드(1.5배·1.3초)·🚧 장애물(0.35배·1.2초) 충돌 판정 · 서버 틱 거리 계산 · 1000m 자동 완주 약 20초 · 포디움 150/100/70점 · MC 마감 거리순 순위 · 팀전 팀별 카트 1대(최대 6대)·운전수 자원/랜덤 자동 배정·팀원 🔥 응원 게이지(+5%·초당 6회 제한·100% 자동 부스트 1.35배)·팀 점수 합산
- 눈싸움: 충전 게이지 판정(0.2초 미만 약함 · 0.2~1.5초 일반 60→90% · 골든존 65~90% 슈퍼 +25·97% · 과충전 90~100% 약함 · 1.5초 초과 뭉개짐 0점) · `chargeMs` 0~2000ms 클램핑·0.35초 쿨타임 · 서버 RNG 명중 판정 · `room.add_score` 반영 · 전광판 아바타·던지기 이벤트 버퍼 · 팀전 상대 팀 대상 · 결과 TOP 3/MVP·최다 명중·슈퍼 눈덩이 왕·팀 순위 · 15초 옵션 자동 마감
- 점수 초기화 · 게임 선택 해제 · **재연결 시 토큰 세션/점수 유지**
- 게임 플러그인 자동 등록(템플릿 복사 3단계)

### 브라우저 UI 검증 + 스크린샷 (선택)
```bash
pip install playwright pillow zxing-cpp   # 선택 도구
CHROME_BIN=/경로/chrome python tests/ui_preview.py
```
실제 Chromium에서 무대 화면(1920×1080)과 폰 화면(390×844 터치) 6대를 띄워 게임을 진행하고,  
QR 디코딩 일치 · Socket.IO의 polling→websocket 업그레이드 · 폰과 무대 점수 일치 등을 확인한 뒤 `screenshots/` 에 저장합니다.  
(이 저장소의 `preview-host.png`, `preview-play.png` 도 이 스크립트로 촬영했습니다.)

---

## ❓ 자주 묻는 질문 / 문제 해결

**Q. QR을 찍었는데 “사이트에 연결할 수 없음”이 나와요 (로컬 실행)**  
→ ① 폰과 노트북이 **같은 와이파이**인지 확인 ② Windows 방화벽에서 Python 허용 ③ 공유기 “AP/클라이언트 격리” 끄기 ④ 폰 주소창에 화면의 `http://<IP>:3000/play?room=4829` 직접 입력.  
→ 그래도 안 되면 ② 인터넷 배포(Render) 주소로 QR을 쓰는 게 가장 확실합니다(관객은 모바일 데이터로 접속).

**Q. Render 주소를 열었더니 30초쯤 멈췄다가 열려요.**  
→ 무료 티어 슬립입니다. 행사 5~10분 전에 `/host` 를 미리 열어 깨워 두세요.

**Q. 게임 중에 폰 화면이 잠깐 꺼졌다 켜졌어요. 점수가 날아갈까요?**  
→ 닉네임·토큰을 폰에 저장(`localStorage`)해 두어서, 화면을 다시 켜면 **자동으로 같은 세션(닉네임·점수)으로 복구**됩니다. 서버가 재시작된 경우에만 새 참가자로 다시 입장됩니다.

**Q. 점수를 다 0으로 만들고 싶어요.**  
→ 무대 화면 오른쪽 아래 **점수 초기화** 버튼 (한 번 더 확인함).

**Q. 닉네임이 이미 사용 중이라고 나와요.**  
→ 같은 방에 같은 닉네임은 한 명만 가능합니다. 다른 이름으로 입장해 주세요.

**Q. 탄막이 안 보여요.**  
→ 무대 화면 상단 `💬 탄막 ON` 인지 확인. 관객은 보낸 뒤 2초 쿨타임이 있고, 전체 메시지가 많으면 **최대 0.85초 간격**으로 순서대로 내보냅니다(약간의 지연이 생길 수 있음).

**Q. 참가자가 많으면 버틸 수 있나요?**  
→ 한 방 최대 500명까지 등록되며, 수백 명 규모 행사까지를 권장합니다. 무료 서버(스레드 128개)로 수백 명이 동시에 연타하면 렉이 있을 수 있으니, 아주 큰 행사는 유료 사양(워커 스레드 추가)을 고려하세요.

**Q. 화면에 글 대신 네모(□)가 보여요.**  
→ PC에 한글 글꼴이 없는 경우입니다. Windows/Mac은 기본 글꼴이 있어 괜찮고, 최소 PC에 “맑은 고딕(Windows)” 또는 “Apple SD Gothic Neo(Mac)”가 있으면 정상입니다. 이모지는 OS 기본 이모지 글꼴을 씁니다.

**Q. HTML을 직접 수정했는데 반영이 안 돼요.**  
→ `python app.py` 로 직접 실행 중이면 서버를 껐다 켜세요. 정적 파일(js/css)은 브라우저 **강력 새로고침(Ctrl+Shift+R)** 이 필요할 수 있습니다.

---

## ⚠️ 알려진 한계 · 안전 안내

- 방·참가자·점수·게임 상태는 **서버 메모리**에 저장됩니다. 서버(또는 무료 티어)가 재시작되면 초기화됩니다.
- 무대 화면(`/host`)에는 기본적으로 비밀번호가 없습니다. 공개 주소를 쓸 때는 필요하면 `HOST_PIN` 을 설정하세요. `/host` 주소는 관객에게 공유하지 마세요.
- 욕설 필터는 가벼운 부분 일치 필터입니다. 행사 성격에 맞게 `engine/profanity.py` 의 `BANNED` 목록을 수정하세요.
- 탄막 텍스트는 화면에 `textContent` 로만 표시되고(HTML로 해석하지 않음) 서버에서 길이를 30자로 제한합니다.

---

## 📜 오픈소스 고지

- **Socket.IO client v4.8.1** — MIT License, © 2014–2024 Guillermo Rauch (`static/vendor/socket.io.min.js`)
- **Flask / Flask-SocketIO / python-engineio / simple-websocket / qrcode / gunicorn** — 각 라이선스(BSD/MIT)에 따름
- 본 앱 코드는 자유롭게 수정·운영할 수 있습니다.
