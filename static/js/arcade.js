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
  bowling:['볼링','폰을 휘둘러 볼링공을 굴려요! 스트라이크 30점 · 만점 90점','#ffce63','#37194f'],
  sprint_100m:['100m 달리기','왼발·오른발 번갈아 톡톡! 먼저 100m 결승선을 통과하세요','#ff6b81','#14224f'],
  archery:['양궁','바람 칸만큼 보정해서 3세트 합계로 승부','#ffd166','#123a2a'],
  flash_memory:['반짝 기억','반짝이는 컬러 순서를 기억해서 그대로 따라 누르세요','#f472b6','#2a1220']
 }
 const colors=['#73f5d2','#ff768d','#ffd567','#89baff','#c899ff','#ffac6b']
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
   if(['sprint_100m','archery','flash_memory'].includes(g.id))return g.status!=='idle'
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
     rect(38,29,12,43,accent,6);text(title,68,50,38,white,370,'left')
     text(tag,600,50,22,accent,300)
     text(right,1006,50,30,white,290,'right')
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
   const KAY_GOAL=200,KAY_X0=118,KAY_X1=1090,KAY_TOP=152,KAY_BOT=660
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
     c.save();c.globalAlpha=alpha;c.translate(600,124);c.scale(pop,pop)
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
     text('10초에 멈추세요    ·    '+(s.submittedCount||0)+'명 제출',600,616,36)
     text((s.submittedNames||[]).slice(-6).join('    '),600,660,24,colors[0],1090)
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
   // ================================================= 🏎️ 카트 레이스 (미니맵·응원 피드·LAP·부스터!)
   function kart(s,t,dt,now){
     const theme=s.theme==='xmas'?'xmas':'day'
     const cars=(s.karts||[]).slice().sort((a,b)=>a.rank-b.rank)
     const lead=cars[0]?.dist||0
     const near=clamp(lead-158,0,645)
     const road=(lane,z)=>[430+(lane-1)*(245-145*z),640-465*z]
     // ---- 배경 (낮 서킷 / 크리스마스 밤)
     if(theme==='xmas'){
       const sky=c.createLinearGradient(0,96,0,300);sky.addColorStop(0,'#060a24');sky.addColorStop(1,'#241350')
       c.fillStyle=sky;c.fillRect(0,96,W,214)
       for(let i=0;i<70;i++){const sx=(i*131+7)%W,sy=100+((i*61)%176);dot(sx,sy,1.4+((i*7)%3)*.6,'#ffffffcc')}
       dot(1034,150,34,'#fff6cf');dot(1050,142,29,'#0a0e2a')
       for(let i=0;i<19;i++){const x=i*45;rect(x,120,43,134,i%2?'#1a1f52':'#141842')
         for(let j=0;j<4;j++)rect(x+5,126+j*20,11,5,i%2?'#ff6b8a99':'#ffd16699')}
     }else{
       for(let i=0;i<19;i++){const x=i*45;rect(x,120,43,134,i%2?'#6b4c7f':'#573a70')
         for(let j=0;j<4;j++)rect(x+5,126+j*20,11,5,'#ffda7280')}
     }
     poly([[270,166],[590,166],[862,706],[-10,706]],theme==='xmas'?'#1b2446':'#273048')
     for(let i=0;i<26;i++){
       const z=(i*16-near%16)/355;if(z<0||z>1)continue
       for(const side of [-1,1]){
         const [x,y]=road(1+side*.5,z);line(x,y,x+side*2,y+8,4,'#b5c6e5')
         const [rx]=road(1+side*1.5,z);line(rx,y,rx+side*8,y+18,10,(i+floor(near/16))%2?white:'#ff696f')
         if(theme==='xmas'&&i%3===0){const [tx,ty]=road(1+side*1.72,z);local(tx,ty,1-.62*z,0,()=>{poly([[0,-46],[-15,0],[15,0]],'#1f8a5a');poly([[0,-32],[-11,0],[11,0]],'#22a86c');dot(0,-42,4,'#ffe066')})}
       }
     }
     if(theme==='xmas')for(let i=0;i<54;i++){dot((i*173+sin(t*.7+i)*52+t*12)%W,100+((i*97+t*(46+i%4*18))%596),1.6+(i%3),'#ffffffaa')}
     for(const it of s.items||[]){
       if(it.used)continue
       const z=(it.dist-near)/355;if(z<0||z>1)continue
       const [x,y]=road(it.lane,z)
       local(x,y,1-.47*z,0,()=>{
         if(it.kind==='boost'){dot(0,0,30,'#ffb53933');poly([[-5,-26],[-21,6],[-3,6],[-10,27],[21,-9],[4,-9],[13,-26]],'#ffe04e')}
         else{rect(-33,-13,66,24,'#ff574c',4);for(let j=-26;j<29;j+=22)line(j,6,j+8,-8,6,white)}
       })
     }
     const finish=(1000-near)/355
     if(finish<=1)for(let i=0;i<16;i++)rect(270+i*20,160,20,12,i%2?ink:white)
     const used=[],spots={}
     cars.forEach((p,i)=>{
       const z=clamp((p.dist-near)/355),[tx,y]=road(p.lane,z)
       let x=tx
       for(let n=1;n<12&&used.some(a=>abs(a.x-x)<87&&abs(a.y-y)<69);n++)x=tx+ceil(n/2)*(n%2?88:-88)
       if(x<45||x>772)x=clamp(tx+((i%5)-2)*43,44,775)
       used.push({x,y});spots[p.kid]={x,y}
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
         if(theme==='xmas'){poly([[-20,-38],[0,-64],[20,-38]],'#e0314b');rect(-22,-42,44,9,white,4.5);dot(0,-68,6,white)}
         rect(-47,theme==='xmas'?-92:-65,94,24,ink,8);text(p.name,0,theme==='xmas'?-80:-53,18,white,87)
       })
     })
     // ---- LAP 알약
     const lap=cars.length?clamp(cars[0].lap||1,1,s.laps||2):1
     rr(600-92,124,184,50,25);c.fillStyle='#fff1d6';c.fill();c.lineWidth=3;c.strokeStyle='#e0b980';c.stroke()
     text('LAP '+lap,600,150,30,'#3a2410',168)
     // ---- 부스터! 팝업 (패드 통과)
     for(const pp of s.padPops||[]){
       const age=(now-(pp.ts||0))/1000
       if(age<0||age>1.6)continue
       const sp=spots[pp.kid]||{x:520,y:500}
       const pop=min(1,age*8+.3),fo=clamp(1.6-age)
       c.save();c.globalAlpha=fo;c.translate(clamp(sp.x,120,760),sp.y-66-pop*22);c.scale(pop,pop)
       font(22);const tw=c.measureText('🔥 부스터!').width+34
       rr(-tw/2,-17,tw,34,17);c.fillStyle='rgba(34,20,6,.9)';c.fill();c.lineWidth=2.4;c.strokeStyle='#ffd166';c.stroke()
       text('🔥 부스터!',0,1,22,'#ffe066',tw-12)
       c.restore()
     }
     // ---- 좌측 미니맵
     panel(28,112,240,196,'rgba(8,10,24,.86)')
     c.save();c.translate(148,198)
     c.beginPath();c.ellipse(0,0,82,48,0,0,tau);c.lineWidth=15;c.strokeStyle='rgba(255,255,255,.14)';c.stroke()
     c.beginPath();c.ellipse(0,0,82,48,0,0,tau);c.lineWidth=4;c.strokeStyle='rgba(255,255,255,.62)';c.stroke()
     c.setLineDash([5,9]);c.beginPath();c.ellipse(0,0,82,48,0,0,tau);c.lineWidth=2;c.strokeStyle='rgba(255,209,102,.55)';c.stroke();c.setLineDash([])
     text('🏁',82,2,18)
     cars.forEach((p,i)=>{
       const a=clamp((p.dist||0)/1000,0,1)*tau-PI/2
       const mx=cos(a)*82,my=sin(a)*48
       if(i===0){dot(mx,my,12,hexFade(p.color||'#fff',.35))}
       dot(mx,my,i===0?8:6.5,p.color||'#fff')
     })
     c.restore()
     text('진행 '+round(clamp(lead/1000,0,1)*100)+'% · '+(s.laps||2)+'바퀴',148,262,14,'#ffd166',190)
     text('⚡가속  🚧감속',148,288,14,'#c9d6ef',200)
     // ---- 좌측 응원 부스터 피드
     const feed=(s.cheerFeed||[]).slice(-4)
     feed.forEach((f,i)=>{
       const age=(now-(f.ts||0))/1000,fo=clamp(1.5-age/.6)
       const y=322+i*34
       rr(28,y-14,240,28,14);c.fillStyle=`rgba(12,16,36,${(0.84*fo).toFixed(3)})`;c.fill()
       rect(34,y-9,4,18,f.color||'#ffd166',2)
       text(`🔥 ${f.name} · 팀원 ${f.boosters||1}명 응원 부스터!`,44,y,14,hexFade('#ffffff',fo),218,'left')
     })
     // ---- 우측 골인 순위
     const n=cars.length,h=min(52,470/max(n,1))
     panel(852,112,318,min(540,64+max(n,1)*h+14),'rgba(8,10,24,.86)')
     text('골인 순위',876,140,22,'#b2c6e9',200,'left')
     cars.forEach((p,i)=>{
       const y=178+i*h
       text(i+1,874,y,18,i===0?'#ffd166':i===1?'#d7e3ff':i===2?'#f0a35e':`rgba(225,242,255,.6)`)
       rect(888,y-10,4,20,p.color,2)
       text(p.name,900,y,min(21,h*.46),white,130,'left')
       text(p.finished?'골인':p.stun?'충돌':p.cheerBoost?'응원!':p.padBoost?'가속':round(p.dist)+'m',1158,y,min(19,h*.42),p.finished?'#ffe066':(p.color||'#fff'),92,'right')
       meter(900,y+13,236,5,p.dist/1000,p.color)
     })
   }

   // ================================================= 🏃 100m 달리기 (전광판)
   const SP_X0=92,SP_X1=822,SP_TOP=250,SP_BOT=662
   const sprintState={x:new Map(),y:new Map()}
   function sprintReset(){sprintState.x.clear();sprintState.y.clear()}
   function spRunner(x,y,k,col,t,moving){
     local(x,y,k,0,()=>{
       const sw=moving?sin(t*20):.2*sin(t*3)
       line(-12*sw-1,-6,-16*sw*1.5-4,-1,6,col)
       line(12*sw+1,-6,16*sw*1.5+4,-1,6,col)
       dot(-16*sw*1.5-5,0,5,white);dot(16*sw*1.5+5,0,5,white)
       line(0,-31,0,-5,7,col)
       line(-4,-27,-16-9*sw,-14+6*sw,5,col)
       line(4,-27,16+9*sw,-14-6*sw,5,col)
       dot(0,-41,11,white);dot(0,-42,9.5,'#ffd7c2');rect(-9,-51,18,7,col,4)
       dot(-3.5,-42,1.6,ink);dot(3.5,-42,1.6,ink);line(-2.5,-37,2.5,-37,1.6,ink)
     })
   }
   function sprint(s,status,t,dt,now){
     const sky=c.createLinearGradient(0,96,0,SP_TOP);sky.addColorStop(0,'#0a1230');sky.addColorStop(1,'#1a2756')
     c.fillStyle=sky;c.fillRect(0,96,W,SP_TOP-96)
     for(let i=0;i<170;i++){const sx=(i*97+13)%W,sy=104+((i*53)%(SP_TOP-118));c.fillStyle=i%5===0?'#ffd166aa':i%3===0?'#7c8cff88':'#ffffff26';c.fillRect(sx,sy,3,3)}
     const tr=c.createLinearGradient(0,SP_TOP,0,SP_BOT);tr.addColorStop(0,'#2c4dd4');tr.addColorStop(.5,'#2444c0');tr.addColorStop(1,'#192f92')
     c.fillStyle=tr;c.fillRect(0,SP_TOP,W,SP_BOT-SP_TOP)
     const runners=(s.runners||[]).slice(0,16),nLane=max(1,min(16,runners.length)),laneH=(SP_BOT-SP_TOP)/nLane
     for(let i=0;i<nLane;i++){
       if(i%2===1)rect(0,SP_TOP+i*laneH,W,laneH,'rgba(255,255,255,.055)')
       line(0,SP_TOP+i*laneH,W,SP_TOP+i*laneH,2,'rgba(255,255,255,.26)')
     }
     line(0,SP_BOT,W,SP_BOT,3,'rgba(255,255,255,.3)')
     for(const m of [25,50,75]){const x=SP_X0+(m/100)*(SP_X1-SP_X0);c.save();c.setLineDash([8,10]);c.beginPath();c.moveTo(x,SP_TOP);c.lineTo(x,SP_BOT);c.lineWidth=1.5;c.strokeStyle='rgba(255,255,255,.22)';c.stroke();c.restore();text(m+'m',x,SP_TOP-12,13,'#cfe0ff',50)}
     const cell=8,rows=floor((SP_BOT-SP_TOP)/cell)
     for(let i=0;i<rows;i++)for(let j=0;j<2;j++){c.fillStyle=(i+j)%2?'#ffffff':'#0b152e';c.fillRect(SP_X1-2+j*cell,SP_TOP+i*cell,cell,min(cell,SP_BOT-(SP_TOP+i*cell)))}
     text('🏁 100m',SP_X1-8,SP_TOP-16,15,'#ffe066',90)
     const seen=new Set()
     runners.forEach((r,i)=>{
       const lane=min(i,15),ty=SP_TOP+laneH*(lane+.55),tx=SP_X0+clamp((r.dist||0)/100,0,1)*(SP_X1-SP_X0)
       let x=sprintState.x.get(r.rid),y=sprintState.y.get(r.rid)
       if(x==null||y==null){x=tx;y=ty;sprintState.x.set(r.rid,x);sprintState.y.set(r.rid,y)}
       x+=(tx-x)*(1-exp(-dt*14));y+=(ty-y)*(1-exp(-dt*10))
       sprintState.x.set(r.rid,x);sprintState.y.set(r.rid,y);seen.add(r.rid)
       const k=clamp(laneH/62,.42,.92)
       dot(x,y+16*k,17*k,'rgba(0,0,0,.28)',6*k)
       spRunner(x,y,k,r.color||colors[i%6],t+i*1.7,status==='running'&&!r.finished)
       const nm=String(r.name||'');font(14);const nw=c.measureText(nm).width
       const pw=nw+28,px=clamp(x-pw/2,6,SP_X1-pw-4),py=clamp(y-laneH*.52-11,SP_TOP+2,SP_BOT-24)
       rr(px,py,pw,21);c.fillStyle='rgba(8,12,30,.88)';c.fill();c.lineWidth=1.8;c.strokeStyle=hexFade(r.color||'#38bdf8',.95);c.stroke()
       dot(px+11,py+10.5,4.5,r.color);text(nm,px+20,py+11,14,white,nw+2,'left')
       if(r.finished)text('🏁'+Number(r.finishTime||0).toFixed(2)+'s',px+pw+5,py+11,12,'#ffe066',70,'left')
     })
     for(const k of [...sprintState.x.keys()])if(!seen.has(k)){sprintState.x.delete(k);sprintState.y.delete(k)}
     // 우측 골인 순위
     panel(852,112,318,600,'rgba(8,10,24,.86)')
     text('골인 순위',876,140,22,'#b2c6e9',200,'left')
     const list=[];const fin=s.finishers||[]
     fin.forEach(f=>list.push({name:f.name,color:f.color,done:true,time:f.time}))
     runners.forEach(r=>{if(!r.finished)list.push({name:r.name,color:r.color,done:false,progress:r.dist})})
     const row=[...list].slice(0,16),rh=min(34,530/max(row.length,1))
     row.forEach((it,i)=>{
       const cy=172+i*rh
       text(i+1,876,cy,min(19,rh*.55),it.done?'#ffd166':'#8fa3c8')
       rect(890,cy-rh*.3,4,rh*.6,it.color||'#38bdf8',2)
       text(it.name,902,cy,min(18,rh*.52),it.done?white:'#c9d6ef',170,'left')
       text(it.done?('골인 '+Number(it.time||0).toFixed(2)+'s'):(round(it.progress||0)+'m'),1158,cy,min(16,rh*.48),it.done?'#ffe066':'#8fa3c8',84,'right')
     })
     if(status==='countdown'){
       const remain=s.countdownEndsAt?max(0,(s.countdownEndsAt-now)/1000):3
       rect(0,96,W,H-96,'rgba(4,14,28,.5)')
       ring(600,390,128,remain%1||1,'#ff8fa3',14);text(max(1,ceil(remain)),600,382,148)
       text('🏃 100m 달리기! 왼발·오른발 번갈아 톡톡!',600,590,32,'#ffd6de',1040)
       text('같은 발 두 번은 제자리예요',600,636,24,'rgba(255,255,255,.72)')
     }
   }

   // ================================================= 🏹 양궁 (전광판)
   const ARCH_CX=540,ARCH_CY=400,ARCH_R=262,ARCH_CELL=0.19*262
   const archX=x=>ARCH_CX+clamp(x*ARCH_CELL,-ARCH_R*.98,ARCH_R*.98)
   function archery(s,status,t,dt,now){
     const g1=c.createLinearGradient(0,96,0,H);g1.addColorStop(0,'#123a2a');g1.addColorStop(.55,'#0c221c');g1.addColorStop(1,'#060b12')
     c.fillStyle=g1;c.fillRect(0,96,W,H-96)
     text('양궁 챔피언',40,500,46,'rgba(255,255,255,.08)',400,'left')
     text('WITH',900,330,120,'rgba(160,220,255,.06)',320,'left')
     dot(ARCH_CX+8,ARCH_CY+14,ARCH_R+12,'rgba(0,0,0,.38)')
     ;[[1,'#eef2ff'],[.8,'#1b2236'],[.6,'#2f6df6'],[.4,'#e8414e'],[.2,'#f3d36b']].forEach(([f,col])=>dot(ARCH_CX,ARCH_CY,ARCH_R*f,col))
     for(const f of [.2,.4,.6,.8]){c.beginPath();c.arc(ARCH_CX,ARCH_CY,ARCH_R*f,0,tau);c.lineWidth=2;c.strokeStyle='rgba(255,255,255,.35)';c.stroke()}
     c.beginPath();c.arc(ARCH_CX,ARCH_CY,ARCH_R,0,tau);c.lineWidth=4;c.strokeStyle='rgba(255,255,255,.55)';c.stroke()
     ;(s.arrows||[]).forEach(a=>{
       const hsh=k=>{const v=sin((a.id||1)*k)*43758.5453;return v-floor(v)}
       const x=archX(a.x||0)+(hsh(12.9898)-.5)*ARCH_CELL*1.5
       const y=ARCH_CY+(hsh(7.233)*2-1)*ARCH_R*.42
       const ang=-.42+(hsh(3.117)-.5)*.6,dx=cos(ang),dy=sin(ang),len=60
       line(x,y,x+dx*(len-24),y+dy*(len-24),5,'#1c2029')
       const tx=x+dx*len,ty=y+dy*len,col=a.color||'#ffd166'
       poly([[tx-dy*10,ty+dx*10],[tx+dx*3,ty+dy*3],[tx+dy*10,ty-dx*10],[tx+dx*17,ty+dy*17]],col)
       dot(x,y,4.5,'#0b0e16')
     })
     const w=s.wind
     if(w){
       panel(30,124,264,116,'rgba(10,16,34,.84)')
       text('🏴 바람',54,150,18,'#b2c6e9',150,'left')
       text(`${w.arrow} ${w.speed} m/s`,54,190,40,'#ffd166',240,'left')
       text(w.correctLabel,54,222,19,'#ffffff',236,'left')
     }
     for(let i=0;i<(s.totalRounds||3);i++){const on=(i+1)<=(s.round||1);dot(318+i*24,150,8,on?'#ffd166':'#ffffff30')}
     text((s.round||1)+'세트 · '+(s.arrowsPerSet||2)+'발',300,176,15,'#c9d6ef',140,'left')
     panel(852,112,318,540,'rgba(8,10,24,.86)')
     text('실시간 순위',876,140,22,'#b2c6e9',200,'left')
     const live=(s.live||[]).slice(0,10),rh=min(46,480/max(live.length,1))
     live.forEach((row,i)=>{
       const cy=184+i*rh,medal=i===0?'#ffd166':i===1?'#d7e3ff':i===2?'#f0a35e':null
       dot(878,cy,14,medal||'rgba(255,255,255,.1)');text(i+1,878,cy+1,17,medal?ink:'#b2c6e9')
       dot(906,cy,6,row.color);text(row.name,920,cy,min(21,rh*.5),white,150,'left')
       text(round(row.score||0)+'점',1158,cy,min(21,rh*.5),'#ffe066',84,'right')
     })
     const pops=s.pops||[]
     if(pops.length){
       const p0=pops[pops.length-1],age=(now-(p0.ts||0))/1000
       if(age>=0&&age<3.2){
         const pop=min(1,age*6+.4),fo=clamp(1.4-age)*2
         c.save();c.globalAlpha=clamp(fo);c.translate(ARCH_CX,166);c.scale(pop,pop)
         const label=(p0.x10?'🎯 X10! ':'🎯 10점! ')+p0.name
         font(34);const tw=c.measureText(label).width,bw=tw+72
         rr(-bw/2,-28,bw,56);c.fillStyle='rgba(20,16,8,.92)';c.fill();c.lineWidth=3;c.strokeStyle='#ffd166';c.stroke()
         text(label,0,2,34,'#ffe066',bw-24)
         c.restore()
       }
     }
   }

   // ================================================= 🧠 반짝 기억 (전광판)
   const FL_FLOOR=576, FL_COLORS={red:'#ff4d6d',yellow:'#ffd166',green:'#34d399',blue:'#60a5fa'}
   function flashCreature(x,y,k,col,t,done){
     local(x,y,k,0,()=>{
       dot(-16,-22,9,col);dot(16,-22,9,col)
       dot(0,-8,26,col);dot(0,2,17,'#fff7fb')
       dot(-9,-10,3.4,ink);dot(9,-10,3.4,ink)
       c.beginPath();c.arc(0,-2,7,0,PI);c.lineWidth=2.6;c.strokeStyle=ink;c.stroke()
       if(done)text('★',0,-36,18,'#ffe066')
     })
   }
   function flashMem(s,status,t,dt,now){
     const bg=c.createLinearGradient(0,96,0,H);bg.addColorStop(0,'#2e1322');bg.addColorStop(.55,'#1a1424');bg.addColorStop(1,'#0c0a16')
     c.fillStyle=bg;c.fillRect(0,96,W,H-96)
     for(const side of [0,1]){
       for(let i=0;i<4;i++){
         const w=22,gx=side?W-88+(i*w):-i*w
         const g2=c.createLinearGradient(gx,0,gx+w,0);g2.addColorStop(0,'#7a1626');g2.addColorStop(.5,'#a8203a');g2.addColorStop(1,'#6a1220')
         c.fillStyle=g2;c.fillRect(gx,96,w,H-96)
       }
     }
     const mx=420,my=106,mw=360,mh=64
     rr(mx,my,mw,mh,18);c.fillStyle='rgba(10,8,18,.62)';c.fill();c.lineWidth=3;c.strokeStyle='#ffd166';c.stroke()
     for(let i=0;i<18;i++){const a=i/18*tau+t*.8;dot(mx+mw/2+cos(a)*(mw/2+8),my+mh/2+sin(a)*(mh/2+8),4.2,i%2?'#ffe066':'#ff9fb5')}
     text('🧠 반짝 기억',600,my+mh/2+2,34,'#ffd9a8',330)
     const fl=c.createLinearGradient(0,FL_FLOOR,0,H);fl.addColorStop(0,'#3a1728');fl.addColorStop(1,'#140a14')
     c.fillStyle=fl;c.fillRect(0,FL_FLOOR,W,H-FL_FLOOR)
     line(0,FL_FLOOR,W,FL_FLOOR,3,'rgba(255,209,102,.35)')
     const seq=s.seq||[],itemMs=s.itemMs||520
     if(status==='running'&&(s.phase==='show'||s.phase==='input')){
       const y=206
       if(s.phase==='show'){
         const idx=clamp(floor((now-(s.showStartsAt||now))/itemMs),0,max(0,seq.length-1))
         const n=seq.length,step=min(54,360/max(1,n)),x0=600-step*(n-1)/2
         seq.forEach((cc,i)=>{const isOn=i===idx;dot(x0+i*step,y,isOn?20:12,isOn?FL_COLORS[cc]:hexFade(FL_COLORS[cc]||'#fff',.3))})
         text('순서를 잘 기억하세요! 👀',600,y+34,20,'#ffd6e6')
       }else{
         const remain=s.inputEndsAt?max(0,(s.inputEndsAt-now)/1000):0
         text(`순서대로 따라 누르세요! ✋  ${remain.toFixed(1)}초`,600,y,25,'#ffe066',620)
       }
     }
     const board=(s.board||[]).slice(0,12),n=max(1,board.length)
     const areaX=110,areaW=980,colW=min(74,areaW/n),barW=min(46,colW-10),maxLevel=s.totalRounds||12
     board.forEach((e,i)=>{
       const cx=areaX+colW*(i+.5),lvl=Number(e.level)||0
       const h=max(lvl>0?14:4,clamp(lvl/maxLevel,0,1)*300),topY=FL_FLOOR-h
       const bg2=c.createLinearGradient(0,topY,0,FL_FLOOR);bg2.addColorStop(0,hexFade(e.color,.98));bg2.addColorStop(1,hexFade(e.color,.52))
       rr(cx-barW/2,topY,barW,h,7);c.fillStyle=bg2;c.fill()
       for(let yy=topY+10;yy<FL_FLOOR-3;yy+=16)line(cx-barW/2+4,yy,cx+barW/2-4,yy,1.5,'rgba(255,255,255,.16)')
       if(!e.alive&&lvl>0){rr(cx-barW/2,topY,barW,h,7);c.fillStyle='rgba(6,6,14,.42)';c.fill()}
       flashCreature(cx,topY-18,clamp(colW/64,.68,1.1),e.alive?'#ffd7e4':'#aab4cc',t+i,e.alive&&e.done)
       text(lvl+'단계',cx,min(FL_FLOOR-16,topY+16),13,'#ffffff',barW-4)
       const age=(now-(e.popAt||0))/1000
       if(e.popAt&&age>=0&&age<1.25){const fo=clamp(1.25-age);text('+1',cx,topY-72-min(1,age*5)*18-age*22,34,hexFade('#ffe066',fo),70)}
     })
     const cards=board.slice(0,8)
     if(cards.length){
       const cwm=min(126,1060/cards.length-6),x0=600-(cwm+6)*cards.length/2
       cards.forEach((e,i)=>{
         const x=x0+i*(cwm+6),y=598
         rr(x,y,cwm,56,10);c.fillStyle='rgba(10,10,24,.88)';c.fill();c.lineWidth=1.6;c.strokeStyle=hexFade(e.color,.85);c.stroke()
         rect(x+4,y+7,4,42,e.color,2)
         dot(x+18,y+17,8,i===0?'#ffd166':'rgba(255,255,255,.16)');text(i+1,x+18,y+18,12,i===0?ink:'#c9d6ef')
         text(e.name,x+31,y+17,min(14,cwm*.17),white,cwm-36,'left')
         text((e.isTeam?'평균 ':'')+e.level+'단계',x+cwm-8,y+41,13,'#ffd166',cwm-14,'right')
       })
     }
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
     panel(155,626,890,50,'rgba(11,21,46,.9)')
     text(ev?ev.nickname+'  →  '+(ev.target?.nickname||'눈밭')+'      '+(ev.hit?'명중  +'+ev.points+'점':ev.kind==='crumble'?'뭉개짐':'빗나감'):'금색 구간에 맞춰 손을 떼세요',600,651,26,white,850)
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
       // ---- per-lane popup (큰 배너가 뜨는 순간에는 작은 글자가 겹치지 않게 숨김)
       if(roll&&e>=rollT+.08&&e<rollT+1.95&&!(ban&&ban.r.seq===roll.seq)){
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
       if(id==='sprint_100m')sprintReset()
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
         tag=status==='idle'?'200m · 터치 1회 = 1m':`실시간 1~10위  ·  ${s.liveTotal||0}명`
         display=status==='countdown'?'출발 준비!':status==='running'?`🏁 ${s.finishedCount||0}/${s.liveTotal||0} 완주`:''
     }
     if(id==='sprint_100m'){
       tag=status==='countdown'?'출발 준비!':`실시간 1~${s.liveTotal||0}위 · ${s.finishedCount||0}명 골인`
       display=status==='countdown'?'준비!':status==='running'&&s.endsAt?max(0,(s.endsAt-now)/1000).toFixed(1)+'초':'🏆 결과'
     }
     if(id==='archery'){
       tag=`${s.mode==='team'?'단체전':s.mode==='rep'?'대표자':'개인전'} · 세트 ${s.round||1}/${s.totalRounds||3}`
       display=status==='running'&&s.endsAt?max(0,(s.endsAt-now)/1000).toFixed(1)+'초':'🏆 결과'
     }
     if(id==='flash_memory'){
       tag=`${s.seqLen||2}개 색 · ${s.liveTotal||0}명`
       display=status==='running'&&s.endsAt?max(0,(s.endsAt-now)/1000).toFixed(1)+'초':'🏆 결과'
     }
     if(id==='kart_race'){
       tag=`${s.mode==='team'?'팀전':'개인전'} · ${(s.karts||[]).length}대 · LAP ${(s.karts||[]).reduce((m,k)=>Math.max(m,k.lap||1),1)}/${s.laps||2}`
     }
     header(title,accent,display,tag)
     if(id==='bowling'){bowl(s,status,t,now);return}
     if(id==='tap_rush'){kayak(s,status,t,dt,now);return}
     if(id==='sprint_100m'){sprint(s,status,t,dt,now);return}
     if(id==='archery'){archery(s,status,t,dt,now);return}
     if(id==='flash_memory'){flashMem(s,status,t,dt,now);return}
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
     if(!g)return
     drawFrame(g,now,t)
   }
   return {draw,dispose:()=>{obs.disconnect()}}
 }
 return {catalog,accepts,mount,sound,win:()=>notes([523,659,784,1046])}
})()
