// The server determines outcomes. The stage interpolates poses and effects only.
window.Arcade = (() => {
 const catalog={
  tap_rush:['200m 카약 레이스','터치 1회 = 1m! 가장 먼저 200m 결승선을 통과하세요','#38bdf8','#0b3550'],
  ox_quiz:['OX 퀴즈','문장을 읽고 O 또는 X를 선택하세요','#5fe9cb','#103e54'],
  chosung_quiz:['초성 퀴즈','힌트를 보고 휴대폰에 정답을 입력하세요','#ffe679','#452980'],
  lucky_draw:['럭키 드로우','입장한 닉네임으로 추첨에 참여해요','#ffd46c','#7b2454'],
  balloon_pop:['풍선 터뜨리기','함께 펌프를 눌러요. 마지막 한 번에 보너스!','#ff9fba','#692e67'],
  blind_timer:['눈감고 10초','처음 3초를 기억하고 10초에 멈추세요','#99ddff','#233758'],
  color_reflex:['색깔 눈치 게임','글자의 뜻에 속지 말고 잉크 색을 고르세요','#fff377','#432763'],
  kart_race:['팀 카트 레이스','좌우로 이동해 번개를 먹고 장애물을 피하세요','#ffb664','#452449'],
  snowball_fight:['눈싸움','꾹 눌렀다가 금색 구간에서 손을 떼세요','#9bf6ff','#22547c'],
  bowling:['볼링','폰을 휘둘러 볼링공을 굴려요! 스트라이크 30점 · 만점 90점','#ffce63','#37194f']
 }
 const colors=['#73f5d2','#ff768d','#ffd567','#89baff','#c899ff','#ffac6b']
 // 🚣 연습 경기(데모) — 서버·방 상태를 건드리지 않는 클라이언트 전용 가상 레이스. mount() 가 practiceApi 를 연결한다.
 let practiceApi=null,practiceEndCb=null
 const practice={
   start(){practiceApi&&practiceApi.start()},
   stop(){practiceApi&&practiceApi.stop()},
   isActive(){return !!(practiceApi&&practiceApi.isActive())},
   onEnd(cb){practiceEndCb=cb}
 }
 const ink='#0b152e',white='#f8fbff', {sin,cos,PI,abs,min,max,round}=Math,tau=PI*2
 const clamp=(x,a=0,b=1)=>max(a,min(b,x))
 let ac,enabled=false
 function notes(arr,d=.11,type='sine',vol=.1,when=0){
   if(!enabled||!ac)return
   arr.forEach((f,i)=>{
     const a=ac.currentTime+when+i*d,o=ac.createOscillator(),v=ac.createGain()
     o.type=type;o.frequency.value=f;v.gain.setValueAtTime(.0001,a)
     v.gain.exponentialRampToValueAtTime(vol,a+.008);v.gain.exponentialRampToValueAtTime(.0001,a+d*1.9)
     o.connect(v).connect(ac.destination);o.start(a);o.stop(a+2*d)
   })
 }
 let noiseBuf=null
 function tone(freq,dur=.2,vol=.12,type='sine',when=0,slideTo=0){
   if(!enabled||!ac)return
   try{
     const t=ac.currentTime+when,o=ac.createOscillator(),v=ac.createGain()
     o.type=type;o.frequency.setValueAtTime(freq,t)
     if(slideTo)o.frequency.exponentialRampToValueAtTime(slideTo,t+dur)
     v.gain.setValueAtTime(.0001,t);v.gain.exponentialRampToValueAtTime(vol,t+.012);v.gain.exponentialRampToValueAtTime(.0001,t+dur)
     o.connect(v).connect(ac.destination);o.start(t);o.stop(t+dur+.06)
   }catch{}
 }
 function burst(dur=.25,vol=.16,freq=1400,q=.8,type='bandpass',when=0){
   if(!enabled||!ac)return
   try{
     if(!noiseBuf){noiseBuf=ac.createBuffer(1,ac.sampleRate,ac.sampleRate);const d=noiseBuf.getChannelData(0);for(let i=0;i<d.length;i++)d[i]=Math.random()*2-1}
     const src=ac.createBufferSource();src.buffer=noiseBuf;src.loop=true
     const f=ac.createBiquadFilter();f.type=type;f.frequency.value=freq;f.Q.value=q
     const v=ac.createGain(),t=ac.currentTime+when
     v.gain.setValueAtTime(.0001,t);v.gain.exponentialRampToValueAtTime(vol,t+.02);v.gain.exponentialRampToValueAtTime(.0001,t+dur)
     src.connect(f).connect(v).connect(ac.destination);src.start(t);src.stop(t+dur+.08)
   }catch{}
 }
 function sound(btn){
   btn.onclick=async()=>{
     try{
       ac ||= new (window.AudioContext||window.webkitAudioContext)()
       await ac.resume();enabled=!enabled
       btn.textContent=enabled?'효과음 켜짐':'효과음 꺼짐';btn.setAttribute('aria-pressed',String(enabled))
       notes([440,660,880])
     }catch{btn.textContent='오디오 미지원'}
   }
 }
 function accepts(g){
   if(!g||!catalog[g.id])return false
   if(g.id==='bowling')return true
   return !(g.status==='idle'&&['snowball_fight','kart_race'].includes(g.id))
     &&(!['done','result'].includes(g.status)||g.id==='lucky_draw'&&g.status==='done')
 }
 function mount(canvas){
   const c=canvas.getContext('2d'),W=1200,H=720
   let scale,dx,dy,last=0,age=0,phase='',cue='',prevLead='',lastEvent=0,lastBeat=0
   const smooth=new Map(),tapPrev=new Map(),tapFlash=new Map(),tapBar=new Map()
   let tapPage=0,tapPageAt=0,tapPageN=0
   function size(){
     const d=min(2,devicePixelRatio),w=canvas.width=round(canvas.clientWidth*d),h=canvas.height=round(canvas.clientHeight*d)
     scale=min(w/W,h/H);dx=(w-scale*W)/2;dy=(h-scale*H)/2
   }
   size();const obs=new ResizeObserver(size);obs.observe(canvas)
   function rect(x,y,w,h,col,r=0){
     c.fillStyle=col;c.beginPath();c.roundRect(x,y,w,h,r);c.fill()
   }
   function dot(x,y,r,col,ry=r){
     c.fillStyle=col;c.beginPath();c.ellipse(x,y,r,ry,0,0,tau);c.fill()
   }
   function line(x,y,a,b,width,col){
     c.beginPath();c.moveTo(x,y);c.lineTo(a,b);c.lineWidth=width;c.strokeStyle=col;c.stroke()
   }
   function poly(arr,col){
     c.fillStyle=col;c.beginPath();arr.forEach(([x,y])=>c.lineTo(x,y));c.closePath();c.fill()
   }
   function font(n){c.font='900 '+n+'px "Malgun Gothic","Apple SD Gothic Neo",sans-serif'}
   function text(str,x,y,n,col=white,limit=1150,align='center'){
     font(n);c.fillStyle=col;c.textAlign=align;c.textBaseline='middle';c.fillText(str??'',x,y,limit)
   }
   function wrap(str,y,n,width,colour=white){
     while(n>24){font(n);if(c.measureText(str||'').width<=width)break;n--}
     if(n===24&&c.measureText(str||'').width>width)n=34
     font(n);const lines=['']
     for(const ch of String(str||'')){
       if(c.measureText(lines.at(-1)+ch).width>width)lines.push('')
       lines[lines.length-1]+=ch
     }
     lines.forEach((v,i)=>text(v.trim(),600,y+(i-(lines.length-1)/2)*n*1.28,n,colour,width))
   }
   function local(x,y,k,a,paint){c.save();c.translate(x,y);c.scale(k,k);c.rotate(a);paint();c.restore()}
   function meter(x,y,w,h,f,col){rect(x,y,w,h,'#ffffff20',h/2);if(f>0)rect(x,y,w*clamp(f),h,col,h/2)}
   function bot(x,y,k,col,t,tilt=0){
     local(x,y+sin(t*4)*3,k,tilt,()=>{
       line(0,-42,0,-73,6,col);dot(0,-74,10,white)
       for(let i of [-1,1]){dot(i*59,1,13,col,23);dot(i*29,53,16,col,10)}
       rect(-58,-48,116,97,col,35);rect(-48,-29,96,61,ink,25)
       for(let i of [-1,1])dot(i*20,-4,7,col,t%3<.13?2:12)
       line(-6,16,5,16,4,white)
     })
   }
   function spark(x,y,r,col){poly([[x,y-r],[x+r*.22,y-r*.2],[x+r,y],[x+r*.22,y+r*.2],[x,y+r],[x-r*.22,y+r*.2],[x-r,y],[x-r*.22,y-r*.2]],col)}
   function confetti(t){
     for(let i=0;i<75;i++){
       const x=(i*347+sin(t*2+i)*64+1200)%1200,y=(i*73+t*(89+i%7*24))%700
       local(x,y,1,t*4+i,()=>rect(-5,-9,10,18,colors[i%6],2))
     }
   }
   function panel(x,y,w,h,col=ink){rect(x,y+7,w,h,'#0309224d',28);rect(x,y,w,h,col,28)}
   function header(title,accent,right,tag){
     rect(38,29,12,43,accent,6);text(title,68,50,38,white,440,'left')
     text(tag,610,50,24,accent,350)
     text(right,1160,50,32,white,360,'right')
     line(40,96,1160,96,2,'#ffffff32')
   }
   function roster(rows,key,x,y,w,title){
     text(title,x,y,26,'#b2c6e9',w,'left')
     rows.slice(0,6).forEach((p,i)=>{
       const cy=y+64+i*69
       rect(x,cy-27,w,56,i?'#ffffff11':'#ffe272',17)
       const col=i?white:ink
       text(i+1,x+30,cy,26,col);text(p.nickname||p.name,x+65,cy,28,col,w-185,'left')
       text(p[key],x+w-18,cy,26,col,94,'right')
     })
   }
   function ring(x,y,r,p,col,w){
     c.beginPath();c.arc(x,y,r,-PI/2,-PI/2+tau*clamp(p));c.strokeStyle=col;c.lineWidth=w;c.stroke()
   }
   function rocket(x,y,k,col,t){
     local(x,y,k,.04*sin(t*7),()=>{
       for(const i of [-1,1])poly([[i*12,12],[i*43,55],[i*40,12],[i*18,-12]],col)
       dot(0,51,15,'#ff754f',30+8*sin(t*23));dot(0,49,9,'#fff197',20)
       dot(0,0,27,white,52);rect(-22,30,44,11,col,4);dot(0,-6,19,ink);dot(-2,-8,12,col);dot(-6,-13,4,white)
       poly([[-21,-31],[0,-67],[21,-31]],col)
     })
   }
   function fitText(str,limit){
     str=String(str??'')
     if(c.measureText(str).width<=limit)return str
     let lo=0,hi=str.length
     while(lo<hi){const mid=Math.ceil((lo+hi)/2);if(c.measureText(str.slice(0,mid)+'…').width<=limit)lo=mid;else hi=mid-1}
     return (lo?str.slice(0,lo):'')+'…'
   }
   // ================================================= 🚣 200m 카약 레이스 (전광판)
   const KAY_GOAL=200,KAY_X0=118,KAY_X1=1090,KAY_TOP=152,KAY_BOT=704
   const KAY_MARKS=[0,50,100,150,180,200]
   const KAY_LANES=(()=>{
     const ws=[],sum={v:0}
     for(let i=0;i<10;i++){const w=.86+.03*i;ws.push(w);sum.v+=w}
     const unit=(KAY_BOT-KAY_TOP)/sum.v,arr=[];let y=KAY_TOP
     for(let i=0;i<10;i++){const h=ws[i]*unit;arr.push({y:y+h/2,h,k:.78+.22*(i/9)});y+=h}
     return arr
   })()
   const kayX=d=>KAY_X0+(clamp(d,0,KAY_GOAL)/KAY_GOAL)*(KAY_X1-KAY_X0)
   const kayState={boats:new Map(),fx:null,winner:null,winnerAt:0,idleBoats:null}
   window.__kayak=kayState
   function kayReset(){
     kayState.boats.clear();kayState.winner=null;kayState.winnerAt=0
     kayState.fx=window.KayakArt?window.KayakArt.makeFx():null
   }
   function kayBackdrop(t){
     const A=window.KayakArt
     const bt=c.createLinearGradient(0,96,0,KAY_TOP)
     bt.addColorStop(0,'#0d3040');bt.addColorStop(1,'#155a4a')
     c.fillStyle=bt;c.fillRect(0,96,W,KAY_TOP-96)
     const bb=c.createLinearGradient(0,KAY_BOT,0,H)
     bb.addColorStop(0,'#155a4a');bb.addColorStop(1,'#0a2a34')
     c.fillStyle=bb;c.fillRect(0,KAY_BOT,W,H-KAY_BOT)
     for(let i=0;i<40;i++){
       const gx=((i*197+37)%(W+40))-20,gy=99+(i*53)%47
       c.fillStyle=i%3?'rgba(120,214,150,.22)':'rgba(190,245,210,.16)'
       c.beginPath();c.ellipse(gx,gy,7+(i%3)*3,2.4,0,0,tau);c.fill()
     }
     if(A)A.drawWater(c,0,KAY_TOP,W,KAY_BOT-KAY_TOP,t,{flow:30})
     else rect(0,KAY_TOP,W,KAY_BOT-KAY_TOP,'#0d4c6e')
     for(let i=0;i<10;i++){
       const ln=KAY_LANES[i]
       if(i%2===1)rect(0,ln.y-ln.h/2,W,ln.h,'rgba(255,255,255,.022)')
       if(i<9){
         const yb=ln.y+ln.h/2
         c.save();c.setLineDash([14,16]);c.beginPath();c.moveTo(KAY_X0-30,yb);c.lineTo(KAY_X1+36,yb)
         c.lineWidth=1.6;c.strokeStyle='rgba(210,240,255,.13)';c.stroke();c.restore()
       }
     }
   }
   function kayGuides(t){
     // 180~200m 마지막 20m 스퍼트 구간
     const x180=kayX(180),x200=kayX(200),sh=.5+.5*sin(t*3.4)
     const lg=c.createLinearGradient(x180,0,x200,0)
     lg.addColorStop(0,'rgba(255,209,102,.04)');lg.addColorStop(1,`rgba(255,209,102,${(.15+sh*.08).toFixed(3)})`)
     c.fillStyle=lg;c.fillRect(x180,KAY_TOP,x200-x180,KAY_BOT-KAY_TOP)
     for(const m of KAY_MARKS){
       const x=kayX(m),last=m>=180
       if(m!==0){
         c.save();c.setLineDash([8,10]);c.beginPath();c.moveTo(x,KAY_TOP);c.lineTo(x,KAY_BOT)
         c.lineWidth=m===200?2.4:(last?2:1.4)
         c.strokeStyle=m===200?'rgba(255,255,255,.5)':last?'rgba(255,209,102,.34)':'rgba(220,245,255,.16)'
         c.stroke();c.restore()
       }
       const label=m===0?'0m':m===200?'🏁 200m':m+'m'
       font(14)
       const lw=c.measureText(label).width+18
       rect(x-lw/2,138,lw,18,m===200?'rgba(255,209,102,.26)':'rgba(6,22,36,.55)',9)
       text(label,x,147,14,m===200?'#ffe066':(last?'#ffd166':'#bfe6f7'),lw-6)
     }
     for(const m of [50,100,150,200]){
       const x=kayX(m)
       for(let i=1;i<10;i++){
         const yb=KAY_LANES[i].y-KAY_LANES[i].h/2
         dot(x,yb,4.6,'rgba(4,20,32,.5)')
         dot(x,yb-1.2,3.5,(i+m/50)%2?'#ff6b6b':'#f8fbff')
       }
     }
     const cell=9,n=ceil((KAY_BOT-KAY_TOP)/cell)
     for(let i=0;i<n;i++)for(let j=0;j<2;j++){
       c.fillStyle=(i+j)%2?'#f8fbff':'#0b152e'
       c.fillRect(x200-cell+j*cell,KAY_TOP+i*cell,cell,min(cell,KAY_BOT-(KAY_TOP+i*cell)))
     }
     for(const yy of [KAY_TOP-2,KAY_BOT+2]){
       dot(x200,yy,9,'rgba(4,20,32,.55)');dot(x200,yy,7,'#ff5c6c');dot(x200,yy,3.4,'#fff')
     }
   }
   function kayRankColumn(live){
     for(let i=0;i<10;i++){
       const ln=KAY_LANES[i],r=i+1,has=i<live.length
       const medal=r===1?'#ffd166':r===2?'#d7e3ff':r===3?'#f0a35e':null
       if(medal&&has){dot(46,ln.y,ln.h*.32,'rgba(4,18,31,.7)');dot(46,ln.y,ln.h*.28,medal)}
       else dot(46,ln.y,ln.h*.26,`rgba(255,255,255,${has?.12:.045})`)
       text(String(r),46,ln.y+1,min(24,ln.h*.44),medal&&has?ink:`rgba(225,242,255,${has?.88:.25})`)
       if(has)line(70,ln.y,KAY_X0-24,ln.y,2,hexFade(medal||'#7fe7ff',medal?.55:.16))
     }
   }
   function kayLabel(b){
     const nick=String(b.name||''),done=b.finished
     const val=done?`완주 ${Number(b.finishTime||0).toFixed(2)}s`:`${max(0,round(b.rem))}m`
     font(15);const nw=c.measureText(nick).width
     font(15);const vw=c.measureText(val).width
     const w=nw+vw+42,h=22
     // 보트 앞쪽(오른쪽)에 붙이되 화면 밖으로 나가면 뒤쪽으로 — 다른 레인의 보트를 가리지 않는다
     let left=b.x+55*b.k+4
     if(left+w>W-14)left=b.x-55*b.k-4-w
     left=clamp(left,12,W-w-12)
     const cy=b.y-1
     rect(left,cy-h/2,w,h,done?'rgba(34,26,6,.88)':'rgba(5,16,30,.84)',h/2)
     if(done){c.save();c.beginPath();c.roundRect(left,cy-h/2,w,h,h/2);c.lineWidth=1.5;c.strokeStyle=hexFade('#ffd166',.85);c.stroke();c.restore()}
     dot(left+12,cy,4.5,b.color)
     text(nick,left+20,cy+1,15,white,nw+2,'left')
     text(val,left+w-10,cy+1,15,done?'#ffe066':'#d6f4ff',vw+2,'right')
   }
   function kayWinner(s,t){
     const w=s.winner
     if(!w)return
     if(!kayState.winner||kayState.winner.nickname!==w.nickname){kayState.winner={...w};kayState.winnerAt=t}
     const wa=max(0,t-kayState.winnerAt),pop=1+.2*exp(-wa*6),alpha=clamp(.3+wa*10)
     const nm=String(w.nickname||''),val=`완주 ${Number(w.finishTime||0).toFixed(2)}초`
     font(25);const nw=c.measureText('🏆 우승  '+nm).width
     font(26);const vw=c.measureText(val).width
     const bw=clamp(nw+vw+96,380,800),bh=38
     c.save();c.globalAlpha=alpha;c.translate(600,118);c.scale(pop,pop)
     const glow=c.createLinearGradient(-bw/2-30,0,bw/2+30,0)
     glow.addColorStop(0,'rgba(255,209,102,0)');glow.addColorStop(.18,`rgba(255,209,102,${(.34+.12*sin(wa*6)).toFixed(3)})`)
     glow.addColorStop(.82,`rgba(255,209,102,${(.34+.12*sin(wa*6)).toFixed(3)})`);glow.addColorStop(1,'rgba(255,209,102,0)')
     rect(-bw/2-26,-bh/2-5,bw+52,bh+10,glow,(bh+10)/2)
     rect(-bw/2,-bh/2,bw,bh,'rgba(8,20,34,.94)',bh/2)
     c.save();c.beginPath();c.roundRect(-bw/2,-bh/2,bw,bh,bh/2);c.lineWidth=2.4;c.strokeStyle='rgba(255,209,102,.92)';c.stroke();c.restore()
     text('🏆 우승  '+nm,-bw/2+26,1,25,'#ffe066',bw*.58,'left')
     text(val,bw/2-24,1,26,white,vw+6,'right')
     if(wa<1.8){
       for(let k=0;k<12;k++){
         const ang=k*tau/12+wa*3,dist=.35+.65*min(1,wa*1.2)
         const sx=cos(ang)*(bw/2+18)*dist,sy=sin(ang)*(bh*.92)*dist
         spark(sx,sy,4+6*abs(sin(wa*9+k)),k%2?'#ffe066':'#ffffff')
       }
     }
     c.restore()
   }
   function kayIdle(t,dt){
     const A=window.KayakArt
     kayBackdrop(t)
     if(!kayState.idleBoats)kayState.idleBoats=[
       {x:320,y:KAY_LANES[6].y,k:KAY_LANES[6].k*1.16,color:'#38bdf8',c:.1,acc:0},
       {x:600,y:KAY_LANES[7].y,k:KAY_LANES[7].k*1.16,color:'#ffd166',c:.45,acc:0},
       {x:880,y:KAY_LANES[8].y,k:KAY_LANES[8].k*1.16,color:'#ff768d',c:.75,acc:0},
     ]
     const fx=kayState.fx,kdt=min(dt,.05)
     if(A)A.stepFx(fx,kdt)
     for(const b of kayState.idleBoats){
       const prev=floor(b.c*2+1e-9)
       b.c+=kdt*.62
       const ns=floor(b.c*2+1e-9)
       if(A&&ns!==prev){
         const e=A.bladeEntry(ns%2===0?'left':'right')
         A.spawnSplash(fx,b.x+e.x*b.k,b.y+e.y*b.k,b.k,{boost:false,color:b.color})
       }
       if(A){b.acc+=kdt*1.1;if(b.acc>=1){b.acc-=1;A.spawnWake(fx,b.x-36*b.k,b.y,b.k,4)}}
     }
     if(A)A.drawRipples(c,fx)
     for(let i=kayState.idleBoats.length-1;i>=0;i--){
       const b=kayState.idleBoats[i]
       if(A)A.drawBoat(c,{x:b.x,y:b.y+sin(t*2+b.x)*2,k:b.k,color:b.color,c:b.c,active:true,wake:.5,t})
     }
     if(A)A.drawSplashes(c,fx)
     rect(170,214,860,186,'rgba(5,18,32,.72)',30)
     text('🚣 200m 카약 레이스',600,272,66,white,800)
     text('터치 1회 = 1m! 가장 먼저 200m 결승선을 통과하세요',600,330,29,'#7fe7ff',800)
     text('실시간 1~10위 · 남은 거리 표시 · 터치가 빠를수록 노 젓기·물보라가 커져요',600,372,22,'rgba(255,255,255,.72)',790)
     const pulse=.6+.4*sin(t*4)
     rect(220,640,760,44,`rgba(255,209,102,${(.13+pulse*.08).toFixed(3)})`,22)
     text('📱 휴대폰을 준비하세요 — MC가 시작을 누르면 출발!',600,663,22,'#ffe6a8',736)
   }
   function kayak(s,status,t,dt,now){
     const A=window.KayakArt
     if(!kayState.fx)kayState.fx=A?A.makeFx():null
     if(status==='idle'){kayIdle(t,dt);return}
     const kdt=min(dt,.05),fx=kayState.fx
     kayBackdrop(t);kayGuides(t)
     const live=status==='countdown'?(s.live||[]).slice(0,10):((s.top10||(s.live||[]).slice(0,10))||[]).slice(0,10)
     if(A)A.stepFx(fx,kdt)
     const seen=new Set()
     live.forEach((row,i)=>{
       const lane=KAY_LANES[min(i,9)],tx=kayX(row.distance||0),ty=lane.y,k=lane.k
       let b=kayState.boats.get(row.nickname)
       if(!b){
         b={x:tx,y:ty,c:0,rate:0,wake:0,acc:0,moving:false,k,color:row.color}
         kayState.boats.set(row.nickname,b)
       }
       b.k=k;b.color=row.color||'#38bdf8';b.name=row.nickname;b.finished=!!row.finished
       b.finishTime=row.finishTime;b.rem=row.remaining??max(0,KAY_GOAL-(row.distance||0))
       b.distance=row.distance||0;b.strokeRate=row.strokeRate||0
       b.boost=!row.finished&&b.distance>=180;b.rank=row.rank
       // 가로(진행 거리)는 유지, 세로(순위 레인)만 부드럽게 보간해서 교체
       b.x+=(tx-b.x)*(1-exp(-kdt*26))
       b.y+=(ty-b.y)*(1-exp(-kdt*(status==='countdown'?30:10.5)))
       seen.add(row.nickname)
       const targetRate=status==='countdown'?0:(b.finished?0:clamp(b.strokeRate,0,25))
       b.rate+=(targetRate-b.rate)*(1-exp(-kdt*7))
       if(targetRate===0&&b.rate<.3)b.rate=0
       b.wake+=((b.rate>.4&&!b.finished?clamp(b.rate/9,.25,1):0)-b.wake)*(1-exp(-kdt*5))
       const prevStroke=floor(b.c*2+1e-9),wasMoving=b.moving
       if(b.rate>.35)b.c+=kdt*min(b.rate,14)/2
       else{
         // 멈추면 하던 스트로크를 마무리하고 노를 세운다 — 추가 이동 없음, 잔물결만 서서히 사라짐
         const rest=round(b.c*2)/2,d=rest-b.c
         if(abs(d)>.001)b.c+=d*min(1,kdt*9)
       }
       b.moving=b.rate>.35
       const strokeNow=floor(b.c*2+1e-9)
       if(A&&b.rate>.35&&(!wasMoving||strokeNow!==prevStroke)){
         const e=A.bladeEntry(strokeNow%2===0?'left':'right')
         A.spawnSplash(fx,b.x+e.x*b.k,b.y+e.y*b.k,b.k,{boost:b.boost,color:b.color})
       }
       if(A&&b.rate>.6&&!b.finished){
         b.acc+=kdt*(.7+b.rate*.22)
         while(b.acc>=1){b.acc-=1;A.spawnWake(fx,b.x-36*b.k,b.y,b.k,b.rate)}
       }
     })
     for(const name of [...kayState.boats.keys()])if(!seen.has(name))kayState.boats.delete(name)
     kayRankColumn(live)
     if(A)A.drawRipples(c,fx)
     for(let i=live.length-1;i>=0;i--){
       const row=live[i],b=kayState.boats.get(row.nickname)
       if(b&&A)A.drawBoat(c,{x:b.x,y:b.y,k:b.k,color:b.color,c:b.c,active:b.moving&&!b.finished,finished:b.finished,boost:b.boost,wake:b.wake,t})
     }
     if(A)A.drawSplashes(c,fx)
     live.forEach(row=>{const b=kayState.boats.get(row.nickname);if(b)kayLabel(b)})
     if(status==='countdown'){
       const remain=s.countdownEndsAt?max(0,(s.countdownEndsAt-now)/1000):3,n2=max(1,ceil(remain))
       rect(0,96,W,H-96,'rgba(4,14,28,.42)')
       ring(600,396,148,remain%1||1,'#7fe7ff',14)
       text(n2,600,388,172)
       text('🚣 200m 카약 레이스! 터치 1회 = 1m — 200번째 터치로 완주!',600,600,33,'#bff1ff',1040)
       text('준비됐나요? 곧 출발합니다!',600,648,26,'rgba(255,255,255,.75)')
     }
     if(status==='running')kayWinner(s,t)
   }
   // ================================================= 🚣 연습 경기(데모) — 전부 클라이언트에서만 도는 가상 레이스
   // 서버·방 상태를 건드리지 않는다(emit/fetch 없음). 실제 경기와 같은 kayak()/kayWinner()/kayLabel() 를 그대로 재사용한다.
   const PRAC_N=10,PRAC_CD=3.0,PRAC_RETURN=3.0,PRAC_DT=.02
   const pracGauss=(t,mu,sg)=>{const q=(t-mu)/sg;return Math.exp(-(q*q))}
   // 봇 10명: 초반 빠름·중반 돌진·막판 스퍼트·파도형 등 서로 다른 속도 프로파일
   const PRAC_PROFILES=[
     {name:'연습1',base:9.25,kind:'early'},                                            // 초반 빠르고 후반 처짐
     {name:'연습2',base:8.95,kind:'mid',peak:9.8,sig:2.6,amp:2.7},                      // 중반에 치고 나감
     {name:'연습3',base:8.75,kind:'late'},                                              // 마지막 20m 스퍼트
     {name:'연습4',base:9.10,kind:'steady'},                                            // 꾸준한 페이스
     {name:'연습5',base:8.95,kind:'double'},                                            // 두 번의 돌진
     {name:'연습6',base:11.1,kind:'fade'},                                              // 초반 선두 → 점점 처짐
     {name:'연습7',base:8.62,kind:'wave',a1:.95,p1:4.6,ph1:.3,a2:.5,p2:2.3,ph2:1.1},   // 추월 반복
     {name:'연습8',base:8.44,kind:'wave',a1:1.05,p1:3.9,ph1:2.0,a2:.55,p2:5.3,ph2:.2}, // 추월 반복
     {name:'연습9',base:8.55,kind:'lateMid'},                                           // 후반 스퍼트
     {name:'연습10',base:8.46,kind:'wave',a1:1.15,p1:4.2,ph1:3.6,a2:.55,p2:2.6,ph2:1.5},
   ]
   // 서버 golden_color() 와 같은 황금각(137.508°) 팔레트 — 순위가 바뀌어도 색은 유지된다
   function pracGolden(i){
     const hue=((i*137.508)+196)%360,l=58+(i%2)*5,s=78+(i%3)*6
     const cc=(1-Math.abs(2*l/100-1))*(s/100),x=cc*(1-Math.abs((hue/60)%2-1)),m=l/100-cc/2
     let rgb
     if(hue<60)rgb=[cc,x,0];else if(hue<120)rgb=[x,cc,0];else if(hue<180)rgb=[0,cc,x]
     else if(hue<240)rgb=[0,x,cc];else if(hue<300)rgb=[x,0,cc];else rgb=[cc,0,x]
     const hx=v=>Math.round((v+m)*255).toString(16).padStart(2,'0')
     return '#'+hx(rgb[0])+hx(rgb[1])+hx(rgb[2])
   }
   function pracVel(b,t,d){
     let v=b.base
     switch(b.kind){
       case 'early': v+=1.9*Math.exp(-t/4.5)-1.35*clamp((t-9)/13); break
       case 'mid': v+=b.amp*pracGauss(t,b.peak,b.sig)+.25*sin(t*1.1+1); break
       case 'late': if(d>178)v+=3.4; else if(d>150)v+=.9; v+=.25*sin(t*.9+2); break
       case 'steady': v+=.42*sin(t*.95+.4)+.3*sin(t*1.7+2); break
       case 'double': v+=2.3*pracGauss(t,6.2,1.9)+2.1*pracGauss(t,15.5,2.1); break
       case 'fade': v-=3.9*(1-Math.exp(-t/6.5)); v+=.35*sin(t*1.3+.8); break
       case 'wave': v+=b.a1*sin(tau*t/b.p1+b.ph1)+b.a2*sin(tau*t/b.p2+b.ph2); break
       case 'lateMid': v+=2.2*pracGauss(t,17.5,2.2)+.25*sin(t*1.2+3); break
     }
     return max(2,v)
   }
   // 시작 시 한 번 거리 표를 미리 계산 — 완주 순서·완주 기록(finishTime)이 프레임 타이밍과 무관하게 고정된다
   let pracBots=null
   function pracEnsure(){
     if(pracBots)return pracBots
     pracBots=PRAC_PROFILES.map((p,i)=>{
       const ts=[0],ds=[0];let t=0,d=0,fin=null
       while(t<80){
         const v=pracVel(p,t,d),d2=d+v*PRAC_DT
         t+=PRAC_DT
         if(d2>=KAY_GOAL){fin=t-PRAC_DT+((KAY_GOAL-d)/(d2-d))*PRAC_DT;d=KAY_GOAL}else d=d2
         ts.push(t);ds.push(d)
         if(fin!==null)break
       }
       const f=fin??t
       return {i,name:p.name,prof:p,color:pracGolden(i),ts,ds,fin:f,finishTime:Math.round(f*100)/100,finishOrder:0}
     })
     pracBots.slice().sort((a,b)=>a.fin-b.fin).forEach((b,k)=>{b.finishOrder=k+1})
     return pracBots
   }
   function pracDist(b,t){
     if(t<=0)return 0
     if(t>=b.fin)return KAY_GOAL
     const n=b.ts.length
     let i=Math.min(n-2,Math.max(0,Math.floor(t/PRAC_DT)))
     while(i<n-2&&b.ts[i+1]<t)i++
     const t0=b.ts[i],t1=b.ts[i+1],d0=b.ds[i],d1=b.ds[i+1]
     return d0+(d1-d0)*(t-t0)/(t1-t0)
   }
   const practice={active:false,run:0,startT:null}
   window.__kayakPractice=practice
   function pracRows(rt){
     const bots=pracEnsure()
     const rows=bots.map(b=>{const finished=rt>=b.fin;return {b,finished,d:finished?KAY_GOAL:pracDist(b,rt)}})
     // 서버 _live_ranked 와 같은 규칙: 완주자는 완주 순서 고정, 미완주자는 거리 내림차순
     rows.sort((a,b)=>{
       if(a.finished&&b.finished)return a.b.fin-b.b.fin
       if(a.finished!==b.finished)return a.finished?-1:1
       return (b.d-a.d)||(a.b.i-b.b.i)
     })
     let finishedCount=0,totalStrokes=0
     const live=rows.map((r,i)=>{
       const b=r.b
       if(r.finished)finishedCount++
       totalStrokes+=Math.floor(r.d)
       const v=r.finished?0:pracVel(b.prof,rt,r.d)
       return {nickname:b.name,color:b.color,distance:r.d,remaining:r.finished?0:max(1,KAY_GOAL-Math.floor(r.d)),rank:i+1,
         finished:r.finished,finishTime:r.finished?b.finishTime:null,finishMs:r.finished?Math.round(b.fin*1000):null,
         finishOrder:r.finished?b.finishOrder:null,strokeRate:r.finished?0:max(1,Math.round(v)),strokes:Math.floor(r.d)}
     })
     const wb=bots.slice().sort((a,b)=>a.fin-b.fin)[0]
     const winner=rt>=wb.fin?{nickname:wb.name,finishTime:wb.finishTime,finishMs:Math.round(wb.fin*1000),color:wb.color,finishOrder:1,strokes:KAY_GOAL}:null
     return {live,winner,finishedCount,totalStrokes}
   }
   function practiceFrame(t,now){
     const p=practice
     if(!p.active)return null
     if(p.startT==null)p.startT=t
     const el=t-p.startT
     if(el<PRAC_CD){
       const live=pracEnsure().map((b,i)=>({nickname:b.name,color:b.color,distance:0,remaining:KAY_GOAL,rank:i+1,finished:false,finishTime:null,strokeRate:0}))
       return {id:'tap_rush',status:'countdown',practice:true,
         state:{status:'countdown',round:100+p.run,countdown:PRAC_CD,countdownEndsAt:now+(PRAC_CD-el)*1000,startedAt:null,goal:KAY_GOAL,
           liveTotal:PRAC_N,totalStrokes:0,finishedCount:0,winner:null,live,top10:live}}
     }
     const rt=el-PRAC_CD,r=pracRows(rt)
     return {id:'tap_rush',status:'running',practice:true,
       state:{status:'running',round:100+p.run,countdown:PRAC_CD,countdownEndsAt:0,startedAt:0,goal:KAY_GOAL,
         liveTotal:PRAC_N,totalStrokes:r.totalStrokes,finishedCount:r.finishedCount,winner:r.winner,live:r.live,top10:r.live}}
   }
   function pracEndT(t){
     const last=pracEnsure().reduce((m,b)=>Math.max(m,b.fin),0)
     return (practice.startT??t)+PRAC_CD+last+PRAC_RETURN
   }
   function pracStart(){
     pracEnsure();practice.run++;practice.active=true;practice.startT=null
   }
   function pracStop(){practice.active=false;practice.startT=null}
   function pracFinish(){if(!practice.active)return;practice.active=false;practice.startT=null;practiceEndCb&&practiceEndCb()}
   practiceApi={start:pracStart,stop:pracStop,isActive:()=>practice.active}
   function quiz(id,s,status,t,accent){
     const reveal=status==='reveal'
     if(id==='ox_quiz'){
       panel(51,139,1098,247,white)
       wrap(s.question,260,min(64,Math.sqrt(132000/max(1,s.question?.length))),988,ink)
       if(!reveal){
         for(let i=0;i<2;i++){
           const x=i?885:315,col=i?colors[1]:colors[0]
           panel(x-265,430,530,163,col)
           text(i?'X':'O',x-73,510,120,ink);text(i?'아니다':'맞다',x+78,510,44,ink)
         }
         text((s.answeredCount||0)+'명 선택 완료',600,650,34)
       }else{
         const answer=s.answer?'O':'X',n=s.counts||{}
         text('정답  '+answer,600,456,68,s.answer?colors[0]:colors[1])
         wrap(s.explain,543,min(34,Math.sqrt(50000/max(1,s.explain?.length))),1090)
         text('O  '+(n.O||0)+'명     /     X  '+(n.X||0)+'명      ·      정답 '+(s.correctCount||0)+'명'+(s.fastest?'     ·     최속 '+s.fastest:''),600,645,31,accent)
       }
     }else{
       const letters=Array.from((reveal?s.answer:s.chosung)||'')
       const step=min(168,1050/max(1,letters.length))
       letters.forEach((ch,i)=>{
         const x=600+step*(i-(letters.length-1)/2),y=292+sin(i+t*3)*4
         panel(x-step*.45,y-104,step*.9,208,reveal?accent:white)
         text(ch,x,y,105,ink,step*.8)
       })
       text(reveal?'정답 공개':s.hint||'초성을 보고 맞혀 보세요',600,482,45,accent,1060)
       text('정답자  '+(s.solvedCount||0)+'명',600,553,31)
       const arr=(reveal?s.solvers:s.topSolvers)||[]
       text(arr.slice(0,4).map(p=>p.rank+'위 '+p.nickname+'  +'+p.points).join('     '),600,639,31,white,1080)
     }
   }

   function lottery(s,t,done,now){
     const people=done?s.winners||[]:s.candidates||[]
     const remaining=max(0,(s.rollEndsAt-now)/1000)
     const turn=done?0:remaining*(.25+min(remaining,2)*.65)
     for(let i=0;i<34;i++){
       const a=i*tau/34+t*.05
       dot(600+sin(a)*540,390+cos(a)*250,7,i%2?'#ffbd54':'#fff6bf')
     }
     if(done){
       confetti(t)
       panel(154,182,892,411,'#4b2043')
       text('당첨을 축하합니다',600,251,54,colors[2])
       const n=people.length
       people.forEach((p,i)=>{
         const cols=n>3?2:1,rows=Math.ceil(n/cols),x=600+(i%cols-(cols-1)/2)*430
         const y=435+(Math.floor(i/cols)-(rows-1)/2)*min(82,248/rows)
         text(p.nickname,x,y,min(95,202/rows),white,cols===1?810:396)
       })
       if(!n)text('추첨 대상이 없어요',600,415,47)
     }else{
       panel(165,226,870,330,'#361937')
       c.save();c.beginPath();c.roundRect(177,241,846,298,25);c.clip()
       const v=turn*7,idx=Math.floor(v)
       for(let j=-2;j<=2;j++){
         const y=390+((v-idx)-j)*126
         text(people[(idx+j+people.length*3)%people.length]||'행운의 주인공',600,y,76,abs(y-390)<62?white:'#ffffff4d',710)
       }
       c.restore()
       for(const x of [144,1056])poly([[x,355],[x,425],[x+(x<600?73:-73),390]],colors[2])
       text('행운의 주인공은?',600,641,39,colors[2])
     }
   }
   function balloon(s,t,popped){
     const pct=clamp((s.pressure||0)/100),r=92+pct*117,x=376+sin(t*3)*8,y=367+cos(t*2)*10
     if(!popped){
       line(x,y+r,x+25,623,4,'#ffd6dc')
       poly([[x,y+r],[x-19,y+r+34],[x+19,y+r+34]],'#e43c69')
       const grad=c.createRadialGradient(x-r*.4,y-r*.53,12,x,y,r*1.14)
       grad.addColorStop(0,'#ffc7bc');grad.addColorStop(.47,'#ff5984');grad.addColorStop(1,'#ae1257')
       dot(x,y,r,grad,r*1.08);dot(x-r*.56,y-r*.49,r*.14,'#ffffff7a',r*.23)
       text(round(pct*100)+'%',x,y,69,white)
       text((s.totalPumps||0)+' / '+s.target+'회',370,655,35)
       roster(s.live||[],'pumps',731,162,420,'펌프 순위')
       if(s.teamContrib?.length)text(s.teamContrib.map(p=>p.name+' '+p.pumps).join('   '),930,634,25,colors[2],427)
     }else{
       confetti(t)
       for(let i=0;i<36;i++){
         const a=tau*i/36,k=min(1,age*2.8)*(220+80*sin(i*42))
         spark(x+sin(a)*k,y+cos(a)*k,6+6*abs(sin(t+i)),colors[i%6])
       }
       text('마지막 한 번!',370,266,47,colors[2]);text(s.popper?.nickname,370,369,86,white,610)
       text('보너스  +'+(s.popper?.popBonus||0)+'점',370,473,43,colors[0])
       roster(s.results||[],'points',731,162,420,'이번 라운드 점수')
     }
   }
   function clock(s,now){
     const elapsed=max(0,(now-s.startedAt)/1000),visible=elapsed<(s.showTime||3)
     for(let i=0;i<60;i++){
       const a=i*tau/60,r=i%5?201:190
       line(600+sin(a)*r,362-cos(a)*r,600+sin(a)*207,362-cos(a)*207,i%5?2:6,'#98cde6')
     }
     dot(600,362,176,ink)
     if(visible){ring(600,362,179,elapsed/10,colors[0],10);text(elapsed.toFixed(2),600,356,96);text('초',600,445,28)}
     else{
       for(const x of [552,648]){c.beginPath();c.arc(x,320,25,0,PI);c.lineWidth=9;c.strokeStyle=colors[0];c.stroke()}
       text('마음속으로!',600,415,40)
     }
     text('10초에 멈추세요    ·    '+(s.submittedCount||0)+'명 제출',600,625,37)
     text((s.submittedNames||[]).slice(-6).join('    '),600,680,25,colors[0],1090)
   }
   function reflex(s,status,t){
     const list=s.colors||[],find=k=>list.find(x=>x.key===k)||{}
     if(status==='waiting'){
       bot(600,276,1.62,colors[2],t)
       text('아직 누르지 마세요',600,472,64)
       list.forEach((x,i)=>dot(480+i*80,588,21,x.hex))
     }else{
       const colour=find(s.color),word=find(s.word)
       if(status==='signal'){
         text('잉크 색을 터치하세요',600,190,46)
         panel(170,254,860,285,'#090d20')
         text(word.name||colour.name,600,389,177,colour.hex)
         text((s.answeredCount||0)+'명 선택',600,627,36)
       }else{
         text(word.name,600,210,77,colour.hex)
         text('정답은 '+colour.name,600,327,80)
         text(s.fastest?'가장 빠른 손   '+s.fastest.nickname+'   '+s.fastest.ms+' ms':'이번에는 정답자가 없어요',600,457,46,colors[2])
         text((s.correct||[]).slice(0,4).map(p=>p.nickname+' +'+p.points).join('     '),600,555,31,white,1080)
         text('오답 '+(s.wrong||[]).length+'명   ·   신호 전 터치 '+(s.early||[]).length+'명',600,643,29,'#bfcbdd')
       }
     }
   }
   function kart(s,t,dt,now){
     const cars=(s.karts||[]).slice().sort((a,b)=>a.rank-b.rank)
     const lead=cars[0]?.dist||0
     // A tracking camera follows the pack. The side panel shows absolute distances.
     const near=clamp(lead-158,0,645)
     const road=(lane,z)=>[410+(lane-1)*(245-145*z),632-465*z]
     for(let i=0;i<19;i++){
       const x=i*45
       rect(x,120,43,134, i%2?'#6b4c7f':'#573a70')
       for(let j=0;j<4;j++)rect(x+5,126+j*20,11,5,'#ffda7280')
     }
     poly([[258,166],[562,166],[837,706],[-17,706]],'#273048')
     for(let i=0;i<26;i++){
       const z=(i*16-near%16)/355
       if(z<0||z>1)continue
       for(const side of [-1,1]){
         const [x,y]=road(1+side*.5,z)
         line(x,y,x+side*2,y+8,4,'#b5c6e5')
         const [rx]=road(1+side*1.5,z)
         line(rx,y,rx+side*8,y+18,10,(i+Math.floor(near/16))%2?white:'#ff696f')
       }
     }
     for(const it of s.items||[]){
       if(it.used)continue
       const z=(it.dist-near)/355
       if(z<0||z>1)continue
       const [x,y]=road(it.lane,z)
       local(x,y,1-.47*z,0,()=>{
         if(it.kind==='boost'){
           dot(0,0,30,'#ffb53933')
           poly([[-5,-26],[-21,6],[-3,6],[-10,27],[21,-9],[4,-9],[13,-26]],'#ffe04e')
         }else{
           rect(-33,-13,66,24,'#ff574c',4)
           for(let j=-26;j<29;j+=22)line(j,6,j+8,-8,6,white)
         }
       })
     }
     const finish=(1000-near)/355
     if(finish<=1)for(let i=0;i<16;i++)rect(258+i*19,160,19,12,i%2?ink:white)
     const used=[]
     cars.forEach((p,i)=>{
       const z=clamp((p.dist-near)/355),[tx,y]=road(p.lane,z)
       let x=tx
       for(let n=1;n<12&&used.some(a=>abs(a.x-x)<87&&abs(a.y-y)<69);n++)x=tx+Math.ceil(n/2)*(n%2?88:-88)
       if(x<45||x>772)x=clamp(tx+((i%5)-2)*43,44,775)
       used.push({x,y})
       const old=smooth.get(p.kid)??x
       x=old+(x-old)*(1-Math.exp(-dt*15));smooth.set(p.kid,x)
       local(x,y,(1-.36*z)*(cars.length>6?.74:1),p.stun?.1*sin(t*31):0,()=>{
         const boost=p.padBoost||p.cheerBoost
         dot(0,19,52,'#0006',13)
         for(const side of [-1,1]){
           if(boost)poly([[side*16,10],[side*23,55+sin(t*40)*10],[side*30,11]],colors[2])
           rect(side*37-10,-10,20,34,'#070c18',6)
         }
         rect(-36,-24,72,44,p.color,13);rect(-41,-10,82,9,ink,4)
         dot(0,-25,22,p.color);rect(-17,-35,34,15,ink,8);rect(-9,-32,14,4,white,2)
         rect(-47,-65,94,24,ink,8);text(p.name,0,-53,18,white,87)
       })
     })
     panel(846,121,326,571)
     const h=min(72,510/max(cars.length,1))
     cars.forEach((p,i)=>{
       const y=149+i*h
       text(i+1,872,y,22,p.color)
       text(p.name,900,y,23,white,140,'left')
       text(p.finished?'골인':p.stun?'충돌':p.cheerBoost?'응원!':p.padBoost?'가속':round(p.dist)+'m',1152,y,21,p.color,97,'right')
       meter(876,y+17,274,6,p.dist/1000,p.color)
       if(h>57&&p.isTeam)text('응원 '+round(p.cheerGauge)+'%',910,y+38,17,colors[2],210,'left')
     })
     text('번개 가속    /    빨간 바리케이드 감속',408,690,23)
   }

   function snow(s,t,now){
     c.save();c.beginPath();c.rect(0,113,W,607);c.clip()
     dot(903,216,69,'#fffbc9')
     for(let i=0;i<7;i++){
       const x=i*215,y=135+sin(i*27)*59
       poly([[x-240,450],[x,y],[x+252,450]],'#608ec3')
       poly([[x-61,y+82],[x,y],[x+65,y+82],[x+22,y+60],[x,y+93],[x-17,y+71]],'#e6f7ff')
     }
     dot(600,673,1270,'#d6efff',354)
     for(let i=0;i<15;i++){
       const x=22+82*i,y=298+cos(i)*31
       for(let j=0;j<3;j++)poly([[x-41+j*7,y-j*24+49],[x,y-j*24-24],[x+41-j*7,y-j*24+49]],j===2?'#f2fbff':'#337689')
     }
     for(let i=0;i<91;i++)dot((i*179+sin(i+t)*40)%1210,110+(t*(26+i%6*7)+i*53)%615,i%4+1,'#ffffffcf')
     const actors=s.actors||[],spots=new Map(),throws=s.recentThrows||[]
     actors.forEach((p,i)=>{
       const n=actors.length,rows=n>8?2:1,cols=Math.ceil(n/rows),row=Math.floor(i/cols)
       const x=(i%cols+.5)*1160/(row?n-cols:cols)+20,y=rows===1?472:356+row*193,k=min(1.42,7/cols,rows===1?2:.85)
       spots.set(p.token,{x,y})
       const hit=throws.find(e=>e.target?.token===p.token&&e.hit&&now-e.ts>=470&&now-e.ts<820)
       dot(x,y+54*k,66*k,'#3065a033',18*k)
       bot(x,y,k,p.color||colors[i%6],t+i,hit?.27*sin(t*47):sin(t*4+i)*.06)
       const w=min(226,1110/cols)
       rect(x-w/2,y+60*k,w,43,ink,14)
       text(p.nickname+'  '+p.points,x,y+81*k+21*(1-k),24,white,w-12)
     })
     for(const e of throws){
       const a=spots.get(e.token)||{x:40,y:632},b=spots.get(e.target?.token)||{x:1135,y:332}
       const z=(now-e.ts)/470
       if(z<0||z>2.3)continue
       const gold=e.kind==='super',col=gold?'#ffbc19':white
       const q=min(1,z),x=a.x+(b.x-a.x)*q,y=a.y+(b.y-a.y)*q-4*q*(1-q)*167-(e.hit?0:113*q)
       if(e.kind==='crumble'){text('뭉개짐',a.x,a.y-85,23,ink);continue}
       if(z<1){dot(x,y,gold?24:16,'#316394');dot(x,y,gold?21:13,col);dot(x-5,y-6,5,white)}
       else{
         for(let j=0;j<12;j++)dot(x+cos(j*2.4)*(z-1)*60,y+sin(j*2.4)*(z-1)*60,5,col)
         text(e.hit?'+'+e.points:'빗나감',x,y-48*z,37,ink)
       }
     }
     const ev=throws.at(-1)
     panel(155,645,890,57)
     text(ev?ev.nickname+'  →  '+(ev.target?.nickname||'눈밭')+'      '+(ev.hit?'명중  +'+ev.points+'점':ev.kind==='crumble'?'뭉개짐':'빗나감'):'금색 구간에 맞춰 손을 떼세요',600,672,28,white,850)
     c.restore()
   }
   // ================================================= 🎳 볼링 (canvas bowling alley)
   const PIN_POS=[[0,0],[1,-.5],[1,.5],[2,-1],[2,0],[2,1],[3,-1.5],[3,-.5],[3,.5],[3,1.5]]
   const BOWL_ROLL_T=1.05,BOWL_SCATTER=1.05,BOWL_DEPTH=.58
   const sgn=v=>v<0?-1:v>0?1:0,exp=Math.exp,pow=Math.pow,floor=Math.floor,ceil=Math.ceil
   const seed=v=>((v||1)*1.6180339)%1
   let bowSeenSeq=-1,bowCue=''
   function hexFade(col,a){
     let h=String(col||'#38bdf8').replace('#','')
     if(h.length===3)h=h.split('').map(x=>x+x).join('')
     h=(h+'000000').slice(0,6)
     const v=parseInt(h,16)||0x38bdf8
     return `rgba(${(v>>16)&255},${(v>>8)&255},${v&255},${a})`
   }
   function rr(x,y,w,h,r){c.beginPath();c.roundRect(x,y,w,h,r)}
   const pinSprites=new Map()
   function pinSprite(h,w){
     const key=round(h*2)+'x'+round(w*2)
     let sp=pinSprites.get(key)
     if(sp)return sp
     const pad=5,cw=Math.ceil(w*2.6)+pad*2,ch=Math.ceil(h*1.15)+pad*2
     const cv=document.createElement('canvas');cv.width=Math.ceil(cw*2);cv.height=Math.ceil(ch*2)
     const x=cv.getContext('2d');x.scale(2,2);x.translate(cw/2,ch-pad)
     const hw=w/2
     const path=()=>{x.beginPath();x.moveTo(-hw*.95,0);x.bezierCurveTo(-hw*1.3,-h*.2,-hw*.7,-h*.4,-hw*.4,-h*.56);x.bezierCurveTo(-hw*.28,-h*.64,-hw*.58,-h*.73,-hw*.58,-h*.85);x.bezierCurveTo(-hw*.56,-h*1.04,hw*.56,-h*1.04,hw*.58,-h*.85);x.bezierCurveTo(hw*.58,-h*.73,hw*.28,-h*.64,hw*.4,-h*.56);x.bezierCurveTo(hw*.7,-h*.4,hw*1.3,-h*.2,hw*.95,0);x.closePath()}
     path()
     const pg=x.createLinearGradient(-w*.5,0,w*.5,0)
     pg.addColorStop(0,'#ffffff');pg.addColorStop(.42,'#f7f9ff');pg.addColorStop(.78,'#c8d3e8');pg.addColorStop(1,'#8c9bbb')
     x.fillStyle=pg;x.fill()
     x.save();path();x.clip()
     x.fillStyle='#e5334b';x.fillRect(-w*1.5,-h*.728,w*3,h*.05);x.fillRect(-w*1.5,-h*.648,w*3,h*.05)
     const sh=x.createLinearGradient(-w*.5,0,w*.5,0)
     sh.addColorStop(0,'rgba(255,255,255,0)');sh.addColorStop(.55,'rgba(40,50,90,0)');sh.addColorStop(1,'rgba(20,28,60,.34)')
     x.fillStyle=sh;x.fillRect(-w,-h,w*2,h)
     x.restore()
     sp={cv,w:cw,h:ch,ox:cw/2,oy:ch-pad}
     pinSprites.set(key,sp)
     return sp
   }
   function paintPin(x,y,h,w,rot=0,alpha=1,scale=1){
     if(alpha<=.01)return
     const sp=pinSprite(h,w)
     c.save();c.globalAlpha=alpha;c.translate(x,y);c.rotate(rot);c.scale(scale,scale)
     c.drawImage(sp.cv,-sp.ox,-sp.oy,sp.w,sp.h)
     c.restore()
   }
   function paintBall(x,y,r,col,rot=0,alpha=1,shadow=true){
     if(r<1.6||alpha<=.01)return
     if(shadow){c.fillStyle='rgba(0,0,0,.4)';c.beginPath();c.ellipse(x+r*.2,y+r*.86,r*1.02,r*.34,0,0,tau);c.fill()}
     c.save();c.globalAlpha=alpha
     const gr=c.createRadialGradient(x-r*.36,y-r*.42,r*.06,x,y,r*1.06)
     gr.addColorStop(0,'#ffffff');gr.addColorStop(.16,'#eafcff');gr.addColorStop(.44,col);gr.addColorStop(.84,'#1a0b32');gr.addColorStop(1,'#07040f')
     c.fillStyle=gr;c.beginPath();c.arc(x,y,r,0,tau);c.fill()
     c.save();c.beginPath();c.arc(x,y,r,0,tau);c.clip();c.translate(x,y);c.rotate(rot)
     c.strokeStyle='rgba(255,255,255,.32)';c.lineWidth=max(1,r*.13);c.beginPath();c.ellipse(0,0,r*.8,r*.3,r*.5,-.4,2.2);c.stroke()
     c.strokeStyle=hexFade(col,.55);c.lineWidth=max(1,r*.2);c.beginPath();c.ellipse(0,0,r*.96,r*.44,-r*.6,-2.5,.1);c.stroke()
     if(r>7){
       c.fillStyle='rgba(5,5,14,.88)'
       for(const [hx,hy,hr] of [[-.28,-.22,.15],[-.05,-.36,.14],[.2,-.2,.13]]){c.beginPath();c.arc(hx*r,hy*r,hr*r,0,tau);c.fill()}
     }
     c.restore()
     c.fillStyle='rgba(255,255,255,.72)';c.beginPath();c.ellipse(x-r*.36,y-r*.44,r*.2,r*.12,-.55,0,tau);c.fill()
     c.restore()
   }
   function bowl(s,status,t,now){
     const lanes=(s.lanes||[]).slice(0,6),n=lanes.length
     const phase=status==='running'?(s.phase||'play'):(status==='done'?'done':'idle')
     // ---- hall backdrop
     const sky=c.createLinearGradient(0,96,0,720)
     sky.addColorStop(0,'#2b1548');sky.addColorStop(.36,'#1a1032');sky.addColorStop(.7,'#120b23');sky.addColorStop(1,'#090614')
     c.fillStyle=sky;c.fillRect(0,96,1200,624)
     const halo=c.createRadialGradient(600,110,20,600,110,780)
     halo.addColorStop(0,'rgba(255,196,110,.20)');halo.addColorStop(.5,'rgba(255,140,90,.05)');halo.addColorStop(1,'rgba(0,0,0,0)')
     c.fillStyle=halo;c.fillRect(0,96,1200,624)
     const wall=c.createLinearGradient(0,164,0,298)
     wall.addColorStop(0,'#251339');wall.addColorStop(.6,'#1b0e2e');wall.addColorStop(1,'#120a20')
     c.fillStyle=wall;c.fillRect(0,164,1200,134)
     for(let i=0;i<50;i++){c.fillStyle=i%2?'rgba(255,255,255,.025)':'rgba(0,0,0,.10)';c.fillRect(i*24+(i%2?6:0),164,12,134)}
     c.fillStyle='rgba(255,206,99,.24)';c.fillRect(0,290,1200,3)
     if(!n){text('레인을 준비하고 있어요...',600,380,48,white);return}
     // ---- geometry
     const Y0=n<=2?632:650,Y1=294,gap=n>=4?12:18
     const bottomW=min(520,(1156-gap*(n-1))/n)
     const cxB=i=>600+(i-(n-1)/2)*(bottomW+gap)
     const pz=z=>1-BOWL_DEPTH*z
     const pt=(i,z,u)=>{const p=pz(z);return [600+(cxB(i)-600)*p+u*bottomW*p,Y0+(Y1-Y0)*z]}
     const unit=bottomW*pz(.95)*.26
     // ---- latest strike/spare banner + shake amount
     let ban=null
     for(const ln of lanes){
       const r=ln.lastRoll
       if(!r||!(r.strike||r.spare))continue
       const T=BOWL_ROLL_T+max(0,.55-(r.power||0))*.45,e2=(now-r.ts)/1000
       if(e2>=T+.06&&e2<T+2.15&&(!ban||r.seq>ban.r.seq))ban={r,ln,e:e2,T}
     }
     let shx=0,shy=0
     if(ban&&ban.r.strike){const a=ban.e-ban.T-.06;if(a<.6){const amp=11*exp(-a*7);shx=sin(t*97)*amp;shy=cos(t*83)*amp}}
     // ---- roll sound cues (newest roll only)
     if(s.seq!==undefined&&s.seq!==bowSeenSeq){
       if(bowSeenSeq>=0&&s.seq>bowSeenSeq){
         const r=(s.recentRolls||[]).slice().reverse().find(x=>x.seq===s.seq)||lanes.map(l=>l.lastRoll).find(x=>x&&x.seq===s.seq)
         if(r&&(now-r.ts)/1000<.7){
           const T=BOWL_ROLL_T+max(0,.55-(r.power||0))*.45,el=(now-r.ts)/1000,dly=max(0,T-el)
           burst(1.1,.2,170,.6,'lowpass');tone(74,.95,.05,'sine',0,50)
           tone(96,.18,.2,'sine',dly,42);burst(.42,.24,2100,.7,'bandpass',dly+.02)
           if(r.strike){notes([523,659,784,1046,1318],.085,'triangle',.16,dly+.1);burst(.7,.13,5200,.4,'highpass',dly+.08)}
           else if(r.spare)notes([659,880,1046],.08,'triangle',.15,dly+.1)
           else if(r.gutter){tone(240,.5,.07,'sawtooth',dly,110);burst(.5,.08,500,.5,'lowpass',dly)}
           else if(r.knockedCount>0)notes([740],.06,'triangle',.1,dly+.05)
           else notes([330,247],.07,'triangle',.1,dly+.05)
         }
       }
       bowSeenSeq=s.seq
     }
     // ================================================== lanes (shakes on strike)
     c.save();c.translate(shx,shy)
     for(let i=0;i<n;i++){
       const lane=lanes[i],col=lane.color||'#38bdf8'
       // ---- gutters + LED rails
       for(const side of [-1,1]){
         const gg=c.createLinearGradient(0,Y0,0,Y1)
         gg.addColorStop(0,'#2a3352');gg.addColorStop(.6,'#1a2138');gg.addColorStop(1,'#101527')
         poly([pt(i,-.19,side*.5),pt(i,-.19,side*.60),pt(i,1,side*.60),pt(i,1,side*.5)],gg)
         const a=pt(i,-.19,side*.6),b=pt(i,1,side*.6)
         line(a[0],a[1],b[0],b[1],10,hexFade(col,.20))
         line(a[0],a[1],b[0],b[1],4.2,hexFade(col,.92))
         const a2=pt(i,-.19,side*.5),b2=pt(i,1,side*.5)
         line(a2[0],a2[1],b2[0],b2[1],2.2,'rgba(255,255,255,.38)')
         for(let k=0;k<4;k++){
           const z=((t*.32+k/4+i*.13)%1)*1.15-.15
           const [lx,ly]=pt(i,z,side*.6),lr=2.1+2*(1-z)
           dot(lx,ly,lr*2.2,hexFade(col,.25))
           dot(lx,ly,lr,'#ffffff')
         }
       }
       // ---- wood lane
       const lg=c.createLinearGradient(0,Y0,0,Y1)
       lg.addColorStop(0,'#e6b26b');lg.addColorStop(.32,'#d79e55');lg.addColorStop(.66,'#c88d46');lg.addColorStop(.86,'#dba154');lg.addColorStop(1,'#b87c36')
       poly([pt(i,-.19,-.5),pt(i,-.19,.5),pt(i,1,.5),pt(i,1,-.5)],lg)
       const boards=n>=5?8:n>=3?10:14
       for(let b=1;b<boards;b++){
         const u=-.5+b/boards,p0=pt(i,-.19,u),p1=pt(i,1,u)
         line(p0[0],p0[1],p1[0],p1[1],b%2?1:1.8,b%2?'rgba(74,38,10,.16)':'rgba(255,232,186,.11)')
       }
       for(let b=0;b<boards;b+=2)for(let j=0;j<2;j++){
         const z=(((b*37+j*53+i*29)%90)/100)*.85+.03
         const q0=pt(i,z,-.5+b/boards),q1=pt(i,z,-.5+(b+1)/boards)
         line(q0[0],q0[1],q1[0],q1[1],1,'rgba(90,45,10,.24)')
       }
       const sg=c.createLinearGradient(0,Y0,0,Y1)
       sg.addColorStop(0,'rgba(255,255,255,.15)');sg.addColorStop(.45,'rgba(255,255,255,.03)');sg.addColorStop(.85,'rgba(255,240,210,.15)');sg.addColorStop(1,'rgba(255,240,210,.05)')
       poly([pt(i,-.19,-.17),pt(i,-.19,.17),pt(i,1,.17),pt(i,1,-.17)],sg)
       // ---- pin deck glow + front edge
       const [decz,decy]=pt(i,.9,0),deckW=bottomW*pz(.9)
       const pool=c.createRadialGradient(decz,decy,4,decz,decy,deckW*.95)
       pool.addColorStop(0,'rgba(255,244,214,.34)');pool.addColorStop(.55,'rgba(255,230,180,.10)');pool.addColorStop(1,'rgba(255,230,180,0)')
       c.fillStyle=pool;c.fillRect(decz-deckW,decy-deckW,deckW*2,deckW*2)
       poly([pt(i,.885,-.5),pt(i,.885,.5),pt(i,1,.5),pt(i,1,-.5)],'rgba(30,14,8,.20)')
       const d0=pt(i,.885,-.5),d1=pt(i,.885,.5)
       line(d0[0],d0[1],d1[0],d1[1],7,hexFade(col,.24))
       line(d0[0],d0[1],d1[0],d1[1],2.6,hexFade(col,.9))
       // ---- arrows, approach dots, foul line
       for(let k=-3;k<=3;k++){
         const u=k*.075,z=.335-Math.abs(k)*.032
         poly([pt(i,z+.038,u),pt(i,z,u-.015),pt(i,z,u+.015)],'rgba(72,34,10,.5)')
       }
       for(const u of [-.24,-.12,0,.12,.24]){
         const [dx2,dy2]=pt(i,-.075,u)
         dot(dx2,dy2,3.2*pz(-.075),'rgba(66,32,10,.42)')
       }
       const f0=pt(i,.012,-.5),f1=pt(i,.012,.5)
       line(f0[0],f0[1],f1[0],f1[1],8,'rgba(255,231,176,.26)')
       line(f0[0],f0[1],f1[0],f1[1],3.4,'rgba(255,244,220,.92)')
       // ---- overhead spotlight cone on the pin deck
       {
         const lx=pt(i,1,0)[0],ly=178,lw=max(18,deckW*.34)
         const lc=c.createLinearGradient(0,ly,0,decy+deckW*.1)
         lc.addColorStop(0,'rgba(255,236,190,.30)');lc.addColorStop(.5,'rgba(255,226,160,.10)');lc.addColorStop(1,'rgba(255,226,160,0)')
         poly([[lx-lw/2,ly],[lx+lw/2,ly],[decz+deckW*.66,decy+deckW*.12],[decz-deckW*.66,decy+deckW*.12]],lc)
         const lg2=c.createRadialGradient(lx,ly,1,lx,ly,lw*1.5)
         lg2.addColorStop(0,'rgba(255,248,225,.95)');lg2.addColorStop(.24,'rgba(255,235,180,.55)');lg2.addColorStop(1,'rgba(255,225,150,0)')
         dot(lx,ly,lw*1.5,lg2,lw*.55)
         dot(lx,ly,lw*.34,'#fffaf0')
       }
       // ---- pins
       const roll=lane.lastRoll
       const rollT=BOWL_ROLL_T+max(0,.55-((roll&&roll.power)||0))*.45
       const e=roll?(now-roll.ts)/1000:-1
       const animating=!!roll&&e<rollT+BOWL_SCATTER+.35
       for(let idx=0;idx<10;idx++){
         const [row,px]=PIN_POS[idx]
         const z=.905+row*.030,psf=pz(z)/pz(.95)
         const [cxz,py]=pt(i,z,0)
         const bx=cxz+px*unit*psf,ph=unit*1.36*psf,pw=unit*.58*psf
         const knockedNow=animating&&roll.knocked&&roll.knocked.includes(idx)
         const standing=knockedNow?true:!!lane.standing[idx]
         if(!standing)continue
         if(knockedNow){
           const delay=rollT+.02+row*.03+abs(px-roll.x)*.04+((idx*7)%5)*.012
           const sd=clamp((e-delay)/BOWL_SCATTER)
           if(sd>0){
             const dx=roll.x-px,dir=dx===0?(idx%2?1:-1):sgn(dx)
             const swp=dir*unit*(1.1+2.8*sd)*(.7+roll.power*.6)*psf
             const lift=unit*(.35+1.6*sd)*(.55+roll.power*.7)*psf
             const grav=unit*2.5*sd*sd*psf
             const fx=bx+swp,fy=py-lift+grav
             const rot=dir*(sin(sd*PI*1.1)*1.35+sd*.9)+idx*.35*sd
             c.fillStyle='rgba(0,0,0,'+(.26*(1-sd))+')';c.beginPath();c.ellipse(bx+swp*.45,py,pw*.85,pw*.3,0,0,tau);c.fill()
             paintPin(fx,fy,ph,pw,rot,1-clamp((sd-.7)/.3)*.95,1-.18*sd)
             continue
           }
         }
         let wob=0
         if(roll&&e>=rollT-.04&&e<rollT+.5){
           const k=clamp((e-rollT+.04)/.54)
           wob=sin((e-rollT)*46+idx*1.7)*.17*(1-k)*max(0,1-abs(roll.x-px)/1.5)
         }
         c.fillStyle='rgba(0,0,0,.3)';c.beginPath();c.ellipse(bx+unit*.05,py+1,pw*.82,pw*.26,0,0,tau);c.fill()
         paintPin(bx,py,ph,pw,wob,1,1)
       }
       // ---- rolling ball, trail, impact sparks
       if(roll){
         const gside=roll.gutterSide||(roll.spin>=0?1:-1)
         const ballPos=ee=>{
           const q=clamp(ee/rollT)
           const z=ee<=rollT?.905*pow(q,.95):.905+.07*clamp((ee-rollT)/.3)
           const p=pz(z),psf=p/pz(.95)
           const [cxz,by]=pt(i,z,0)
           const xoff=roll.gutter?gside*(bottomW*p*.5)*clamp(.14*q+1.15*pow(q,2.1)):roll.x*unit*psf*(.28*q+.72*pow(q,2.3))
           return {x:cxz+xoff,y:by,r:bottomW*.098*p}
         }
         if(e>0&&e<rollT+.26){
           for(let j=5;j>=1;j--){
             const ee=e-j*.04
             if(ee<=0)continue
             const bp=ballPos(ee)
             c.fillStyle=hexFade(col,.075*(1-j/6));c.beginPath();c.arc(bp.x,bp.y,bp.r*.82,0,tau);c.fill()
           }
           const bp=ballPos(e)
           paintBall(bp.x,bp.y,bp.r,col,e*15,e<=rollT?1:1-clamp((e-rollT)/.22),true)
         }
         if(!roll.gutter&&e>=rollT-.02&&e<rollT+.72){
           const age2=max(0,e-rollT),iy=pt(i,.95,0)[1],ix=pt(i,.95,0)[0]+roll.x*unit
           const fl=c.createRadialGradient(ix,iy,2,ix,iy,unit*(2.2+age2*4))
           fl.addColorStop(0,'rgba(255,250,220,'+(.75*clamp(1-age2/.32))+')');fl.addColorStop(1,'rgba(255,230,160,0)')
           c.fillStyle=fl;c.beginPath();c.arc(ix,iy,unit*(2.4+age2*5),0,tau);c.fill()
           for(let k=0;k<12;k++){
             const a=k*tau/12+seed(roll.seq)*6.28,sp=unit*(1.2+age2*7)*(.6+((k*7)%5)/5)
             c.fillStyle=hexFade(k%2?'#ffe9a8':'#ffffff',clamp(1-age2/.6)*.9)
             c.beginPath();c.arc(ix+cos(a)*sp,iy+sin(a)*sp*.55-unit*age2*1.2,max(1,unit*.09*(1-age2/.7)),0,tau);c.fill()
           }
         }
       }
       // ---- per-lane popup
       if(roll&&e>=rollT+.08&&e<rollT+1.95){
         const age2=e-rollT-.08,pop=min(1,age2*7+.4),fo=clamp((1.95-(e-rollT))/.4)
         const fsize=n<=2?56:n===3?44:n===4?34:28
         let msg,col2
         if(roll.strike){msg='STRIKE!';col2='#ffe066'}
         else if(roll.spare){msg='SPARE!';col2='#7ff3ff'}
         else if(roll.gutter){msg='GUTTER';col2='#a9bcdc'}
         else if(roll.label==='MISS'){msg='0핀';col2='#cbd5ef'}
         else {msg=(roll.knockedCount||0)+'핀!';col2='#ffffff'}
         const [pxc,pyc]=pt(i,.5,0)
         c.save();c.translate(pxc,pyc-40*pop);c.scale(pop,pop);c.globalAlpha=fo
         font(fsize);c.textAlign='center';c.textBaseline='middle';c.lineJoin='round'
         c.lineWidth=fsize*.55;c.strokeStyle=hexFade(col2,.28);c.strokeText(msg,0,0,bottomW*.96)
         c.lineWidth=max(4,fsize*.18);c.strokeStyle='rgba(10,8,28,.9)';c.strokeText(msg,0,0,bottomW*.96)
         c.fillStyle=col2;c.fillText(msg,0,0,bottomW*.96)
         c.restore()
       }
     }
     c.restore()
     // ================================================== lane header cards
     for(let i=0;i<n;i++){
       const lane=lanes[i],col=lane.color||'#38bdf8'
       const cardW=min(236,bottomW+(n>1?gap:0)-6)
       const cardH=n<=2?66:n===3?60:n===4?54:50
       const x0=cxB(i)-cardW/2,y0=102
       const ready=phase==='play'&&lane.status==='ready'
       if(ready){
         const pulse=.5+.5*sin(t*4+i)
         rr(x0-2,y0-2,cardW+4,cardH+4,16);c.lineWidth=7;c.strokeStyle=hexFade(col,.14+.22*pulse);c.stroke()
       } else if(lane.lastRoll){
         const e2=(now-lane.lastRoll.ts)/1000
         if(lane.lastRoll.strike&&e2<2.4){rr(x0-3,y0-3,cardW+6,cardH+6,17);c.lineWidth=10;c.strokeStyle=hexFade('#ffe066',.36*max(0,1-e2/2.4));c.stroke()}
       }
       rr(x0,y0,cardW,cardH,14);c.fillStyle='rgba(10,9,28,.88)';c.fill()
       rr(x0,y0,cardW,cardH,14);c.lineWidth=2.4;c.strokeStyle=ready?hexFade(col,.62+.38*sin(t*4+i)):hexFade(col,.55);c.stroke()
       rect(x0+6,y0+7,5,cardH-14,col,3)
       const nameFont=n<=2?22:n===3?18:n===4?15:13
       const nx=x0+18,ny=y0+cardH*.30
       dot(nx+2,ny,4,col)
       text(lane.name,nx+13,ny,nameFont,white,cardW-78,'left')
       let stTxt='',stCol=col
       if(phase==='play'){
         if(lane.status==='rolling'){stTxt='굴러가는 중';stCol='#ffe066'}
         else if(lane.status==='done'){stTxt='✓ 완료';stCol='#8ff5b0'}
         else {stTxt=(lane.ball===2?'2구':'1구')+' 준비';stCol=col}
       } else if(phase==='countdown'){stTxt='대기';stCol='#b9c6e8'}
       else if(phase==='between'){stTxt='완료';stCol='#8ff5b0'}
       else if(phase==='idle'){stTxt='READY';stCol=col}
       if(stTxt)text(stTxt,x0+cardW-9,ny,nameFont*.64,stCol,60,'right')
       const tf=Math.max(1,s.totalFrames||3)
       const bw=n<=2?34:n===3?29:n===4?24:20,bh=n<=2?26:n===3?23:n===4?19:16,bgap=n<=2?5:4
       const fy=y0+cardH*(n<=2?.72:.70)
       for(let f=0;f<tf;f++){
         const fr=(lane.frames&&lane.frames[f])||{marks:[]},bx=x0+14+f*(bw+bgap),cur=f===(lane.frameIndex||0)
         rr(bx,fy-bh/2,bw,bh,6);c.fillStyle=cur?hexFade(col,.22):'rgba(255,255,255,.06)';c.fill();c.lineWidth=cur?1.6:1;c.strokeStyle=cur?hexFade(col,.9):'rgba(255,255,255,.16)';c.stroke()
         const marks=fr.marks||[]
         const str=marks.length>=2?marks.join(''):(marks[0]||'')
         if(str){
           const sc2=marks.includes('X')?'#ffe066':marks.includes('/')?'#7ff3ff':white
           text(str,bx+bw/2,fy+1,min(bh*.56,(bw-4)/str.length*1.5),sc2,bw-3)
         }
       }
       const tfSize=n<=2?26:n===3?21:n===4?18:16
       text(String(lane.total??0),x0+cardW-(n<=2?31:23),fy+1,tfSize,'#ffe066',46,'right')
       text('점',x0+cardW-8,fy+2,tfSize*.52,'#c9b98d',20,'right')
     }
     // ================================================== big celebration banner
     if(ban){
       const ageB=ban.e-ban.T-.06,pop=min(1,ageB*6+.35),fo=clamp((2.15-(ban.e-ban.T))/.45)
       const strikeB=ban.r.strike,gc=strikeB?'#ffe066':'#7ff3ff',yy=372
       c.save();c.globalAlpha=fo
       const gl=c.createRadialGradient(600,yy,10,600,yy,400)
       gl.addColorStop(0,strikeB?'rgba(255,224,102,.32)':'rgba(125,243,255,.28)');gl.addColorStop(1,'rgba(0,0,0,0)')
       c.fillStyle=gl;c.beginPath();c.arc(600,yy,400,0,tau);c.fill()
       for(let k=0;k<2;k++){
         const pr=(ageB*.85+k*.4)%1
         c.beginPath();c.arc(600,yy,70+pr*270,0,tau);c.lineWidth=9*(1-pr);c.strokeStyle=hexFade(gc,(1-pr)*.6);c.stroke()
       }
       if(strikeB)for(let k=0;k<26;k++){
         const a=k*tau/26+seed(ban.r.seq)*6.28,sp=120+ageB*340*(.5+((k*11)%7)/7)
         local(600+cos(a)*sp,yy+sin(a)*sp*.55+ageB*ageB*90,1,a+ageB*5,()=>rect(-4,-6,8,12,colors[k%6],2))
       }
       c.translate(600,yy);c.scale(pop+.06*sin(ageB*24)*exp(-ageB*5),pop)
       const big=strikeB?'STRIKE! 💥':'SPARE! ✨'
       font(strikeB?128:106);c.textAlign='center';c.textBaseline='middle';c.lineJoin='round'
       c.lineWidth=38;c.strokeStyle=hexFade(gc,.26);c.strokeText(big,0,0,1130)
       c.lineWidth=16;c.strokeStyle='rgba(16,8,36,.92)';c.strokeText(big,0,0,1130)
       const tg=c.createLinearGradient(0,-70,0,70);tg.addColorStop(0,'#fffbd6');tg.addColorStop(.5,gc);tg.addColorStop(1,strikeB?'#ff9b2e':'#35c8ff')
       c.fillStyle=tg;c.fillText(big,0,0,1130)
       const sub=`${ban.ln.name}  +${strikeB?30:20}점!`
       font(38);c.fillStyle='#ffffff';c.lineWidth=7;c.strokeStyle='rgba(15,8,35,.88)';c.strokeText(sub,0,102,900);c.fillText(sub,0,102,900)
       c.restore()
     }
     // ================================================== phase overlays
     if(phase==='countdown'){
       const remain=max(0,((s.countdownEndsAt||now)-now)/1000),num=max(1,ceil(remain))
       if(bowCue!=='cd'+num){bowCue='cd'+num;notes([392+(3-Math.min(3,num))*98],.1,'triangle',.14)}
       rect(0,96,1200,624,'rgba(6,5,20,.58)')
       const cx=600,cy=396,R=136,frac=remain-floor(remain)||1
       c.beginPath();c.arc(cx,cy,R,0,tau);c.lineWidth=22;c.strokeStyle='rgba(255,206,99,.16)';c.stroke()
       c.beginPath();c.arc(cx,cy,R,0,tau);c.lineWidth=16;c.strokeStyle='rgba(255,255,255,.12)';c.stroke()
       c.beginPath();c.arc(cx,cy,R,-PI/2,-PI/2+tau*frac);c.lineWidth=16;c.lineCap='round';c.strokeStyle='#ffce63';c.stroke()
       c.textAlign='center';c.textBaseline='middle';c.lineJoin='round'
       font(196);c.lineWidth=28;c.strokeStyle='rgba(255,206,99,.3)';c.strokeText(String(num),cx,cy-8)
       c.fillStyle='#ffffff';c.fillText(String(num),cx,cy-8)
       font(50);c.fillStyle='#ffe9a8';c.fillText(`FRAME ${s.frame||1}  ·  투구 준비!`,600,214)
       font(32);c.fillStyle='rgba(255,255,255,.86)';c.fillText(s.mode==='team'?'각 팀 레인에서 누구나 폰을 휘둘러 투구!':'내 레인에서 폰을 휘둘러 투구!',600,588,1080)
     } else if(phase==='play'&&s.countdownEndsAt){
       const ago=(now-s.countdownEndsAt)/1000
       if(ago>=0&&ago<.85){
         if(bowCue!=='go'){bowCue='go';notes([523,659,784],.07,'triangle',.15);burst(.35,.12,2600,.6,'bandpass')}
         const fo=clamp(1-ago/.85),sc=1+ago*.5
         c.save();c.globalAlpha=fo;c.translate(600,392);c.scale(sc,sc)
         font(124);c.textAlign='center';c.textBaseline='middle';c.lineJoin='round'
         c.lineWidth=34;c.strokeStyle='rgba(255,206,99,.3)';c.strokeText('투구! 🎳',0,0,1100)
         c.lineWidth=16;c.strokeStyle='rgba(16,8,36,.9)';c.strokeText('투구! 🎳',0,0,1100)
         const tg=c.createLinearGradient(0,-60,0,60);tg.addColorStop(0,'#fffbd6');tg.addColorStop(1,'#ffb23e')
         c.fillStyle=tg;c.fillText('투구! 🎳',0,0,1100);c.restore()
       } else if(bowCue!=='go')bowCue='go'
     }
     if(phase==='between'){
       rect(0,96,1200,624,'rgba(6,5,20,.58)')
       const fin=(s.frame||1)>=(s.totalFrames||3)
       panel(320,258,560,150,'rgba(20,13,44,.94)')
       text(`FRAME ${s.frame} 완료!`,600,312,62,'#ffe9a8')
       text(fin?'결과 집계 중... 잠시만요!':`잠시 후 FRAME ${(s.frame||0)+1} 시작!`,600,372,33,'#e6edff')
       const sorted=lanes.slice().sort((a,b)=>(b.total||0)-(a.total||0)).slice(0,3)
       sorted.forEach((l,k)=>{
         const w=min(200,1120/sorted.length-10),x=600+(k-(sorted.length-1)/2)*(w+12)
         rr(x-w/2,430,w,42,21);c.fillStyle=hexFade(l.color,.24);c.fill();c.lineWidth=2;c.strokeStyle=hexFade(l.color,.9);c.stroke()
         text(`${k+1}위 ${l.name} ${l.total||0}점`,x,452,20,white,w-14)
       })
     }
     if(phase==='done'){
       rect(0,96,1200,624,'rgba(5,4,16,.82)')
       confetti(t)
       const results=s.results||[]
       text('🏆 최종 결과',600,140,42,'#ffe9a8')
       const top=results[0]
       if(top){
         rr(146,164,908,126,29);c.lineWidth=10;c.strokeStyle=hexFade(top.color,.28);c.stroke()
         rr(150,168,900,118,26);c.fillStyle='rgba(28,16,56,.94)';c.fill();c.lineWidth=3;c.strokeStyle=hexFade(top.color,.95);c.stroke()
         rect(162,186,8,82,top.color,4)
         text(`${top.name} 우승!`,600,208,58,'#ffffff',820)
         const mv=s.mvp&&s.mvp.nickname&&s.mode==='team'?`  ·  🏅 MVP ${s.mvp.nickname}`:''
         text(`${top.total}점 / ${s.maxTotal||90}점${mv}`,600,258,32,'#ffe066',850)
       }
       const pod=results.slice(0,3)
       pod.forEach((r,k)=>{
         const cx=600+(k-(pod.length-1)/2)*372,w=344,h=k===0?262:228,y=k===0?330:364
         if(k===0){rr(cx-w/2-4,y-4,w+8,h+8,27);c.lineWidth=10;c.strokeStyle=hexFade(r.color,.3);c.stroke()}
         rr(cx-w/2,y,w,h,24);c.fillStyle='rgba(20,13,44,.94)';c.fill();c.lineWidth=k===0?4:2.4;c.strokeStyle=hexFade(r.color,.95);c.stroke()
         text(['🥇','🥈','🥉'][k]||'🏅',cx,y+42,50)
         text(r.name,cx,y+92,30,white,w-28)
         const marks=(r.frames||[]).map(f=>f.length?(f.length===1?f[0]:f[0]+f[1]):'').join('   ')||'-'
         text(marks,cx,y+h-84,24,'#cfd8f5',w-30)
         text(`${r.total}점`,cx,y+h-40,46,'#ffe066',w-30)
       })
       const rest=results.slice(3,6)
       if(rest.length)text(rest.map((r,i)=>`${i+4}위 ${r.name} ${r.total}점`).join('    ·    '),600,656,24,'#dbe4ff',1080)
       text('MC가 다시 하기를 누르면 한 판 더!',600,696,22,'rgba(255,255,255,.62)')
     }
     // ================================================== bottom hint pill
     if(phase==='idle'||phase==='play'){
       const hint=phase==='idle'?'🎳 폰을 휘둘러 스트라이크!  ·  스타트 버튼을 누르면 시작!':'폰을 휘둘러 투구!  ·  스트라이크 30점 / 스페어 20점 / 핀당 1점'
       c.save();rr(600-335,686,670,28,14);c.fillStyle='rgba(8,6,22,.74)';c.fill();c.lineWidth=1;c.strokeStyle='rgba(255,255,255,.12)';c.stroke();c.restore()
       text(hint,600,701,19,'#e6edff',640)
     }
   }
   function drawFrame(g,now,t){
     const {id,status,state:s}=g,[title,hint,accent,bg]=catalog[id]
     const dt=clamp(t-last,0,.1);last=t
     const key=id+status+s.round
     if(key!==phase){
       phase=key;age=0;lastBeat=0;lastEvent=0;cue='';prevLead='';smooth.clear()
       tapPrev.clear();tapFlash.clear();tapBar.clear();tapPage=0;tapPageAt=t;tapPageN=0
       if(id==='bowling'){bowSeenSeq=s.seq??-1;bowCue=''}
       if(id==='tap_rush')kayReset()
       if(status==='popped')notes([155,88,522,660,784,1046],.087,'triangle',.18)
       else if(status==='signal')notes([986],.14)
       else if(['done','reveal'].includes(status))notes([523,659,784,1046])
       else if(!['idle','countdown','waiting'].includes(status))notes([392,523],.085)
     }else age+=dt
     const grad=c.createLinearGradient(0,0,0,canvas.height);grad.addColorStop(0,bg);grad.addColorStop(1,ink)
     c.setTransform(1,0,0,1,0,0);rect(0,0,canvas.width,canvas.height,grad)
     c.setTransform(scale,0,0,scale,dx,dy);c.lineCap='round'
     for(let i=0;i<47;i++)spark(i*327%1197,117+i*87%597,2+abs(sin(i+t*.78))*5,'#ffffff26')
     const end=status==='countdown'?s.countdownEndsAt:s.endsAt||s.signalEndsAt
     const remaining=end?max(0,(end-now)/1000):0
     let tag=s.totalRounds>1?'ROUND  '+s.round+' / '+s.totalRounds:''
     const timed=id!=='blind_timer'&&end&&['running','question','signal'].includes(status)
     let display=timed?remaining.toFixed(1)+'초':id==='lucky_draw'&&status!=='idle'?(s.winnersCount||1)+'명 추첨':''
     if(id==='bowling'){
       tag=status==='idle'?`${s.totalFrames||3}프레임 · ${s.maxTotal||90}점 만점`:`FRAME ${s.frame||1} / ${s.totalFrames||3}  ·  ${s.mode==='team'?'팀전':'개인전'}`
       display=status==='done'?'🏆 결과':status==='idle'?'':(s.phase==='countdown'?'준비!':s.phase==='between'?'프레임 종료':max(0,((s.frameEndsAt||now)-now)/1000).toFixed(1)+'초')
     }
     if(id==='tap_rush'){
       if(g.practice){
         tag=status==='countdown'?'🚩 연습 경기 · 봇 10명':'🚩 연습 경기 · 실시간 1~10위'
         display=status==='countdown'?'출발 준비!':`🏁 ${s.finishedCount||0}/${s.liveTotal||0} 완주`
       }else{
         tag=status==='idle'?'200m · 터치 1회 = 1m':`실시간 1~10위  ·  ${s.liveTotal||0}명`
         display=status==='countdown'?'출발 준비!':status==='running'?`🏁 ${s.finishedCount||0}/${s.liveTotal||0} 완주`:''
       }
     }
     header(title,accent,display,tag)
     if(id==='bowling'){bowl(s,status,t,now);return}
     if(id==='tap_rush'){kayak(s,status,t,dt,now);return}
     if(status==='idle'){
       for(let i=0;i<3;i++)bot(600+(i-1)*193,272+(i===1?0:29),i===1?1.65:1, i===1?accent:colors[i+1],t+i,.12*sin(t*2+i))
       text(title,600,478,85);text(hint,600,586,37,accent,1070)
       text('휴대폰을 준비하세요',600,665,25,'#d7e4ff');return
     }
     if(status==='countdown'){
       const n=max(1,Math.ceil(remaining))
       if(cue!==n){cue=n;notes([420],.09)}
       ring(600,367,197,remaining%1,accent,14);text(n,600,360,202);text(hint,600,646,37,accent);return
     }
     if(timed&&remaining<=3&&cue!==Math.ceil(remaining)){cue=Math.ceil(remaining);notes([620],.07)}
     if(t-lastBeat>.18){
       const lead=s.live?.[0]?.nickname||s.karts?.find(k=>k.rank===1)?.name
       const ev=s.recentThrows?.at(-1)
       if(lead&&prevLead&&lead!==prevLead){notes([660,888],.06);lastBeat=t}
       if(lead)prevLead=lead
       if(ev&&ev.seq!==lastEvent){notes(ev.hit?[822,1132]:[320,209],.056,'triangle');lastEvent=ev.seq;lastBeat=t}
       if(id==='kart_race'&&s.lastBoost?.seq&&s.lastBoost.seq!==lastEvent){notes([330,495,660],.07,'triangle');lastEvent=s.lastBoost.seq;lastBeat=t}
       if(id==='lucky_draw'&&status==='rolling'){notes([370],.04,'triangle');lastBeat=t}
       if(id==='balloon_pop'&&status==='running'&&s.totalPumps!==lastEvent){notes([260+s.pressure*4],.06,'triangle');lastEvent=s.totalPumps;lastBeat=t}
       if(id==='tap_rush'&&status==='running'&&s.winner&&s.winner.finishMs!==kayWinSeen){kayWinSeen=s.winner.finishMs;notes([523,659,784,1046,1318],.09,'triangle',.16);burst(.5,.1,4200,.5,'highpass');lastBeat=t}
     }
     if(id!=='tap_rush')switch(id){
       case 'ox_quiz':case 'chosung_quiz':quiz(id,s,status,t,accent);break
       case 'lucky_draw':lottery(s,t,status==='done',now);break
       case 'balloon_pop':balloon(s,t,status==='popped');break
       case 'blind_timer':clock(s,now);break
       case 'color_reflex':reflex(s,status,t);break
       case 'kart_race':kart(s,t,dt,now);break
       case 'snowball_fight':snow(s,t,now);break
     }
   }
   function draw(g,now,t){
     if(!scale)return
     if(practice.active){
       // 연습 모드: 실제 상태(state.game)가 무엇이든 연습 화면만 그린다 — 서버·방 상태와 무관.
       const endT=pracEndT(t)
       if(t>=endT){pracFinish();return}
       const pg=practiceFrame(t,now)
       if(!pg)return
       drawFrame(pg,now,t)
       // 전원 완주 후 3초 뒤 로비로 부드럽게 돌아가기 위한 페이드아웃
       const fo=clamp((t-(endT-.55))/.55)
       if(fo>0){c.save();c.setTransform(1,0,0,1,0,0);c.fillStyle=`rgba(5,12,24,${(fo*.94).toFixed(3)})`;c.fillRect(0,0,canvas.width,canvas.height);c.restore()}
       return
     }
     if(!g)return
     drawFrame(g,now,t)
   }
   return {draw,dispose:()=>{obs.disconnect();if(practice.active){practice.active=false;practice.startT=null;practiceApi=null}}}
 }
 return {catalog,accepts,mount,sound,practice,win:()=>notes([523,659,784,1046])}
})()
