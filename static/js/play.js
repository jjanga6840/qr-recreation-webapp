/* 🎉 QR 레크리에이션 — 관객 스마트폰(/play) 스크립트 */
(() => {
  'use strict';

  const BOOT = window.__BOOT__ || {};
  const ROOM = String(BOOT.room || '4829');
  const STORE_TOKEN = 'qrr_token_v1';
  const STORE_NICK = 'qrr_nick_v1';
  const STORE_TEAM = `qrr_team_v1_${ROOM}`;

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));

  let socket = null;
  let me = null;                 // {token, nickname}
  let state = null;
  let clockOffset = 0;
  let playKey = '';
  let lastScore = null;
  let localTaps = 0;
  let ptLiveInit = false;
  let ptLiveSig = '';
  let ptFinished = false;
  let ptFinishTime = null;
  let ptKayak = null;
  let ptKayakRaf = null;
  let localPumps = 0;
  let joinBusy = false;
  let toastTimer = null;
  let dmCooldownEnd = 0;
  let confettiFired = false;

  // 팀전 상태 (입장 화면 팀 선택 + 참가 중 팀 변경)
  let joinTeamMode = false;
  let joinTeams = [];
  let selectedTeamId = '';
  let teamSheetOpen = false;
  let roomPollTimer = null;

  const serverNow = () => Date.now() + clockOffset;

  /* ------------------------------------------------------------ storage */
  function saveSession() {
    try {
      if (me) { localStorage.setItem(STORE_TOKEN, me.token); localStorage.setItem(STORE_NICK, me.nickname); }
    } catch (e) { /* 사파리 프라이빗 모드 등 */ }
  }
  function clearStoredSession() {
    try { localStorage.removeItem(STORE_TOKEN); } catch (e) { /* ignore */ }
  }
  function loadSession() {
    try { return { token: localStorage.getItem(STORE_TOKEN) || '', nick: localStorage.getItem(STORE_NICK) || '' }; }
    catch (e) { return { token: '', nick: '' }; }
  }
  function loadTeamSelection() {
    try { return localStorage.getItem(STORE_TEAM) || ''; } catch (e) { return ''; }
  }
  function saveTeamSelection(id) {
    try {
      if (id) localStorage.setItem(STORE_TEAM, id); else localStorage.removeItem(STORE_TEAM);
    } catch (e) { /* ignore */ }
  }

  /* -------------------------------------------------------------- socket */
  function connectSocket() {
    socket = io({
      transports: ['polling', 'websocket'],   // 폴링 먼저 → WebSocket 자동 업그레이드 (방화벽 대비)
      reconnection: true,
      reconnectionDelay: 400,
      reconnectionDelayMax: 3000,
      timeout: 10000,
    });
    socket.on('connect', () => {
      $('reconnectBar').classList.add('hidden');
      setConnState('🟢 연결됨');
      if (me && me.token) doJoin(me.nickname, me.token, true);   // 재연결 시 기존 닉네임·점수 세션 유지
    });
    socket.on('disconnect', () => {
      $('reconnectBar').classList.remove('hidden');
      setConnState('🔴 연결이 끊겼어요');
    });
    socket.on('connect_error', () => setConnState('🟡 연결 중...'));
    socket.on('state', (st) => setState(st));
    socket.on('kicked', () => {
      clearStoredSession();
      me = null;
      $('view-main').classList.add('hidden');
      $('view-join').classList.remove('hidden');
      showJoinError('방에서 나가졌어요.');
      refreshRoomInfo();
    });
  }

  function doJoin(nickname, token, silent) {
    if (joinBusy) return;
    joinBusy = true;
    const teamId = selectedTeamId && joinTeams.some((t) => t.id === selectedTeamId) ? selectedTeamId : undefined;
    socket.emit('player:join', { room: ROOM, token: token || undefined, nickname, teamId }, (res) => {
      joinBusy = false;
      if (!res) {
        if (!silent) showJoinError('연결이 불안정해요. 다시 시도해 주세요');
        return;
      }
      if (!res.ok) {
        if (silent && res.error !== 'team_required') { clearStoredSession(); me = null; }
        if (res.error === 'team_required') refreshRoomInfo();
        showJoinError(res.message || '입장할 수 없어요');
        return;
      }
      me = { token: res.token, nickname: res.nickname };
      saveSession();
      showMain();
      if (res.state) setState(res.state);
      if (!silent) toast(`${me.nickname}님, 환영해요! 🎉`);
    });
  }

  function showMain() {
    $('view-join').classList.add('hidden');
    $('view-main').classList.remove('hidden');
    $('meNick').textContent = (me && me.nickname) || '-';
    playKey = '';
    lastScore = null;
  }

  function setConnState(text) {
    const el = $('connState');
    if (el) el.textContent = text;
  }
  function showJoinError(msg) {
    const el = $('joinError');
    if (el) el.textContent = msg || '';
  }

  /* --------------------------------------------------------- join screen */
  function initJoin() {
    $('joinRoomCode').textContent = ROOM;
    const roomOk = BOOT.roomExists !== false;
    if (!roomOk) {
      $('joinRoomState').textContent = '❌ 없는 방';
      showJoinError('방을 찾을 수 없어요. QR 코드를 다시 찍어 주세요!');
    } else {
      $('joinRoomState').textContent = '🟢 열림';
    }
    const saved = loadSession();
    const nickInput = $('nickInput');
    if (saved.nick) nickInput.value = saved.nick;
    updateNickCount();

    // 팀전 정보: 서버가 내려 준 초기값 → /api/config 폴링으로 실시간 반영
    selectedTeamId = loadTeamSelection();
    applyRoomInfo({ teamMode: BOOT.teamMode, teams: BOOT.teams });
    const grid = $('joinTeamGrid');
    if (grid) {
      grid.addEventListener('click', (e) => {
        const b = e.target.closest('.team-pick');
        if (!b) return;
        selectJoinTeam(b.dataset.team);
      });
    }
    roomPollTimer = setInterval(() => {
      if (me && !$('view-main').classList.contains('hidden')) return;   // 이미 입장함 → state로 받음
      refreshRoomInfo();
    }, 2500);

    nickInput.addEventListener('input', updateNickCount);
    $('joinForm').addEventListener('submit', (e) => {
      e.preventDefault();
      if (!roomOk) { showJoinError('방을 찾을 수 없어요. QR 코드를 다시 찍어 주세요!'); return; }
      const nick = nickInput.value.trim().replace(/\s+/g, ' ');
      if (!nick) { showJoinError('닉네임을 입력해 주세요!'); nickInput.focus(); return; }
      if (nick.length > 10) { showJoinError('닉네임은 최대 10자까지 가능해요'); return; }
      if (joinTeamMode && joinTeams.length && !selectedTeamId) {
        showJoinError('👥 내 팀을 먼저 골라 주세요!');
        const box = $('joinTeamBox');
        if (box) box.scrollIntoView({ behavior: 'smooth', block: 'center' });
        return;
      }
      showJoinError('');
      $('joinBtn').disabled = true;
      $('joinBtn').textContent = '들어가는 중...';
      socket.emit('player:join', { room: ROOM, token: saved.token || undefined, nickname: nick, teamId: selectedTeamId || undefined }, (res) => {
        $('joinBtn').disabled = false;
        $('joinBtn').textContent = '입장하기 🚀';
        if (!res) { showJoinError('연결이 불안정해요. 다시 시도해 주세요'); return; }
        if (!res.ok) {
          if (res.error === 'team_required') refreshRoomInfo();
          showJoinError(res.message || '입장할 수 없어요');
          return;
        }
        if (saved.token && res.token !== saved.token) clearStoredSession();  // 새 토큰으로 교체
        me = { token: res.token, nickname: res.nickname };
        saveSession();
        showMain();
        if (res.state) setState(res.state);
        toast(`${me.nickname}님, 환영해요! 🎉`);
      });
    });

    // 저장된 세션으로 자동 재입장 (폰 잠깐 껐다 켜도 점수 유지)
    if (saved.token && saved.nick && roomOk) {
      $('joinBtn').textContent = '다시 입장 중...';
      setTimeout(() => {
        $('joinBtn').textContent = '입장하기 🚀';
      }, 1500);
    }
  }

  /* --------------------------------------------------------- team (join) */
  function applyRoomInfo(info) {
    if (!info) return;
    joinTeamMode = !!info.teamMode;
    joinTeams = Array.isArray(info.teams) ? info.teams : [];
    if (joinTeamMode && joinTeams.length && selectedTeamId && !joinTeams.some((t) => t.id === selectedTeamId)) {
      selectedTeamId = '';
      saveTeamSelection('');
    }
    renderJoinTeams();
  }

  function refreshRoomInfo() {
    if (BOOT.roomExists === false && !me) return;
    fetch(`/api/config?room=${encodeURIComponent(ROOM)}`, { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (d && d.ok) applyRoomInfo(d); })
      .catch(() => { /* 오프라인 등 – 다음 폴링에서 재시도 */ });
  }

  function selectJoinTeam(id) {
    if (!id) return;
    selectedTeamId = id;
    saveTeamSelection(id);
    showJoinError('');
    renderJoinTeams();
    if (navigator.vibrate) { try { navigator.vibrate(12); } catch (e) { /* ignore */ } }
  }

  function teamButtonsHtml(teams, currentId) {
    return teams.map((t) => {
      const sel = t.id === currentId;
      return `<button type="button" class="team-pick ${sel ? 'selected' : ''}" data-team="${esc(t.id)}"
        style="--tc:${esc(t.color)};--ttc:${esc(t.textColor)}" aria-pressed="${sel ? 'true' : 'false'}">
        <span class="tp-dot"></span>
        <span class="tp-name">${esc(t.name)}</span>
        <span class="tp-check">✓</span>
      </button>`;
    }).join('');
  }

  function renderJoinTeams() {
    const box = $('joinTeamBox');
    if (!box) return;
    const show = joinTeamMode;
    box.classList.toggle('hidden', !show);
    if (!show) return;
    const grid = $('joinTeamGrid');
    if (grid) grid.innerHTML = teamButtonsHtml(joinTeams, selectedTeamId);
    const hint = $('joinTeamHint');
    if (hint) {
      if (!joinTeams.length) hint.textContent = 'MC가 팀을 준비 중이에요. 잠시 후 다시 나타나요!';
      else if (selectedTeamId) {
        const t = joinTeams.find((x) => x.id === selectedTeamId);
        hint.textContent = t ? `선택한 팀: ${t.name}` : '';
      } else hint.textContent = '팀을 고르면 입장 버튼이 활성화돼요!';
    }
  }

  function updateNickCount() {
    const v = $('nickInput').value;
    $('nickCount').textContent = v.length;
  }

  /* -------------------------------------------------------------- state */
  function setState(st) {
    if (!st) return;
    state = st;
    clockOffset = (st.serverNow || Date.now()) - Date.now();
    if (st.teamMode && st.you && st.you.teamId) {
      selectedTeamId = st.you.teamId;
      saveTeamSelection(selectedTeamId);
    }
    renderMain();
  }

  function renderMain() {
    renderMeBar();
    renderTeamBar();
    renderPlayStage();
    renderDanmakuBar();
  }

  /* ------------------------------------------------------ team (in game) */
  function renderTeamBar() {
    const bar = $('teamBar');
    if (!bar) return;
    const on = !!state.teamMode;
    bar.classList.toggle('hidden', !on);
    if (!on) { if (teamSheetOpen) closeTeamSheet(); return; }
    const y = state.you || {};
    const badge = $('myTeamBadge');
    const info = $('myTeamInfo');
    if (y.teamId && y.teamName) {
      badge.textContent = y.teamName;
      badge.style.background = y.teamColor || '#7c5cff';
      badge.style.color = y.teamTextColor || '#fff';
      badge.classList.remove('none');
      info.innerHTML = `팀 총점 <b>${y.teamTotal ?? 0}</b>점 · <b>${y.teamRank ?? '-'}</b>등 <small>(${y.teamCount ?? 0}명)</small>`;
    } else {
      badge.textContent = '팀 선택';
      badge.style.background = 'rgba(255, 209, 102, .25)';
      badge.style.color = '#ffe6a8';
      badge.classList.add('none');
      info.innerHTML = '<span class="team-join-prompt">👆 눌러서 내 팀을 골라 주세요!</span>';
    }
    if (teamSheetOpen) renderTeamSheet();
  }

  function renderTeamSheet() {
    const grid = $('teamSheetGrid');
    const teams = (state && state.teams) || [];
    const cur = (state && state.you && state.you.teamId) || '';
    if (grid) {
      grid.innerHTML = teamTeamsEmpty(teams) ? '<div class="ts-empty">지금은 고를 수 있는 팀이 없어요.<br>MC가 팀을 만들면 여기에 바로 나타나요!</div>' : teamButtonsHtml(teams, cur);
    }
  }
  function teamTeamsEmpty(teams) { return !teams || !teams.length; }

  function openTeamSheet() {
    if (!state || !state.teamMode) return;
    teamSheetOpen = true;
    renderTeamSheet();
    $('teamSheet').classList.remove('hidden');
  }
  function closeTeamSheet() {
    teamSheetOpen = false;
    const s = $('teamSheet');
    if (s) s.classList.add('hidden');
  }
  function chooseTeam(id) {
    if (!id) return;
    socket.emit('player:set_team', { teamId: id }, (res) => {
      if (res && res.ok) {
        selectedTeamId = res.teamId || id;
        saveTeamSelection(selectedTeamId);
        toast(`'${res.teamName || ''}' 팀으로 변경! 👥`);
        if (navigator.vibrate) { try { navigator.vibrate(15); } catch (e) { /* ignore */ } }
        closeTeamSheet();
      } else if (res) {
        toast(res.message || '팀을 바꿀 수 없어요');
      } else {
        toast('전송 실패! 다시 시도해 주세요');
      }
    });
  }

  function renderMeBar() {
    const y = state.you || {};
    $('meNick').textContent = y.nickname || (me && me.nickname) || '-';
    const scoreEl = $('meScore');
    const newScore = y.score ?? 0;
    if (lastScore !== null && newScore > lastScore) {
      scoreEl.classList.remove('bump'); void scoreEl.offsetWidth; scoreEl.classList.add('bump');
    }
    lastScore = newScore;
    scoreEl.textContent = newScore;
    $('meRank').textContent = y.rank ?? '-';
    $('meTotal').textContent = state.totalPlayers ?? 0;
  }

  /* ----------------------------------------------------------- play stage */
  function renderPlayStage() {
    if (!state) return;
    const g = state.game;
    let key = 'wait';
    if (g) {
      key = `g|${g.id}|${g.status}|${(g.state && g.state.round) || 0}`;
      const meS = g.me || {};
      if (g.id === 'ox_quiz' && g.status === 'question') key += `|a:${meS.answered ? (meS.myAnswer ? 'O' : 'X') : '-'}`;
      if (g.id === 'chosung_quiz' && g.status === 'question') key += `|s:${meS.solved ? '1' : '0'}`;
      if (g.id === 'blind_timer' && g.status === 'running') key += `|s:${meS.submitted ? '1' : '0'}`;
      if (g.id === 'color_reflex') key += `|e:${meS.early ? 1 : 0}|a:${meS.answered ? 1 : 0}:${meS.chosen || ''}`;
    }
    if (key !== playKey) {
      const prev = playKey;
      playKey = key;
      mountPlayStage();
      onKeyChange(prev, key);
    }
    $('playStage').dataset.game = g?.id || '';
    updatePlayStage();
  }

  function onKeyChange(prev, key) {
    if (key.includes('|tap_rush|countdown')) { localTaps = 0; ptLiveInit = false; ptLiveSig = ''; ptFinished = false; ptFinishTime = null; ptKayak = null; }
    if (key.includes('|balloon_pop|countdown')) localPumps = 0;
    if (key.includes('|sprint_100m|countdown')) spLocal = { dist: 0, remaining: 100, rank: null, foot: null, finished: false, finTime: null };
    if (key.includes('|archery|')) { arDrag = null; }
    if (key.includes('|lucky_draw|done')) {
      const g = state.game;
      if (g && g.me && g.me.won && !confettiFired) { confettiFired = true; burstConfetti(); }
    }
    if (key.includes('|lucky_run|done') || key.includes('|call_puppy|done') || key.includes('|kart_race|done') || key.includes('|snowball_fight|done') || key.includes('|bowling|done')) {
      const g = state.game;
      if (g && g.me && g.me.won && !confettiFired) { confettiFired = true; burstConfetti(); }
    }
    if (!key.includes('|lucky_draw|') && !key.includes('|lucky_run|') && !key.includes('|call_puppy|')
      && !key.includes('|kart_race|') && !key.includes('|snowball_fight|') && !key.includes('|bowling|')) confettiFired = false;
    if (!key.includes('|call_puppy|measuring')) stopPuppyAudio();
    if (key.includes('|bowling|')) { pbThrowPending = false; pbResetMotion(); }
  }

  function mountPlayStage() {
    const g = state.game;
    const stage = $('playStage');
    if (!g) { stage.innerHTML = waitingSkeleton(null); return; }
    if (g.status === 'idle') {
      if (g.id === 'kart_race') { stage.innerHTML = kartIdleView(g); bindKartIdle(g); return; }
      if (g.id === 'bowling') { stage.innerHTML = bowlingIdleView(g); return; }
      stage.innerHTML = waitingSkeleton(g); return;
    }
    switch (g.id) {
      case 'tap_rush': stage.innerHTML = kayakView(g); bindKayak(g); break;
      case 'ox_quiz': stage.innerHTML = oxView(g); bindOx(); break;
      case 'chosung_quiz': stage.innerHTML = choView(g); bindCho(); break;
      case 'lucky_draw': stage.innerHTML = luckyView(g); break;
      case 'balloon_pop': stage.innerHTML = balloonView(g); bindBalloon(g); break;
      case 'blind_timer': stage.innerHTML = blindView(g); bindBlind(g); break;
      case 'color_reflex': stage.innerHTML = colorView(g); bindColor(g); break;
      case 'lucky_run': stage.innerHTML = luckyRunView(g); bindLuckyRun(g); break;
      case 'call_puppy': stage.innerHTML = callPuppyView(g); bindCallPuppy(g); break;
      case 'kart_race':
        if (g.status === 'done' || g.status === 'result') { stage.innerHTML = kartDoneView(g); }
        else { stage.innerHTML = kartRunView(g); bindKartRun(g); }
        break;
      case 'snowball_fight': stage.innerHTML = snowballView(g); bindSnowball(g); break;
      case 'bowling': stage.innerHTML = bowlingView(g); bindBowling(g); break;
      case 'sprint_100m': stage.innerHTML = sprintView(g); bindSprint(g); break;
      case 'archery': stage.innerHTML = archeryView(g); bindArchery(g); break;
      case 'flash_memory': stage.innerHTML = flashView(g); bindFlash(g); break;
      default: stage.innerHTML = genericView(g); bindGeneric(g); break;
    }
  }

  function waitingSkeleton(g) {
    if (g) {
      return `<div class="p-stage-view p-center">
        <div class="p-emoji">${esc(g.emoji)}</div>
        <div class="p-title">${esc(g.name)}</div>
        <div class="p-sub">${esc(g.description)}</div>
        <div class="p-waiting-pill">⏳ MC가 시작 버튼을 누르면 시작돼요!</div>
        <div class="p-tip">아래 📣 입력창으로 무대에 응원 메시지를 보내 보세요!</div>
      </div>`;
    }
    return `<div class="p-stage-view p-center">
      <div class="p-emoji">🎮</div>
      <div class="p-title">잠시만 기다려 주세요!</div>
      <div class="p-sub">MC가 게임을 고르면<br>여기에 바로 나타나요</div>
      <div class="p-tip">📣 아래 입력창으로 무대에 한마디 남겨 보세요!</div>
    </div>`;
  }

  /* ---- 🚣 200m 카약 레이스 ---- */
  function kayakView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    const goal = Number(s.goal) || 200;
    if (g.status === 'countdown') {
      return `<div class="p-stage-view p-center p-kayak-countdown">
        <div class="p-emoji">🚣</div>
        <div class="p-big-num" id="ptCountdownNum">3</div>
        <div class="p-title">곧 출발!</div>
        <div class="p-sub">터치 1회 = 1m!<br>가장 먼저 <b>200m</b> 결승선을 통과하세요</div>
      </div>`;
    }
    if (g.status === 'running') {
      const dist = Math.min(goal, Math.max(localTaps, Number(meS.distance) || 0));
      const finished = !!meS.finished || ptFinished || dist >= goal;
      const ft = meS.finishTime ?? ptFinishTime;
      const total = s.liveTotal ?? ((state && state.totalPlayers) || 0);
      const color = meS.color || '#38bdf8';
      const pct = Math.min(100, Math.round(dist / goal * 100));
      const remainTxt = finished ? (ft != null ? Number(ft).toFixed(2) : '--') : Math.max(0, goal - dist);
      const unitTxt = finished ? '초' : 'm';
      const labelTxt = finished ? '완주!' : '남은 거리';
      return `<div class="p-stage-view p-kayak" id="pkRoot" style="--pkc:${esc(color)}">
        <div class="pk-top">
          <div class="pk-card pk-rank">
            <span class="pk-label">내 순위</span>
            <div class="pk-rank-line"><b id="pkRank">${meS.rank ?? '-'}</b><small>위</small><i>/</i><span>전체 <b id="pkTotal">${total}</b>명</span></div>
          </div>
          <div class="pk-card pk-dist${finished ? ' done' : ''}" id="pkDistCard">
            <span class="pk-label" id="pkDistLabel">${labelTxt}</span>
            <div class="pk-dist-line"><b id="pkRemain">${remainTxt}</b><small id="pkRemainUnit">${unitTxt}</small></div>
          </div>
        </div>
        <div class="pk-progress" aria-hidden="true">
          <div class="pk-progress-track"><i id="pkProgressFill" style="width:${pct}%"></i><span class="pk-flag">🏁</span></div>
          <div class="pk-progress-labels"><span>0m</span><span>50m</span><span>100m</span><span>150m</span><span>200m</span></div>
        </div>
        <button class="pk-touch${finished ? ' done' : ''}" id="tapBtn" type="button"${finished ? ' disabled' : ''} aria-label="터치해서 노 젓기">
          <canvas id="pkKayakCanvas" class="pk-canvas"></canvas>
          <span class="pk-fin-badge${finished ? ' show' : ''}" id="pkFinishBadge">${finished ? `🏁 완주!${ft != null ? ' ' + Number(ft).toFixed(2) + '초' : ''}` : ''}</span>
          <span class="pk-touch-glow" aria-hidden="true"></span>
          <span class="pk-touch-hint" id="pkTouchHint">${finished ? '다른 선수들의 경주를 지켜보세요 🎉' : '👆 연타해서 노 저어요!'}</span>
          <span class="pk-touch-sub" id="pkTouchSub">${finished ? '' : '터치 1회 = 1m'}</span>
        </button>
        <div class="pk-live-head"><span>🏁 전체 순위</span><small id="ptLiveMeta">전체 ${total}명</small></div>
        <div class="pt-live pk-live" id="ptLive"><div class="ptl-empty">순위를 불러오는 중…</div></div>
      </div>`;
    }
    if (g.status === 'result') {
      const r = meS.result;
      if (!r) {
        return `<div class="p-stage-view p-center">
          <div class="p-emoji">🚣</div>
          <div class="p-title">레이스 종료!</div>
          <div class="p-sub">다음 게임에서 꼭 참여해 보세요!</div>
        </div>`;
      }
      const medals = { 1: '🥇', 2: '🥈', 3: '🥉' };
      return `<div class="p-stage-view p-center p-result-card">
        <div class="p-emoji">${medals[r.rank] || '🏁'}</div>
        <div class="p-title">카약 레이스 결과!</div>
        <div class="prc-main"><b>${r.rank}위</b> / 전체 ${s.liveTotal ?? 0}명</div>
        <div class="prc-breakdown">
          <span>${r.finished ? `완주 ${Number(r.finishTime || 0).toFixed(2)}초` : `${r.distance}m`}</span>
          <span>보너스 +${r.bonus}점</span>
          <span class="total">+${r.points}점 획득!</span>
        </div>
        <div class="p-tip">최종 순위는 무대 화면에서 확인하세요 🏆</div>
      </div>`;
    }
    return waitingSkeleton(g);
  }

  function bindKayak(g) {
    if (g.status !== 'running') return;
    const meS = g.me || {};
    const goal = Number((g.state || {}).goal) || 200;
    localTaps = Math.max(0, Number(meS.distance) || 0);
    ptFinished = !!meS.finished;
    ptFinishTime = meS.finishTime ?? null;
    ptLiveInit = false;
    ptLiveSig = '';
    ptKayak = {
      phase: 0, target: 0, taps: [], rate: 0, goal,
      color: meS.color || '#38bdf8',
      fx: window.KayakArt ? window.KayakArt.makeFx() : null,
      last: 0, moving: false, finished: ptFinished, finishTime: ptFinishTime, acc: 0,
      localRank: meS.rank ?? null,
    };
    const btn = $('tapBtn');
    if (btn) {
      btn.addEventListener('pointerdown', onKayakTap);
      btn.addEventListener('contextmenu', (e) => e.preventDefault());
    }
    startKayakLoop();
  }

  function startKayakLoop() {
    if (ptKayakRaf) return;
    const step = (nowMs) => {
      const cv = $('pkKayakCanvas');
      if (!cv || !cv.isConnected || !ptKayak) { ptKayakRaf = null; return; }
      try { drawKayakCanvas(cv, nowMs); } catch (err) { /* 캔버스 오류가 게임을 막지 않게 */ }
      ptKayakRaf = requestAnimationFrame(step);
    };
    ptKayakRaf = requestAnimationFrame(step);
  }

  function drawKayakCanvas(cv, nowMs) {
    const A = window.KayakArt;
    if (!A || !ptKayak) return;
    const a = ptKayak;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const cw = cv.clientWidth || 340;
    const ch = cv.clientHeight || 180;
    const pw = Math.round(cw * dpr), ph = Math.round(ch * dpr);
    if (cv.width !== pw || cv.height !== ph) { cv.width = pw; cv.height = ph; }
    const ctx = cv.getContext('2d');
    if (!ctx) return;
    const t = nowMs / 1000;
    const dt = a.last ? Math.min(0.05, Math.max(0, (nowMs - a.last) / 1000)) : 0.016;
    a.last = nowMs;

    // 최근 0.9초 터치 속도
    while (a.taps.length && nowMs - a.taps[0] > 900) a.taps.shift();
    const rawRate = a.taps.length / 0.9;
    a.rate += (rawRate - a.rate) * (1 - Math.exp(-dt * 9));
    if (rawRate === 0 && a.rate < 0.3) a.rate = 0;

    // 터치 1회 = 반 주기(왼쪽/오른쪽 교대 스트로크)
    const prevStroke = Math.floor(a.phase * 2 + 1e-9);
    const wasMoving = a.moving;
    const gap = a.target - a.phase;
    if (gap > 0.0008) a.phase += Math.min(gap, dt * 16 + 0.015);
    a.moving = (a.target - a.phase) > 0.0008;
    const strokeNow = Math.floor(a.phase * 2 + 1e-9);

    const goal = a.goal || 200;
    const dist = Math.min(goal, Math.max(localTaps, 0));
    const finished = a.finished || ptFinished || dist >= goal;
    const boost = !finished && dist >= 180;
    const k0 = 1.5;
    const bx = cw * 0.30, by = ch * 0.45 + Math.sin(t * 2.2) * 1.4;

    if (a.moving && (!wasMoving || strokeNow !== prevStroke)) {
      const side = strokeNow % 2 === 0 ? 'left' : 'right';
      const e = A.bladeEntry(side);
      A.spawnSplash(a.fx, bx + e.x * k0, by + e.y * k0, k0, { boost, color: a.color });
    }
    A.stepFx(a.fx, dt);

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    A.drawWater(ctx, 0, 0, cw, ch, t, { flow: 26 + Math.min(a.rate, 12) * 5, top: '#0a3f66', mid: '#0f5c86', bot: '#0a3a5e' });
    // 위쪽 강둑 띠
    ctx.fillStyle = 'rgba(16, 78, 70, .5)'
    ctx.fillRect(0, 0, cw, 14)
    ctx.fillStyle = 'rgba(170, 240, 200, .18)'
    for (let i = 0; i < 14; i++) {
      const gx = (i * 41 + 17) % cw
      ctx.beginPath(); ctx.ellipse(gx, 4 + (i % 3) * 3, 8, 2.2, 0, 0, Math.PI * 2); ctx.fill()
    }

    // 거리 마커 · 마지막 20m 골드 구간 · 결승선 (내 카약 기준으로 흘러간다)
    const pxPerM = (cw - bx - 22) / goal;
    const markX = (m) => bx + (m - dist) * pxPerM;
    const x180 = markX(180), x200 = markX(200);
    if (x200 > bx - 10) {
      const gx0 = Math.max(0, x180), gx1 = Math.min(cw, x200);
      if (gx1 > gx0) {
        const sh = .5 + .5 * Math.sin(t * 3.4);
        const gr = ctx.createLinearGradient(gx0, 0, gx1, 0);
        gr.addColorStop(0, 'rgba(255,209,102,.04)')
        gr.addColorStop(1, `rgba(255,209,102,${(.16 + sh * .1).toFixed(3)})`)
        ctx.fillStyle = gr; ctx.fillRect(gx0, 14, gx1 - gx0, ch - 14);
      }
    }
    for (const m of [50, 100, 150]) {
      const mx = markX(m);
      if (mx < 6 || mx > cw - 4) continue;
      ctx.save(); ctx.setLineDash([5, 6]); ctx.beginPath(); ctx.moveTo(mx, 14); ctx.lineTo(mx, ch)
      ctx.lineWidth = 1.2; ctx.strokeStyle = 'rgba(220,245,255,.22)'; ctx.stroke(); ctx.restore()
      ctx.font = '900 11px "Malgun Gothic","Apple SD Gothic Neo",sans-serif'
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillStyle = 'rgba(205,240,255,.85)'
      ctx.fillText(m + 'm', mx, 23)
      ctx.fillStyle = 'rgba(4,20,32,.5)'; ctx.beginPath(); ctx.arc(mx, ch - 10, 4.5, 0, Math.PI * 2); ctx.fill()
      ctx.fillStyle = (m / 50) % 2 ? '#f8fbff' : '#ff6b6b'; ctx.beginPath(); ctx.arc(mx, ch - 11, 3.2, 0, Math.PI * 2); ctx.fill()
    }
    const fx2 = markX(200);
    if (fx2 > -20 && fx2 < cw + 20) {
      const cell = 7, n = Math.ceil((ch - 14) / cell);
      for (let i = 0; i < n; i++) for (let j = 0; j < 2; j++) {
        ctx.fillStyle = (i + j) % 2 ? '#f8fbff' : '#0b152e';
        ctx.fillRect(fx2 - cell + j * cell, 14 + i * cell, cell, Math.min(cell, ch - (14 + i * cell)));
      }
      ctx.font = '900 12px "Malgun Gothic","Apple SD Gothic Neo",sans-serif'
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle'
      const pw2 = ctx.measureText('🏁 200m').width + 12
      ctx.fillStyle = 'rgba(8, 22, 36, .72)'
      ctx.beginPath(); ctx.roundRect(fx2 - pw2 / 2, 17, pw2, 17, 8); ctx.fill()
      ctx.fillStyle = '#ffe066'; ctx.fillText('🏁 200m', fx2, 26)
    }

    // 잔물결 → 내 카약 → 물보라
    A.drawRipples(ctx, a.fx);
    if (a.rate > 0.5 && !finished) {
      a.acc = (a.acc || 0) + dt * (0.9 + Math.min(a.rate, 12) * 0.3);
      while (a.acc >= 1) { a.acc -= 1; A.spawnWake(a.fx, bx - 44 * k0, by + 2, k0, a.rate); }
    }
    A.drawBoat(ctx, {
      x: bx, y: by, k: k0, color: a.color, c: a.phase,
      active: a.moving && !finished, finished, boost,
      wake: finished ? 0 : Math.min(1, a.rate / 9), t,
    });
    A.drawSplashes(ctx, a.fx);

    if (finished) {
      const pz = (nowMs % 1400) / 1400;
      ctx.save(); ctx.globalAlpha = 0.75 * (1 - pz);
      for (let i = 0; i < 8; i++) {
        const ang = i * Math.PI / 4 + pz * 2;
        ctx.fillStyle = i % 2 ? '#ffe066' : '#ffffff';
        ctx.beginPath(); ctx.arc(bx + Math.cos(ang) * (50 + pz * 70), by + Math.sin(ang) * (30 + pz * 36), 2.6 * (1 - pz), 0, Math.PI * 2); ctx.fill();
      }
      ctx.restore();
    }
  }

  function renderKayakTop(g) {
    if (!g) g = state && state.game;
    if (!g || g.id !== 'tap_rush') return;
    const s = g.state || {}, meS = g.me || {};
    const goal = Number(s.goal) || 200;
    const serverDist = Number(meS.distance) || 0;
    const dist = Math.min(goal, Math.max(localTaps, serverDist));
    const finished = !!meS.finished || ptFinished || dist >= goal;
    const ft = meS.finishTime ?? ptFinishTime;
    const total = s.liveTotal ?? ((state && state.totalPlayers) || 0);
    setText('pkRank', meS.rank ?? (ptKayak && ptKayak.localRank) ?? '-');
    setText('pkTotal', total);
    setText('ptLiveMeta', `전체 ${total}명`);
    const card = $('pkDistCard'), lb = $('pkDistLabel'), rv = $('pkRemain'), un = $('pkRemainUnit');
    if (card) card.classList.toggle('done', finished);
    if (lb) lb.textContent = finished ? '완주!' : '남은 거리';
    if (rv) rv.textContent = finished ? (ft != null ? Number(ft).toFixed(2) : '--') : String(Math.max(0, goal - dist));
    if (un) un.textContent = finished ? '초' : 'm';
    const fill = $('pkProgressFill');
    if (fill) fill.style.width = Math.min(100, Math.round(dist / goal * 100)) + '%';
    const btn = $('tapBtn');
    if (btn) {
      btn.classList.toggle('done', finished);
      btn.disabled = finished;
    }
    const badge = $('pkFinishBadge');
    if (badge) {
      badge.classList.toggle('show', finished);
      badge.textContent = finished ? `🏁 완주!${ft != null ? ' ' + Number(ft).toFixed(2) + '초' : ''}` : '';
    }
    setText('pkTouchHint', finished ? '다른 선수들의 경주를 지켜보세요 🎉' : '👆 연타해서 노 저어요!');
    setText('pkTouchSub', finished ? '' : '터치 1회 = 1m');
  }

  function markKayakFinished(ft) {
    ptFinished = true;
    if (ft != null) ptFinishTime = Number(ft);
    const goal = Number((state && state.game && state.game.state && state.game.state.goal)) || 200;
    localTaps = goal;
    if (ptKayak) {
      ptKayak.finished = true;
      if (ptFinishTime != null) ptKayak.finishTime = ptFinishTime;
    }
    const btn = $('tapBtn');
    if (btn && btn.classList.contains('pk-touch')) btn.disabled = true;
  }

  function renderKayakLive(g) {
    const liveEl = $('ptLive');
    if (!liveEl) return;
    const s = (g && g.state) || {};
    const list = s.live || [];
    const goal = Number(s.goal) || 200;
    const myNick = (state && state.you && state.you.nickname) || '';
    const sig = myNick + '|' + list.map((x) => `${x.rank}:${x.nickname}:${x.distance}:${x.finished ? x.finishTime : ''}:${x.color}`).join('|');
    if (sig === ptLiveSig) return;
    const keep = liveEl.scrollTop;
    ptLiveSig = sig;
    if (!list.length) {
      liveEl.innerHTML = '<div class="ptl-empty">참가자를 기다리는 중…</div>';
      return;
    }
    liveEl.innerHTML = list.map((x) => {
      const rank = Number(x.rank) || 0;
      const dist = Number(x.distance) || 0;
      const mine = x.nickname === myNick;
      const pct = Math.min(100, Math.round(dist / goal * 100));
      const val = x.finished ? `완주 ${Number(x.finishTime || 0).toFixed(2)}s` : `${Math.max(0, x.remaining ?? (goal - dist))}m`;
      const medal = rank === 1 ? ' r1' : rank === 2 ? ' r2' : rank === 3 ? ' r3' : '';
      return `<div class="ptl-row${mine ? ' me' : ''}${x.finished ? ' fin' : ''}">
        <span class="ptl-rank${medal}">${rank}</span>
        <span class="ptl-nick"><i class="ptl-color" style="background:${esc(x.color || '#38bdf8')}"></i><span class="ptl-name">${esc(x.nickname)}</span>${mine ? '<em class="ptl-me">나</em>' : ''}</span>
        <span class="ptl-val">${esc(val)}</span>
        <span class="ptl-bar"><i style="width:${pct}%;background:${esc(x.color || '#38bdf8')}"></i></span>
      </div>`;
    }).join('');
    if (!ptLiveInit) {
      ptLiveInit = true;
      const row = liveEl.querySelector('.ptl-row.me');
      if (row) liveEl.scrollTop = Math.max(0, row.offsetTop - (liveEl.clientHeight - row.offsetHeight) / 2);
    } else {
      liveEl.scrollTop = keep;
    }
  }

  function onKayakTap(e) {
    e.preventDefault();
    const g = state && state.game;
    if (!g || g.id !== 'tap_rush' || g.status !== 'running') return;
    const meS = g.me || {};
    const goal = Number((g.state || {}).goal) || 200;
    if (ptFinished || meS.finished || localTaps >= goal) return;
    localTaps = Math.min(goal, localTaps + 1);
    const nowMs = performance.now();
    if (ptKayak) {
      ptKayak.taps.push(nowMs);
      ptKayak.target += 0.5;
      ptKayak.color = meS.color || ptKayak.color;
    }
    renderKayakTop(g);
    const btn = $('tapBtn');
    if (btn) {
      btn.classList.add('pressed');
      clearTimeout(btn._pk);
      btn._pk = setTimeout(() => btn.classList.remove('pressed'), 55);
    }
    if (navigator.vibrate) { try { navigator.vibrate(5); } catch (err) { /* ignore */ } }
    spawnKayakFx(e);
    socket.emit('player:input', { type: 'tap' }, (res) => {
      if (!state || !state.game || state.game.id !== 'tap_rush' || !res) return;
      if (res.ok) {
        localTaps = Math.max(localTaps, Number(res.distance) || 0);
        if (res.finished || res.error === 'finished') markKayakFinished(res.finishTime);
        renderKayakTop(state.game);
      } else if (res.error === 'too_fast') {
        if (res.distance != null) localTaps = Math.min(localTaps, Number(res.distance));
        renderKayakTop(state.game);
      } else if (res.error === 'finished') {
        markKayakFinished(res.finishTime);
        renderKayakTop(state.game);
      }
    });
  }

  function spawnKayakFx(e) {
    const stage = $('playStage');
    if (!stage) return;
    const rect = stage.getBoundingClientRect();
    const x = (e.clientX || rect.left + rect.width / 2) - rect.left;
    const y = (e.clientY || rect.top + rect.height * 0.55) - rect.top;
    const el = document.createElement('span');
    el.className = 'tap-ripple pk-ripple';
    el.style.left = x + 'px';
    el.style.top = y + 'px';
    stage.appendChild(el);
    const kill = () => el.remove();
    el.addEventListener('animationend', kill, { once: true });
    setTimeout(kill, 480);
    const pop = document.createElement('div');
    pop.className = 'tap-plus pk-plus';
    pop.textContent = '+1m';
    pop.style.left = x + 'px';
    pop.style.top = y + 'px';
    stage.appendChild(pop);
    setTimeout(() => pop.remove(), 480);
  }
  /* ---- OX Quiz ---- */
  function oxView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    if (g.status === 'question') {
      if (meS.answered) {
        const ans = !!meS.myAnswer;
        return `<div class="p-stage-view p-ox">
          <div class="po-top"><span class="po-round">Q <b>${s.round}</b>/${s.totalRounds}</span><span class="po-timer" id="poTimer"></span></div>
          <div class="po-timerbar"><div id="poTimerFill"></div></div>
          <div class="po-question">${esc(s.question)}</div>
          <div class="po-answered">
            <div class="poa-mark ${ans ? 'o' : 'x'}">${ans ? 'O' : 'X'}</div>
            <div class="poa-text">${ans ? '⭕ O (맞다)' : '❌ X (아니다)'} 선택 완료!</div>
            <div class="poa-sub">⏳ 다른 친구들을 기다리는 중...</div>
          </div>
        </div>`;
      }
      return `<div class="p-stage-view p-ox">
        <div class="po-top"><span class="po-round">Q <b>${s.round}</b>/${s.totalRounds}</span><span class="po-timer" id="poTimer"></span></div>
        <div class="po-timerbar"><div id="poTimerFill"></div></div>
        <div class="po-question">${esc(s.question)}</div>
        <div class="po-buttons">
          <button class="ox-btn ox-o" data-ans="true" type="button"><span>O</span><small>맞다</small></button>
          <button class="ox-btn ox-x" data-ans="false" type="button"><span>X</span><small>아니다</small></button>
        </div>
        <div class="po-hint">⏱ 빠를수록 스피드 보너스 최대 +${s.speedBonusMax}점!</div>
      </div>`;
    }
    if (g.status === 'reveal') {
      const correct = !!s.answer;
      const ok = !!meS.correct;
      const noAns = meS.answered !== true || meS.myAnswer == null;
      let title, pointsLine;
      if (ok) { title = '정답! 🎉'; pointsLine = `+${meS.gained}점 <small>(기본 ${s.basePoints} + 스피드 ${meS.bonus})</small>`; }
      else if (noAns) { title = '시간 초과! ⏰'; pointsLine = '이번 문제는 답하지 못했어요'; }
      else { title = '땡! 😅'; pointsLine = '다음 문제에서 만회해 보자!'; }
      const counts = s.counts || { O: 0, X: 0 };
      return `<div class="p-stage-view p-ox-reveal ${ok ? 'ok' : 'no'}">
        <div class="por-title">${title}</div>
        <div class="por-answer">정답은 <b class="${correct ? 'o' : 'x'}">${correct ? '⭕ O (맞다)' : '❌ X (아니다)'}</b></div>
        <div class="por-points">${pointsLine}</div>
        <div class="por-explain">${esc(s.explain || '')}</div>
        <div class="por-stats">⭕ O ${counts.O}명 · ❌ X ${counts.X}명 · ✅ 정답 ${s.correctCount}명</div>
      </div>`;
    }
    if (g.status === 'result') {
      return doneCard('⭕❌', 'OX 퀴즈 끝!', '최종 등수는 무대 화면에서 확인하세요 🏆');
    }
    return waitingSkeleton(g);
  }

  function bindOx() {
    document.querySelectorAll('.ox-btn').forEach((btn) => {
      btn.onclick = () => {
        if (!state || !state.game || state.game.status !== 'question') return;
        const val = btn.dataset.ans === 'true';
        document.querySelectorAll('.ox-btn').forEach((b) => { b.disabled = true; });
        btn.classList.add('chosen');
        if (navigator.vibrate) { try { navigator.vibrate(15); } catch (err) { /* ignore */ } }
        socket.emit('player:input', { type: 'answer', value: val }, (res) => {
          if (res && res.ok === false && res.message) toast(res.message);
        });
      };
    });
  }

  /* ---- Chosung Quiz ---- */
  function choView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    if (g.status === 'question') {
      if (meS.solved) {
        return `<div class="p-stage-view p-cho">
          <div class="pc-top"><span class="pc-round">Q <b>${s.round}</b>/${s.totalRounds}</span><span class="pc-timer" id="pcTimer"></span></div>
          <div class="pc-timerbar"><div id="pcTimerFill"></div></div>
          <div class="pc-chosung">${esc(s.chosung)}</div>
          <div class="pc-hint">${esc(s.hint)}</div>
          <div class="pc-solved">
            <div class="pcs-emoji">🎉</div>
            <div class="pcs-title">정답!</div>
            <div class="pcs-line"><b>${meS.myRank}등</b> · +${meS.points}점 획득!</div>
            <div class="pcs-sub">정답: ${esc(meS.myAnswer || '')}</div>
          </div>
        </div>`;
      }
      return `<div class="p-stage-view p-cho">
        <div class="pc-top"><span class="pc-round">Q <b>${s.round}</b>/${s.totalRounds}</span><span class="pc-timer" id="pcTimer"></span></div>
        <div class="pc-timerbar"><div id="pcTimerFill"></div></div>
        <div class="pc-chosung">${esc(s.chosung)}</div>
        <div class="pc-hint">${esc(s.hint)}</div>
        <div class="pc-status" id="pcStatus">✅ 정답자 ${s.solvedCount ?? 0}명</div>
        <div class="pc-solvers" id="pcTopSolvers"></div>
        <form class="pc-form" id="pcForm" autocomplete="off">
          <input id="pcInput" class="pc-input" type="text" maxlength="20" placeholder="정답 입력!" enterkeyhint="send" autocomplete="off" autocapitalize="off" spellcheck="false">
          <button class="pc-submit" id="pcSubmit" type="submit">제출</button>
        </form>
        <div class="pc-feedback" id="pcFeedback"></div>
      </div>`;
    }
    if (g.status === 'reveal') {
      const solvers = (s.solvers || []).map((x) =>
        `<span class="pcs-chip">${x.rank}등 ${esc(x.nickname)}<b>+${x.points}</b></span>`).join('');
      const ok = meS.solved === true;
      return `<div class="p-stage-view p-cho-reveal ${ok ? 'ok' : 'no'}">
        <div class="pcr-title">${ok ? `정답! ${meS.myRank}등 🎉` : '아쉽지만...'}</div>
        <div class="pcr-answer">${esc(s.answer || '')}</div>
        <div class="pcr-points">${ok ? `+${meS.points}점 획득!` : '다음 문제는 꼭 맞혀 보자! 💪'}</div>
        <div class="pcr-solvers">${solvers || '<span class="pcr-none">이번엔 정답자가 없었어요</span>'}</div>
      </div>`;
    }
    if (g.status === 'result') {
      return doneCard('🔤', '초성 퀴즈 끝!', '최종 등수는 무대 화면에서 확인하세요 🏆');
    }
    return waitingSkeleton(g);
  }

  function bindCho() {
    const form = $('pcForm');
    if (!form) return;
    form.addEventListener('submit', (e) => {
      e.preventDefault();
      submitGuess();
    });
    const input = $('pcInput');
    if (input) setTimeout(() => input.focus({ preventScroll: true }), 120);
  }

  function submitGuess() {
    const input = $('pcInput');
    if (!input) return;
    const text = input.value.trim();
    if (!text) { input.focus(); return; }
    const btn = $('pcSubmit');
    if (btn) btn.disabled = true;
    socket.emit('player:input', { type: 'guess', text }, (res) => {
      if (btn) btn.disabled = false;
      if (!res) { toast('전송 실패! 다시 시도해 주세요'); return; }
      if (res.ok && res.correct) {
        input.value = '';
        input.blur();
        showGain(res.points);
        if (navigator.vibrate) { try { navigator.vibrate([20, 30, 40]); } catch (err) { /* ignore */ } }
      } else if (res.ok && res.correct === false) {
        const fb = $('pcFeedback');
        if (fb) {
          fb.textContent = res.message || '땡! 다시 도전!';
          fb.classList.remove('shake'); void fb.offsetWidth; fb.classList.add('shake');
        }
        input.select();
        if (navigator.vibrate) { try { navigator.vibrate(40); } catch (err) { /* ignore */ } }
      } else if (res.ok && res.already) {
        toast(res.message || '이미 정답!');
      } else {
        toast(res.message || '잠시 후 다시 시도해 주세요');
      }
    });
  }

  /* ---- Lucky Draw ---- */
  function luckyView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    if (g.status === 'rolling') {
      return `<div class="p-stage-view p-center p-lucky">
        <div class="draw-ticket"><small>행운의 티켓</small><b>추첨 중</b></div>
        <div class="p-title">당첨자를 뽑고 있어요</div>
        <div class="p-sub">두근두근! 행운의 주인공은?!</div>
        <div class="p-waiting-pill">🍀 ${s.winnersCount}명 추첨 · 당첨 시 +${s.bonus}점</div>
      </div>`;
    }
    if (g.status === 'done' || g.status === 'result') {
      const winners = s.winners || [];
      if (meS.won) {
        return `<div class="p-stage-view p-center p-lucky-won">
          <div class="plw-crown">👑</div>
          <div class="plw-title">당첨! 🎉</div>
          <div class="plw-points">+${meS.myBonus}점</div>
          <div class="p-sub">축하합니다! 무대 화면에 이름이 떴어요!</div>
        </div>`;
      }
      const names = winners.map((w) => `<span class="plw-chip">👑 ${esc(w.nickname)}</span>`).join('');
      return `<div class="p-stage-view p-center p-lucky">
        <div class="pl-dice dim">🎲</div>
        <div class="p-title">아쉽지만 다음 기회에! 🍀</div>
        <div class="p-sub">당첨자: ${winners.length ? names : '없음'}</div>
      </div>`;
    }
    return waitingSkeleton(g);
  }

  /* ---- 🎈 풍선 터뜨리기 ---- */
  function balloonView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    if (g.status === 'countdown') {
      return `<div class="p-stage-view p-center">
        <div class="p-big-num" id="pbCountNum">3</div>
        <div class="p-title">곧 시작! 🎈</div>
        <div class="p-sub">다 같이 펌프질!<br>압력 100%가 되면 <b>팡!</b> 💥</div>
      </div>`;
    }
    if (g.status === 'running') {
      return `<div class="p-stage-view p-balloon">
        <div class="pb-head">
          <span class="pb-title">🎈 풍선 터뜨리기</span>
          <span class="pb-pct"><b id="pbPct">0</b>%</span>
        </div>
        <div class="pb-gauge"><div class="pb-gauge-fill" id="pbGaugeFill"></div></div>
        <div class="pb-info">
          <span>내 펌프 <b id="pbMyPumps">0</b>회</span>
          <span class="pb-total">전체 <b id="pbTotal">0</b>/<span id="pbTarget">30</span></span>
        </div>
        <div id="pbTeamLine" class="pb-team-line"></div>
        <button class="pb-pump-btn" id="pbPumpBtn" type="button">
          <span class="pb-pump-emoji">💨</span>
          <span class="pb-pump-label">펌프!</span>
        </button>
      </div>`;
    }
    if (g.status === 'popped') {
      const r = meS.result;
      const popper = meS.popper;
      const popperLine = popper
        ? `<div class="pb-popper-me">🎯 내가 터뜨렸다! +${s.popBonus ?? 0}점</div>`
        : (s.popper ? `<div class="p-sub">터뜨린 주인공: <b>${esc(s.popper.nickname)}</b> 👑</div>` : '');
      const card = r
        ? `<div class="prc-main"><b>${r.pumps}</b>회 펌프 · <b>${r.rank}위</b></div>
          <div class="prc-breakdown">
            <span>펌프 ${r.pumps}점</span>
            ${r.bonus ? `<span>기여 보너스 +${r.bonus}점</span>` : ''}
            ${r.popBonus ? `<span>터뜨린 보너스 +${r.popBonus}점</span>` : ''}
            <span class="total">합계 +${r.points}점</span>
          </div>`
        : '<div class="p-sub">이번 라운드엔 펌프를 못 했어요!</div>';
      return `<div class="p-stage-view p-center p-balloon-pop">
        <div class="pb-pop-emoji">💥</div>
        <div class="pb-pop-title">팡! 🎈</div>
        ${popperLine}
        ${card}
        <div class="p-tip">MC가 다음 풍선을 준비 중이에요...</div>
      </div>`;
    }
    if (g.status === 'result') {
      return doneCard('🎈', '풍선 터뜨리기 끝!', '최종 등수는 무대 화면에서 확인하세요 🏆');
    }
    return waitingSkeleton(g);
  }

  function bindBalloon(g) {
    if (g.status !== 'running') return;
    localPumps = (g.me && g.me.pumps) || 0;
    const btn = $('pbPumpBtn');
    if (btn) btn.addEventListener('pointerdown', onPumpPress);
  }

  function onPumpPress(e) {
    e.preventDefault();
    if (!state || !state.game || state.game.status !== 'running') return;
    localPumps += 1;
    const c = $('pbMyPumps');
    if (c) c.textContent = localPumps;
    const btn = $('pbPumpBtn');
    if (btn) {
      btn.classList.add('pressed');
      clearTimeout(btn._pp);
      btn._pp = setTimeout(() => btn.classList.remove('pressed'), 55);
    }
    if (navigator.vibrate) { try { navigator.vibrate(8); } catch (err) { /* ignore */ } }
    spawnPlusOne(e);
    socket.emit('player:input', { type: 'pump' });
  }

  /* ---- ⏱️ 눈감고 10초 ---- */
  function blindView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    if (g.status === 'countdown') {
      return `<div class="p-stage-view p-center">
        <div class="p-big-num" id="ptbCountNum">3</div>
        <div class="p-title">곧 시작! ⏱️</div>
        <div class="p-sub">타이머가 3초만 보이고 사라져요!<br>정확히 <b>10.00초</b>라고 느껴질 때 한 번 탭!</div>
      </div>`;
    }
    if (g.status === 'running') {
      if (meS.submitted) {
        const names = (s.submittedNames || []).map((n) => `<span class="bt-wait-chip">✅ ${esc(n)}</span>`).join('');
        return `<div class="p-stage-view p-center p-blind-submitted">
          <div class="p-emoji">🤫</div>
          <div class="p-title">제출 완료!</div>
          <div class="p-sub">기록은 결과 발표 때 공개돼요!<br>🙋 제출 <b>${s.submittedCount ?? 0}</b>명</div>
          <div class="bt-wait-names">${names}</div>
        </div>`;
      }
      return `<div class="p-stage-view p-blind">
        <div class="pbt-head">
          <span class="pbt-title">⏱️ 눈감고 10초</span>
          <span class="pbt-count">제출 <b id="pbtCount">${s.submittedCount ?? 0}</b>/<span id="pbtOnline">${s.onlineCount ?? 0}</span></span>
        </div>
        <div class="pbt-clock" id="pbtClock">0.00</div>
        <div class="pbt-note" id="pbtNote">타이머가 3초 뒤 사라져요! 👀</div>
        <button class="pbt-btn" id="pbtBtn" type="button">
          <span class="pbt-btn-emoji">✋</span>
          <span class="pbt-btn-label">지금!</span>
        </button>
        <div class="pbt-hint">딱 한 번만 누를 수 있어요!</div>
      </div>`;
    }
    if (g.status === 'result') {
      const r = meS.result;
      if (!r) {
        return `<div class="p-stage-view p-center p-result-card">
          <div class="p-emoji">⏰</div>
          <div class="p-title">기록이 없어요!</div>
          <div class="p-sub">시간 안에 못 눌렀어요<br>다음엔 정확히 10초에 도전!</div>
        </div>`;
      }
      const medals = { 1: '🥇', 2: '🥈', 3: '🥉' };
      return `<div class="p-stage-view p-center p-result-card">
        <div class="p-emoji">${medals[r.rank] || '🏁'}</div>
        <div class="p-title">내 기록 ${(r.elapsedMs / 1000).toFixed(2)}초</div>
        <div class="prc-main">오차 <b>${(r.errorMs / 1000).toFixed(2)}초</b> · <b>${r.rank}등</b></div>
        <div class="prc-breakdown"><span class="total">+${r.points}점 획득!</span></div>
        <div class="p-tip">정답은 10.00초 · 최종 등수는 무대 화면에서 확인하세요 🏆</div>
      </div>`;
    }
    return waitingSkeleton(g);
  }

  function bindBlind(g) {
    const btn = $('pbtBtn');
    if (!btn || g.status !== 'running') return;
    btn.addEventListener('click', () => {
      if (!state || !state.game || state.game.status !== 'running') return;
      if (btn.dataset.sent) return;
      btn.dataset.sent = '1';
      btn.disabled = true;
      btn.classList.add('sent');
      if (navigator.vibrate) { try { navigator.vibrate(25); } catch (err) { /* ignore */ } }
      socket.emit('player:input', { type: 'stop' }, (res) => {
        if (res && res.ok) {
          const label = btn.querySelector('.pbt-btn-label');
          if (label) label.textContent = '제출 완료!';
        } else if (res && res.message) {
          toast(res.message);
          btn.disabled = false; btn.dataset.sent = '';
        } else {
          toast('전송 실패! 다시 시도해 주세요');
          btn.disabled = false; btn.dataset.sent = '';
        }
      });
    });
  }

  /* ---- 🎨 색깔 눈치 게임 ---- */
  function colorCardHtml(s) {
    const colors = s.colors || [];
    const ink = colors.find((c) => c.key === s.color) || { name: '', hex: '#ffffff' };
    return `<div class="pcr-card" style="--ink:${esc(ink.hex)}"><div class="pcr-word" style="color:${esc(ink.hex)}">${esc(colors.find(c => c.key === s.word)?.name || ink.name)}</div></div>`;
  }

  function colorButtonsHtml(colors, opts) {
    return (colors || []).map((c) => {
      const chosen = opts.chosen === c.key;
      return `<button type="button" class="cr-btn ${chosen ? 'chosen' : ''}" data-color="${esc(c.key)}"
        style="--c:${esc(c.hex)};--ct:${esc(c.text)}" ${opts.disabled ? 'disabled' : ''}>
        <span class="cr-btn-icon">${esc(c.icon)}</span>
        <span class="cr-btn-name">${esc(c.name)}</span>
      </button>`;
    }).join('');
  }

  function colorView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    const colors = s.colors || [];
    const head = `<div class="pcr-head"><span class="pcr-title">🎨 색깔 눈치 게임</span><span class="pcr-round">R <b>${s.round ?? 1}</b>/${s.totalRounds ?? 5}</span></div>`;
    if (g.status === 'waiting') {
      const locked = !!meS.early;
      return `<div class="p-stage-view p-color">
        ${head}
        <div class="pcr-wait">
          <div class="pcr-dots">${colors.map((c) => `<i style="background:${esc(c.hex)}"></i>`).join('')}</div>
          <div class="pcr-wait-text">${locked ? '헛손질! 😵' : '준비... 👀'}</div>
          <div class="pcr-wait-sub">${locked ? '이번 라운드는 잠겼어요!<br>다음 라운드에 다시 도전!' : '글자의 뜻과 상관없이 잉크 색을 누르세요!<br>미리 누르면 헛손질 😵 이번 라운드 잠김!'}</div>
        </div>
        <div class="pcr-btns ${locked ? 'locked' : ''}">${colorButtonsHtml(colors, { disabled: locked, chosen: null })}</div>
      </div>`;
    }
    if (g.status === 'signal') {
      if (meS.early) {
        return `<div class="p-stage-view p-color">
          ${head}
          ${colorCardHtml(s)}
          <div class="pcr-locked">😵 헛손질! 이번 라운드는 잠겼어요<br><small>다음 색을 기다려요...</small></div>
          <div class="pcr-btns locked">${colorButtonsHtml(colors, { disabled: true, chosen: null })}</div>
        </div>`;
      }
      if (meS.answered) {
        const chosenName = (colors.find((c) => c.key === meS.chosen) || {}).name || '';
        return `<div class="p-stage-view p-color">
          ${head}
          ${colorCardHtml(s)}
          <div class="pcr-done">✅ 선택 완료! <b>${esc(chosenName)}</b><br><small>결과는 곧 공개돼요...</small></div>
          <div class="pcr-btns locked">${colorButtonsHtml(colors, { disabled: true, chosen: meS.chosen })}</div>
        </div>`;
      }
      return `<div class="p-stage-view p-color">
        ${head}
        ${colorCardHtml(s)}
        <div class="pcr-hint">👉 글자 <b>색</b>과 같은 색 버튼을 누르세요! <small>(뜻 X)</small></div>
        <div class="pcr-btns">${colorButtonsHtml(colors, { disabled: false, chosen: null })}</div>
      </div>`;
    }
    if (g.status === 'reveal') {
      const ans = colors.find((c) => c.key === s.color) || {};
      let verdict;
      if (meS.early) verdict = { cls: 'no', title: '헛손질! 😵', line: '이번 라운드는 잠겼어요' };
      else if (meS.correct) verdict = { cls: 'ok', title: `정답! ${meS.rank}등 ⚡`, line: `${meS.ms}ms · +${meS.points}점` };
      else if (meS.answered) verdict = { cls: 'no', title: '땡! 😅', line: `내 선택: ${esc((colors.find((c) => c.key === meS.chosen) || {}).name || '?')}` };
      else verdict = { cls: 'no', title: '시간 초과! ⏰', line: '아직 안 눌렀어요' };
      const fastest = s.fastest ? `<div class="pcr-fastest">⚡ 최속 ${esc(s.fastest.nickname)} · ${s.fastest.ms}ms</div>` : '';
      return `<div class="p-stage-view p-color pcr-reveal ${verdict.cls}">
        <div class="pcr-reveal-title">${verdict.title}</div>
        <div class="pcr-reveal-card">${colorCardHtml(s)}
          <div class="pcr-answer-line">정답은 <span class="pcr-swatch" style="background:${esc(ans.hex || '#fff')}"></span><b>${esc(ans.name || '')}</b></div>
        </div>
        <div class="pcr-reveal-line">${verdict.line}</div>
        ${fastest}
        <div class="pcr-reveal-stats">✅ 정답 ${s.correctCount ?? 0}명 · ❌ 오답 ${s.wrongCount ?? 0}명 · 😵 헛손질 ${s.earlyCount ?? 0}명</div>
      </div>`;
    }
    if (g.status === 'result') {
      const gp = meS.gamePoints ?? 0;
      const best = meS.bestMs != null ? `${meS.bestMs}ms` : '—';
      return `<div class="p-stage-view p-center p-result-card">
        <div class="p-emoji">🎨</div>
        <div class="p-title">색깔 눈치 게임 끝!</div>
        <div class="prc-main">이 게임에서 <b>+${gp}</b>점</div>
        <div class="prc-breakdown"><span>최고 반응 ${best}</span></div>
        <div class="p-tip">최종 등수는 무대 화면에서 확인하세요 🏆</div>
      </div>`;
    }
    return waitingSkeleton(g);
  }

  function bindColor(g) {
    const stage = $('playStage');
    if (!stage) return;
    stage.querySelectorAll('.cr-btn:not([disabled])').forEach((btn) => {
      btn.addEventListener('pointerdown', (e) => {
        e.preventDefault();
        if (!state || !state.game || !['waiting', 'signal'].includes(state.game.status)) return;
        if (btn.dataset.busy) return;
        btn.dataset.busy = '1';
        stage.querySelectorAll('.cr-btn').forEach((b) => { b.disabled = true; });
        btn.classList.add('chosen');
        if (navigator.vibrate) { try { navigator.vibrate(10); } catch (err) { /* ignore */ } }
        socket.emit('player:input', { type: 'tap', color: btn.dataset.color }, (res) => {
          if (!res) { toast('전송 실패! 다시 시도해 주세요'); return; }
          if (res.ok && res.early) {
            toast(res.message || '헛손질! 이번 라운드는 잠겼어요 😵');
            if (navigator.vibrate) { try { navigator.vibrate([30, 40, 30]); } catch (err) { /* ignore */ } }
          } else if (res.ok === false && res.message) {
            toast(res.message);
          }
        });
      });
    });
  }

  /* ---- 🏃 경품 달리기 추첨 ---- */
  function luckyRunMedal(rank) {
    return ({ 1: '🥇', 2: '🥈', 3: '🥉' })[rank] || `${rank}위`;
  }

  function luckyRunView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    if (g.status === 'running') {
      let mine;
      if (meS.inRace) {
        const pct = Math.max(0, Math.min(100, Number(meS.progressPct) || 0));
        const team = meS.team && meS.team.name
          ? `<i class="plr-team" style="background:${esc(meS.team.color)};color:${esc(meS.team.textColor)}">${esc(meS.team.name)}</i>` : '';
        mine = `<div class="plr-me" style="--mc:${esc(meS.color || '#7c5cff')}">
          <div class="plr-me-head">
            <span class="plr-lane">${meS.lane}번 트랙 ${team}</span>
            <span class="plr-name">${esc((me && me.nickname) || '')}</span>
          </div>
          <div class="plr-track"><div class="plr-runner" id="plrRunner" style="left:${(4 + pct * 0.9).toFixed(1)}%"><span>🏃</span></div></div>
          <div class="plr-stats">현재 <b id="plrRank">${meS.rankNow ?? '-'}</b>위 · <b id="plrPct">${pct}</b>% 달리는 중</div>
        </div>`;
      } else {
        mine = '<div class="plr-me"><div class="p-sub">이번 경주에는 참여하지 않았어요.<br>다음 경주에서 꼭 도전해 보세요!</div></div>';
      }
      return `<div class="p-stage-view p-luckyrun">
        <div class="plr-head"><span class="plr-title">🏃 경품 달리기 추첨</span><span class="plr-badge">${s.totalRunners ?? 0}명 질주 중</span></div>
        ${mine}
        <div class="plr-live" id="plrLive"></div>
        <button class="plr-cheer" id="plrCheer" type="button"><span class="plr-cheer-emoji">📣</span> 응원하기! <small id="plrCheers">${meS.cheers ?? 0}</small></button>
        <div class="plr-hint">응원은 재미 연출! 순위는 서버가 공정하게 정해요 😄</div>
      </div>`;
    }
    if (g.status === 'done' || g.status === 'result') {
      if (meS.won) {
        const rk = meS.rank || 1;
        return `<div class="p-stage-view p-center p-luckyrun-won">
          <div class="plrw-crown">🎉</div>
          <div class="plrw-title">당첨! 🎉</div>
          <div class="plrw-rank">${luckyRunMedal(rk)} ${rk}등 골인!</div>
          <div class="plrw-points">+${meS.mePoints ?? 0}점</div>
          <div class="p-sub">축하합니다! 무대 포디움에서 이름을 확인하세요!</div>
        </div>`;
      }
      const winners = s.winners || [];
      const chips = winners.map((w) => `<span class="plw-chip">${luckyRunMedal(w.rank)} ${esc(w.nickname)}</span>`).join('');
      if (meS.inRace) {
        const txt = meS.rank ? `${luckyRunMedal(meS.rank)} ${meS.rank}위로 골인!` : '아쉽지만 다음 경품에 도전!';
        const sub = meS.rank && meS.rank <= 3 ? '아깝게 아깝게! 다음 경주에서 꼭 당첨되길!' : '다음 경주에서 꼭 당첨되길 바랄게요!';
        return `<div class="p-stage-view p-center p-luckyrun">
          <div class="pl-dice dim">🏃</div>
          <div class="p-title">${txt} 💪</div>
          <div class="p-sub">${sub}<br>당첨자: ${chips || '없음'}</div>
        </div>`;
      }
      return `<div class="p-stage-view p-center p-luckyrun">
        <div class="pl-dice dim">🏃</div>
        <div class="p-title">경주 끝! 🏁</div>
        <div class="p-sub">당첨자: ${chips || '없음'}</div>
      </div>`;
    }
    const rp = s.rankPoints || [100, 70, 50];
    return `<div class="p-stage-view p-center p-luckyrun-idle">
      <div class="plr-idle-emoji">🏃</div>
      <div class="p-title">경품 달리기 추첨</div>
      <div class="p-sub">1등 +${rp[0]} · 2등 +${rp[1]} · 3등 +${rp[2]}점<br>곧 출발! MC가 <b>🏁 출발!</b>을 누르면 달려요!</div>
    </div>`;
  }

  function bindLuckyRun(g) {
    const btn = $('plrCheer');
    if (!btn || g.status !== 'running') return;
    btn.addEventListener('pointerdown', (e) => {
      e.preventDefault();
      if (!state || !state.game || state.game.status !== 'running') return;
      if (btn.dataset.busy) return;
      btn.dataset.busy = '1';
      setTimeout(() => { btn.dataset.busy = ''; }, 180);
      if (navigator.vibrate) { try { navigator.vibrate(15); } catch (err) { /* ignore */ } }
      btn.classList.remove('pop'); void btn.offsetWidth; btn.classList.add('pop');
      socket.emit('player:input', { type: 'cheer' }, (res) => {
        if (res && res.ok) setText('plrCheers', res.cheers ?? 0);
        else if (res && res.message) toast(res.message);
      });
    });
  }

  /* ---- 🐶 강아지 부르기 (마이크 + 버튼 연타 fallback) ---- */
  let puppyAudio = null;        // {stream, ctx, timer, source, analyser}
  let puppyLevel = 0;           // 표시용 로컬 레벨 0~100
  let puppyMicState = 'idle';   // idle | requesting | on | denied | unsupported
  let puppyTapAt = 0;

  function puppySetMeter(level) {
    puppyLevel = Math.max(0, Math.min(100, level));
    const fill = $('pcpFill');
    if (fill) fill.style.height = Math.max(2, puppyLevel) + '%';
    setText('pcpVal', Math.round(puppyLevel));
  }

  function stopPuppyAudio() {
    if (puppyAudio) {
      try { clearInterval(puppyAudio.timer); } catch (e) { /* ignore */ }
      try { if (puppyAudio.source) puppyAudio.source.disconnect(); } catch (e) { /* ignore */ }
      try { if (puppyAudio.ctx && puppyAudio.ctx.state !== 'closed') puppyAudio.ctx.close(); } catch (e) { /* ignore */ }
      try { (puppyAudio.stream.getTracks() || []).forEach((t) => t.stop()); } catch (e) { /* ignore */ }
      puppyAudio = null;
    }
    puppyMicState = 'idle';
  }

  function startPuppyMic() {
    stopPuppyAudio();
    const status = $('pcpStatus');
    const setStatus = (txt, cls) => {
      if (status) { status.textContent = txt; status.className = 'pcp-status' + (cls ? ' ' + cls : ''); }
    };
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !AC) {
      puppyMicState = 'unsupported';
      setStatus('🎙️ 이 브라우저는 마이크를 지원하지 않아요 — 아래 버튼을 연타해 주세요!', 'warn');
      return;
    }
    puppyMicState = 'requesting';
    setStatus('🎙️ 마이크 권한을 요청하는 중...', '');
    navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } })
      .then((stream) => {
        if (puppyMicState !== 'requesting' || !status.isConnected || !state || !state.game || state.game.id !== 'call_puppy' || state.game.status !== 'measuring') {
          stream.getTracks().forEach((t) => t.stop());
          return;
        }
        let ctx = null;
        try { ctx = new AC(); } catch (e) { ctx = null; }
        if (!ctx) {
          stream.getTracks().forEach((t) => t.stop());
          puppyMicState = 'unsupported';
          setStatus('🎙️ 마이크를 시작할 수 없어요 — 아래 버튼을 연타해 주세요!', 'warn');
          return;
        }
        if (ctx.state === 'suspended') { try { ctx.resume(); } catch (e) { /* ignore */ } }
        const source = ctx.createMediaStreamSource(stream);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 1024;
        analyser.smoothingTimeConstant = 0.3;
        source.connect(analyser);
        const buf = new Float32Array(analyser.fftSize);
        const byteBuf = new Uint8Array(analyser.fftSize);
        puppyMicState = 'on';
        setStatus('🎙️ 마이크로 소리 크기를 재는 중! 크게 외쳐 주세요!', 'on');
        const timer = setInterval(() => {
          if (!state || !state.game || state.game.id !== 'call_puppy' || state.game.status !== 'measuring') { stopPuppyAudio(); return; }
          let rms = 0;
          if (analyser.getFloatTimeDomainData) {
            analyser.getFloatTimeDomainData(buf);
            let sum = 0;
            for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
            rms = Math.sqrt(sum / buf.length);
          } else if (analyser.getByteTimeDomainData) {
            analyser.getByteTimeDomainData(byteBuf);
            let sum = 0;
            for (let i = 0; i < byteBuf.length; i++) { const v = (byteBuf[i] - 128) / 128; sum += v * v; }
            rms = Math.sqrt(sum / byteBuf.length);
          }
          const db = 20 * Math.log10(Math.max(rms, 0.000001));
          const lvl = Math.max(0, Math.min(100, Math.round(((db + 55) / 45) * 100)));
          puppySetMeter(puppyLevel * 0.35 + lvl * 0.65);
          socket.emit('player:input', { type: 'sound', level: lvl }, (res) => {
            if (res && res.ok) {
              setText('pcpScore', res.score ?? '-');
              setText('pcpRank', res.rank ?? '-');
            }
          });
        }, 100);
        puppyAudio = { stream, ctx, timer, source, analyser };
      })
      .catch((err) => {
        if (puppyMicState !== 'requesting' || !status.isConnected) return;
        puppyMicState = 'denied';
        const name = (err && err.name) || '';
        const why = (name === 'NotAllowedError' || name === 'SecurityError') ? '마이크 권한이 거부됐어요' : '마이크를 쓸 수 없어요';
        setStatus(`🎙️ ${why} — 아래 📣 버튼을 연타해 주세요!`, 'warn');
      });
  }

  function callPuppyView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    if (g.status === 'measuring') {
      return `<div class="p-stage-view p-callpuppy">
        <div class="pcp-head"><span class="pcp-title">🐶 강아지 부르기</span><span class="pcp-timer"><b id="pcpTimer">${s.duration ?? 9}</b>초</span></div>
        <div class="pcp-sub">“보리야!” 하고 불러 주세요</div>
        <div class="pcp-meter-wrap">
          <div class="pcp-meter"><div class="pcp-meter-fill" id="pcpFill"></div></div>
          <div class="pcp-meter-val"><b id="pcpVal">0</b></div>
        </div>
        <div class="pcp-status" id="pcpStatus">🎙️ 마이크를 준비하는 중...</div>
        <div class="pcp-score">내 소리 점수 <b id="pcpScore">${meS.score ?? 0}</b> · 현재 <b id="pcpRank">${meS.rankNow ?? '-'}</b>위</div>
        <button class="pcp-tap" id="pcpTap" type="button">
          <span class="pcp-tap-emoji">📣</span>
          <span class="pcp-tap-label">보리야, 이리 와!</span>
          <small>버튼을 눌러도 보리가 달려와요</small>
        </button>
        <div class="pcp-hint">🔇 오디오 원음은 저장·전송되지 않아요. 소리 크기 숫자만 전달!</div>
      </div>`;
    }
    if (g.status === 'done' || g.status === 'result') {
      const winners = s.winners || [];
      if (meS.won) {
        return `<div class="p-stage-view p-center p-callpuppy-won">
          <div class="pcpw-dog">🐶</div>
          <div class="pcpw-title">보리가 나에게 왔어요! 🎉</div>
          <div class="pcpw-score">소리 점수 <b>${meS.score ?? 0}</b></div>
          <div class="plw-points">+${meS.points ?? 0}점</div>
          <div class="p-sub">축하합니다! 무대에서 강아지가 달려갔어요!</div>
        </div>`;
      }
      const medal = (w) => w.rank === 1 ? '🐶' : (({ 2: '🥈', 3: '🥉' })[w.rank] || `${w.rank}위`);
      const chips = winners.map((w) => `<span class="plw-chip">${medal(w)} ${esc(w.nickname)}</span>`).join('');
      if (meS.participated || meS.rank) {
        return `<div class="p-stage-view p-center p-callpuppy">
          <div class="p-emoji">🐶</div>
          <div class="p-title">${meS.rank ? `${meS.rank}위! 소리 점수 ${meS.score ?? 0}` : '아쉽지만 다음에!'}</div>
          <div class="p-sub">${meS.rank === 2 ? '아깝게 2등! 다음엔 꼭 1등 🐶' : (meS.rank ? '다음에는 더 크게 외쳐 봐요!' : '다음에 꼭 참여해 주세요!')}<br>강아지 선택: ${chips || '없음'}</div>
        </div>`;
      }
      return `<div class="p-stage-view p-center p-callpuppy">
        <div class="p-emoji">🐶</div>
        <div class="p-title">측정 끝!</div>
        <div class="p-sub">강아지 선택: ${chips || '없음'}</div>
      </div>`;
    }
    return `<div class="p-stage-view p-center p-callpuppy-idle">
      <div class="pcp-idle-dog">🐶</div>
      <div class="p-title">강아지 부르기</div>
      <div class="p-sub">곧 시작! 폰 마이크로<br><b>"일루와~!!"</b> 크게 외쳐 주세요!<br><small>마이크 안 되면 버튼 연타!</small></div>
    </div>`;
  }

  function bindCallPuppy(g) {
    const btn = $('pcpTap');
    if (!btn || g.status !== 'measuring') return;
    btn.addEventListener('pointerdown', (e) => {
      e.preventDefault();
      if (!state || !state.game || state.game.status !== 'measuring') return;
      const now = performance.now();
      if (now - puppyTapAt < 130) return;
      puppyTapAt = now;
      stopPuppyAudio();
      $('pcpStatus').textContent='버튼으로 참여 중';
      if (navigator.vibrate) { try { navigator.vibrate(20); } catch (err) { /* ignore */ } }
      btn.classList.remove('pop'); void btn.offsetWidth; btn.classList.add('pop');
      puppySetMeter(Math.max(puppyLevel, 90));
      socket.emit('player:input', { type: 'tap' }, (res) => {
        if (res && res.ok) {
          setText('pcpScore', res.score ?? '-');
          setText('pcpRank', res.rank ?? '-');
        } else if (res && res.message) {
          toast(res.message);
        }
      });
    });
    if (window.isSecureContext && navigator.mediaDevices?.getUserMedia) {
      const status=$('pcpStatus');
      status.innerHTML='<button type="button" class="btn-join" style="padding:10px 24px;font-size:18px;width:auto">마이크 켜기</button>';
      status.firstChild.onclick=startPuppyMic;
    } else {
      $('pcpStatus').textContent='이 연결에서는 아래 버튼으로 불러 주세요';
    }
  }

  /* ---- 🏎️ 팀 카트 레이스 ---- */
  function kartIdleView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    if ((s.mode || 'solo') === 'team') {
      const team = meS.team && meS.team.name ? meS.team : null;
      const badge = team ? `<span class="pkr-team-badge" style="background:${esc(team.color)};color:${esc(team.textColor)}">${esc(team.name)}</span>` : '';
      return `<div class="p-stage-view p-kartrace pkr-idle">
        <div class="pkr-idle-emoji">🏎️</div>
        <div class="p-title">팀 카트 레이스</div>
        <div class="p-sub">${team ? `우리 팀 ${badge}<br>` : ''}팀 대표 운전수 1명이 ◀ ▶ 로 운전!<br>나머지 팀원은 🔥 응원 부스터로 가속!</div>
        <button class="pkr-volunteer" id="pkrVolunteer" type="button">🙋 내가 운전할래!</button>
        <div class="pkr-vol-status" id="pkrVolStatus"></div>
        <div class="pkr-tip">📱 폰을 가로로 돌리면 더 편해요! (세로에서도 OK)</div>
      </div>`;
    }
    return `<div class="p-stage-view p-kartrace pkr-idle">
        <div class="pkr-idle-emoji">🏎️</div>
        <div class="p-title">카트 레이스</div>
        <div class="p-sub">곳 출발! 모두가 각자 카트를 몰고 달려요.<br>◀ 왼쪽 / 오른쪽 ▶ 버튼으로 3레인을 옮겨 다니며<br>⚡ 부스터는 먹고 🚧 장애물은 피하세요!</div>
        <div class="pkr-tip">📱 폰을 가로로 돌리면 더 편해요!</div>
      </div>`;
  }

  function bindKartIdle(g) {
    const btn = $('pkrVolunteer');
    if (!btn) return;
    btn.addEventListener('click', () => {
      if (!state || !state.game || state.game.id !== 'kart_race' || state.game.status !== 'idle') return;
      btn.disabled = true;
      socket.emit('player:input', { type: 'volunteer' }, (res) => {
        btn.disabled = false;
        if (res && res.ok) {
          toast('운전수로 나섰어요! 🏎️');
          if (navigator.vibrate) { try { navigator.vibrate(20); } catch (err) { /* ignore */ } }
        } else if (res && res.message) {
          toast(res.message);
        }
      });
    });
  }

  function updateKartIdle(g) {
    const btn = $('pkrVolunteer');
    if (!btn) return;
    const meS = g.me || {};
    const status = $('pkrVolStatus');
    if (!meS.team) {
      btn.disabled = true;
      btn.textContent = '먼저 내 팀을 골라 주세요';
      if (status) status.textContent = '';
      return;
    }
    if (meS.volunteered) {
      btn.disabled = true;
      btn.textContent = '✅ 내가 운전수!';
      if (status) status.textContent = '출발하면 ◀ ▶ 로 우리 팀 카트를 운전해요!';
    } else if (meS.volunteerName) {
      btn.disabled = true;
      btn.textContent = `🏎️ 운전수: ${meS.volunteerName}`;
      if (status) status.textContent = `${meS.volunteerName}님이 운전수로 나섰어요 — 응원 부스터로 밀어 줘요!`;
    } else {
      btn.disabled = false;
      btn.textContent = '🙋 내가 운전할래!';
      if (status) status.textContent = '운전수를 안 정하면 출발할 때 랜덤 자동 배정돼요!';
    }
  }

  function updateRoad(s,me) {
    const track=$('pkrTrack');
    if (!track) return;
    const dist=me.dist||0;
    const y=d=>16+(d-dist)*.405;
    track.querySelectorAll('.pkr-item').forEach((el,i)=>{
      const item=s.items?.[i];
      if(!item)return;
      el.style.bottom=y(item.dist)+'%';
      el.classList.toggle('ahead',item.dist>=dist && item.dist-dist<85 && item.lane===me.lane);
    });
    track.querySelector('.pkr-finish').style.bottom=y(1000)+'%';
    const near=(s.items||[]).find(item=>item.dist>dist && item.lane===me.lane);
    const tip=track.parentNode.querySelector('.pkr-hint');
    if(tip && me.isDriver) tip.textContent=me.finished?'골인!':near&&near.dist-dist<135?
      (near.kind==='boost'?'번개까지 ':'장애물까지 ')+Math.ceil(near.dist-dist)+'m':'좌우로 피하고 번개를 모으세요';
  }
  function kartRunView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    const isDriver = !!meS.isDriver;
    const inRace = !!meS.inRace;
    const team = meS.team && meS.team.name ? meS.team : null;
    const items = (s.items || []).map((it) => `<div class="pkr-item pkr-item-${it.kind}" data-item="${esc(it.id)}" style="left:${(16.7 + it.lane * 33.3).toFixed(1)}%;bottom:${(6 + Math.max(0, Math.min(1000, it.dist)) / 1000 * 82).toFixed(1)}%">${it.kind === 'boost' ? '⚡' : '🚧'}</div>`).join('');
    const lane = Number.isFinite(meS.lane) ? meS.lane : 1;
    const pct = Math.max(0, Math.min(100, Number(meS.progressPct) || 0));
    const kColor = (team && team.color) || '#ffd166';
    const track = `<div class="pkr-track" id="pkrTrack">
        <div class="pkr-lane-bg l0"></div><div class="pkr-lane-bg l1"></div><div class="pkr-lane-bg l2"></div>
        <div class="pkr-finish">🏁</div>
        ${items}
        <div class="pkr-kart ${isDriver ? 'mine' : 'team'}" id="pkrKart" style="left:${(16.7 + lane * 33.3).toFixed(1)}%;bottom:16%;--kc:${esc(kColor)}">🏎️</div>
      </div>`;
    const head = `<div class="pkr-head">
        <span class="pkr-title">🏎️ ${esc(meS.name || '카트 레이스')}</span>
        <span class="pkr-rank" id="pkrRank">${meS.rankNow ? meS.rankNow + '위' : '-'}</span>
      </div>
      <div class="pkr-timerbar"><div id="pkrTimerFill"></div></div>
      <div class="pkr-progress"><b id="pkrPct">${Math.round(pct)}</b>% 달리는 중 · 남은 <b id="pkrTimer">--</b>초</div>`;
    if (!inRace) {
      return `<div class="p-stage-view p-kartrace">
        ${head}
        <div class="pkr-spectate">이번 레이스는 관전!<br>무대 전광판에서 질주를 지켜봐요 🏁</div>
      </div>`;
    }
    if (isDriver) {
      return `<div class="p-stage-view p-kartrace pkr-driver">
        ${head}
        ${track}
        <div class="pkr-controls">
          <button class="pkr-move left" id="pkrLeft" type="button"><span>◀</span>왼쪽</button>
          <button class="pkr-move right" id="pkrRight" type="button">오른쪽<span>▶</span></button>
        </div>
        <div class="pkr-hint">📱 가로로 돌려도 OK · ⚡ 먹고 🚧 피하기!</div>
      </div>`;
    }
    const teamTxt = team ? `<span class="pkr-team-badge" style="background:${esc(team.color)};color:${esc(team.textColor)}">${esc(team.name)}</span> ` : '';
    return `<div class="p-stage-view p-kartrace pkr-cheer">
        ${head}
        <div class="pkr-driver-line">${teamTxt}운전수 <b>${esc(meS.driverName || '-')}</b> 🏎️</div>
        ${track}
        <div class="pkr-gauge-wrap">
          <div class="pkr-gauge"><div class="pkr-gauge-fill" id="pkrGaugeFill" style="width:${Math.max(0, Math.min(100, Number(meS.cheerGauge) || 0))}%"></div></div>
          <div class="pkr-gauge-label">🔥 응원 게이지 <b id="pkrGaugePct">${Math.round(Number(meS.cheerGauge) || 0)}</b>% <small>100% 면 자동 부스트!</small></div>
        </div>
        <button class="pkr-cheer-btn" id="pkrCheer" type="button"><span>🔥</span> 응원 부스터! <small id="pkrCheers">${meS.cheers || 0}</small></button>
        <div class="pkr-hint">연타해서 우리 팀 카트를 밀어 줘요!</div>
      </div>`;
  }

  function bindKartRun(g) {
    if (g.status !== 'running') return;
    const meS = g.me || {};
    if (meS.isDriver) {
      const fire = (dir) => {
        if (!state || !state.game || state.game.status !== 'running') return;
        socket.emit('player:input', { type: 'move', dir }, (res) => {
          if (res && res.ok === false && res.error !== 'too_fast' && res.message) toast(res.message);
        });
        if (navigator.vibrate) { try { navigator.vibrate(12); } catch (err) { /* ignore */ } }
      };
      const lb = $('pkrLeft'), rb = $('pkrRight');
      if (lb) lb.addEventListener('pointerdown', (e) => { e.preventDefault(); lb.classList.remove('pop'); void lb.offsetWidth; lb.classList.add('pop'); fire(-1); });
      if (rb) rb.addEventListener('pointerdown', (e) => { e.preventDefault(); rb.classList.remove('pop'); void rb.offsetWidth; rb.classList.add('pop'); fire(1); });
    } else if (meS.inRace) {
      const btn = $('pkrCheer');
      if (!btn) return;
      let lastSend = 0;
      btn.addEventListener('pointerdown', (e) => {
        e.preventDefault();
        if (!state || !state.game || state.game.status !== 'running') return;
        const now = performance.now();
        if (now - lastSend < 110) return;
        lastSend = now;
        if (navigator.vibrate) { try { navigator.vibrate(12); } catch (err) { /* ignore */ } }
        btn.classList.remove('pop'); void btn.offsetWidth; btn.classList.add('pop');
        socket.emit('player:input', { type: 'cheer' }, (res) => {
          if (res && res.ok) {
            setText('pkrCheers', res.cheers ?? 0);
            setText('pkrGaugePct', res.gauge ?? 0);
            const fill = $('pkrGaugeFill');
            if (fill) fill.style.width = Math.max(0, Math.min(100, res.gauge ?? 0)) + '%';
            if (res.boosted) {
              toast('🔥 응원 부스트 발동!');
              if (navigator.vibrate) { try { navigator.vibrate([20, 30, 40]); } catch (err) { /* ignore */ } }
            }
          } else if (res && res.error !== 'too_fast' && res.message) {
            toast(res.message);
          }
        });
      });
    }
  }

  function kartDoneView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    const medals = { 1: '🥇', 2: '🥈', 3: '🥉' };
    const winners = s.winners || [];
    const chips = winners.map((w) => `<span class="plw-chip">${medals[w.rank] || w.rank + '위'} ${esc(w.name)}${w.isTeam ? ` (${esc(w.driverName)})` : ''} +${w.points}</span>`).join('');
    if (meS.won) {
      const pts = meS.points || 0;
      const rk = meS.rank || 1;
      const teamName = meS.team && meS.team.name ? `${esc(meS.team.name)} ` : '';
      return `<div class="p-stage-view p-center p-kartrace-won">
        <div class="pkrw-crown">🎉</div>
        <div class="pkrw-title">${meS.isTeam ? `${teamName}${rk}등 골인!` : `${rk}등 골인!`}</div>
        <div class="pkrw-medal">${medals[rk] || rk + '위'} ${meS.isTeam ? `운전수 ${esc(meS.driverName || '')}` : ''}</div>
        <div class="pkrw-points">+${pts}점</div>
        <div class="p-sub">${meS.isTeam && !meS.isDriver
          ? `${esc(meS.driverName || '운전수')}님이 운전한 우리 팀이 ${rk}등! 팀 점수 +${pts}점 🎉`
          : '축하합니다! 무대 포디움에서 이름을 확인하세요!'}</div>
      </div>`;
    }
    const my = meS.rank ? `${meS.rank}위로 골인!` : '레이스 끝!';
    return `<div class="p-stage-view p-center p-kartrace">
      <div class="p-emoji">🏎️</div>
      <div class="p-title">${esc(my)}</div>
      <div class="p-sub">${meS.isDriver ? `🚧 ${meS.hits || 0}회 충돌 · ⚡ ${meS.boosts || 0}회 부스트` : '다음 레이스에서 꼭 포디움에! 💪'}<br>${chips || '결과 없음'}</div>
    </div>`;
  }

  /* ---- ❄️ 눈싸움 ---- */
  function snowballView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    if (g.status === 'running') {
      return `<div class="p-stage-view p-snowball">
        <div class="psb-head"><span class="psb-title">❄️ 눈싸움</span><span class="psb-timer"><b id="psbTimer">${Number(s.duration || 20).toFixed(1)}</b>초</span></div>
        <div class="psb-timerbar"><div id="psbTimerFill"></div></div>
        <div class="psb-stats">
          <span>🎯 명중 <b id="psbHits">${meS.hits || 0}</b></span>
          <span>⚡ 슈퍼 <b id="psbSuperHits">${meS.superHits || 0}</b></span>
          <span>❄️ 던짐 <b id="psbThrows">${meS.throws || 0}</b></span>
          <span>점수 <b id="psbScore">${meS.points || 0}</b></span>
        </div>
        <div class="psb-gauge-wrap">
          <div class="psb-gauge blue" id="psbGauge">
            <div class="psb-zone" style="left:${s.goldMin || 65}%;width:${(s.goldMax || 90) - (s.goldMin || 65)}%"><span>GOLD</span></div>
            <div class="psb-fill" id="psbFill"></div>
          </div>
          <div class="psb-gauge-ticks"><span>0%</span><span>파워 게이지</span><span>100%</span></div>
          <div class="psb-gauge-label"><b id="psbPct">0%</b> <span id="psbState">꾹 누르고 있으면 파워가 차요!</span></div>
        </div>
        <button class="psb-throw" id="psbThrow" type="button">
          <span class="psb-throw-emoji">❄️</span>
          <span class="psb-throw-label">꾹~ 충전 후 떼기!</span>
          <small>골든존(${Math.round(s.goldMin || 65)}~${Math.round(s.goldMax || 90)}%)에서 떼면 ⚡ 슈퍼 눈덩이!</small>
        </button>
        <div class="psb-feedback" id="psbFeedback"></div>
        <div class="psb-hint">너무 짧거나 너무 길게(과충전) 쥐면 약해져요! · 내 순위 <b id="psbRank">${meS.rankNow ?? '-'}</b>위</div>
      </div>`;
    }
    if (g.status === 'done' || g.status === 'result') {
      if (meS.won) {
        const wt = s.winnerTeam;
        return `<div class="p-stage-view p-center p-snowball-won">
          <div class="psbw-emoji">❄️🏆</div>
          <div class="psbw-title">${wt && s.mode === 'team' ? `${esc(wt.name)} 우승! 🎉` : '눈싸움 1위! 🎉'}</div>
          <div class="psbw-points">${meS.points || 0}점 · ${meS.hits || 0}명중</div>
          <div class="p-sub">슈퍼 눈덩이 ${meS.superHits || 0}번 명중! 축하합니다!</div>
        </div>`;
      }
      const medals = { 1: '🥇', 2: '🥈', 3: '🥉' };
      const chips = (s.results || []).slice(0, 3).map((r) => `<span class="plw-chip">${medals[r.rank] || r.rank + '위'} ${esc(r.nickname)} ${r.points}점</span>`).join('');
      return `<div class="p-stage-view p-center p-snowball">
        <div class="p-emoji">❄️</div>
        <div class="p-title">${meS.rank ? `${meS.rank}위! ${meS.points || 0}점` : '눈싸움 끝!'}</div>
        <div class="p-sub">명중 ${meS.hits || 0} · 슈퍼 ${meS.superHits || 0} · 던짐 ${meS.throws || 0}<br>${chips || '아무도 맞히지 못했어요 😅'}</div>
      </div>`;
    }
    return waitingSkeleton(g);
  }

  function bindSnowball(g) {
    const btn = $('psbThrow');
    if (!btn || g.status !== 'running') return;
    let downAt = 0;
    let raf = null;
    let active = false;
    let goldVib = false;
    const fb = $('psbFeedback');

    function paint() {
      if (!active) return;
      const pct = Math.min(150, Math.max(0, (performance.now() - downAt) / 1500 * 100));
      const fill = $('psbFill');
      const gauge = $('psbGauge');
      const pctEl = $('psbPct');
      const stateEl = $('psbState');
      if (fill) fill.style.width = Math.min(100, pct) + '%';
      if (gauge) {
        gauge.classList.remove('blue', 'sky', 'gold', 'red');
        gauge.classList.add(pct < 13 ? 'blue' : (pct < 65 ? 'sky' : (pct <= 90 ? 'gold' : 'red')));
      }
      if (pctEl) pctEl.textContent = Math.round(pct) + '%';
      if (stateEl) {
        stateEl.textContent = pct < 13 ? '너무 약해요! 좀 더 눌러요'
          : (pct < 65 ? '계속 충전 중...'
            : (pct <= 90 ? '⚡ 골든존! 지금 떼면 슈퍼!' : (pct <= 100 ? '과충전! 빨리 떼세요!' : '💦 뭉개지려 해요!!')));
      }
      btn.classList.toggle('sweet',pct>=65 && pct<=90);
      btn.style.setProperty('--ball',String(.65+Math.min(100,pct)/90));
      if (pct >= 65 && !goldVib) {
        goldVib = true;
        if (navigator.vibrate) { try { navigator.vibrate(30); } catch (err) { /* ignore */ } }
      }
      if (performance.now() - downAt < 2100) raf = requestAnimationFrame(paint);
    }

    function release() {
      if (!active) return;
      active = false;
      if (raf) { cancelAnimationFrame(raf); raf = null; }
      const chargeMs = Math.min(2000, Math.max(0, Math.round(performance.now() - downAt)));
      btn.classList.remove('charging','sweet');
      btn.style.removeProperty('--ball');
      const fill = $('psbFill');
      const gauge = $('psbGauge');
      const pctEl = $('psbPct');
      const stateEl = $('psbState');
      if (fill) fill.style.width = '0%';
      if (gauge) { gauge.classList.remove('sky', 'gold', 'red'); gauge.classList.add('blue'); }
      if (pctEl) pctEl.textContent = '0%';
      if (stateEl) stateEl.textContent = '던지는 중...';
      if (navigator.vibrate) { try { navigator.vibrate(25); } catch (err) { /* ignore */ } }
      if (!state || !state.game || state.game.id !== 'snowball_fight' || state.game.status !== 'running') return;
      socket.emit('player:input', { type: 'throw', chargeMs }, (res) => {
        const f = $('psbFeedback');
        if (res && res.ok) {
          if (stateEl) stateEl.textContent = '꾹 누르고 있으면 파워가 차요!';
          if (f) {
            f.className = 'psb-feedback';
            void f.offsetWidth;
            if (res.kind === 'crumble') {
              f.textContent = '💦 손에서 뭉개졌어요! (너무 오래 눌렀어요)';
              f.classList.add('fb-ng', 'show');
            } else if (res.kind === 'super' && res.hit) {
              f.textContent = `⚡ 슈퍼 눈덩이 명중! +${res.points}점`;
              f.classList.add('fb-super', 'show');
              showGain(res.points);
            } else if (res.hit) {
              f.textContent = `❄️ 명중! +${res.points}점` + (res.kind === 'weak' ? ' (약한 눈덩이)' : '');
              f.classList.add('fb-hit', 'show');
              showGain(res.points);
            } else {
              f.textContent = `❄️ 빗나갔어요! ${res.targetNickname ? '→ ' + res.targetNickname : ''}` + (res.kind === 'weak' ? ' (약한 눈덩이)' : '');
              f.classList.add('fb-miss', 'show');
            }
          }
          setText('psbHits', res.hits ?? 0);
          setText('psbSuperHits', res.superHits ?? 0);
          setText('psbThrows', res.throws ?? 0);
          setText('psbScore', res.points_total ?? 0);
        } else if (res && res.error === 'too_fast') {
          if (stateEl) stateEl.textContent = '조금만 천천히 던져요!';
        } else if (res && res.message) {
          toast(res.message);
        }
      });
    }

    btn.addEventListener('pointerdown', (e) => {
      e.preventDefault();
      if (active) return;
      if (!state || !state.game || state.game.status !== 'running') return;
      active = true;
      goldVib = false;
      downAt = performance.now();
      try { btn.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
      btn.classList.add('charging');
      if (fb) fb.classList.remove('show');
      if (navigator.vibrate) { try { navigator.vibrate(10); } catch (err) { /* ignore */ } }
      paint();
    });
    btn.addEventListener('pointerup', (e) => { e.preventDefault(); release(); });
    btn.addEventListener('pointercancel', () => { release(); });
    btn.addEventListener('contextmenu', (e) => e.preventDefault());
  }

  /* ---- 🎳 볼링 ---- */
  let pbSeenSeq = null;
  let pbThrowPending = false;
  const pbMotion = { enabled: false, armed: false, armedAt: 0, peak: 0, peakDx: 0, peakAt: 0, grav: { x: 0, y: 0, z: 0 }, calib: 0, handler: null };

  function bowlingIdleView(g) {
    const s = g.state || {};
    const tf = s.totalFrames || 3;
    const max = s.maxTotal || tf * 30;
    return `<div class="p-stage-view p-bowling pb-idle">
      <div class="pb-idle-hero">
        <div class="pb-idle-ball"><i></i><i></i><i></i></div>
        <div class="pb-idle-title">🎳 볼링</div>
        <div class="pb-idle-sub">폰을 볼링공처럼 휘둘러<br>스트라이크를 날려라!</div>
        <div class="pb-idle-rules">
          <span><b>${tf}프레임</b></span><span>스트라이크 <b>30점</b></span><span>스페어 <b>20점</b></span><span>만점 <b>${max}점</b></span>
        </div>
        <div class="pb-idle-tip">📱 폰을 꽉 잡고 휘두르거나, 위로 쓸어올려 투구!</div>
        <div class="p-waiting-pill">⏳ MC가 시작 버튼을 누르면 시작돼요!</div>
      </div>
    </div>`;
  }

  function bowlingView(g) {
    if (g.status === 'done' || g.status === 'result') return bowlingDoneView(g);
    const s = g.state || {};
    const meS = g.me || {};
    const lane = meS.lane || {};
    const tf = s.totalFrames || 3;
    return `<div class="p-stage-view p-bowling" id="pbRoot" style="--pb:${esc(lane.color || '#38bdf8')};--pbtc:${esc(lane.textColor || '#111527')}">
      <div class="pb-head">
        <span class="pb-lane" id="pbLaneName"><i class="pb-dot"></i>${esc(lane.name || g.name)}</span>
        <span class="pb-frame" id="pbFrameTag">FRAME ${Math.max(1, s.frame || 1)} / ${tf}</span>
      </div>
      <div class="pb-scores" id="pbScores"></div>
      <div class="pb-pins-row">
        <div class="pb-pins" id="pbPinMap" aria-label="남은 핀"></div>
        <div class="pb-pin-info">
          <div class="pb-pin-left"><b id="pbStandCount">10</b><span>핀 남음</span></div>
          <div class="pb-ball-tag" id="pbBallTag">1구 차례</div>
        </div>
        <div class="pb-timer" id="pbTimer">--</div>
      </div>
      <div class="pb-play" id="pbPlay">
        <div class="pb-arena" id="pbArena">
          <div class="pb-arena-lane"></div>
          <div class="pb-aim-arrow" id="pbAimArrow"></div>
          <div class="pb-swipe-ball" id="pbSwipeBall"><i></i><i></i><i></i></div>
          <div class="pb-arena-hint" id="pbArenaHint">위로 쓸어올려 투구!</div>
          <div class="pb-safety">📱 폰을 꽉 잡고 휘두르세요!</div>
          <div class="pb-lock" id="pbLock"><span class="pb-lock-ico">🎳</span><b id="pbLockText">공이 굴러가는 중...</b></div>
        </div>
        <div class="pb-meters">
          <div class="pb-power" id="pbPower"><div class="pb-power-sweet"></div><div class="pb-power-fill" id="pbPowerFill"></div><span class="pb-meter-cap">파워</span><b id="pbPowerPct">0%</b></div>
          <div class="pb-spin"><div class="pb-spin-mid"></div><div class="pb-spin-needle" id="pbSpinNeedle"></div><span class="pb-meter-cap">방향</span></div>
        </div>
        <div class="pb-feedback" id="pbFeedback"></div>
        <div class="pb-actions">
          <button class="pb-motion-btn" id="pbMotionBtn" type="button">🎯 센서로 볼링 치기</button>
        </div>
        <div class="pb-hint">스트라이크 <b>30점</b> · 스페어 <b>20점</b> · 스트라이크는 파워 60%↑ 정면!</div>
      </div>
      <div class="pb-phase" id="pbPhase">
        <div class="pb-phase-ring"><b id="pbPhaseNum">3</b></div>
        <div class="pb-phase-title" id="pbPhaseTitle">FRAME 1 · 투구 준비!</div>
        <div class="pb-phase-sub" id="pbPhaseSub">📱 폰을 꽉 잡고 기다려 주세요!</div>
      </div>
    </div>`;
  }

  function pbFrameMarksHtml(frames) {
    return (frames || []).map((f) => {
      const m = (f && f.marks) || (Array.isArray(f) ? f : []);
      const str = Array.isArray(m) ? m.join('') : String(m || '');
      const cls = str.includes('X') ? 'x' : str.includes('/') ? 'sp' : '';
      return `<span class="pb-fbox ${cls}">${esc(str || '·')}</span>`;
    }).join('');
  }

  function bowlingDoneView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    const lane = meS.lane || {};
    const medals = { 1: '🥇', 2: '🥈', 3: '🥉' };
    const wt = s.winnerTeam;
    if (meS.won) {
      return `<div class="p-stage-view p-center p-bowling-done pb-won">
        <div class="pbw-trophy">🏆</div>
        <div class="pbw-title">${wt && s.mode === 'team' ? `${esc(wt.name)} 우승!` : '볼링 1위! 🎉'}</div>
        <div class="pbw-frames">${pbFrameMarksHtml(lane.frames)}</div>
        <div class="pbw-total"><b>${meS.total ?? 0}</b>점 <small>/ ${s.maxTotal || 90}점</small></div>
        <div class="p-sub">${s.mvp && s.mode === 'team' ? `MVP ${esc(s.mvp.nickname)} · ` : ''}축하합니다! 🎉</div>
      </div>`;
    }
    const chips = (s.results || []).slice(0, 3).map((r) => `<span class="plw-chip">${medals[r.rank] || r.rank + '위'} ${esc(r.name)} ${r.total}점</span>`).join('');
    return `<div class="p-stage-view p-center p-bowling-done">
      <div class="p-emoji">🎳</div>
      <div class="p-title">${meS.rank ? `${meS.rank}위! ${meS.total ?? 0}점` : '볼링 끝!'}</div>
      <div class="pbw-frames">${pbFrameMarksHtml(lane.frames)}</div>
      <div class="p-sub">${s.mode === 'team' && lane.name ? `${esc(lane.name)} · ` : ''}${meS.myThrows || 0}구 투구<br>${chips || '이번엔 결과가 없어요 😅'}</div>
    </div>`;
  }

  function bowlingScoresHtml(lane, s) {
    const tf = s.totalFrames || 3;
    const frames = lane.frames || [];
    const curIdx = lane.frameIndex != null ? lane.frameIndex : Math.max(0, (s.frame || 1) - 1);
    let boxes = '';
    for (let i = 0; i < tf; i++) {
      const fr = frames[i] || { marks: [] };
      const marks = fr.marks || [];
      const str = marks.join('');
      const cls = (str.includes('X') ? 'x ' : str.includes('/') ? 'sp ' : '') + (fr.done ? 'done ' : '') + (i === curIdx ? 'cur' : '');
      boxes += `<div class="pb-sbox ${cls}"><span class="pb-smark">${esc(str || (i === curIdx ? '·' : ''))}</span><span class="pb-sscore">${fr.score != null ? fr.score : ''}</span></div>`;
    }
    return `${boxes}<div class="pb-stotal"><span>총점</span><b>${lane.total ?? 0}</b><small>/${s.maxTotal || tf * 30}</small></div>`;
  }

  function bowlingPinMapHtml(standing, color) {
    const rows = [[6, 7, 8, 9], [3, 4, 5], [1, 2], [0]];
    return rows.map((row) => `<div class="pb-pinrow">${row.map((i) => `<span class="pb-pin ${standing[i] ? 'up' : 'down'}" title="${i + 1}번 핀">${i + 1}</span>`).join('')}</div>`).join('');
  }

  function pbRollText(r) {
    if (r.strike) return ['fb-strike', `💥 STRIKE! +${r.frameScore ?? 30}점`];
    if (r.spare) return ['fb-spare', `✨ SPARE! +${r.frameScore ?? 20}점`];
    if (r.gutter) return ['fb-gutter', r.ball === 2 ? `💧 거터... ${r.frameScore ?? 0}점` : '💧 거터! 공이 홈에 빠졌어요'];
    if (r.label === 'MISS' || r.knockedCount === 0) return ['fb-gutter', r.ball === 2 ? `😅 아쉽게 0핀... ${r.frameScore ?? 0}점` : '😅 핀을 맞히지 못했어요!'];
    if (r.ball === 1) return ['fb-pin', `🎳 ${r.knockedCount}핀! 2구 차례! (남은 핀 ${r.remaining ?? '?'}개)`];
    return ['fb-pin', `🎳 ${r.knockedCount}핀! 프레임 완료 (${r.frameScore ?? 0}점)`];
  }

  function pbShowRollFeedback(r) {
    const fb = $('pbFeedback');
    if (!fb) return;
    let [cls, txt] = pbRollText(r);
    if (r.token && me && r.token !== me.token && r.nickname) txt = `${r.nickname} 투구 · ${txt}`;
    fb.className = 'pb-feedback show ' + cls;
    void fb.offsetWidth;
    fb.textContent = txt;
  }

  function pbCanThrow() {
    const g = state && state.game;
    if (!g || g.id !== 'bowling' || g.status !== 'running') return false;
    const s = g.state || {}, meS = g.me || {}, lane = meS.lane || {};
    if ((s.phase || 'play') !== 'play') return false;
    if (meS.reason === 'no_team' || meS.reason === 'idle' || meS.reason === 'done') return false;
    if (lane.frameDone) return false;
    if (lane.lockedUntil && serverNow() < lane.lockedUntil) return false;
    return true;
  }

  function pbResetMotion() {
    pbMotion.armed = false;
    const fill = $('pbPowerFill'); if (fill) fill.style.width = '0%';
    setText('pbPowerPct', '0%');
    const needle = $('pbSpinNeedle'); if (needle) needle.style.left = '50%';
    const pw = $('pbPower'); if (pw) pw.classList.remove('sweet');
    setText('pbArenaHint', '위로 쓸어올려 투구!');
    pbPaintMotionBtn();
  }

  function pbPaintMotionBtn() {
    const btn = $('pbMotionBtn');
    if (!btn) return;
    btn.classList.toggle('on', pbMotion.enabled);
    btn.classList.toggle('armed', pbMotion.armed);
    if (!pbMotion.enabled) btn.textContent = '🎯 센서로 볼링 치기';
    else if (pbMotion.armed) btn.textContent = '✅ 휘두르세요!! (눌러서 취소)';
    else btn.textContent = '🏁 준비! 누르고 휘두르기';
  }

  async function pbMotionTap() {
    if (pbMotion.enabled && pbMotion.armed) { pbResetMotion(); return; }
    if (!pbMotion.enabled) {
      if (typeof window.DeviceMotionEvent === 'undefined') { toast('이 브라우저는 센서를 지원하지 않아요. 위로 쓸어올려 투구하세요!'); return; }
      try {
        if (typeof window.DeviceMotionEvent.requestPermission === 'function') {
          const perm = await window.DeviceMotionEvent.requestPermission();
          if (perm !== 'granted') { toast('센서 권한이 거부됐어요. 위로 쓸어올려 투구하세요!'); return; }
        }
      } catch (err) { toast('센서를 켤 수 없어요. 위로 쓸어올려 투구하세요!'); return; }
      pbMotion.handler = pbHandleMotion;
      window.addEventListener('devicemotion', pbMotion.handler);
      pbMotion.enabled = true;
      pbMotion.grav = { x: 0, y: 0, z: 0 };
      pbMotion.calib = 0;
    }
    if (!pbCanThrow()) { toast('지금은 준비할 수 없어요! 잠시 후 다시 눌러 주세요'); return; }
    pbMotion.armed = true;
    pbMotion.armedAt = performance.now();
    pbMotion.peak = 0; pbMotion.peakDx = 0; pbMotion.peakAt = 0;
    if (navigator.vibrate) { try { navigator.vibrate(20); } catch (e) { /* ignore */ } }
    setText('pbArenaHint', '휘두르세요!! 🎳');
    pbPaintMotionBtn();
    const fb = $('pbFeedback'); if (fb) fb.classList.remove('show');
  }

  function pbHandleMotion(e) {
    const a = e.accelerationIncludingGravity || e.acceleration;
    if (!a || a.x == null) return;
    const g = pbMotion.grav;
    if (!pbMotion.calib) { g.x = a.x; g.y = a.y; g.z = a.z; pbMotion.calib = 1; return; }
    g.x += (a.x - g.x) * 0.08; g.y += (a.y - g.y) * 0.08; g.z += (a.z - g.z) * 0.08;
    const dx = a.x - g.x, dy = a.y - g.y, dz = a.z - g.z;
    const m = Math.sqrt(dx * dx + dy * dy + dz * dz);
    if (!pbMotion.armed) return;
    const nowP = performance.now();
    if (m > pbMotion.peak) { pbMotion.peak = m; pbMotion.peakDx = dx; pbMotion.peakAt = nowP; }
    const pct = Math.max(0, Math.min(1, (pbMotion.peak - 6) / 19));
    const fill = $('pbPowerFill'); if (fill) fill.style.width = (pct * 100).toFixed(1) + '%';
    setText('pbPowerPct', Math.round(pct * 100) + '%');
    const needle = $('pbSpinNeedle'); if (needle) needle.style.left = (50 + Math.max(-1, Math.min(1, (pbMotion.peakDx / Math.max(pbMotion.peak, 1)) * 2.4)) * 46).toFixed(1) + '%';
    const pw = $('pbPower'); if (pw) pw.classList.toggle('sweet', pct >= .6);
    if (pbMotion.peak >= 9.5 && (m < pbMotion.peak * 0.6 || nowP - pbMotion.peakAt > 110 || pbMotion.peak > 26)) {
      const peak = pbMotion.peak, pdx = pbMotion.peakDx;
      pbMotion.armed = false;
      pbPaintMotionBtn();
      pbResetMotion();
      const power = Math.max(0.05, Math.min(1, (peak - 6) / 19));
      const spin = Math.max(-1, Math.min(1, (pdx / Math.max(peak, 1)) * 2.4));
      pbEmitThrow(power, spin, 'motion');
    }
  }

  function pbEmitThrow(power, spin, source) {
    if (!pbCanThrow()) { toast('지금은 투구할 수 없어요! 잠시만요'); return; }
    if (pbThrowPending) return;
    pbThrowPending = true;
    if (navigator.vibrate) { try { navigator.vibrate(source === 'motion' ? [25, 30, 45] : 25); } catch (e) { /* ignore */ } }
    const fb = $('pbFeedback');
    if (fb) { fb.className = 'pb-feedback show fb-rolling'; fb.textContent = '🎳 공이 굴러갑니다...'; }
    const p = Math.round(Math.max(0, Math.min(1, power)) * 1000) / 1000;
    const sp = Math.round(Math.max(-1, Math.min(1, spin)) * 1000) / 1000;
    socket.emit('player:input', { type: 'throw', power: p, spin: sp, source }, (res) => {
      pbThrowPending = false;
      if (!res) { toast('전송 실패! 다시 시도해 주세요'); return; }
      if (res.ok) {
        pbShowRollFeedback(res);
        if (res.strike) { if (navigator.vibrate) { try { navigator.vibrate([35, 45, 35, 45, 110]); } catch (e) { /* ignore */ } } }
        else if (res.spare) { if (navigator.vibrate) { try { navigator.vibrate([25, 35, 70]); } catch (e) { /* ignore */ } } }
        else if (navigator.vibrate) { try { navigator.vibrate(40); } catch (e) { /* ignore */ } }
      } else {
        if (fb) fb.classList.remove('show');
        toast(res.message || '투구할 수 없어요');
      }
    });
  }

  function pbRefreshControls() {
    const root = $('pbRoot'); if (!root) return;
    const g = state && state.game;
    if (!g || g.id !== 'bowling' || g.status !== 'running') return;
    const s = g.state || {}, meS = g.me || {}, lane = meS.lane || {};
    const phase = s.phase || 'play';
    const now = serverNow();
    const can = pbCanThrow();
    const locked = phase === 'play' && !can && !lane.frameDone && meS.reason !== 'no_team' && lane.lockedUntil && now < lane.lockedUntil;
    root.classList.toggle('pb-canthrow', can);
    root.classList.toggle('pb-rolling', !!locked);
    const lock = $('pbLock'), lt = $('pbLockText');
    if (lock) lock.classList.toggle('show', phase === 'play' && !can);
    if (phase === 'play' && !can && lt) {
      let txt = '잠시만요...';
      if (meS.reason === 'no_team') txt = '먼저 내 팀을 골라 주세요!';
      else if (lane.frameDone) txt = s.mode === 'team' ? '우리 팀 프레임 완료! ✓ 팀원을 기다려요' : '이번 프레임 완료! ✓ 다음 프레임을 기다려요';
      else if (locked) txt = `🎳 공이 굴러가는 중... ${Math.max(0, Math.ceil((lane.lockedUntil - now) / 1000))}초`;
      if (lt.textContent !== txt) lt.textContent = txt;
    }
    const arena = $('pbArena'); if (arena) arena.classList.toggle('disabled', !can);
    const btn = $('pbMotionBtn'); if (btn) btn.disabled = !can && !pbMotion.armed;
  }

  function bowlingTick() {
    const g = state && state.game;
    if (!g || g.id !== 'bowling' || g.status !== 'running') return;
    const s = g.state || {};
    const phase = s.phase || 'play';
    const now = serverNow();
    if (phase === 'countdown' && s.countdownEndsAt) {
      const remain = Math.max(0, s.countdownEndsAt - now);
      setText('pbPhaseNum', Math.max(1, Math.min(3, Math.ceil(remain / 1000))));
    } else if (phase === 'play' && s.frameEndsAt) {
      const remain = Math.max(0, s.frameEndsAt - now);
      setText('pbTimer', Math.max(0, Math.ceil(remain / 1000)) + '초');
    }
    if (pbMotion.armed && performance.now() - pbMotion.armedAt > 9000) { pbResetMotion(); }
    pbRefreshControls();
  }

  function updateBowling(g) {
    const root = $('pbRoot'); if (!root) return;
    const s = g.state || {}, meS = g.me || {}, lane = meS.lane || {};
    const phase = s.phase || 'play';
    root.dataset.phase = phase;
    const tf = s.totalFrames || 3;
    root.style.setProperty('--pb', lane.color || '#38bdf8');
    root.style.setProperty('--pbtc', lane.textColor || '#111527');
    const ln = $('pbLaneName');
    if (ln) ln.innerHTML = `<i class="pb-dot"></i>${esc(lane.name || g.name)}${s.mode === 'team' ? ' <small>팀 레인</small>' : ''}`;
    setText('pbFrameTag', `FRAME ${Math.max(1, s.frame || 1)} / ${tf}`);
    const scEl = $('pbScores');
    if (scEl) {
      const html = bowlingScoresHtml(lane, s);
      if (scEl.dataset.html !== html) { scEl.innerHTML = html; scEl.dataset.html = html; }
    }
    const pm = $('pbPinMap');
    if (pm) {
      const html = bowlingPinMapHtml(lane.standing || [], lane.color);
      if (pm.dataset.html !== html) { pm.innerHTML = html; pm.dataset.html = html; }
    }
    setText('pbStandCount', lane.standingCount ?? 10);
    setText('pbBallTag', lane.frameDone ? '프레임 완료 ✓' : (lane.ball === 2 ? '2구 차례 · 스페어 도전!' : '1구 차례'));
    if (lane.lastRoll && lane.lastRoll.seq !== pbSeenSeq) {
      pbSeenSeq = lane.lastRoll.seq;
      pbShowRollFeedback(lane.lastRoll);
    }
    const ph = $('pbPhase');
    if (ph) {
      if (phase === 'countdown') {
        setText('pbPhaseTitle', `FRAME ${s.frame || 1} · 투구 준비!`);
        setText('pbPhaseSub', s.mode === 'team' ? '각 팀 레인에서 누구나 투구!' : '📱 폰을 꽉 잡고 기다려 주세요!');
        ph.classList.remove('between');
      } else if (phase === 'between') {
        const fin = (s.frame || 1) >= tf;
        setText('pbPhaseTitle', `FRAME ${s.frame} 완료!`);
        setText('pbPhaseSub', fin ? '결과 집계 중... 잠시만요!' : `잠시 후 FRAME ${(s.frame || 0) + 1} 시작! · 현재 ${lane.total ?? 0}점`);
        ph.classList.add('between');
      }
    }
    pbPaintMotionBtn();
    pbRefreshControls();
  }

  function bindBowling(g) {
    if (g.status !== 'running') return;
    const root = $('pbRoot'); if (!root) return;
    const meS = g.me || {}, lane = meS.lane || {};
    pbSeenSeq = (lane.lastRoll && lane.lastRoll.seq) || null;
    pbThrowPending = false;
    pbMotion.armed = false;
    updateBowling(g);
    const arena = $('pbArena');
    if (!arena) return;
    let drag = null;
    const fullDist = () => Math.max(120, arena.clientHeight * 0.66);
    function paintPreview() {
      if (!drag) return;
      const pct = Math.max(0, Math.min(1, drag.dy / fullDist()));
      const spin = Math.max(-1, Math.min(1, drag.dx / 70));
      const fill = $('pbPowerFill'), ball = $('pbSwipeBall'), arrow = $('pbAimArrow'), needle = $('pbSpinNeedle');
      if (fill) fill.style.width = (pct * 100).toFixed(1) + '%';
      setText('pbPowerPct', Math.round(pct * 100) + '%');
      if (ball) ball.style.transform = `translate(-50%,-50%) translate(${(spin * 26).toFixed(1)}px, ${(-pct * Math.max(80, arena.clientHeight - 110)).toFixed(1)}px) scale(${(1 + pct * .22).toFixed(2)})`;
      if (arrow) { arrow.style.opacity = pct > .05 ? 1 : .5; arrow.style.transform = `translateX(-50%) rotate(${(spin * 12).toFixed(1)}deg)`; arrow.style.height = (50 + pct * 95).toFixed(0) + 'px'; }
      if (needle) needle.style.left = (50 + spin * 46).toFixed(1) + '%';
      const pw = $('pbPower'); if (pw) pw.classList.toggle('sweet', pct >= .6);
    }
    function resetPreview() {
      const fill = $('pbPowerFill'), ball = $('pbSwipeBall'), needle = $('pbSpinNeedle'), arrow = $('pbAimArrow');
      if (fill) fill.style.width = '0%';
      setText('pbPowerPct', '0%');
      if (ball) ball.style.transform = 'translate(-50%,-50%)';
      if (needle) needle.style.left = '50%';
      if (arrow) { arrow.style.opacity = .5; arrow.style.transform = 'translateX(-50%)'; arrow.style.height = '50px'; }
      const pw = $('pbPower'); if (pw) pw.classList.remove('sweet');
      setText('pbArenaHint', '위로 쓸어올려 투구!');
    }
    arena.addEventListener('pointerdown', (e) => {
      if (e.pointerType === 'mouse' && e.button !== 0) return;
      if (pbMotion.armed) { toast('휘두르세요! (버튼을 누르면 스와이프로 전환)'); return; }
      if (!pbCanThrow()) { toast('지금은 투구할 수 없어요! 잠시만요'); return; }
      e.preventDefault();
      drag = { id: e.pointerId, sx: e.clientX, sy: e.clientY, dx: 0, dy: 0, t0: performance.now() };
      try { arena.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
      arena.classList.add('dragging');
      const fb = $('pbFeedback'); if (fb) fb.classList.remove('show');
      paintPreview();
    });
    arena.addEventListener('pointermove', (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      e.preventDefault();
      drag.dx = e.clientX - drag.sx;
      drag.dy = Math.max(0, drag.sy - e.clientY);
      paintPreview();
    });
    const endDrag = (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      if (e.cancelable) e.preventDefault();
      const d = drag; drag = null;
      arena.classList.remove('dragging');
      resetPreview();
      if (distTooSmall(d)) return;
      let power = Math.max(0, Math.min(1, d.dy / fullDist()));
      const dt = Math.max(1, performance.now() - d.t0);
      if (dt < 300 && d.dy / dt > 0.9) power = Math.min(1, power + 0.22);
      const spin = Math.max(-1, Math.min(1, d.dx / 70));
      pbEmitThrow(power, spin, 'swipe');
    };
    const distTooSmall = (d) => {
      if (d.dy < 26) { setText('pbArenaHint', '위로 길게 쓸어올려 투구!'); return true; }
      return false;
    };
    arena.addEventListener('pointerup', endDrag);
    arena.addEventListener('pointercancel', () => { drag = null; arena.classList.remove('dragging'); resetPreview(); });
    arena.addEventListener('contextmenu', (e) => e.preventDefault());
    const mb = $('pbMotionBtn');
    if (mb) mb.onclick = () => pbMotionTap();
  }

  /* ---- 🏃 100m 달리기 ---- */
  let spLocal = { dist: 0, remaining: 100, rank: null, foot: null, finished: false, finTime: null };
  function sprintView(g) {
    const s = g.state || {}, meS = g.me || {};
    if (g.status === 'countdown') {
      return `<div class="p-stage-view p-center p-sprint-count">
        <div class="p-emoji">🏃</div>
        <div class="p-big-num" id="pspCountNum">3</div>
        <div class="p-title">곧 출발!</div>
        <div class="p-sub">왼발·오른발 번갈아 톡톡!<br>같은 발 두 번은 제자리예요</div>
      </div>`;
    }
    if (g.status === 'running') {
      const dist = Math.min(100, Math.max(spLocal.dist, Number(meS.dist) || 0));
      const remain = Math.max(0, 100 - dist);
      const finished = spLocal.finished || meS.finished;
      return `<div class="p-stage-view p-sprint" id="pspRoot" style="--spc:${esc(meS.color || '#ff6b81')}">
        <div class="psp-top">
          <div class="psp-card"><span>내 순위</span><b id="pspRank">${meS.rank ?? '-'}<small>위</small></b></div>
          <div class="psp-card"><span>남은 거리</span><b><i id="pspRemain">${Math.round(remain)}</i><small>m</small></b></div>
        </div>
        <div class="psp-bar"><i id="pspFill" style="width:${Math.round(dist)}%"></i><span class="psp-run" id="pspDot" style="left:${Math.round(dist)}%">🏃</span><span class="psp-flag">🏁</span></div>
        <div class="psp-dist"><b id="pspDist">${Math.round(dist)}</b>m / 100m</div>
        <div class="psp-tip" id="pspTip">${finished ? '🏁 완주!' : '왼발·오른발 번갈아 톡톡!'}</div>
        <div class="psp-btns">
          <button class="psp-foot l" id="pspL" type="button" ${meS.canTap && !finished ? '' : 'disabled'}><b>L</b><small>왼발</small></button>
          <button class="psp-foot r" id="pspR" type="button" ${meS.canTap && !finished ? '' : 'disabled'}><b>R</b><small>오른발</small></button>
        </div>
        <div class="psp-top5" id="pspTop">${(s.top || []).slice(0, 5).map((r) => `<span class="psp-chip">${r.rank}위 ${esc(r.name)} <b>${Math.round(r.dist)}m</b></span>`).join('')}</div>
      </div>`;
    }
    const r = meS.result;
    if (!r) return `<div class="p-stage-view p-center"><div class="p-emoji">🏃</div><div class="p-title">100m 달리기 종료!</div><div class="p-sub">다음 게임에서 꼭 참여해 보세요!</div></div>`;
    const medals = { 1: '🥇', 2: '🥈', 3: '🥉' };
    return `<div class="p-stage-view p-center p-result-card">
      <div class="p-emoji">${medals[r.rank] || '🏃'}</div>
      <div class="p-title">100m 달리기 결과!</div>
      <div class="prc-main"><b>${r.rank}위</b> / 전체 ${s.liveTotal ?? 0}명</div>
      <div class="prc-breakdown"><span>${r.finished ? `완주 ${Number(r.finishTime || 0).toFixed(2)}초` : `${r.dist}m`}</span><span class="total">+${r.points}점 획득!</span></div>
      <div class="p-tip">최종 순위는 무대 화면에서 확인하세요 🏆</div>
    </div>`;
  }
  function bindSprint(g) {
    if (g.status !== 'running') return;
    const meS = g.me || {};
    spLocal = { dist: Number(meS.dist) || 0, remaining: Number(meS.remaining) ?? 100, rank: meS.rank ?? null, foot: meS.lastFoot || null, finished: !!meS.finished, finTime: meS.finishTime ?? null };
    const send = (foot, btn) => {
      const gg = state && state.game;
      if (!gg || gg.id !== 'sprint_100m' || gg.status !== 'running') return;
      const me = gg.me || {};
      if (!me.canTap || spLocal.finished) {
        if (me.isRep === false) toast(`👥 ${me.repName || '팀 대표'}님이 대표로 뛰고 있어요!`);
        return;
      }
      if (btn) { btn.classList.add('pressed'); clearTimeout(btn._t); btn._t = setTimeout(() => btn.classList.remove('pressed'), 70); }
      if (navigator.vibrate) { try { navigator.vibrate(6); } catch (e) { /* ignore */ } }
      socket.emit('player:input', { type: 'tap', foot }, (res) => {
        if (!state || !state.game || state.game.id !== 'sprint_100m' || !res) return;
        if (res.ok) {
          spLocal.dist = Number(res.dist) || spLocal.dist;
          spLocal.remaining = Number(res.remaining) ?? spLocal.remaining;
          spLocal.rank = res.rank ?? spLocal.rank;
          spLocal.foot = res.foot;
          if (res.finished) { spLocal.finished = true; spLocal.finTime = res.finishTime; }
          paintSprint();
        } else if (res.error === 'same_foot') {
          const tip = $('pspTip');
          if (tip) { tip.textContent = '✋ 같은 발은 제자리! 반대 발을 눌러요'; tip.classList.add('bad'); setTimeout(() => tip.classList.remove('bad'), 450); }
          if (navigator.vibrate) { try { navigator.vibrate([14, 30, 14]); } catch (e) { /* ignore */ } }
        } else if (res.error === 'too_fast') {
          const tip = $('pspTip'); if (tip) tip.textContent = '😅 살짝 천천히!';
        } else if (res.error === 'finished') {
          spLocal.finished = true; spLocal.finTime = res.finishTime ?? spLocal.finTime; paintSprint();
        } else if (res.message) toast(res.message);
      });
    };
    const L = $('pspL'), R = $('pspR');
    if (L) L.addEventListener('pointerdown', (e) => { e.preventDefault(); send('L', L); });
    if (R) R.addEventListener('pointerdown', (e) => { e.preventDefault(); send('R', R); });
    [L, R].forEach((b) => { if (b) b.addEventListener('contextmenu', (e) => e.preventDefault()); });
    paintSprint();
  }
  function paintSprint() {
    const gg = state && state.game; if (!gg || gg.id !== 'sprint_100m') return;
    const me = gg.me || {};
    const dist = Math.max(0, Math.min(100, spLocal.dist));
    setText('pspDist', Math.round(dist));
    setText('pspRemain', Math.round(Math.max(0, 100 - dist)));
    if (spLocal.rank != null) { const r = $('pspRank'); if (r) r.innerHTML = `${spLocal.rank}<small>위</small>`; }
    const fill = $('pspFill'); if (fill) fill.style.width = dist + '%';
    const dot = $('pspDot'); if (dot) dot.style.left = dist + '%';
    const next = (spLocal.foot || me.lastFoot) === 'L' ? 'R' : 'L';
    const L = $('pspL'), R = $('pspR');
    if (L) { L.classList.toggle('next', next === 'L' && !spLocal.finished); L.disabled = spLocal.finished || me.canTap === false; }
    if (R) { R.classList.toggle('next', next === 'R' && !spLocal.finished); R.disabled = spLocal.finished || me.canTap === false; }
    const tip = $('pspTip');
    if (tip) {
      if (spLocal.finished) tip.textContent = `🏁 완주! ${spLocal.finTime != null ? Number(spLocal.finTime).toFixed(2) + '초' : ''}`;
      else if (me.isRep === false) tip.textContent = `👥 ${me.repName || '팀 대표'}님이 대표로 뛰는 중!`;
      else tip.textContent = next === 'L' ? '다음은 왼발 👈' : '다음은 오른발 👉';
    }
  }

  /* ---- 🏹 양궁 ---- */
  let arDrag = null;
  let arRaf = null;
  function archeryView(g) {
    const s = g.state || {}, meS = g.me || {};
    if (g.status === 'running') {
      const wind = s.wind || { speed: 0, dir: 1, cells: 0, label: '바람 없음', correctLabel: '바람 없음' };
      const arrowsLeft = meS.arrowsLeft ?? 0;
      const tip = !meS.inRace ? '이번 양궁에 출전하지 않았어요'
        : meS.isRep === false ? `👥 ${esc(meS.repName || '팀 대표')}님이 대표로 쏘는 중!`
        : arrowsLeft === 0 ? '🏹 이번 세트 화살을 다 쐈어요! 다음 세트를 기다려요'
        : '화면을 꾹 눌러 활을 당기고, 옆으로 밀어 조준한 뒤 손을 떼서 발사!';
      return `<div class="p-stage-view p-archery" id="parRoot">
        <div class="par-top">
          <div class="par-card"><span>내 점수</span><b id="parScore">${meS.score ?? 0}<small>점</small></b></div>
          <div class="par-card"><span>세트</span><b><span id="parSet">${s.round || 1}</span><small>/${s.sets || 3}</small></b></div>
          <div class="par-card"><span>남은 화살</span><b id="parArrows">${arrowsLeft}<small>발</small></b></div>
        </div>
        <div class="par-wind"><span id="parWind">🏴 바람 ${esc(wind.label)} · <b>${esc(wind.correctLabel)}</b></span><small id="parWindT">바람 1m/s = 한 칸</small></div>
        <div class="par-aim-wrap" id="parArea">
          <div class="par-target"><i class="r5"></i><i class="r4"></i><i class="r3"></i><i class="r2"></i><i class="r1"></i><span class="par-cross"></span></div>
          <span class="par-marker" id="parMarker">⊕</span>
          <span class="par-aimtext" id="parAimText">꾹 눌러 시작</span>
          <span class="par-pull" id="parPull"><i></i></span>
        </div>
        <div class="par-shots" id="parShots">${(meS.shots || []).slice(-8).map((x) => `<span class="par-shot ${x.x10 ? 'x10' : ''}">${x.x10 ? 'X10' : x.score + '점'}</span>`).join('')}</div>
        <div class="par-tip" id="parTip">${tip}</div>
        <div class="par-live">${(s.live || []).slice(0, 5).map((r) => `<span class="psp-chip">${r.rank}위 ${esc(r.name)} <b>${Math.round(r.score)}점</b></span>`).join('')}</div>
      </div>`;
    }
    const r = meS.result;
    if (!r) return `<div class="p-stage-view p-center"><div class="p-emoji">🏹</div><div class="p-title">양궁 종료!</div><div class="p-sub">다음 게임에서 꼭 참여해 보세요!</div></div>`;
    const medals = { 1: '🥇', 2: '🥈', 3: '🥉' };
    return `<div class="p-stage-view p-center p-result-card">
      <div class="p-emoji">${medals[r.rank] || '🏹'}</div>
      <div class="p-title">양궁 결과!</div>
      <div class="prc-main"><b>${r.rank}위</b> / 전체 ${s.liveTotal ?? 0}명</div>
      <div class="prc-breakdown"><span>합계 ${r.score}점 (${(r.breakdown || []).join(' · ')})</span><span class="total">+${r.points}점 획득!</span></div>
      <div class="p-tip">최종 순위는 무대 화면에서 확인하세요 🏆</div>
    </div>`;
  }
  function arPaintAim() {
    const marker = $('parMarker'), txt = $('parAimText'), pullEl = $('parPull');
    const gg = state && state.game;
    if (!marker || !gg) return;
    const wind = (gg.state || {}).wind || { cells: 0 };
    const area = $('parArea');
    const aw = area ? area.clientWidth : 320;
    const cellPx = aw / 11;
    if (!arDrag) {
      marker.style.left = '50%';
      marker.classList.remove('drawing');
      if (txt) txt.textContent = '꾹 눌러 시작';
      if (pullEl) pullEl.style.setProperty('--pull', '0');
      return;
    }
    const cells = arDrag.cells;
    marker.style.left = (50 + cells * cellPx / aw * 100) + '%';
    marker.classList.add('drawing');
    const preview = Math.max(0, 10 - Math.abs(cells + (wind.cells || 0)));
    const dirTxt = cells === 0 ? '정중앙' : (cells < 0 ? `왼쪽 ${-cells}칸` : `오른쪽 ${cells}칸`);
    if (txt) txt.textContent = `${dirTxt} 조준 · 예상 ${preview}점${preview === 10 ? ' 🎯' : ''}`;
    if (pullEl) pullEl.style.setProperty('--pull', arDrag.pull.toFixed(2));
  }
  function bindArchery(g) {
    if (g.status !== 'running') return;
    const area = $('parArea');
    if (!area) return;
    const meS = g.me || {};
    const can = !!meS.canShoot;
    const windCells = ((g.state || {}).wind || {}).cells || 0;
    const finishDrag = (e) => {
      if (!arDrag || (e && arDrag.id !== e.pointerId)) return;
      const d = arDrag; arDrag = null;
      try { area.releasePointerCapture(d.id); } catch (err) { /* ignore */ }
      arPaintAim();
      const gg = state && state.game;
      if (!gg || gg.id !== 'archery' || gg.status !== 'running') return;
      const elapsed = performance.now() - d.startedAt;
      if (elapsed < 140) { toast('화면을 꾹 눌러 활시위를 당겨 주세요!'); return; }
      const pull = Math.max(0.25, Math.min(1, elapsed / 700));
      const aim = d.cells;
      socket.emit('player:input', { type: 'shoot', aim, pull }, (res) => {
        if (!state || !state.game || state.game.id !== 'archery' || !res) return;
        if (res.ok) {
          toast(res.x10 ? '🎯 X10! 10점!!' : `🏹 ${res.score}점! (바람 ${res.wind > 0 ? '+' : ''}${res.wind}칸)`);
          if (navigator.vibrate) { try { navigator.vibrate(res.x10 ? [30, 40, 30] : 12); } catch (err) { /* ignore */ } }
          const sh = $('parShots');
          if (sh) sh.insertAdjacentHTML('beforeend', `<span class="par-shot ${res.x10 ? 'x10' : ''}">${res.x10 ? 'X10' : res.score + '점'}</span>`);
          setText('parScore', res.total);
          const sc = $('parScore'); if (sc) sc.innerHTML = `${res.total}<small>점</small>`;
          const ar = $('parArrows'); if (ar) ar.innerHTML = `${res.arrowsLeft}<small>발</small>`;
          const tip = $('parTip');
          if (tip && res.arrowsLeft === 0) tip.textContent = '🏹 이번 세트 화살을 다 쐈어요! 다음 세트를 기다려요';
        } else if (res.message) toast(res.message);
      });
    };
    area.addEventListener('pointerdown', (e) => {
      e.preventDefault();
      const gg = state && state.game;
      if (!gg || gg.id !== 'archery' || gg.status !== 'running') return;
      const me = gg.me || {};
      if (!me.canShoot) {
        if (me.isRep === false) toast(`👥 ${me.repName || '팀 대표'}님이 대표로 쏘고 있어요!`);
        else if ((me.arrowsLeft ?? 0) === 0) toast('이번 세트 화살을 다 쐈어요!');
        return;
      }
      arDrag = { id: e.pointerId, startX: e.clientX, cells: 0, pull: 0.25, startedAt: performance.now() };
      try { area.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
      if (navigator.vibrate) { try { navigator.vibrate(8); } catch (err) { /* ignore */ } }
    });
    area.addEventListener('pointermove', (e) => {
      if (!arDrag || arDrag.id !== e.pointerId) return;
      const aw = area.clientWidth || 320, cellPx = aw / 11;
      arDrag.cells = Math.max(-9, Math.min(9, Math.round((e.clientX - arDrag.startX) / cellPx)));
    });
    area.addEventListener('pointerup', finishDrag);
    area.addEventListener('pointercancel', finishDrag);
    area.addEventListener('contextmenu', (e) => e.preventDefault());
    if (arRaf) cancelAnimationFrame(arRaf);
    const loop = () => {
      const el = $('parArea');
      if (!el || !el.isConnected) { arRaf = null; return; }
      if (arDrag) {
        arDrag.pull = Math.max(0.25, Math.min(1, (performance.now() - arDrag.startedAt) / 700));
        arPaintAim();
      }
      arRaf = requestAnimationFrame(loop);
    };
    arRaf = requestAnimationFrame(loop);
    void can; void windCells;
  }

  /* ---- 🧠 반짝 기억 ---- */
  let flRaf = null;
  function flashView(g) {
    const s = g.state || {}, meS = g.me || {};
    if (g.status === 'running') {
      const seqLen = s.seqLen || (s.seq || []).length || 2;
      const alive = meS.alive !== false && meS.inRace !== false;
      const doneNow = !!meS.doneNow;
      const phase = s.phase;
      const statusTxt = !alive ? '😵 탈락! 다른 참가자를 응원해요'
        : phase === 'show' ? '👀 순서를 잘 기억하세요!'
        : doneNow ? '✅ 완료! 다음 단계 준비 중…'
        : '✋ 순서대로 따라 누르세요!';
      return `<div class="p-stage-view p-flash" id="pflRoot">
        <div class="par-top">
          <div class="par-card"><span>내 단계</span><b id="pflLevel">${meS.reached ?? 0}<small>단계</small></b></div>
          <div class="par-card"><span>단계</span><b><span id="pflRound">${s.round || 1}</span><small>/${s.totalRounds || 12}</small></b></div>
          <div class="par-card"><span>내 순위</span><b id="pflRank">${meS.rank ?? '-'}<small>위</small></b></div>
        </div>
        <div class="pfl-status" id="pflStatus">${statusTxt}</div>
        <div class="pfl-dots" id="pflDots">${Array.from({ length: seqLen }).map((_, i) => `<i class="${i < (meS.progress || 0) ? 'on' : ''}"></i>`).join('')}</div>
        <div class="pfl-grid" id="pflGrid">
          <button class="pfl-btn red" data-color="red" type="button"><b>●</b></button>
          <button class="pfl-btn yellow" data-color="yellow" type="button"><b>●</b></button>
          <button class="pfl-btn green" data-color="green" type="button"><b>●</b></button>
          <button class="pfl-btn blue" data-color="blue" type="button"><b>●</b></button>
        </div>
        <div class="par-tip" id="pflTip">${!meS.inRace ? '이번 게임에 참여하지 않았어요' : !alive ? '도달한 단계가 기록으로 남아요!' : '틀리면 탈락! 도달한 단계가 점수'}</div>
        <div class="par-live">${(s.top || []).slice(0, 5).map((r) => `<span class="psp-chip">${r.rank}위 ${esc(r.name)} <b>${r.level}단계</b></span>`).join('')}</div>
      </div>`;
    }
    const r = meS.result;
    if (!r) return `<div class="p-stage-view p-center"><div class="p-emoji">🧠</div><div class="p-title">반짝 기억 종료!</div><div class="p-sub">다음 게임에서 꼭 참여해 보세요!</div></div>`;
    const medals = { 1: '🥇', 2: '🥈', 3: '🥉' };
    return `<div class="p-stage-view p-center p-result-card">
      <div class="p-emoji">${medals[r.rank] || '🧠'}</div>
      <div class="p-title">반짝 기억 결과!</div>
      <div class="prc-main"><b>${r.rank}위</b> · <b>${r.level}단계</b></div>
      <div class="prc-breakdown"><span>도달 ${r.level}단계 × 10점 + 순위 보너스</span><span class="total">+${r.points}점 획득!</span></div>
      <div class="p-tip">최종 순위는 무대 화면에서 확인하세요 🏆</div>
    </div>`;
  }
  function bindFlash(g) {
    if (g.status !== 'running') return;
    const grid = $('pflGrid');
    if (!grid) return;
    grid.querySelectorAll('.pfl-btn').forEach((btn) => {
      btn.addEventListener('pointerdown', (e) => {
        e.preventDefault();
        const gg = state && state.game;
        if (!gg || gg.id !== 'flash_memory' || gg.status !== 'running') return;
        const ss = gg.state || {}, me = gg.me || {};
        if (ss.phase !== 'input') { toast('반짝이는 순서를 먼저 잘 보세요 👀'); return; }
        if (!me.inRace) return;
        if (!me.alive) { toast('아쉽지만 탈락했어요!'); return; }
        if (me.doneNow) { toast('이미 이번 단계 완료! 잠시만요'); return; }
        const color = btn.dataset.color;
        btn.classList.add('hit'); setTimeout(() => btn.classList.remove('hit'), 160);
        if (navigator.vibrate) { try { navigator.vibrate(8); } catch (err) { /* ignore */ } }
        socket.emit('player:input', { type: 'press', color }, (res) => {
          if (!state || !state.game || state.game.id !== 'flash_memory' || !res) return;
          if (res.ok) {
            const dots = $('pflDots');
            if (dots) dots.querySelectorAll('i').forEach((d, i) => d.classList.toggle('on', i < (res.progress || 0)));
            if (res.done) {
              const lv = $('pflLevel'); if (lv) lv.innerHTML = `${res.level}<small>단계</small>`;
              const st = $('pflStatus'); if (st) st.textContent = '✅ 완료! 다음 단계 준비 중…';
              toast(`🎉 +1단계! (${res.level}단계)`);
            }
          } else if (res.error === 'wrong') {
            const st = $('pflStatus'); if (st) st.textContent = '😵 순서가 틀렸어요! 탈락';
            toast('아쉽다! 순서가 틀렸어요');
            if (navigator.vibrate) { try { navigator.vibrate([40, 60, 40]); } catch (err) { /* ignore */ } }
          } else if (res.message) toast(res.message);
        });
      });
      btn.addEventListener('contextmenu', (e) => e.preventDefault());
    });
    if (flRaf) cancelAnimationFrame(flRaf);
    const loop = () => {
      const root = $('pflRoot');
      if (!root || !root.isConnected) { flRaf = null; return; }
      const gg = state && state.game;
      if (gg && gg.id === 'flash_memory' && gg.status === 'running') {
        const ss = gg.state || {};
        const btns = root.querySelectorAll('.pfl-btn');
        const me = gg.me || {};
        const disabled = ss.phase !== 'input' || !me.alive || me.doneNow || !me.inRace;
        btns.forEach((b) => { b.classList.toggle('off', disabled); });
        btns.forEach((b) => b.classList.remove('lit'));
        if (ss.phase === 'show') {
          const seq = ss.seq || [];
          const idx = Math.floor((serverNow() - (ss.showStartsAt || 0)) / (ss.itemMs || 520));
          if (idx >= 0 && idx < seq.length) {
            const b = root.querySelector(`.pfl-btn[data-color="${seq[idx]}"]`);
            if (b) b.classList.add('lit');
          }
        }
        const st = $('pflStatus');
        if (st) {
          let txt;
          if (me.alive === false || me.inRace === false) txt = me.inRace ? '😵 탈락! 다른 참가자를 응원해요' : '이번 게임에 참여하지 않았어요';
          else if (ss.phase === 'show') txt = '👀 순서를 잘 기억하세요!';
          else if (me.doneNow) txt = '✅ 완료! 다음 단계 준비 중…';
          else txt = '✋ 순서대로 따라 누르세요!';
          if (st.textContent !== txt) st.textContent = txt;
        }
      }
      flRaf = requestAnimationFrame(loop);
    };
    flRaf = requestAnimationFrame(loop);
  }
  function tickArchery(g) {
    const s = g.state || {}, meS = g.me || {};
    const now = serverNow();
    const remainSet = s.setEndsAt ? Math.max(0, (s.setEndsAt - now) / 1000) : 0;
    setText('parWindT', `바람 1m/s = 한 칸 · 이번 세트 ${remainSet.toFixed(1)}초`);
    setText('parSet', s.round ?? 1);
    if (meS.score != null) { const sc = $('parScore'); if (sc) sc.innerHTML = `${meS.score}<small>점</small>`; }
    const ar = $('parArrows'); if (ar) ar.innerHTML = `${meS.arrowsLeft ?? 0}<small>발</small>`;
    const wind = s.wind; const wEl = $('parWind');
    if (wind && wEl) wEl.innerHTML = `🏴 바람 ${esc(wind.label)} · <b>${esc(wind.correctLabel)}</b>`;
  }

  /* ---- Generic plugin game ---- */
  function genericView(g) {
    return `<div class="p-stage-view p-generic">
      <div class="pg-headline" id="pgHeadline"></div>
      <div class="pg-big" id="pgBig"></div>
      <div class="pg-message" id="pgMessage"></div>
      <button class="pg-action hidden" id="pgAction" type="button"></button>
    </div>`;
  }

  function bindGeneric(g) {
    const btn = $('pgAction');
    if (!btn) return;
    btn.onclick = () => {
      const meS = (state.game && state.game.me) || {};
      btn.disabled = true;
      socket.emit('player:input', { type: meS.actionType || 'poke' }, (res) => {
        btn.disabled = false;
        if (res && res.ok) {
          if (res.points) showGain(res.points);
          if (res.already) toast('이미 참여했어요!');
        } else if (res && res.message) toast(res.message);
      });
    };
  }

  function updateGenericView(g) {
    const s = g.state || {};
    const meS = g.me || {};
    const set = (id, v) => { const el = $(id); if (el && v != null && el.textContent !== String(v)) el.textContent = String(v); };
    set('pgHeadline', s.headline || `${g.emoji} ${g.name}`);
    set('pgBig', meS.big || s.big || '');
    set('pgMessage', s.message || '');
    const btn = $('pgAction');
    if (btn) {
      const label = meS.actionLabel || (meS.actionType ? '참여하기' : '');
      if (label) {
        btn.classList.remove('hidden');
        btn.textContent = label;
        btn.disabled = !!meS.pressed;
      } else {
        btn.classList.add('hidden');
      }
    }
  }

  function doneCard(emoji, title, sub) {
    const y = state.you || {};
    return `<div class="p-stage-view p-center p-result-card">
      <div class="p-emoji">${emoji}</div>
      <div class="p-title">${title}</div>
      <div class="prc-main">내 점수 <b>${y.score ?? 0}</b>점 · <b>${y.rank ?? '-'}위</b></div>
      <div class="p-tip">${sub || ''}</div>
    </div>`;
  }

  /* ------------------------------------------------- update stage dynamic */
  function updatePlayStage() {
    const g = state.game;
    if (!g) return;
    const s = g.state || {};
    const meS = g.me || {};

    if (g.status === 'idle') {
      if (g.id === 'kart_race') updateKartIdle(g);
      return;
    }

    if (g.id === 'tap_rush') {
      if (g.status === 'running') {
        const meS2 = g.me || {};
        const goal = Number(s.goal) || 200;
        if (meS2.finished && !ptFinished) markKayakFinished(meS2.finishTime);
        else if (!ptFinished) localTaps = Math.max(localTaps, Math.min(goal, Number(meS2.distance) || 0));
        if (ptKayak && meS2.color) ptKayak.color = meS2.color;
        if (ptKayak && meS2.rank != null) ptKayak.localRank = meS2.rank;
        renderKayakTop(g);
        renderKayakLive(g);
      }
      tickPlayTimers();
      return;
    }
    if (g.id === 'ox_quiz') { tickPlayTimers(); return; }
    if (g.id === 'chosung_quiz') {
      if (g.status === 'question' && !meS.solved) {
        const st = $('pcStatus');
        if (st) st.textContent = `✅ 정답자 ${s.solvedCount ?? 0}명`;
        const sol = $('pcTopSolvers');
        if (sol) sol.innerHTML = (s.topSolvers || []).map((x) => `<span class="pcs-chip small">${x.rank}등 ${esc(x.nickname)}</span>`).join('');
      }
      tickPlayTimers();
      return;
    }
    if (g.id === 'lucky_draw') return;
    if (g.id === 'balloon_pop') {
      if (g.status === 'running') {
        localPumps = Math.max(localPumps, meS.pumps || 0);
        setText('pbMyPumps', localPumps);
        const pct = Math.max(0, Math.min(100, Number(s.pressure) || 0));
        setText('pbPct', Math.round(pct));
        setText('pbTotal', s.totalPumps ?? 0);
        setText('pbTarget', s.target ?? 0);
        const fill = $('pbGaugeFill');
        if (fill) fill.style.width = pct + '%';
        const btn = $('pbPumpBtn');
        if (btn) btn.classList.toggle('hot', pct >= 80);
        const tl = $('pbTeamLine');
        if (tl) {
          tl.innerHTML = (meS.teamName && meS.teamPumps != null)
            ? `<span class="pb-team-badge">${esc(meS.teamName)}</span> 우리 팀 기여 <b>${meS.teamPumps}</b>회 💨`
            : '';
        }
      }
      tickPlayTimers();
      return;
    }
    if (g.id === 'blind_timer') { tickPlayTimers(); return; }
    if (g.id === 'color_reflex') { tickPlayTimers(); return; }
    if (g.id === 'lucky_run') {
      if (g.status === 'running') {
        setText('plrRank', meS.rankNow ?? '-');
        const pct = Math.max(0, Math.min(100, Number(meS.progressPct) || 0));
        setText('plrPct', pct);
        const r = $('plrRunner');
        if (r) r.style.left = (4 + pct * 0.9).toFixed(1) + '%';
        const live = $('plrLive');
        if (live) {
          live.innerHTML = (s.liveTop || []).map((x, i) => `<span class="plrl-item">${i + 1}위 ${esc(x.nickname)} <b>${x.progressPct}%</b></span>`).join('');
        }
      }
      return;
    }
    if (g.id === 'call_puppy') {
      if (g.status === 'measuring') {
        setText('pcpScore', meS.score ?? 0);
        setText('pcpRank', meS.rankNow ?? '-');
      }
      tickPlayTimers();
      return;
    }
    if (g.id === 'kart_race') {
      if (g.status === 'idle') { updateKartIdle(g); return; }
      if (g.status === 'running') {
        setText('pkrRank', meS.rankNow ? meS.rankNow + '위' : '-');
        const pct = Math.max(0, Math.min(100, Number(meS.progressPct) || 0));
        setText('pkrPct', Math.round(pct));
        const kart = $('pkrKart');
        if (kart) {
          if (Number.isFinite(meS.lane)) kart.style.left = (16.7 + meS.lane * 33.3).toFixed(1) + '%';
          updateRoad(s,meS);
        }
        setText('pkrGaugePct', Math.round(Number(meS.cheerGauge) || 0));
        const gf = $('pkrGaugeFill');
        if (gf) gf.style.width = Math.max(0, Math.min(100, Number(meS.cheerGauge) || 0)) + '%';
        setText('pkrCheers', meS.cheers || 0);
        tickPlayTimers();
      }
      return;
    }
    if (g.id === 'sprint_100m') {
      if (g.status === 'running') {
        const d = Number(meS.dist) || 0;
        if (d > spLocal.dist) spLocal.dist = d;
        if (meS.finished && !spLocal.finished) { spLocal.finished = true; spLocal.finTime = meS.finishTime ?? spLocal.finTime; }
        if (meS.rank != null) spLocal.rank = meS.rank;
        paintSprint();
        const top = $('pspTop');
        if (top) top.innerHTML = (s.top || []).slice(0, 5).map((r) => `<span class="psp-chip">${r.rank}위 ${esc(r.name)} <b>${Math.round(r.dist)}m</b></span>`).join('');
        tickPlayTimers();
      }
      return;
    }
    if (g.id === 'archery') { tickArchery(g); tickPlayTimers(); return; }
    if (g.id === 'flash_memory') {
      if (g.status === 'running') {
        const lv = $('pflLevel'); if (lv) lv.innerHTML = `${meS.reached ?? 0}<small>단계</small>`;
        const rn = $('pflRound'); if (rn) rn.textContent = s.round ?? 1;
        const rk = $('pflRank'); if (rk) rk.innerHTML = `${meS.rank ?? '-'}<small>위</small>`;
        const dots = $('pflDots');
        if (dots) dots.querySelectorAll('i').forEach((d, i) => d.classList.toggle('on', i < (meS.progress || 0)));
      }
      tickPlayTimers();
      return;
    }
    if (g.id === 'bowling') {
      if (g.status === 'running') updateBowling(g);
      return;
    }
    if (g.id === 'snowball_fight') {
      if (g.status === 'running') {
        setText('psbHits', meS.hits || 0);
        setText('psbSuperHits', meS.superHits || 0);
        setText('psbThrows', meS.throws || 0);
        setText('psbScore', meS.points || 0);
        setText('psbRank', meS.rankNow ?? '-');
        tickPlayTimers();
      }
      return;
    }
    updateGenericView(g);
  }

  /* ------------------------------------------------------ timers (phone) */
  function tickPlayTimers() {
    if (!state || !state.game) return;
    const g = state.game;
    const s = g.state || {};
    const now = serverNow();

    if (g.id === 'tap_rush') {
      if (g.status === 'countdown' && s.countdownEndsAt) {
        const n = Math.max(1, Math.ceil((s.countdownEndsAt - now) / 1000));
        const el = $('ptCountdownNum');
        if (el && el.textContent !== String(n)) el.textContent = n;
      }
    } else if (g.id === 'ox_quiz' && g.status === 'question' && s.endsAt) {
      const total = (s.questionTime || 15) * 1000;
      const remain = Math.max(0, s.endsAt - now);
      const t = $('poTimer'); if (t) { t.textContent = Math.ceil(remain / 1000) + '초'; t.classList.toggle('warn', remain < 5000); }
      const f = $('poTimerFill'); if (f) {
        f.style.width = Math.max(0, Math.min(100, remain / total * 100)) + '%';
        f.classList.toggle('warn', remain < 5000);
      }
    } else if (g.id === 'chosung_quiz' && g.status === 'question' && s.endsAt) {
      const total = (s.questionTime || 20) * 1000;
      const remain = Math.max(0, s.endsAt - now);
      const t = $('pcTimer'); if (t) { t.textContent = Math.ceil(remain / 1000) + '초'; t.classList.toggle('warn', remain < 5000); }
      const f = $('pcTimerFill'); if (f) {
        f.style.width = Math.max(0, Math.min(100, remain / total * 100)) + '%';
        f.classList.toggle('warn', remain < 5000);
      }
    } else if (g.id === 'balloon_pop' && g.status === 'countdown' && s.countdownEndsAt) {
      const n = Math.max(1, Math.ceil((s.countdownEndsAt - now) / 1000));
      const el = $('pbCountNum');
      if (el && el.textContent !== String(n)) el.textContent = n;
    } else if (g.id === 'blind_timer') {
      if (g.status === 'countdown' && s.countdownEndsAt) {
        const n = Math.max(1, Math.ceil((s.countdownEndsAt - now) / 1000));
        const el = $('ptbCountNum');
        if (el && el.textContent !== String(n)) el.textContent = n;
      } else if (g.status === 'running' && s.startedAt) {
        const clock = $('pbtClock');
        const note = $('pbtNote');
        if (clock) {
          const elapsed = now - s.startedAt;
          const showMs = (s.showTime || 3) * 1000;
          if (elapsed < showMs) {
            clock.textContent = (elapsed / 1000).toFixed(2);
            if (clock.classList.contains('masked')) clock.classList.remove('masked');
            if (note) note.textContent = '타이머가 곧 사라져요! 👀';
          } else if (!clock.classList.contains('masked')) {
            clock.textContent = '??.??';
            clock.classList.add('masked');
            if (note) note.textContent = '머릿속으로 10초를 세세요! 🤫';
          }
        }
      }
    } else if (g.id === 'call_puppy' && g.status === 'measuring') {
      const remain = Math.max(0, (s.endsAt || now) - now);
      const t = $('pcpTimer');
      if (t) t.textContent = (remain / 1000).toFixed(1);
      if (puppyMicState !== 'on' && puppyLevel > 0) puppySetMeter(puppyLevel - 4);
    } else if (g.id === 'kart_race' && g.status === 'running') {
      const remain = Math.max(0, (s.endsAt || now) - now);
      setText('pkrTimer', (remain / 1000).toFixed(1));
      const f = $('pkrTimerFill');
      if (f) {
        const total = s.raceLimitMs || 24000;
        f.style.width = Math.max(0, Math.min(100, remain / total * 100)) + '%';
        f.classList.toggle('warn', remain < 4000);
      }
      const meS = g.me || {};
      const pct = Math.max(0, Math.min(100, Number(meS.progressPct) || 0));
      const kart = $('pkrKart');
      if (kart) {
        if (Number.isFinite(meS.lane)) kart.style.left = (16.7 + meS.lane * 33.3).toFixed(1) + '%';
        updateRoad(s,meS);
      }
    } else if (g.id === 'snowball_fight' && g.status === 'running') {
      const remain = Math.max(0, (s.endsAt || now) - now);
      const t = $('psbTimer');
      if (t) t.textContent = (remain / 1000).toFixed(1);
      const f = $('psbTimerFill');
      if (f) {
        f.style.width = Math.max(0, Math.min(100, remain / ((s.duration || 20) * 1000) * 100)) + '%';
        f.classList.toggle('warn', remain < 5000);
      }
    }
    if (g.id === 'sprint_100m' && g.status === 'countdown' && s.countdownEndsAt) {
      const n = Math.max(1, Math.ceil((s.countdownEndsAt - now) / 1000));
      const el = $('pspCountNum');
      if (el && el.textContent !== String(n)) el.textContent = n;
    }
    if (g.id === 'archery' && g.status === 'running') tickArchery(g);
    if (g.id === 'bowling') bowlingTick();
  }

  /* ------------------------------------------------------------- danmaku */
  function renderDanmakuBar() {
    const enabled = state.danmakuEnabled !== false;
    const en = $('dmEnabled');
    if (en) en.textContent = enabled ? '' : '🔇 지금은 MC가 탄막을 꺼 두었어요';
    if (enabled && state.danmakuCooldownRemaining > 0) {
      dmCooldownEnd = Math.max(dmCooldownEnd, Date.now() + state.danmakuCooldownRemaining * 1000);
    }
    updateCooldownUI();
  }

  function updateDmCount() {
    const input = $('dmInput');
    $('dmCount').textContent = `${input.value.length}/30`;
  }

  function sendDanmaku() {
    if (!state) return;
    const input = $('dmInput');
    const text = input.value.trim();
    if (!text) { toast('보낼 메시지를 입력해 주세요'); input.focus(); return; }
    if (Date.now() < dmCooldownEnd) { toast('잠깐! 2초에 한 번만 보낼 수 있어요 😄'); return; }
    const btn = $('dmSend');
    btn.disabled = true;
    socket.emit('player:danmaku', { text }, (res) => {
      if (res && res.ok) {
        input.value = '';
        updateDmCount();
        startCooldown((state && state.danmakuCooldown) || 2);
        toast('📣 전송 완료! 무대 화면을 확인하세요');
      } else if (res) {
        if (res.retryIn) startCooldown(res.retryIn);
        toast(res.message || '전송할 수 없어요');
        btn.disabled = Date.now() < dmCooldownEnd;
      } else {
        toast('전송 실패! 다시 시도해 주세요');
        btn.disabled = false;
      }
    });
  }

  function startCooldown(sec) {
    dmCooldownEnd = Math.max(dmCooldownEnd, Date.now() + Math.max(0, sec) * 1000);
    updateCooldownUI();
  }

  function updateCooldownUI() {
    const remain = Math.max(0, dmCooldownEnd - Date.now());
    const el = $('dmCooldown');
    const btn = $('dmSend');
    if (remain > 0.05) {
      if (el) el.textContent = `⏳ ${remain.toFixed(1)}초 후 전송`;
      if (btn) btn.disabled = true;
    } else {
      if (el) el.textContent = '';
      if (btn) btn.disabled = false;
    }
  }

  /* ------------------------------------------------------------- extras */
  function setText(id, v) { const el = $(id); if (el) el.textContent = String(v); }

  function toast(text) {
    const t = $('toast');
    if (!t) return;
    t.textContent = text;
    t.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.remove('show'), 2200);
  }

  function showGain(amount) {
    const el = $('gainPop');
    if (!el || !amount) return;
    el.textContent = `+${amount}점`;
    el.classList.remove('show');
    void el.offsetWidth;
    el.classList.add('show');
  }

  const CONFETTI_COLORS = ['#ffd166', '#ff6b6b', '#4ecdc4', '#a78bfa', '#f472b6', '#60a5fa', '#bef264', '#fb923c'];
  function burstConfetti() {
    const layer = $('confetti');
    if (!layer) return;
    for (let i = 0; i < 48; i++) {
      const el = document.createElement('div');
      el.className = 'confetti-piece';
      el.style.left = Math.random() * 100 + '%';
      el.style.background = CONFETTI_COLORS[i % CONFETTI_COLORS.length];
      el.style.animationDuration = (1.8 + Math.random() * 1.8) + 's';
      el.style.animationDelay = (Math.random() * 0.5) + 's';
      layer.appendChild(el);
      setTimeout(() => el.remove(), 4400);
    }
  }

  /* --------------------------------------------------------------- boot */
  function boot() {
    initJoin();
    connectSocket();
    $('dmInput').addEventListener('input', updateDmCount);
    $('dmInput').addEventListener('keydown', (e) => {
      if (e.isComposing || e.keyCode === 229) return;   // 한글 조합 중 Enter는 글자 확정용
      if (e.key === 'Enter') { e.preventDefault(); sendDanmaku(); }
    });
    $('dmSend').addEventListener('click', sendDanmaku);

    // 팀전: 상단 팀 배지/버튼을 누르면 내 팀 선택 시트가 열림
    $('teamPickBtn').addEventListener('click', openTeamSheet);
    $('teamSheetClose').addEventListener('click', closeTeamSheet);
    $('teamSheet').addEventListener('click', (e) => { if (e.target === $('teamSheet')) closeTeamSheet(); });
    $('teamSheetGrid').addEventListener('click', (e) => {
      const b = e.target.closest('.team-pick');
      if (b) chooseTeam(b.dataset.team);
    });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && teamSheetOpen) closeTeamSheet(); });

    setInterval(() => { updateCooldownUI(); tickPlayTimers(); }, 100);

    // 저장된 세션이 있으면 연결되자마자 조용히 재입장
    const saved = loadSession();
    if (saved.token && saved.nick && BOOT.roomExists !== false) {
      socket.on('connect', () => {
        if (!me) doJoin(saved.nick, saved.token, true);
      });
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();

  // (점검용) 개발자도구에서 연결 상태를 확인할 때 사용
  window.__qrr = { getSocket: () => socket, getState: () => state, getMe: () => me };
})();
