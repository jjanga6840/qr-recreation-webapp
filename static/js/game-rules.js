/* 📖 게임별 룰 안내 + "폰에서는 이렇게!" 미리보기 (무대 전광판 시작 전 오버레이용) */
window.GameRules = (() => {
  const tapPhone = `<div class="rp-card"><div class="rp-tiny">내 순위 · 남은 거리</div><div class="rp-big">2위 · 42<small>m</small></div><div class="rp-progress"><i></i><span>🏁</span></div><button class="rp-tapbtn">👆 연타해서 노 저어요!<small>터치 1회 = 1m</small></button></div>`;
  const sprintPhone = `<div class="rp-card"><div class="rp-tiny">내 순위 · 57<small>m</small></div><div class="rp-big">25m</div><div class="rp-lr"><div class="rp-lrbtn l"><b>L</b><small>왼발</small></div><div class="rp-lrbtn r"><b>R</b><small>오른발</small></div></div><div class="rp-hint">왼발·오른발 번갈아 톡톡!</div></div>`;
  const archeryPhone = `<div class="rp-card"><div class="rp-tiny">우리팀 · 2번째 세트</div><div class="rp-wind">🏴 바람 → 3m/s 이면 <b>왼쪽으로 3칸 겨누기</b><small>바람 1m/s = 한 칸 · 세트마다 2발</small></div><div class="rp-target"><span class="rp-ring o1"></span><span class="rp-ring o2"></span><span class="rp-ring o3"></span><span class="rp-ring o4"></span><span class="rp-aim">⊕</span></div><div class="rp-hint">꾹 누르고 → 옆으로 밀어 조준 → 떼서 발사!</div></div>`;
  const memoryPhone = `<div class="rp-card"><div class="rp-tiny">기억할 순서</div><div class="rp-seq"><i style="background:#ff4d6d"></i><i style="background:#ffd166"></i><i style="background:#34d399"></i><i style="background:#60a5fa"></i></div><div class="rp-grid4"><span style="background:#ff4d6d"></span><span style="background:#ffd166"></span><span style="background:#34d399"></span><span style="background:#60a5fa"></span></div><div class="rp-hint">반짝이는 순서 그대로 따라 누르기!</div></div>`;
  const oxPhone = `<div class="rp-card"><div class="rp-tiny">문제를 읽고 선택</div><div class="rp-ox"><b>O</b><b class="x">X</b></div><div class="rp-hint">맞다 / 아니다를 빠르게!</div></div>`;
  const choPhone = `<div class="rp-card"><div class="rp-tiny">초성 퀴즈</div><div class="rp-chosung">ㄱ ㅇ ㅌ</div><div class="rp-input">정답 입력…</div><button class="rp-btn">제출</button></div>`;
  const luckyPhone = `<div class="rp-card"><div class="rp-lucky">🎉</div><div class="rp-hint">입장만 하면 자동으로 추첨 대상에 들어요!</div></div>`;
  const balloonPhone = `<div class="rp-card"><div class="rp-tiny">풍선 압력 68%</div><div class="rp-balloon">🎈</div><button class="rp-btn pink">💨 펌프! 펌프!</button></div>`;
  const blindPhone = `<div class="rp-card"><div class="rp-tiny">정확히 10.00초에!</div><div class="rp-clock">10.00<small>초</small></div><button class="rp-btn cyan">✋ 지금! (한 번만)</button></div>`;
  const colorPhone = `<div class="rp-card"><div class="rp-word">빨강</div><div class="rp-colors"><i style="background:#ef4444"></i><i style="background:#3b82f6"></i><i style="background:#facc15"></i><i style="background:#22c55e"></i></div><div class="rp-hint">글자의 '뜻' 말고 '색'을 누르세요!</div></div>`;
  const luckyRunPhone = `<div class="rp-card"><div class="rp-lucky">🏃‍♂️</div><div class="rp-hint">내 캐릭터가 트랙을 달려요!</div><button class="rp-btn orange">📣 응원하기!</button></div>`;
  const puppyPhone = `<div class="rp-card"><div class="rp-lucky">🐶</div><div class="rp-mic"><i style="width:72%"></i></div><button class="rp-btn sky">📣 손터치로 외치기!</button><div class="rp-hint">마이크 또는 버튼으로 크게!</div></div>`;
  const kartPhone = `<div class="rp-card"><div class="rp-tiny">팀 카트 레이스 · LAP 1/2</div><div class="rp-kart">🏎️</div><div class="rp-kart-btns"><b>◀ 왼쪽</b><b>오른쪽 ▶</b></div><button class="rp-btn orange">🔥 응원 부스터!</button><div class="rp-hint">대표 1명 운전 · 팀원은 응원!</div></div>`;
  const snowPhone = `<div class="rp-card"><div class="rp-tiny">눈덩이 충전</div><div class="rp-charge"><i></i><span class="gold"></span></div><button class="rp-btn sky2">❄️ 꾹~ 충전 후 떼기!</button><div class="rp-hint">골든존에서 떼면 슈퍼 눈덩이!</div></div>`;
  const bowlingPhone = `<div class="rp-card"><div class="rp-tiny">FRAME 1 / 3</div><div class="rp-bowl">🎳</div><div class="rp-hint">폰을 위로 휘둘러 투구!<br>(또는 위로 스와이프)</div></div>`;

  const RULES = {
    tap_rush: {
      tag: '올림픽 · 터치 1회 = 1m',
      headline: '200m 카약 레이스',
      sub: '터치 1회 = 1m! 가장 먼저 200m 결승선을 통과하세요',
      steps: [
        '폰 화면을 빠르게 연타해서 노를 저어요 — 터치 1회 = 1m',
        '200번째 유효 터치로 200m 완주! 완주 순서와 기록은 그대로 고정돼요',
        '우승 후에도 나머지 선수는 계속 경주 — 남은 거리순으로 다음 순위가 정해져요',
      ],
      note: '최대 500명까지 함께 달릴 수 있어요 · 전광판은 항상 실시간 1~10위',
      phone: tapPhone,
    },
    ox_quiz: {
      tag: '퀴즈 · 5문항',
      headline: 'OX 퀴즈',
      sub: '문장을 읽고 O 또는 X를 선택하세요 — 정답 100점 + 빠른 정답 보너스!',
      steps: [
        '전광판에 나오는 문장을 읽고, 폰에서 O(맞다) / X(아니다)를 누르세요',
        '정답 100점 + 빠른 정답 스피드 보너스(최대 +50점)',
        '정답 공개 때 O/X 분포와 설명을 함께 확인해요',
      ],
      phone: oxPhone,
    },
    chosung_quiz: {
      tag: '퀴즈 · 5문항',
      headline: '초성 퀴즈',
      sub: '초성과 힌트를 보고 정답을 가장 먼저 입력하세요',
      steps: [
        '전광판의 초성과 힌트를 보고 폰에 정답을 입력하세요',
        '먼저 맞힌 순서대로 차등 점수 (1등 100 · 2등 80 · 3등 60 · 4등 50…)',
        '힌트가 나오면 더 쉬워져요 — 아는 문제는 바로 제출!',
      ],
      phone: choPhone,
    },
    lucky_draw: {
      tag: '추첨 · 무작위',
      headline: '럭키 드로우',
      sub: '입장한 닉네임으로 무작위 추첨 — 당첨자 +200점!',
      steps: [
        '따로 누를 건 없어요 — 입장해 있으면 자동으로 추첨 대상!',
        '전광판 슬롯이 돌아가고 당첨자가 발표돼요 (1·3·5명 선택)',
        '당첨자는 +200점 · 이미 뽑힌 사람은 다시 안 나와요',
      ],
      phone: luckyPhone,
    },
    balloon_pop: {
      tag: '협동 · 펌프',
      headline: '풍선 터뜨리기',
      sub: '다 같이 펌프를 눌러 풍선을 부풀려요 — 마지막 한 번에 보너스!',
      steps: [
        '폰의 💨 펌프 버튼을 연타해 풍선 압력을 채워요 (1회 = 1점)',
        '압력이 100%가 되는 순간 누른 사람이 터뜨린 주인공! +30점',
        '기여 TOP 3 보너스(50·30·20점) · 팀별 기여 막대도 표시돼요',
      ],
      phone: balloonPhone,
    },
    blind_timer: {
      tag: '정확 · 10초',
      headline: '눈감고 10초',
      sub: '처음 3초를 기억하고, 정확히 10.00초에 멈추세요',
      steps: [
        '타이머가 3초만 보이고 ?? . ?? 로 사라져요 — 눈으로 외워 두세요',
        '머릿속으로 10초를 세다가 정확히 10.00초에 ✋ 지금! 한 번만',
        '오차가 작을수록 점수가 높아요 (1등 150 · 2등 120 · 3등 100…)',
      ],
      phone: blindPhone,
    },
    color_reflex: {
      tag: '반사신경 · 5라운드',
      headline: '색깔 눈치 게임',
      sub: '글자의 뜻에 속지 말고 잉크 색을 고르세요!',
      steps: [
        '준비 신호 뒤 화면에 색깔 글자가 나타나면, 글자 색과 같은 색 버튼을 누르세요',
        '글자의 뜻과 색이 다른 스트룹 함정이 섞여 있어요 😜',
        '신호 전에 누르면 헛손질! 빠른 정답 순서대로 100·80·60·30점',
      ],
      phone: colorPhone,
    },
    lucky_run: {
      tag: '추첨 · 경품 달리기',
      headline: '경품 달리기 추첨',
      sub: '전원이 트랙을 달리고 먼저 골인한 1~3등 당첨!',
      steps: [
        '입장해 있으면 내 캐릭터가 트랙에서 달려요 (서버가 공정하게 결정)',
        '폰은 📣 응원하기! — 재미 연출용이에요',
        '먼저 골인한 1~3등 당첨(100·70·50점) · 이미 뽑힌 사람은 제외',
      ],
      phone: luckyRunPhone,
    },
    call_puppy: {
      tag: '마이크 · 9초',
      headline: '강아지 부르기',
      sub: '"일루와~!" 가장 크게 외친 사람에게 강아지가 달려가요',
      steps: [
        '9초 동안 폰 마이크로 소리를 내질러요 (음량 숫자만 전송돼요)',
        '마이크가 안 되면 📣 손터치로 외치기! 버튼을 연타해도 돼요',
        '점수 = 평균×60% + 최고×40% · TOP 3에게 150·100·70점',
      ],
      phone: puppyPhone,
    },
    kart_race: {
      tag: '레이스 · 1000m',
      headline: '팀 카트 레이스',
      sub: '폰을 기울로 돌리고 왼쪽·오른쪽을 눌러 운전! 부스터는 먹고 방해물은 피하세요',
      steps: [
        '폰을 가로로 들고 화면 왼쪽·오른쪽을 눌러 3레인에서 운전하세요 · 가속은 자동',
        '⚡ 부스터 패드를 먹으면 가속! 🚧 장애물에 부딪히면 잠깐 느려져요 · LAP 2바퀴',
        '단체전: 팀 대표 1명이 운전하고 팀원은 🔥 응원 부스터! · 개인전: 모두 직접 운전',
      ],
      note: '크리스마스 밤 테마는 아래 옵션에서 바꿔요 🎄',
      phone: kartPhone,
    },
    snowball_fight: {
      tag: '꾹! 충전 · 20초',
      headline: '눈싸움',
      sub: '꾹 눌렀다가 떼서 눈덩이 발사 — 골든존에서 떼면 슈퍼 눈덩이!',
      steps: [
        '폰의 ❄️ 버튼을 꾹 누르면 눈덩이가 커져요 — 손을 떼면 발사!',
        '골든존(65~90%)에서 떼면 ⚡ 슈퍼 눈덩이 · 일반 명중 +10 · 슈퍼 +25점',
        '0.2초 미만은 약한 눈덩이 · 1.5초 넘으면 뭉개져요 · 20초 동안 가장 많이 명중!',
      ],
      phone: snowPhone,
    },
    bowling: {
      tag: '센서 · 3프레임',
      headline: '볼링',
      sub: '폰을 휘둘러 볼링공을 굴려요! 스트라이크 30점 · 만점 90점',
      steps: [
        '카운트다운 뒤 폰을 위로 휘둘러(또는 위로 스와이프) 볼링공을 굴려요',
        '정면으로 파워 있게 = STRIKE! +30점 · 2구에서 남은 핀 모두 = SPARE! +20점',
        '그 외 핀당 1점 · 3프레임 합계로 우승! 팀전은 팀별 레인에서 누구나 투구',
      ],
      phone: bowlingPhone,
    },
    sprint_100m: {
      tag: '올림픽 · 75초',
      headline: '100m 달리기',
      sub: '왼발·오른발 번갈아 톡톡! 빨리 칠수록 빨라요',
      steps: [
        '왼쪽·오른쪽 버튼을 번갈아 톡톡 (예: 왼-오-왼-오)',
        '같은 발 두 번은 안 나가요 (예: 왼-왼 = 제자리)',
        '1초에 8번 치면 약 35초, 4번이면 70초 · 먼저 골인하면 1등!',
      ],
      modes: {
        key: 'mode',
        team: { label: '단체전', desc: '팀원 평균' },
        rep: { label: '대표자', desc: '1명만 뛰어요' },
        note: '대표자: 대표 계정 폰에서 [이번엔 내가 대표] 누른 1명만 해요',
      },
      phone: sprintPhone,
    },
    archery: {
      tag: '올림픽 · 90초',
      headline: '양궁',
      sub: '바람 1m/s = 과녁 한 칸! 바람 반대쪽으로 겨눠야 10점입니다',
      steps: [
        '화면을 꾹 누르면 활을 당겨요 · 누른 채 손가락을 옆으로 밀면 조준이 따라가요',
        '바람 1m/s = 화살이 한 칸 밀려요. 예) 바람 → 3m/s 이면 왼쪽으로 3칸 겨누고 떼기',
        '세트마다 2발 · 바람은 세트마다 세져요(2→3→4 m/s) · 3세트 합계로 순위',
      ],
      modes: {
        key: 'mode',
        team: { label: '단체전', desc: '팀원 평균' },
        rep: { label: '대표자', desc: '1명만 쏴요' },
        note: '단체전: 접속한 팀원 모두 참여 · 팀 점수는 팀원 평균',
      },
      phone: archeryPhone,
    },
    flash_memory: {
      tag: '기억력 · 60초',
      headline: '반짝 기억',
      sub: '반짝이는 컬러 순서를 기억했다가 그대로 따라 누르세요',
      steps: [
        '반짝이는 컬러 순서를 잘 기억하세요 (1단계 = 2개, 단계마다 하나씩 길어져요)',
        '같은 순서대로 버튼을 누르면 +1단계! 시간이 끝나면 현재 단계가 기록돼요',
        '틀리거나 시간이 지나면 탈락 · 실패하기 전까지 도달한 단계가 점수!',
      ],
      note: '점수 = 도달 단계 × 10점 + 순위 보너스 · 팀전은 팀원 평균 단계',
      phone: memoryPhone,
    },
  };

  return {
    get: (id) => RULES[id] || null,
    ids: () => Object.keys(RULES),
  };
})();
