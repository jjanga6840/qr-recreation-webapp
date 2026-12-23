window.LiveShow=(()=>{
 const clamp=(v,min,max)=>Math.max(min,Math.min(max,v))
 function park(root){
   root.innerHTML='<div class="sunny"></div><header><small>보리의 산책길</small><strong></strong><span></span></header><div class="voices"></div><div class="tracktime"><i></i></div>'
   const sky=root.firstChild,voices=root.querySelector('.voices'),title=root.querySelector('strong'),stamp=root.querySelector('header span')
   let model
   try{model=boriPark(sky)}catch(err){
     sky.innerHTML='<div style="position:absolute;top:43%;font-size:14vh;transition:left .4s;transform:translateX(-50%)">🐶</div>'
     model={draw(t,x){sky.firstChild.style.left=(10+80*x)+'%'},dispose(){}}
   }
   let hold=-1,focus=null,spot=.5,signature='',last=-1,slots=[],rows=[]
   return {draw(t,s,remain){
     const idle=s.status==='idle',done=s.status==='done',winner=s.results?.[0]
     if(last!==s.round){hold=-1;focus=null;slots=[];last=s.round}
     const live=s.live||[],ranked=[...live].sort((a,b)=>b.level-a.level)
     const loud=ranked[0]
     const count=clamp(Math.floor(root.clientWidth/136),2,8)
     if(done){
       rows=(s.results||[]).slice(0,Math.min(3,count))
       focus=winner?.nickname
     }else{
       const prior=live.find(p=>p.nickname===focus)
       if(!idle && loud?.level>15 && (!prior||t>=hold&&(loud.level>prior.level+5||prior.level<=15||t>hold+.5&&loud.level>=prior.level&&loud!==prior))){
         focus=loud.nickname;hold=t+.54
       }
       if(!idle&&(!loud||loud.level<16)&&t>hold)focus=null
       const pool=live.slice().sort((a,b)=>(b.nickname===focus)-(a.nickname===focus)||a.rank-b.rank).slice(0,count)
       slots=slots.slice(0,pool.length).map(name=>pool.some(x=>x.nickname===name)?name:null)
       for(const x of pool.sort((a,b)=>a.slot-b.slot)){
         if(slots.includes(x.nickname))continue
         const empty=slots.indexOf(null)
         slots[empty<0?slots.length:empty]=x.nickname
       }
       rows=slots.map(name=>pool.find(x=>x.nickname===name)).filter(Boolean)
     }
     const key=JSON.stringify([done,rows.map(p=>p.nickname)])
     if(key!==signature){
       signature=key;voices.replaceChildren()
       rows.forEach(p=>{
         const el=document.createElement('div')
         el.innerHTML='<b></b><em></em><i></i>';el.firstChild.textContent=p.nickname;voices.append(el)
       })
     }
     let loudness=0
     rows.forEach((p,i)=>{
       const el=voices.children[i],chosen=p.nickname===focus
       el.classList.toggle('chosen',chosen)
       el.children[1].textContent=done?p.rank+'위  +'+p.points+'점':Math.round(p.level)
       el.lastChild.style.width=(done?100:p.level)+'%'
       if(chosen){spot=(i+.5)/rows.length;loudness=p.level/100||0}
     })
     if(!focus)spot=.5
     if(!done&&focus&&rows.length===1)spot=.5+.31*Math.sin(t*2.3)*loudness
     title.textContent=idle?'보리야, 이리 와!':done?(winner?winner.nickname+'님에게 달려갔어요!':'다시 불러 주세요'):focus?focus+'님 목소리가 들려요!':'보리를 불러 주세요!'
     stamp.textContent=idle?'휴대폰 마이크 또는 버튼으로 불러 주세요':done?'평균 60%  +  최고 40%':(remain/1000).toFixed(1)+'초  ·  '+s.liveTotal+'명 참여'
     root.querySelector('.tracktime i').style.width=(done?0:idle?100:100*remain/(s.duration*1000))+'%'
     model.draw(t,spot,loudness,!!winner&&done)
   },dispose:model.dispose}
 }
 function race(canvas,s){
   const c=canvas.getContext('2d'), runners=s.runners.map((r,i)=>({...r,i}))
   let W,H,dpr
   function resize(){
     dpr=Math.min(2,devicePixelRatio);W=canvas.clientWidth;H=canvas.clientHeight
     canvas.width=W*dpr;canvas.height=H*dpr;c.scale(dpr,dpr)
   }
   const ro=new ResizeObserver(resize);ro.observe(canvas);resize()
   const rect=(x,y,w,h,col,r=0)=>{c.fillStyle=col;c.beginPath();c.roundRect(x,y,w,h,r);c.fill()}
   const ball=(x,y,r,col)=>{c.fillStyle=col;c.beginPath();c.arc(x,y,r,0,7);c.fill()}
   const label=(v,x,y,n,col,align='left',max=W)=>{
     c.font='900 '+n+'px "Malgun Gothic",sans-serif';c.fillStyle=col;c.textAlign=align;c.textBaseline='middle';c.fillText(v,x,y,max)
   }
   const line=(x,y,a,b,w,col)=>{c.strokeStyle=col;c.lineWidth=w;c.beginPath();c.moveTo(x,y);c.lineTo(a,b);c.stroke()}
   function athlete(r,t,h){
     c.save();c.scale(h/66,h/66)
     const ink='#14203d',skin=['#ffd096','#f3a471','#b86945'][r.i%3]
     const stride=r.p>=1000?0:Math.sin(t*17+r.i)
     c.translate(0,-3*Math.abs(stride))
     c.lineCap='round'
     for(const side of [-1,1]){
       const s=stride*side,k=12*s+4,ankle=17*s-6,y=20-8*Math.max(0,-s)
       line(0,0,k,9,7,ink);line(k,9,ankle,y,6,skin);line(ankle-2,y,ankle+5,y,6,'#fff')
     }
     line(0,0,4,-13,15,ink);line(1,-3,4,-13,12,r.color)
     line(3,-12,-9*stride,-5,5,skin);line(-9*stride,-5,-14*stride+3,-11,5,skin)
     ball(6,-23,12,ink);ball(9,-22,10,skin);ball(14,-23,1.7,ink)
     rect(-6,-33,23,9,r.color,5);rect(7,-27,16,3,ink,1)
     c.restore()
   }
   return {draw(ms,cheer){
     if(!W||!H||!runners.length)return
     const t=ms/1000, rem=Math.max(0,s.raceDurationMs-ms),step=s.sampleStepMs
     for(const r of runners){
       const a=r.samples,f=clamp(r.finishMs?ms*(a.length-1)/r.finishMs:ms/step,0,a.length-1),i=Math.floor(f)
       r.p=a[i]+((a[i+1]??a[i])-a[i])*(f-i)
     }
     const sorted=runners.slice().sort((a,b)=>b.p-a.p||(a.p===1000?a.finishRank-b.finishRank:a.i-b.i))
     const header=clamp(H*.16,55,106),foot=clamp(H*.09,32,59),track=H-header-foot
     const capacity=clamp(Math.floor(track/48),5,13)
     const cols=runners.length>capacity*3&&W>=820?2:1
     const n=Math.min(runners.length,capacity*cols),rows=Math.ceil(n/cols)
     let view=runners
     if(runners.length>n){
       // Keep the leaders visible. Rotate fixed blocks so overtakes cannot skip a lane.
       const leaders=sorted.slice(0,3),count=n-3,pages=Math.ceil(runners.length/count)
       const interval=Math.min(1900,s.raceDurationMs*.92/pages)
       const start=Math.floor(ms/interval)*count
       view=leaders.slice()
       for(let i=0;view.length<n;i++){
         const next=runners[(start+i)%runners.length]
         if(!leaders.includes(next))view.push(next)
       }
     }
     const laneWidth=W/cols
     const h=track/rows,unit=Math.min(h,104),finish=laneWidth*.938,origin=Math.min(laneWidth*.32,184),font=clamp(unit*.32,13,26)
     rect(0,0,W,H,'#102238')
     label('경품 달리기',W*.036,header*.5,header*.38,'white')
     label('선두   '+sorted[0].nickname,W*.44,header*.5,header*.29,'#bcff51','center',W*.34)
     label((rem/1000).toFixed(1)+'초',W*.80,header*.5,header*.37,'white','right')
     c.lineCap='butt'
     view.forEach((r,i)=>{
       c.save();c.translate(Math.floor(i/rows)*laneWidth,0)
       const y=header+h*(i%rows),mid=y+h*.5,x=origin+(finish-origin)*r.p/1000
       rect(0,y,laneWidth,h,i%2?'#ba4d40':'#ce5d46')
       line(0,y,laneWidth,y,1.4,'#ffbf93')
       for(let j=0;j<5;j++)line(origin+(finish-origin)*j/5,y,origin+(finish-origin)*j/5,y+6,2,'#ffe2bc')
       label(String(r.lane).padStart(2,'0'),laneWidth*.029,mid,font*.87,'#ffdbb8','center')
       const hot=r===sorted[0],boost=r.boosts?.some(b=>ms>=b.at&&ms<=b.at+b.dur)
       const end=x-unit*.32,tw=Math.min(end-laneWidth*.055,font*(r.nickname.length+1.25))
       if(boost||hot)for(let j=-1;j<=1;j++)line(end-tw-7,mid+7*j,Math.max(laneWidth*.05,end-tw-22-(1+Math.sin(t*24))*8),mid+7*j,2.5,'#ffd97b')
       rect(end-tw,mid-font*.83,tw,font*1.66,hot?'#c1ff57':'#152944',font*.51)
       label(r.nickname,end-tw*.5,mid,font,hot?'#12273a':'white','center',tw-10)
       if(cheer?.lane===r.lane && Math.abs(cheer.ts-s.startedAt-ms)<700)label('♥',x+unit*.36,mid,font*1.1,'#ffec95')
       c.save();c.translate(x,mid+unit*.1);athlete(r,t,unit);c.restore();c.restore()
     })
     for(let col=0;col<cols;col++)for(let j=0;j<2;j++)for(let i=0;i<40;i++)rect(col*laneWidth+finish+j*track/40,header+i*track/40,track/40+.5,track/40+.5,(i+j)%2?'white':'#152944')
     rect(0,H-foot,W,foot,'#102238')
     label(runners.length+'명 참가   /   '+(n<runners.length?'선두 3명 + 순환 중계':'전원 중계'),W*.035,H-foot*.49,foot*.4,'white')
     label('휴대폰으로 응원해 주세요',W*.96,H-foot*.49,foot*.4,'#bfdbff','right',W*.42)
   },dispose(){ro.disconnect()}}
 }
 return {park,race}
})()
