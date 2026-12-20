// Bori's park. All articulation is in local joint coordinates (+Z faces the audience).
window.boriPark = function(root){
 const T=THREE, scene=new T.Scene(), cam=new T.OrthographicCamera(-8,8,5,-5,.1,90)
 const renderer=new T.WebGLRenderer({antialias:true,alpha:true})
 root.prepend(renderer.domElement)
 const {sin,cos,abs,PI}=Math
 let seed=44
 function rand(){seed=seed*16807%2147483647;return seed/2147483647}
 cam.position.set(0,8,24);cam.lookAt(0,1.8,0)
 scene.add(new T.HemisphereLight(0xfffaff,0xffdfbe,1.82))
 const sun=new T.DirectionalLight(0xffefda,2.05)
 sun.position.set(-4,8,5);scene.add(sun)
 const rim=new T.DirectionalLight(0xfffbea,1.5)
 rim.position.set(3,3,-6);scene.add(rim)
 const sphere=new T.SphereGeometry(1,28,19), cube=new T.BoxGeometry(), mats={}
 function add(p,o,x,y,z){p.add(o);o.position.set(x,y,z);return o}
 function joint(p,x=0,y=0,z=0){return add(p,new T.Group(),x,y,z)}
 function mesh(p,c,x,y,z,a,b,d,g=sphere){
   const m=mats[c] ||= new T.MeshStandardMaterial({color:c,roughness:.77})
   const o=add(p,new T.Mesh(g,m),x,y,z);o.scale.set(a,b,d);return o
 }
 const box=(...args)=>mesh(...args,cube)
 const cream=0xfff3da, fur=0xe58a32, honey=0xffb654, ink=0x321e27
 const dog=joint(scene), hips=joint(dog,0,.93,0),head=joint(hips,0,1.01,.54)
 mesh(hips,fur,0,0,0,.76,.75,1.08)
 mesh(hips,cream,0,-.12,.47,.68,.66,.77)
 mesh(hips,0x138fad,0,.49,.44,.79,.23,.83)
 mesh(hips,0xffb425,0,.29,1.22,.166,.18,.068)
 mesh(head,fur,0,0,0,1.12,1.02,.95)
 mesh(head,cream,0,-.35,.28,1.06,.65,.786)
 mesh(head,cream,0,.2,.82,.195,.68,.157)
 const ears=[],eyes=[],legs=[]
 for(const s of [-1,1]){
   const ear=joint(head,s*.72,.61,-.07);ears.push(ear)
   mesh(ear,fur,0,.32,0,.382,.69,.26)
   mesh(ear,0xf28f82,0,.4,.093,.25,.45,.2)
   const eye=joint(head,s*.51,.035,.856);eyes.push(eye)
   mesh(eye,ink,0,0,0,.136,.174,.089)
   mesh(eye,0xffffff,-.034,.062,.076,.042,.048,.023)
   mesh(head,cream,s*.52,.39,.735,.125,.072,.07).rotation.z=-s*.27
   mesh(head,0xffac8e,s*.733,-.19,.787,.155,.073,.044)
   for(const f of [-1,1]){
     const hip=joint(hips,s*.447,-.22,f*.604)
     legs.push({hip,s,f})
     mesh(hip,fur,0,-.215,0,.28,.38,.287)
     mesh(hip,cream,0,-.5,.065,.279,.238,.329)
   }
 }
 mesh(head,ink,0,-.45,1.024,.297,.24,.091)
 const tongue=mesh(head,0xfd6576,0,-.617,1.105,.164,.203,.06)
 for(const s of [-1,1])mesh(head,cream,s*.197,-.271,.975,.319,.212,.214)
 mesh(head,ink,0,-.12,1.148,.21,.14,.132)
 mesh(head,0x886965,-.055,-.066,1.263,.062,.023,.016)
 const tail=joint(hips,0,.13,-.86)
 mesh(tail,fur,0,.28,-.269,.266,.513,.25).rotation.x=-.72
 mesh(tail,cream,0,.61,-.553,.225,.24,.22)
 const shadow=mesh(scene,0x649f48,0,.01,0,1.29,.02,.79)
 mesh(scene,0x9dda68,0,-.45,4,43,.45,17)
 for(let i=-5;i<=5;i++){
   mesh(scene,i%2?0x75bf94:0x81cabc,i*4,-.4,-14,5,1.4+rand()*1.52,2.9)
   mesh(scene,i%2?0x83c553:0x95d657,i*4-1,-.59,-9,4.4,1.65+rand()*.7,3.1)
   const x=i*3.6+1
   for(let n=-1;n<=1;n++)mesh(scene,0xfffef8,x+n*.65,2.42+cos(i*14)*.45,-15,.94,n?.35:.627,.48)
 }
 for(let i=-10;i<=10;i++){
   box(scene,cream,i*1.37,.51,-5.5,.182,1.12,.16)
   mesh(scene,cream,i*1.37,1.07,-5.5,.115,.124,.114)
   if(abs(i)>2&&i%2===0){
     const x=i*1.42,y=1.74+rand()*1.4
     mesh(scene,0x935531,x,.96,-6,.228,1.57,.222)
     mesh(scene,i%4?0x48ad68:0x67bf48,x,y,-6,1.18,1.42,1.09)
     mesh(scene,0x91ce45,x-.65,y-.21,-5.64,.72,.83,.72)
   }
 }
 for(let y of [.4,.86])box(scene,cream,0,y,-5.58,31,.147,.11)
 const mill=joint(scene,3.5,0,-8.5)
 mesh(mill,cream,0,1,0,1,1,1,new T.CylinderGeometry(.49,.77,3.45,24))
 mesh(mill,0xe25a48,0,2.96,0,1,1,1,new T.ConeGeometry(.81,1,24))
 const fan=joint(mill,0,2.52,.81)
 for(let i=0;i<4;i++){const a=joint(fan);a.rotation.z=i*PI/2;box(a,cream,.098,.8,0,.259,1.29,.086)}
 mesh(fan,0xb94928,0,0,.1,.204,.204,.156)
 const flowerGeo=new T.SphereGeometry(1,8,6)
 for(let i=0;i<124;i++){
   const x=rand()*25-12.5,z=rand()*14-5
   if(abs(z)<2.5)continue
   mesh(scene,0x79bf41,x,0,z,.104,.113,.097,flowerGeo)
   if(i%2)continue
   const c=[0xfffbdf,0xffb32a,0xff7897][i%3]
   for(let j=0;j<5;j++)mesh(scene,c,x+.112*cos(j*1.257),.22+.106*sin(j*1.257),z,.092,.09,.068,flowerGeo)
   mesh(scene,0xffab19,x,.23,z+.068,.084,.079,.055,flowerGeo)
 }
 let width,last=-1,phase=0,vel=0,angle=0
 function size(){
   width=10*root.clientWidth/Math.max(1,root.clientHeight)
   cam.left=-width/2;cam.right=width/2;cam.updateProjectionMatrix()
   renderer.setPixelRatio(Math.min(devicePixelRatio,1.5))
   renderer.setSize(root.clientWidth,root.clientHeight)
 }
 const ro=new ResizeObserver(size);ro.observe(root);size()
 return {draw(t,target,loud,won){
   const dt=last<0?0:Math.min(.1,t-last);last=t
   const scale=Math.min(1,width/9)
   const goal=(target-.5)*(width-3.3*scale),diff=goal-dog.position.x
   vel+=(Math.max(-13,Math.min(13,diff*6))-vel)*(1-Math.exp(-dt*12))
   dog.position.x+=vel*dt
   const run=Math.min(1,abs(vel)/3.5)
   phase+=dt*(7+run*10)
   angle+=(Math.tanh(vel*.43)*1.29-angle)*(1-Math.exp(-dt*12))
   dog.scale.setScalar(scale)
   dog.rotation.y=angle
   dog.position.z=.6+cos(dog.position.x*.84)*.95
   shadow.position.set(dog.position.x,.015,dog.position.z)
   shadow.scale.x=(1.02+run*.37)*scale
   hips.position.y=.95+.024*sin(t*4)+run*.18*abs(sin(phase))+(won?.33*Math.max(0,sin(t*8)):0)
   hips.rotation.x=.076*run*cos(phase)
   head.rotation.z=.14*sin(t*2.67)*(1-run)+.05*sin(phase)*run
   head.rotation.y=angle*-.27+Math.tanh(diff)*.38+.19*sin(t*2)*(1-run)
   head.rotation.x=-.145+.065*cos(t*4)-loud*.14
   tail.rotation.z=.87*sin(13*t)
   ears.forEach((e,i)=>{e.rotation.z=(i?1:-1)*(-.45+.19*loud+.075*sin(phase));e.rotation.x=run*.326*sin(phase)})
   eyes.forEach(e=>e.scale.y=(t%3.7)<.114?.09:1)
   tongue.scale.y=.18+.039*sin(t*11)
   legs.forEach(({hip,s,f})=>{hip.rotation.x=run*.94*sin(phase+(s*f<0?PI:0));hip.position.y=-.22+run*.131*Math.max(0,cos(phase)*s*f)})
   fan.rotation.z=t*.52
   renderer.render(scene,cam)
 },dispose(){ro.disconnect();scene.traverse(o=>o.geometry?.dispose());Object.values(mats).forEach(m=>m.dispose());renderer.dispose()}}
}