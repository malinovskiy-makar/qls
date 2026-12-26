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

 // ── карта тем: с 19.12.2026 — встраиваемый режим карты каталога (topic_map_preview.js), своей сферы нет

 // ── три кита помощи: карточки встают по очереди, когда блок доходит до экрана ──
 (function(){var w=document.getElementById('whales');if(reduce||!('IntersectionObserver' in window)){w.classList.add('on');return}
  var io=new IntersectionObserver(function(es){if(es[0].isIntersecting){w.classList.add('on');io.disconnect()}},{threshold:.25});io.observe(w)})();

 // ── окно помощника ──
 // Окно рисуется, только когда помощник включён (assistant_url в home.html). Выключен — на его месте
 // «Умный поиск задач», обычная форма каталога, и этому блоку делать нечего.
 // ДОГОВОР С ЭНДПОИНТОМ (ADR 0182): POST JSON {text, message, turn_uuid, thread_id, context_token,
 // explicit_action}, заголовок X-CSRFToken. «Разобрать здесь» начинает новую учебную ветку (thread),
 // ссылка на задачу уносит ветку в карточку (?thread=). Историю хранит сервер, браузер её не шлёт. Ответ 200 JSON
 // {reply, actions:[{label, href, problem_id}], sources:[{title, url, status}], thread_id}; при ошибке —
 // любой код и, если есть, JSON {error: "текст для человека"}. Ответ рисует общий рендерер
 // static/assistant/render.js (узлы и textContent, HTML не исполняется); ссылки только свои (с «/») и источники только http(s).
 (function(){
  var f=document.getElementById('askf'),a=document.getElementById('ask'),log=document.getElementById('asklog'),nw=document.getElementById('asknew');
  if(!f)return;
  document.querySelectorAll('#askchips button').forEach(function(b){b.addEventListener('click',function(){a.value=b.dataset.q;if(f.dataset.endpoint)f.requestSubmit();else a.focus()})});
  var url=f.dataset.endpoint;if(!url)return;
  var ctxUrl=url.replace(/turn\/$/,'context/'),busy=false,thread='',ctx='',tok=(f.querySelector('[name=csrfmiddlewaretoken]')||{}).value||'';
  // Поколение беседы (ревью 20.12.2026): «Новый разговор» его меняет, и всё, что начато раньше (ответ,
  // повтор in_progress, таймер, привязка задачи), уже не трогает ленту, фокус, ветку и задачу.
  // binding — ждём подтверждения «Разобрать здесь»; queued — ученик отправил текст, пока ждали.
  var gen=0,bindN=0,binding=false,queued=false,retryT=0;
  function uid(){if(window.crypto&&crypto.randomUUID)return crypto.randomUUID();return'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g,function(c){var r=Math.random()*16|0;return(c=='x'?r:(r&3|8)).toString(16)})}
  function post(u,body){return fetch(u,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':tok},body:JSON.stringify(body)}).then(function(r){return r.json().catch(function(){return{}}).then(function(d){return{ok:r.ok,d:d}})})}
  // Разговор живёт в sessionStorage вкладки: переход в карточку и «Назад» не стирают его. Только текст
  // реплик и ссылки, которые и так были на экране; «Новый разговор» и закрытие вкладки его убирают.
  var KEY='weco.ask.v1',st={turns:[]},restoring=false;
  // Чей разговор: после выхода и входа другим аккаунтом в той же вкладке чужая лента не всплывает.
  var who=f.dataset.who||'';
  // «Дублировать вкладку» копирует и sessionStorage: две вкладки писали бы в одну ветку вперемешку.
  // Ветку держит замок вкладки (Web Locks); занят — эта вкладка копия и продолжает своей веткой.
  // own — обещание, пока замок спрашиваем; потом null, а copy говорит, копия ли это.
  var drop=null,own=null,copy=false,locks=(window.navigator||{}).locks;
  function claim(){var t0=thread;if(drop){drop();drop=null}copy=false;own=null;if(!thread||!locks)return;
   own=new Promise(function(res){function got(ok){if(t0===thread){copy=!ok;own=null}res()}
    locks.request('weco.ask.'+t0,{ifAvailable:true},function(l){got(!!l);return l&&t0===thread?new Promise(function(r){drop=r}):null}).catch(function(){got(true)})})}
  function setThread(v){if(v===thread)return;thread=v;claim()}
  function save(){if(restoring)return;st.who=who;st.thread=thread;st.ctx=ctx;st.turns=st.turns.slice(-60);try{sessionStorage.setItem(KEY,JSON.stringify(st))}catch(e){}}
  function say(role,text,src){var m=document.createElement('div'),md=window.weco&&window.weco.md;m.className='msg '+role;
   if(md&&role.indexOf('assistant')===0&&role.indexOf('wait')<0)md.render(m.appendChild(document.createElement('div')),text,{sources:src});else m.textContent=text;log.appendChild(m);log.hidden=false;nw.hidden=false;f.classList.add('talk');log.scrollTop=log.scrollHeight;if(role.indexOf('wait')<0&&!restoring){st.turns.push({r:role,t:text});save()}return m}
  // Карточки задач, варианты ответа и пометки нового движка — общим модулем.
  function cards(node,d){weco.talk.view(node,{
   bind:function(x){bind(x.problem_id,x.title||'Задача')},
   link:function(h){return thread?h+(h.indexOf('?')<0?'?':'&')+'thread='+thread:h},
   pick:function(q){if(busy||binding)return false;send(q)}}).done({reply:'',tasks:d.tasks,choices:d.choices,notes:d.notes,stopped:d.stopped})}
  function extras(m,d){
   if(!restoring&&st.turns.length){st.turns[st.turns.length-1].d={actions:d.actions,sources:d.sources,clarify:d.clarify,diagnostic:d.diagnostic,tasks:d.tasks,choices:d.choices,notes:d.engine?d.notes:[],stopped:d.stopped};save()}
   if((d.tasks||[]).length||d.choices||d.stopped||(d.engine&&(d.notes||[]).length)){var tv=document.createElement('div');m.appendChild(tv);cards(tv,d)}
   (d.actions||[]).forEach(function(x){
    if(x.href&&/^\/(?!\/)/.test(x.href)){var l=document.createElement('a');l.href=x.href;if(x.problem_id)l.addEventListener('click',function(){if(thread)l.href=x.href+(x.href.indexOf('?')<0?'?':'&')+'thread='+thread});l.textContent=x.label;l.className='ask-act';m.appendChild(document.createElement('br'));m.appendChild(l)}
    if(x.problem_id){var b=document.createElement('button');b.type='button';b.className='ask-act';b.textContent='Разобрать здесь';b.addEventListener('click',function(){bind(x.problem_id,x.label)});m.appendChild(document.createTextNode(' '));m.appendChild(b)}
   });
   if(d.clarify){var c=document.createElement('div');c.className='ask-clarify';c.textContent=d.clarify;m.appendChild(c)}
   // Диагностика заглушки приходит отдельным полем и только сотруднику (сервер её ученику не шлёт).
   if(d.diagnostic){var g=document.createElement('div');g.className='ask-clarify';g.textContent='Для сотрудника: '+d.diagnostic;m.appendChild(g)}
   var box=window.weco&&window.weco.md&&window.weco.md.sources(d.sources);if(box)m.appendChild(box);
  }
  // «Разобрать здесь»: пока сервер не подтвердил задачу, вопрос не уходит (иначе он ушёл бы со старой
  // задачей или без неё). Из двух быстрых выборов действует последний. Текст в поле не стираем.
  function bind(pk,label){
   var g=gen,n=++bindN;binding=true;
   function fail(msg){if(g!==gen||n!==bindN)return;binding=false;queued=false;say('assistant err',msg+' Нажми «Разобрать здесь» ещё раз: набранный текст остался в поле.')}
   post(ctxUrl,{problem_id:pk}).then(function(x){if(g!==gen||n!==bindN)return;
     if(x.ok&&x.d.context_token){binding=false;ctx=x.d.context_token;setThread(uid());say('assistant','Работаем с задачей: '+label+'. Покажи свой ход или спроси, с чего начать.');flush()}
     else fail(x.d.error||'Не удалось открыть задачу.')})
    .catch(function(){fail('Нет связи с помощником.')});
  }
  // Отложенный вопрос уходит ровно один раз и с подтверждённой задачей.
  function flush(){if(!queued||binding||busy)return;queued=false;var q=a.value.trim();if(q)send(q)}
  function send(q){a.value='';if(own){busy=true;own.then(function(){send(q)});return}
    if(copy){setThread(uid());ctx='';say('assistant','Это копия вкладки. Дальше здесь новый разговор, прежний продолжается в первой вкладке.')}
    say('user',q);ask(q,'',uid())}
  function ask(q,action,key){
   if(f.dataset.stream&&window.weco&&weco.talk)return stream(q,action,key);
   var g=gen,t0=thread;busy=true;var wait=say('assistant wait','Думаю…');
   post(url,{text:q,message:q,turn_uuid:key,thread_id:thread,context_token:ctx,explicit_action:action||''})
    .then(function(x){wait.remove();if(g!==gen)return;
     if(x.ok&&x.d.delivery_status==='in_progress'){retryT=setTimeout(function(){if(g===gen)ask(q,action,key)},(x.d.retry_after||3)*1000);return 'wait'}
     // Ветку меняет только ответ той же ветки: пока ждали, могли выбрать другую задачу.
     if(x.ok&&x.d.reply){if(x.d.thread_id&&thread===t0)setThread(x.d.thread_id);extras(say('assistant'+(x.d.error_kind?' err':''),x.d.reply,x.d.sources),x.d)}
     else say('assistant err',x.d.error||'Помощник сейчас не ответил. Попробуй ещё раз.')})
    .catch(function(){wait.remove();if(g!==gen)return;say('assistant err','Нет связи с помощником. Проверь интернет и попробуй ещё раз.')})
    .then(function(r){if(g!==gen||r==='wait')return;busy=false;a.focus();flush()});
  }
  // Ответ потоком (static/assistant/talk.js, движок agent). Живая лента рисуется в пустой реплике,
  // готовый ответ — обычной репликой: она попадает и в sessionStorage.
  var run=null,sb=f.querySelector('button[type=submit]'),sl=sb?sb.textContent:'';
  function stopping(on){if(sb)sb.textContent=on?'Стоп':sl}
  function stream(q,action,key){
   var g=gen,t0=thread;busy=true;stopping(true);
   var m=document.createElement('div');m.className='msg assistant live';log.appendChild(m);log.hidden=false;nw.hidden=false;f.classList.add('talk');
   var live=weco.talk.view(m,{moved:function(){log.scrollTop=log.scrollHeight}});
   run=weco.talk.run({url:f.dataset.stream,stopUrl:f.dataset.stop,token:tok,view:live,
    body:{text:q,message:q,turn_uuid:key,thread_id:thread,context_token:ctx,explicit_action:action||''}});
   function again(msg){var e=say('assistant err',msg),b=document.createElement('button');b.type='button';b.className='ask-act';b.textContent='Повторить';
    b.addEventListener('click',function(){if(busy)return;e.remove();ask(q,action,key)});e.appendChild(document.createElement('br'));e.appendChild(b)}
   function over(){run=null;busy=false;stopping(false);a.focus();flush()}
   run.done.then(function(x){if(g!==gen)return;m.remove();var d=x.d;
     if(x.ok&&(d.reply||d.stopped)){if(d.thread_id&&thread===t0)setThread(d.thread_id);extras(say('assistant'+(d.error_kind?' err':''),d.reply||'Ответ остановлен.',d.sources),d)}
     else again(d.message||d.error||'Помощник сейчас не ответил. Попробуй ещё раз.');over()})
    .catch(function(){if(g!==gen)return;if(!live.cut())m.remove();again('Связь оборвалась. «Повторить» вернёт готовый ответ без новой траты.');over()});
  }
  if(sb)sb.addEventListener('click',function(e){if(run){e.preventDefault();run.stop()}});
  f.addEventListener('submit',function(e){
   e.preventDefault();var q=a.value.trim();if(!q)return;
   if(binding){queued=true;return}
   if(busy)return;send(q);
  });
  try{var sv=JSON.parse(sessionStorage.getItem(KEY)||'null');if(sv&&(sv.who||'')!==who){sessionStorage.removeItem(KEY);sv=null}
   if(sv&&sv.turns&&sv.turns.length){restoring=true;st=sv;thread=sv.thread||'';ctx=sv.ctx||'';
   sv.turns.forEach(function(x){var m=say(x.r,x.t,x.d&&x.d.sources);if(x.d)extras(m,x.d)});restoring=false;claim();if(location.hash==='#ask')f.scrollIntoView({block:'start'})}}catch(e){restoring=false}
  nw.addEventListener('click',function(){gen++;clearTimeout(retryT);if(run){run.abort();run=null;stopping(false)}busy=false;binding=false;queued=false;st={turns:[]};try{sessionStorage.removeItem(KEY)}catch(e){}setThread('');ctx='';log.textContent='';log.hidden=true;nw.hidden=true;f.classList.remove('talk');a.focus()});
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
  // крайние точки спроса: P = 100 при Q = 0 и Q = 100 при P = 0 (20.12.2026)
  el('line',{x1:X(100),y1:Y(0),x2:X(100),y2:Y(0)+4,class:'c2-tick'},nums);el('text',{x:X(100),y:Y(0)+17,'text-anchor':'middle'},nums,'100');
  el('line',{x1:X(0)-4,y1:Y(100),x2:X(0),y2:Y(100),class:'c2-tick'},nums);el('text',{x:X(0)-8,y:Y(100)+3.5,'text-anchor':'end'},nums,'100');
  el('text',{class:'c2-axn',x:X(100)+26,y:Y(0)+5},null,'Q');el('text',{class:'c2-axn',x:X(0)-6,y:Y(100)-24},null,'P');
  var gb=el('line',{class:'c2-guide'}),gs=el('line',{class:'c2-guide'}),gq=el('line',{class:'c2-guide'});
  el('line',{class:'c2-d',x1:X(0),y1:Y(100),x2:X(100),y2:Y(0)});el('line',{class:'c2-s',x1:X(0),y1:Y(0),x2:X(100),y2:Y(100)});
  var st=el('line',{class:'c2-st'}),sthit=el('line',{class:'c2-hit'});
  el('text',{class:'c2-name c2-dn',x:X(97),y:Y(3)-10},null,'D');el('text',{class:'c2-name c2-sn',x:X(97),y:Y(97)+18},null,'S');var stn=el('text',{class:'c2-name c2-sn'},null,'S + t');
  var lb=el('text',{class:'c2-coord','text-anchor':'end'}),ls=el('text',{class:'c2-coord','text-anchor':'end'}),lq=el('text',{class:'c2-coord','text-anchor':'middle'}),lq0=el('text',{class:'c2-coord','text-anchor':'middle'});
  var pB=el('circle',{class:'c2-pd',r:4}),pS=el('circle',{class:'c2-ps-pt',r:4});
  var seg=el('line',{class:'c2-seg'}),hl=el('text',{class:'c2-hlab'}),hd=el('circle',{class:'c2-handle',r:9,tabindex:0,role:'slider','aria-label':'Налог t','aria-valuemin':0,'aria-valuemax':80});
  // легенда, как в calc2
  var lg=el('g',{class:'c2-leg',transform:'translate('+(X(100)-96)+','+Y(66)+')'});el('rect',{class:'c2-leg-bg',x:0,y:0,width:92,height:112,rx:5},lg);
  [['CS','c2-sw-cs'],['PS','c2-sw-ps'],['Tx','c2-sw-tx'],['DWL','c2-sw-dw']].forEach(function(r,i){el('rect',{class:r[1],x:11,y:14+i*24,width:12,height:12,rx:2},lg);el('text',{class:'c2-leg-t',x:31,y:25+i*24},lg,r[0])});
  // подпись точки как в учебнике: индекс у буквы, а не у числа (P_d = 60). Цена покупателя — P_d, продавца — P_s,
  // объём с налогом — Q_t, без налога — Q_0 (решение владельца 20.12.2026)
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
   sub(lb,'P','d',n1(pb));lb.setAttribute('x',X(0)-8);lb.setAttribute('y',Y(pb)+4);
   sub(ls,'P','s',n1(ps));ls.setAttribute('x',X(0)-8);ls.setAttribute('y',Y(ps)+4);ls.style.opacity=t?1:0;
   sub(lq,'Q',t?'t':'0',n1(q));lq.setAttribute('x',X(q));lq.setAttribute('y',Y(0)+17);
   sub(lq0,'Q','0','50');lq0.setAttribute('x',X(50));lq0.setAttribute('y',Y(0)+34);lq0.style.opacity=t>3?1:0;
   // прячем обычные деления, на которые наезжают подписи точек
   for(var v=10;v<100;v+=10){var a=document.getElementById('qx'+v);if(a)a.style.opacity=(Math.abs(v-q)<4||(t>3&&v===50))?0:1;var b=document.getElementById('py'+v);if(b)b.style.opacity=(Math.abs(v-pb)<4||(t&&Math.abs(v-ps)<4))?0:1}
   pB.setAttribute('cx',X(q));pB.setAttribute('cy',Y(pb));pS.setAttribute('cx',X(q));pS.setAttribute('cy',Y(ps));
   seg.setAttribute('x1',X(q));seg.setAttribute('x2',X(q));seg.setAttribute('y1',Y(pb));seg.setAttribute('y2',Y(ps));seg.style.opacity=t?1:0;
   hd.setAttribute('cx',X(q));hd.setAttribute('cy',Y(50));hd.setAttribute('aria-valuenow',t);
   hl.setAttribute('x',X(q)+15);hl.setAttribute('y',Y(50)+4);hl.textContent='';hl.appendChild(document.createTextNode(''));var it=el('tspan',{'font-style':'italic'},hl,'t');hl.appendChild(document.createTextNode('='+t));
   ['vcs','vps','vtx','vdw'].forEach(function(id,i){document.getElementById(id).textContent=fmt([cs,pr,txv,dw][i])});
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
   {min:1,t:'1\u00a0минута',m:'ПУЛЯ. ВЕРНО ИЛИ НЕВЕРНО, ТРИ ЖИЗНИ',q:'Потоварный налог всегда целиком платит покупатель.',a:'<div class="opts two"><div class="o big">Верно</div><div class="o big sel">Неверно</div></div>'},
   {min:2,t:'2\u00a0минуты',m:'БЛИЦ. ОДИН ВАРИАНТ',q:'Спрос Q = 100 − P, предложение Q = P. Равновесная цена?',a:'<div class="opts four"><div class="o"><i class="bx r"></i>25</div><div class="o sel"><i class="bx r"></i>50</div><div class="o"><i class="bx r"></i>75</div><div class="o"><i class="bx r"></i>100</div></div>'},
   {min:5,t:'5\u00a0минут',m:'РАПИД. ВСЕ ВЕРНЫЕ ВАРИАНТЫ',q:'Ввели потоварный налог. Что верно?',a:'<div class="opts four"><div class="o sel"><i class="bx c"></i>Продажи падают</div><div class="o sel"><i class="bx c"></i>Цена для покупателя растёт</div><div class="o"><i class="bx c"></i>Излишек продавцов растёт</div><div class="o"><i class="bx c"></i>Потерь общества нет</div></div>'},
   {min:10,t:'10\u00a0минут',m:'КЛАССИКА. ОТВЕТ ЧИСЛОМ',q:'Налог 20 с единицы на рынке Q = 100 − P и Q = P. Сколько единиц продадут?',a:'<div class="num"><span>40</span></div>'}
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
   document.getElementById('olgives-y').textContent=o.gives_year?'по правилам приёма '+o.gives_year+' года':'';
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
