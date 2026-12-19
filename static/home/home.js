(function(){
 var root=document.documentElement;
 var mp=document.getElementById('markpath');mp.style.setProperty('--len',Math.ceil(mp.getTotalLength()));
 var pat=document.getElementById('pat'),seeds=[[6,12,70,-12,.6,'b'],[22,64,46,18,.3,'a'],[40,8,38,8,.5,'a'],[58,78,64,-20,.4,'b'],[74,30,52,14,.7,'a'],[90,60,44,-8,.35,'b'],[12,90,58,24,.5,'a'],[84,92,40,-16,.6,'b'],[48,44,34,10,.25,'b'],[30,30,30,-24,.45,'a']];
 seeds.forEach(function(s){var i=document.createElement('i');i.style.cssText='left:'+s[0]+'%;top:'+s[1]+'%;--s:'+s[2]+'px;--r:'+s[3]+'deg;--d:'+s[4]+';--c:'+(s[5]==='a'?'var(--sign)':'var(--accent)')+';--o:var(--pat-'+s[5]+')';i.innerHTML='<svg viewBox="508 424 421 309"><use href="#w"/></svg>';pat.appendChild(i)});
 var reduce=matchMedia('(prefers-reduced-motion: reduce)').matches;
 var hero=document.getElementById('hero'),news=document.getElementById('news'),track=document.getElementById('track'),bar=document.querySelector('.bar');
 function tick(){
  var y=scrollY,vh=innerHeight;
  root.style.setProperty('--py',(-y*.15)+'px');
  hero.style.setProperty('--p',Math.min(1,y/vh).toFixed(4));
  }
 function fmt(v){return String(Math.round(v)).replace(/\B(?=(\d{3})+(?!\d))/g,'\u00a0')}

 // ── навигатор глав: появляется после первого экрана ──
 (function(){
  var rail=document.getElementById('rail'),ls=rail.querySelectorAll('a'),ids=['ch1','ch2','ch3'],ends=[document.getElementById('mkt'),document.getElementById('ol')];
  function upd(){var y=innerHeight*.45,cur=-1;ids.forEach(function(id,i){if(document.getElementById(id).getBoundingClientRect().top<y)cur=i});
   var nr=news.getBoundingClientRect().top<innerHeight*.6;rail.classList.toggle('on',cur>=0&&!nr);ls.forEach(function(a,i){a.setAttribute('aria-current',i===cur)})}
  addEventListener('scroll',upd,{passive:true});upd();
 })();

 // ── сфера тем: данные — /catalog/map/data.json (тот же файл, что у карты каталога, с живыми числами)
 function toMAP(d){var idx={},gk=d.groups.map(function(g){return g.k}),par={};d.nodes.forEach(function(n,i){idx[n.id]=i});
  d.links.forEach(function(l){if(l.k==='tree')par[l.t]=l.s});
  return{n:d.nodes.map(function(n){return[n.l,gk.indexOf(n.g),par[n.id]!==undefined?idx[par[n.id]]:-1,n.c||0]}),
   x:d.links.filter(function(l){return l.k!=='tree'}).map(function(l){return[idx[l.s],idx[l.t]]})}}
 function initMap(MAP){
 // ── сфера тем: одна отрисовка для маленькой карты и для полноэкранной ──
 var N=MAP.n,P=[];
 (function(){var seed=7;function rnd(){seed=(seed*16807)%2147483647;return seed/2147483647}
  var TH=[];N.forEach(function(n,i){if(n[2]<0)TH.push(i)});TH.sort(function(a,b){return N[a][1]-N[b][1]||a-b});
  TH.forEach(function(i,k){var y=1-2*(k+.5)/TH.length,r=Math.sqrt(1-y*y),f=k*2.39996;P[i]=[r*Math.cos(f),y,r*Math.sin(f)]});
  N.forEach(function(n,i){if(n[2]>=0){var t=P[n[2]],u=rnd()*2*Math.PI,v=Math.acos(2*rnd()-1),r=.13+rnd()*.12;P[i]=[t[0]*1.08+r*Math.sin(v)*Math.cos(u),t[1]*1.08+r*Math.cos(v),t[2]*1.08+r*Math.sin(v)*Math.sin(u)]}});
 })();
 function sphere(cv,o){
  var ctx=cv.getContext('2d'),dpr=Math.min(2,devicePixelRatio||1),S=[],st={ay:.6,ax:-.25,hov:-1,W:0,H:0,R:0};
  st.size=function(){var r=cv.getBoundingClientRect();st.W=r.width;st.H=r.height;cv.width=r.width*dpr;cv.height=r.height*dpr;st.R=Math.min(r.width,r.height)*o.k};
  st.draw=function(){
   var c=Math.cos(st.ay),s=Math.sin(st.ay),c2=Math.cos(st.ax),s2=Math.sin(st.ax),W=st.W/2,H=st.H/2+(o.dy||0),col=o.col();
   S=P.map(function(p){var x=p[0]*c+p[2]*s,z=-p[0]*s+p[2]*c,y=p[1]*c2-z*s2,z2=p[1]*s2+z*c2,k=1/(1-z2*.35);return[W+x*st.R*k,H+y*st.R*k,z2,k]});
   ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,st.W,st.H);ctx.lineWidth=1;
   N.forEach(function(n,i){if(n[2]>=0){var a=S[i],b=S[n[2]];ctx.strokeStyle='rgba('+col+','+(.08+.16*(a[2]+1)/2)+')';ctx.beginPath();ctx.moveTo(a[0],a[1]);ctx.lineTo(b[0],b[1]);ctx.stroke()}});
   ctx.setLineDash([3,5]);ctx.strokeStyle='rgba('+col+',.2)';MAP.x.forEach(function(l){var a=S[l[0]],b=S[l[1]];ctx.beginPath();ctx.moveTo(a[0],a[1]);ctx.lineTo(b[0],b[1]);ctx.stroke()});ctx.setLineDash([]);
   var ord=S.map(function(_,i){return i}).sort(function(a,b){return S[a][2]-S[b][2]});
   ord.forEach(function(i){var a=S[i],th=N[i][2]<0;ctx.fillStyle='rgba('+col+','+(.3+.7*(a[2]+1)/2)+')';ctx.beginPath();ctx.arc(a[0],a[1],(th?o.r1:o.r2)*a[3]*(i===st.hov?1.7:1),0,7);ctx.fill()});
   if(o.labels){ctx.font='600 '+o.fs+'px "Golos Text", sans-serif';ctx.textBaseline='middle';var lc=o.lcol();
    ord.forEach(function(i){var a=S[i];if(N[i][2]<0&&a[2]>o.lz){ctx.fillStyle='rgba('+lc+','+Math.min(1,.35+.8*a[2])+')';var t=N[i][0];if(t.length>30)t=t.slice(0,28)+'…';ctx.fillText(t,a[0]+9,a[1])}})}
  };
  st.pick=function(x,y){var best=-1,bd=14;S.forEach(function(a,i){var d=Math.hypot(a[0]-x,a[1]-y);if(d<bd&&a[2]>-.4){bd=d;best=i}});return best};
  return st;
 }
 function brandRGB(){return root.getAttribute('data-theme')==='dark'?'61,155,224':'0,120,191'}
 function textRGB(){return root.getAttribute('data-theme')==='dark'?'232,234,240':'20,20,31'}

 // полноэкранная карта: раскрывается кругом из маленькой
 var FMAP=(function(){
  var box=document.getElementById('fmap'),cv=document.getElementById('fcv'),tip=document.getElementById('ftip');
  var sp=sphere(cv,{k:.36,dy:20,r1:5.5,r2:2.2,labels:1,fs:13,lz:-.1,col:function(){return'255,255,255'},lcol:function(){return'255,255,255'}});
  var open=false,rad=0,cx=0,cy=0,raf=0,drag=null,running=false;
  function loop(){if(!running)return;if(!drag&&!reduce)sp.ay+=.0016;sp.draw();raf=requestAnimationFrame(loop)}
  function setR(r){rad=r;box.style.setProperty('--r',r+'px')}
  function full(){return Math.hypot(Math.max(cx,innerWidth-cx),Math.max(cy,innerHeight-cy))}
  function anim(to,done){var from=rad,t0=performance.now(),d=reduce?1:700;(function st(t){var k=Math.min(1,(t-t0)/d),e=1-Math.pow(1-k,4);setR(from+(to-from)*e);if(k<1)requestAnimationFrame(st);else if(done)done()})(t0)}
  function doClose(){open=false;box.classList.remove('open');box.setAttribute('aria-hidden','true');anim(0,function(){running=false;cancelAnimationFrame(raf);box.classList.remove('vis')})}
  document.getElementById('fclose').addEventListener('click',doClose);
  addEventListener('keydown',function(e){if(e.key==='Escape'&&open)doClose()});
  addEventListener('resize',function(){if(running){sp.size();if(open)setR(full())}});
  cv.addEventListener('pointerdown',function(e){drag=[e.clientX,e.clientY,sp.ay,sp.ax];cv.classList.add('drag');cv.setPointerCapture(e.pointerId)});
  cv.addEventListener('pointermove',function(e){
   if(drag){sp.ay=drag[2]+(e.clientX-drag[0])*.006;sp.ax=Math.max(-1.3,Math.min(1.3,drag[3]-(e.clientY-drag[1])*.006));return}
   var b=sp.pick(e.clientX,e.clientY);sp.hov=b;if(b>=0){var n=N[b];tip.style.display='block';tip.style.left=e.clientX+'px';tip.style.top=e.clientY+'px';tip.textContent=n[0]+(n[3]?' · '+n[3]+' задач':'');cv.style.cursor='pointer'}else{tip.style.display='none';cv.style.cursor=''}
  });
  cv.addEventListener('pointerup',function(e){if(drag&&Math.hypot(e.clientX-drag[0],e.clientY-drag[1])<4&&sp.hov>=0)location.href='/catalog/map/';drag=null;cv.classList.remove('drag')});
  return{openFrom:function(x,y,ay,ax){cx=x;cy=y;box.style.setProperty('--cx',x+'px');box.style.setProperty('--cy',y+'px');sp.ay=ay;sp.ax=ax;open=true;box.classList.add('vis');sp.size();if(!running){running=true;loop()}box.setAttribute('aria-hidden','false');anim(full(),function(){box.classList.add('open');document.getElementById('fclose').focus()})}};
 })();

 // маленькая карта в главе «Решай»
 (function(){
  var cv=document.getElementById('ocv'),tip=document.getElementById('otip'),wrap=document.getElementById('orbc');
  var sp=sphere(cv,{k:.34,r1:4.6,r2:1.8,labels:1,fs:12,lz:.35,col:brandRGB,lcol:textRGB});
  var drag=null,moved=false,vis=false;
  sp.size();addEventListener('resize',sp.size);
  new IntersectionObserver(function(es){vis=es[0].isIntersecting}).observe(cv);
  (function loop(){if(vis){if(!drag&&!reduce)sp.ay+=.0022;sp.draw()}requestAnimationFrame(loop)})();
  sp.draw();
  function go(){var r=cv.getBoundingClientRect();FMAP.openFrom(r.left+r.width/2,r.top+r.height/2,sp.ay,sp.ax)}
  cv.addEventListener('pointerdown',function(e){drag=[e.clientX,e.clientY,sp.ay,sp.ax];moved=false;cv.classList.add('drag');cv.setPointerCapture(e.pointerId)});
  cv.addEventListener('pointermove',function(e){var r=cv.getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top;
   if(drag){if(Math.hypot(e.clientX-drag[0],e.clientY-drag[1])>4)moved=true;sp.ay=drag[2]+(e.clientX-drag[0])*.008;sp.ax=Math.max(-1.3,Math.min(1.3,drag[3]-(e.clientY-drag[1])*.008));return}
   var b=sp.pick(x,y);sp.hov=b;if(b>=0){var n=N[b];tip.style.display='block';tip.style.left=x+'px';tip.style.top=y+'px';tip.textContent=n[0]+(n[3]?' · '+n[3]+' задач':'')}else tip.style.display='none'});
  cv.addEventListener('pointerleave',function(){tip.style.display='none';sp.hov=-1});
  cv.addEventListener('pointerup',function(){if(drag&&!moved)go();drag=null;cv.classList.remove('drag')});
  document.getElementById('oopen').addEventListener('click',go);
 })();
 }
 fetch(document.getElementById('orb').dataset.src).then(function(r){return r.json()}).then(function(d){initMap(toMAP(d))}).catch(function(){document.getElementById('orb').hidden=true});

 // ── три кита помощи: карточки встают по очереди, когда блок доходит до экрана ──
 (function(){var w=document.getElementById('whales');if(reduce||!('IntersectionObserver' in window)){w.classList.add('on');return}
  var io=new IntersectionObserver(function(es){if(es[0].isIntersecting){w.classList.add('on');io.disconnect()}},{threshold:.25});io.observe(w)})();

 // ── окно помощника ──
 // Пока у формы нет data-endpoint (settings.HOME_ASSISTANT_URL пуст), она обычная: GET в поиск каталога.
 // ДОГОВОР С ЭНДПОИНТОМ: POST JSON {message, history:[{role:'user'|'assistant', text}]},
 // заголовок X-CSRFToken. Ответ 200 JSON {reply: "текст"}; при ошибке — любой код и, если есть,
 // JSON {error: "текст для человека"}. Ответ выводится ТЕКСТОМ (textContent), разметка не исполняется.
 (function(){
  var f=document.getElementById('askf'),a=document.getElementById('ask'),log=document.getElementById('asklog'),nw=document.getElementById('asknew');
  document.querySelectorAll('#askchips button').forEach(function(b){b.addEventListener('click',function(){a.value=b.dataset.q;if(f.dataset.endpoint)f.requestSubmit();else a.focus()})});
  var url=f.dataset.endpoint;if(!url)return;
  var hist=[],busy=false,tok=(f.querySelector('[name=csrfmiddlewaretoken]')||{}).value||'';
  function say(role,text){var m=document.createElement('div');m.className='msg '+role;m.textContent=text;log.appendChild(m);log.hidden=false;nw.hidden=false;f.classList.add('talk');log.scrollTop=log.scrollHeight;return m}
  f.addEventListener('submit',function(e){
   e.preventDefault();var q=a.value.trim();if(!q||busy)return;
   busy=true;a.value='';say('user',q);var wait=say('assistant wait','Думаю…');
   fetch(url,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':tok},body:JSON.stringify({message:q,history:hist})})
    .then(function(r){return r.json().catch(function(){return{}}).then(function(d){return{ok:r.ok,d:d}})})
    .then(function(x){wait.remove();if(x.ok&&x.d.reply){hist.push({role:'user',text:q},{role:'assistant',text:x.d.reply});say('assistant',x.d.reply)}else say('assistant err',x.d.error||'Помощник сейчас не ответил. Попробуй ещё раз.')})
    .catch(function(){wait.remove();say('assistant err','Нет связи с помощником. Проверь интернет и попробуй ещё раз.')})
    .then(function(){busy=false;a.focus()});
  });
  nw.addEventListener('click',function(){hist=[];log.textContent='';log.hidden=true;nw.hidden=true;f.classList.remove('talk');a.focus()});
 })();

 // ── рынок с налогом — рисунок повторяет calc2 (модель «Налоги и субсидии»): цвета, шрифты, ручка t ──
 (function(){
  var L=86,T=34,Wd=774,Hd=390,X=function(q){return L+q*Wd/100},Y=function(p){return T+Hd-p*Hd/100},NS='http://www.w3.org/2000/svg';
  var svg=document.getElementById('msvg');
  function el(t,a,par,txt){var e=document.createElementNS(NS,t);for(var k in a)e.setAttribute(k,a[k]);(par||svg).appendChild(e);if(txt!=null)e.textContent=txt;return e}
  function pts(a){return a.map(function(p){return X(p[0]).toFixed(1)+','+Y(p[1]).toFixed(1)}).join(' ')}
  var defs=el('defs',{});var mk=el('marker',{id:'c2arr',viewBox:'0 0 10 10',refX:'8',refY:'5',markerWidth:'7',markerHeight:'7',orient:'auto-start-reverse'},defs);el('path',{d:'M0 1 9 5 0 9z',class:'c2-ink-f'},mk);
  var g=el('g',{class:'c2-grid'});for(var v=10;v<=100;v+=10){el('line',{x1:X(v),y1:Y(0),x2:X(v),y2:Y(100)},g);el('line',{x1:X(0),y1:Y(v),x2:X(100),y2:Y(v)},g)}
  var A={cs:el('polygon',{class:'c2-cs'}),tx:el('polygon',{class:'c2-tx'}),ps:el('polygon',{class:'c2-ps'}),dw:el('polygon',{class:'c2-dw'})};
  var ax=el('g',{class:'c2-axes'});el('line',{x1:X(0),y1:Y(0),x2:X(100)+18,y2:Y(0),'marker-end':'url(#c2arr)'},ax);el('line',{x1:X(0),y1:Y(0),x2:X(0),y2:Y(100)-18,'marker-end':'url(#c2arr)'},ax);
  var nums=el('g',{class:'c2-num'});for(v=10;v<100;v+=10){el('line',{x1:X(v),y1:Y(0),x2:X(v),y2:Y(0)+4,class:'c2-tick'},nums);el('text',{x:X(v),y:Y(0)+17,'text-anchor':'middle',id:'qx'+v},nums,v);if(v%20===0){el('line',{x1:X(0)-4,y1:Y(v),x2:X(0),y2:Y(v),class:'c2-tick'},nums);el('text',{x:X(0)-8,y:Y(v)+3.5,'text-anchor':'end',id:'py'+v},nums,v)}}
  el('text',{x:X(0)-8,y:Y(0)+17,'text-anchor':'end'},nums,'0');
  el('text',{class:'c2-axn',x:X(100)+26,y:Y(0)+5},null,'Q');el('text',{class:'c2-axn',x:X(0)-6,y:Y(100)-24},null,'P');
  var gb=el('line',{class:'c2-guide'}),gs=el('line',{class:'c2-guide'}),gq=el('line',{class:'c2-guide'});
  el('line',{class:'c2-d',x1:X(0),y1:Y(100),x2:X(100),y2:Y(0)});el('line',{class:'c2-s',x1:X(0),y1:Y(0),x2:X(100),y2:Y(100)});
  var st=el('line',{class:'c2-st'}),sthit=el('line',{class:'c2-hit'});
  el('text',{class:'c2-name c2-dn',x:X(97),y:Y(3)-10},null,'D');el('text',{class:'c2-name c2-sn',x:X(97),y:Y(97)+18},null,'S');var stn=el('text',{class:'c2-name c2-sn'},null,'S + t');
  var lb=el('text',{class:'c2-coord','text-anchor':'end'}),ls=el('text',{class:'c2-coord','text-anchor':'end'}),lq=el('text',{class:'c2-coord','text-anchor':'middle'});
  var pB=el('circle',{class:'c2-pd',r:4}),pS=el('circle',{class:'c2-ps-pt',r:4});
  var seg=el('line',{class:'c2-seg'}),hl=el('text',{class:'c2-hlab'}),hd=el('circle',{class:'c2-handle',r:9,tabindex:0,role:'slider','aria-label':'Налог t','aria-valuemin':0,'aria-valuemax':80});
  // легенда, как в calc2
  var lg=el('g',{class:'c2-leg',transform:'translate('+(X(100)-96)+','+Y(66)+')'});el('rect',{class:'c2-leg-bg',x:0,y:0,width:92,height:112,rx:5},lg);
  [['CS','c2-sw-cs'],['PS','c2-sw-ps'],['Tx','c2-sw-tx'],['DWL','c2-sw-dw']].forEach(function(r,i){el('rect',{class:r[1],x:11,y:14+i*24,width:12,height:12,rx:2},lg);el('text',{class:'c2-leg-t',x:31,y:25+i*24},lg,r[0])});
  // подпись точки как в учебнике: индекс у буквы, а не у числа (P_b = 60)
  function sub(e,v,i,n){e.textContent='';el('tspan',{'font-style':'italic'},e,v);el('tspan',{dy:4,'font-size':'9.5'},e,i);el('tspan',{dy:-4},e,'\u00a0=\u00a0'+n)}
  function L2(e,a,b){e.setAttribute('x1',X(a[0]));e.setAttribute('y1',Y(a[1]));e.setAttribute('x2',X(b[0]));e.setAttribute('y2',Y(b[1]))}
  var cur=20;
  function n1(v){return (Math.round(v*10)/10).toString().replace('.',',')}
  function set(t){
   t=Math.max(0,Math.min(80,Math.round(t)));cur=t;
   var q=(100-t)/2,pb=(100+t)/2,ps=(100-t)/2,cs=q*q/2,pr=q*q/2,txv=t*q,dw=t*(50-q)/2;
   A.cs.setAttribute('points',pts([[0,100],[0,pb],[q,pb]]));A.tx.setAttribute('points',pts([[0,pb],[q,pb],[q,ps],[0,ps]]));
   A.ps.setAttribute('points',pts([[0,ps],[q,ps],[0,0]]));A.dw.setAttribute('points',pts([[q,pb],[q,ps],[50,50]]));
   L2(st,[0,t],[100-t,100]);L2(sthit,[0,t],[100-t,100]);st.style.opacity=t?1:0;stn.style.opacity=t>3?1:0;stn.setAttribute('x',X(100-t)-34);stn.setAttribute('y',Y(100)+14);
   L2(gb,[0,pb],[q,pb]);L2(gs,[0,ps],[q,ps]);L2(gq,[q,ps],[q,0]);
   sub(lb,'P','b',n1(pb));lb.setAttribute('x',X(0)-8);lb.setAttribute('y',Y(pb)+4);
   sub(ls,'P','s',n1(ps));ls.setAttribute('x',X(0)-8);ls.setAttribute('y',Y(ps)+4);ls.style.opacity=t?1:0;
   sub(lq,'Q','1',n1(q));lq.setAttribute('x',X(q));lq.setAttribute('y',Y(0)+17);
   // прячем обычные деления, на которые наезжают подписи точек
   for(var v=10;v<100;v+=10){var a=document.getElementById('qx'+v);if(a)a.style.opacity=Math.abs(v-q)<4?0:1;var b=document.getElementById('py'+v);if(b)b.style.opacity=(Math.abs(v-pb)<4||(t&&Math.abs(v-ps)<4))?0:1}
   pB.setAttribute('cx',X(q));pB.setAttribute('cy',Y(pb));pS.setAttribute('cx',X(q));pS.setAttribute('cy',Y(ps));
   seg.setAttribute('x1',X(q));seg.setAttribute('x2',X(q));seg.setAttribute('y1',Y(pb));seg.setAttribute('y2',Y(ps));seg.style.opacity=t?1:0;
   hd.setAttribute('cx',X(q));hd.setAttribute('cy',Y(50));hd.setAttribute('aria-valuenow',t);
   hl.setAttribute('x',X(q)+15);hl.setAttribute('y',Y(50)+4);hl.textContent='';hl.appendChild(document.createTextNode(''));var it=el('tspan',{'font-style':'italic'},hl,'t');hl.appendChild(document.createTextNode('='+t));
   document.getElementById('tv').textContent=t;['vcs','vps','vtx','vdw'].forEach(function(id,i){document.getElementById(id).textContent=fmt([cs,pr,txv,dw][i])});
  }
  var drag=null;
  function sp(e){var p=svg.createSVGPoint();p.x=e.clientX;p.y=e.clientY;p=p.matrixTransform(svg.getScreenCTM().inverse());return{q:(p.x-L)*100/Wd,p:(T+Hd-p.y)*100/Hd}}
  hd.addEventListener('pointerdown',function(e){drag='h';svg.setPointerCapture(e.pointerId);e.preventDefault()});
  sthit.addEventListener('pointerdown',function(e){drag='l';svg.setPointerCapture(e.pointerId);e.preventDefault()});
  svg.addEventListener('pointermove',function(e){if(!drag)return;var p=sp(e);set(drag==='h'?100-2*p.q:p.p-p.q)});
  svg.addEventListener('pointerup',function(){drag=null});svg.addEventListener('pointercancel',function(){drag=null});
  hd.addEventListener('keydown',function(e){var k={ArrowUp:1,ArrowLeft:1,ArrowDown:-1,ArrowRight:-1}[e.key];if(k){e.preventDefault();set(cur+k*2)}});
  set(20);
 })();

 // ── Wecon Rush: выбранное время меняет заголовок, таймер и вид ответа (режимы — game/config.py; вопросы — образцы вида ответа, не из пула) ──
 (function(){
  var M=[
   {min:1,t:'1\u00a0минута',m:'ПУЛЯ · ВЕРНО ИЛИ НЕВЕРНО · ТРИ ЖИЗНИ',q:'Потоварный налог всегда целиком платит покупатель.',a:'<div class="opts two"><div class="o big">Верно</div><div class="o big sel">Неверно</div></div>'},
   {min:2,t:'2\u00a0минуты',m:'БЛИЦ · ОДИН ВАРИАНТ',q:'Спрос Q = 100 − P, предложение Q = P. Равновесная цена?',a:'<div class="opts four"><div class="o"><i class="bx r"></i>25</div><div class="o sel"><i class="bx r"></i>50</div><div class="o"><i class="bx r"></i>75</div><div class="o"><i class="bx r"></i>100</div></div>'},
   {min:5,t:'5\u00a0минут',m:'РАПИД · ВСЕ ВЕРНЫЕ ВАРИАНТЫ',q:'Ввели потоварный налог. Что верно?',a:'<div class="opts four"><div class="o sel"><i class="bx c"></i>Продажи падают</div><div class="o sel"><i class="bx c"></i>Цена для покупателя растёт</div><div class="o"><i class="bx c"></i>Излишек продавцов растёт</div><div class="o"><i class="bx c"></i>Потерь общества нет</div></div>'},
   {min:10,t:'10\u00a0минут',m:'КЛАССИКА · ОТВЕТ ЧИСЛОМ',q:'Налог 20 с единицы на рынке Q = 100 − P и Q = P. Сколько единиц продадут?',a:'<div class="num"><span>40</span><em>Enter, чтобы ответить</em></div>'}
  ];
  var bs=document.querySelectorAll('#mm button'),big=document.getElementById('rbig'),rq=document.getElementById('rq'),clk=document.getElementById('rclock'),cur=0,auto=null;
  function pick(i){cur=i;var m=M[i];bs.forEach(function(b,j){b.setAttribute('aria-pressed',i===j)});big.innerHTML=m.t+'<em>.</em>';
   rq.innerHTML='<div><p class="m">'+m.m+'</p><p class="q">'+m.q+'</p>'+m.a+'</div>';
   clk.style.animation='none';void clk.offsetWidth;clk.style.animation='';clk.style.animationDuration=(m.min*60)+'s'}
  bs.forEach(function(b,i){b.addEventListener('click',function(){clearInterval(auto);auto=null;pick(i)})});
  pick(0);
  // пока человек не выбрал сам, режимы сменяют друг друга, когда блок на экране
  if(!reduce&&'IntersectionObserver' in window){new IntersectionObserver(function(es){if(es[0].isIntersecting){if(auto===null||auto===0)auto=setInterval(function(){pick((cur+1)%4)},3600)}else if(auto>0){clearInterval(auto);auto=0}},{threshold:.4}).observe(rq);
   bs.forEach(function(b){b.addEventListener('click',function(){auto=-1})})}
 })();

 // ── олимпиады: всё из справочника (catalog/home_data.py → <script id="home-ol">) ──
 (function(){
  var box=document.getElementById('ol');if(!box)return;
  var D=JSON.parse(document.getElementById('home-ol').textContent),O={},today=new Date(new Date().toDateString());
  D.cards.forEach(function(c){O[c.slug]=c});
  function day(s){var p=s.split('-');return new Date(+p[0],p[1]-1,+p[2])}
  function days(n){var a=n%10,b=n%100;return(a===1&&b!==11)?'день':(a>=2&&a<=4&&(b<12||b>14))?'дня':'дней'}
  var tl=document.getElementById('tl');
  // шкала сезона: от начала текущего месяца на пять месяцев вперёд; без подтверждённых дат шкалы нет
  if(D.timeline.length){
   var A=new Date(today.getFullYear(),today.getMonth(),1),B=new Date(today.getFullYear(),today.getMonth()+5,0),span=B-A;
   var pos=function(d){return Math.max(0,Math.min(100,(d-A)/span*100))};
   var MO=['янв','фев','мар','апр','май','июн','июл','авг','сен','окт','ноя','дек'],h='<div class="ln"></div>';
   for(var k=0;k<5;k++){var m=new Date(A.getFullYear(),A.getMonth()+k,15);h+='<span class="mo" style="left:'+pos(m)+'%">'+MO[m.getMonth()]+'</span>'}
   D.timeline.forEach(function(e){var l=pos(day(e.start));h+='<span class="dt" data-o="'+e.slug+'" style="left:'+l+'%"></span><span class="lb" data-o="'+e.slug+'" style="left:'+l+'%"><b></b><span></span></span>'});
   h+='<span class="now" style="left:'+pos(today)+'%"><i>сегодня</i></span>';tl.innerHTML=h;
   // подписи — текстом, а не разметкой: названия приходят из базы
   tl.querySelectorAll('.lb').forEach(function(lb,i){lb.querySelector('b').textContent=D.timeline[i].title;lb.querySelector('span').textContent=D.timeline[i].when});
  }else tl.hidden=true;
  function sel(id){
   var o=O[id];box.querySelectorAll('.pick button').forEach(function(b){b.setAttribute('aria-pressed',b.dataset.o===id)});
   document.getElementById('olwhat').textContent=o.what;var big=document.getElementById('olbig');
   if(o.date){var d=Math.max(0,Math.round((day(o.date)-today)/864e5));big.className='ol-big';big.textContent=d;var sm=document.createElement('small');sm.textContent=days(d);big.appendChild(sm)}
   else{big.className='ol-big txt';big.textContent='дата ещё не объявлена'}
   var ul=document.getElementById('olgives');ul.textContent='';
   o.gives.forEach(function(g){var li=document.createElement('li'),b=document.createElement('b'),sp=document.createElement('span');b.textContent=g.who;sp.textContent=g.what;li.appendChild(b);li.appendChild(sp);ul.appendChild(li)});
   document.getElementById('olgives-box').hidden=!o.gives.length;
   var v=o.variant,tn=document.getElementById('oltn');tn.textContent='';
   document.getElementById('oltrn').textContent=v?'Вариант '+v.year+' года в условиях тура: то же время, те же баллы.':'Задачи прошлых лет, даты и правила этапов собраны на странице олимпиады.';
   if(v)[[v.tasks,'задач'],[v.score,'баллов'],[v.time,'на тур']].forEach(function(x){var dv=document.createElement('div'),b=document.createElement('b');b.textContent=x[0];dv.appendChild(b);dv.appendChild(document.createTextNode(x[1]));tn.appendChild(dv)});
   document.getElementById('olgo').href=o.url;
   tl.querySelectorAll('[data-o]').forEach(function(e){e.classList.toggle('sel',e.dataset.o===id)});
  }
  box.querySelectorAll('.pick button').forEach(function(b){b.addEventListener('click',function(){sel(b.dataset.o)})});
  if(D.cards.length)sel(D.cards[0].slug);
 })();

 (function(){
  var tr=track,pv=document.getElementById('nprev'),nx=document.getElementById('nnext'),dr=null;
  function upd(){var max=tr.scrollWidth-tr.clientWidth;bar.style.setProperty('--q',max>0?(tr.scrollLeft/max).toFixed(4):1);pv.disabled=tr.scrollLeft<4;nx.disabled=tr.scrollLeft>max-4}
  function step(k){tr.scrollBy({left:k*(tr.querySelector('.card').offsetWidth+20),behavior:reduce?'auto':'smooth'})}
  pv.addEventListener('click',function(){step(-1)});nx.addEventListener('click',function(){step(1)});
  tr.addEventListener('scroll',upd,{passive:true});addEventListener('resize',upd);upd();
  tr.addEventListener('pointerdown',function(e){if(e.pointerType!=='mouse')return;dr={x:e.clientX,s:tr.scrollLeft,moved:false}});
  addEventListener('pointermove',function(e){if(!dr)return;var d=e.clientX-dr.x;if(Math.abs(d)>5){dr.moved=true;tr.classList.add('drag')}if(dr.moved)tr.scrollLeft=dr.s-d});
  addEventListener('pointerup',function(){if(!dr)return;var m=dr.moved;dr=null;tr.classList.remove('drag');if(m){var w=tr.querySelector('.card').offsetWidth+20;tr.scrollTo({left:Math.round(tr.scrollLeft/w)*w,behavior:'smooth'})}});
  tr.addEventListener('click',function(e){if(tr.classList.contains('drag'))e.preventDefault()},true);
  tr.addEventListener('keydown',function(e){if(e.key==='ArrowRight'){e.preventDefault();step(1)}if(e.key==='ArrowLeft'){e.preventDefault();step(-1)}});
 })();

 if(!reduce){addEventListener('scroll',function(){requestAnimationFrame(tick)},{passive:true});addEventListener('resize',tick);tick()}
})();
