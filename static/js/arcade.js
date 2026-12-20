// The server determines outcomes. The stage interpolates poses and effects only.
window.Arcade = (() => {
 const catalog={
  tap_rush:['광클 배틀','버튼을 빠르게 눌러 로켓을 발사하세요','#60f2cf','#173365'],
  ox_quiz:['OX 퀴즈','문장을 읽고 O 또는 X를 선택하세요','#5fe9cb','#103e54'],
  chosung_quiz:['초성 퀴즈','힌트를 보고 휴대폰에 정답을 입력하세요','#ffe679','#452980'],
  lucky_draw:['럭키 드로우','입장한 닉네임으로 추첨에 참여해요','#ffd46c','#7b2454'],
  balloon_pop:['풍선 터뜨리기','함께 펌프를 눌러요. 마지막 한 번에 보너스!','#ff9fba','#692e67'],
  blind_timer:['눈감고 10초','처음 3초를 기억하고 10초에 멈추세요','#99ddff','#233758'],
  color_reflex:['색깔 눈치 게임','글자의 뜻에 속지 말고 잉크 색을 고르세요','#fff377','#432763'],
  kart_race:['팀 카트 레이스','좌우로 이동해 번개를 먹고 장애물을 피하세요','#ffb664','#452449'],
  snowball_fight:['눈싸움','꾹 눌렀다가 금색 구간에서 손을 떼세요','#9bf6ff','#22547c']
 }
 const colors=['#73f5d2','#ff768d','#ffd567','#89baff','#c899ff','#ffac6b']
 const ink='#0b152e',white='#f8fbff', {sin,cos,PI,abs,min,max,round}=Math,tau=PI*2
 const clamp=(x,a=0,b=1)=>max(a,min(b,x))
 let ac,enabled=false
 function notes(arr,d=.11,type='sine',vol=.1){
   if(!enabled||!ac)return
   arr.forEach((f,i)=>{
     const a=ac.currentTime+i*d,o=ac.createOscillator(),v=ac.createGain()
     o.type=type;o.frequency.value=f;v.gain.setValueAtTime(.0001,a)
     v.gain.exponentialRampToValueAtTime(vol,a+.008);v.gain.exponentialRampToValueAtTime(.0001,a+d*1.9)
     o.connect(v).connect(ac.destination);o.start(a);o.stop(a+2*d)
   })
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
   return g&&catalog[g.id]&&!(g.status==='idle'&&['snowball_fight','kart_race'].includes(g.id))
     &&(!['done','result'].includes(g.status)||g.id==='lucky_draw'&&g.status==='done')
 }
 function mount(canvas){
   const c=canvas.getContext('2d'),W=1200,H=720
   let scale,dx,dy,last=0,age=0,phase='',cue='',prevLead='',lastEvent=0,lastBeat=0
   const smooth=new Map()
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
   function tap(s,t){
     const arr=(s.live||[]).slice(0,6),best=max(1,arr[0]?.taps||0)
     if(!arr.length){bot(600,330,2,colors[0],t);text('첫 번째 터치를 기다려요',600,550,52);return}
     arr.forEach((p,i)=>{
       const x=600+(i-(arr.length-1)/2)*min(190,1080/arr.length),col=colors[i]
       const h=90+p.taps/best*238,y=520-h
       rect(x-62,y+20,124,h,'#ffffff10',30);rect(x-6,y+55,12,h-40,col+'66',5)
       for(let j=0;j<6;j++)dot(x+sin(j*4)*28,y+53+(j*41+t*153)%max(1,h-52),3,col)
       rocket(x,y+sin(t*6+i)*5,1,col,t)
       text(p.taps,x,582,46,col);text(p.nickname,x,641,32,white,170)
     })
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
   function draw(g,now,t){
     if(!scale)return
     const {id,status,state:s}=g,[title,hint,accent,bg]=catalog[id]
     const dt=clamp(t-last,0,.1);last=t
     const key=id+status+s.round
     if(key!==phase){
       phase=key;age=0;lastBeat=0;lastEvent=0;cue='';prevLead='';smooth.clear()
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
     const tag=s.totalRounds>1?'ROUND  '+s.round+' / '+s.totalRounds:''
     const timed=id!=='blind_timer'&&end&&['running','question','signal'].includes(status)
     const display=timed?remaining.toFixed(1)+'초':id==='lucky_draw'&&status!=='idle'?(s.winnersCount||1)+'명 추첨':''
     header(title,accent,display,id==='tap_rush'&&status==='running'?'총 '+(s.totalTaps||0)+'회':tag)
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
     }
     switch(id){
       case 'tap_rush':tap(s,t);break
       case 'ox_quiz':case 'chosung_quiz':quiz(id,s,status,t,accent);break
       case 'lucky_draw':lottery(s,t,status==='done',now);break
       case 'balloon_pop':balloon(s,t,status==='popped');break
       case 'blind_timer':clock(s,now);break
       case 'color_reflex':reflex(s,status,t);break
       case 'kart_race':kart(s,t,dt,now);break
       case 'snowball_fight':snow(s,t,now);break
     }
   }
   return {draw,dispose:()=>obs.disconnect()}
 }
 return {catalog,accepts,mount,sound,win:()=>notes([523,659,784,1046])}
})()
