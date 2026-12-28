// Честная цифра на эталоне: node score_etalon.mjs <etalon.json> <папка штрихов> <neat.js>. Печатает только числа, номера и координаты в долях.
import fs from 'node:fs';import path from 'node:path';import {pathToFileURL} from 'node:url';
const [,,EF,SD,mod]=process.argv;const {neatGraph}=await import(pathToFileURL(path.resolve(mod)).href);
const G={},IN={};for(const g of JSON.parse(fs.readFileSync(EF,'utf8'))){const f=path.join(SD,g.id+'.json');if(!fs.existsSync(f)){console.log(g.id,'нет штрихов');continue}
const s=JSON.parse(fs.readFileSync(f,'utf8'));const k=s.scale,[x0,y0,x1,y1]=g.box,px=.05*(x1-x0),py=.05*(y1-y0);const t=p=>[(p[0]-x0+px)*k,(p[1]-y0+py)*k];
IN[g.id]=s.strokes.map(q=>{const pts=[];for(let i=0;i<q.pts.length;i+=3)pts.push(...t([q.pts[i],q.pts[i+1]]),.5);return{id:q.id,page:'p',tool:q.tool,color:q.color,size:q.size*k,th:0,sim:0,q:1,...(q.dash?{dash:q.dash}:{}),pts}});
// Пунктирная линия, записанная и в lines, и в dashes, считается один раз — пунктиром.
G[g.id]={type:g.type,axes:{origin:t(g.axes.origin),x_end:t(g.axes.x_end),y_end:t(g.axes.y_end)},lines:g.lines.filter(l=>!/пунктир/i.test(l.name)).map(l=>({name:l.name,kind:l.kind,pts:l.points.map(t)})),dashes:g.dashes.map(d=>[t(d.from),t(d.to)]),dots:g.dots.map(d=>({at:t(d.at),kind:d.kind}))}}
const H=Math.hypot;const samp=(P,n=40)=>{const L=[0];for(let i=1;i<P.length;i++)L.push(L[i-1]+H(P[i][0]-P[i-1][0],P[i][1]-P[i-1][1]));const o=[];for(let k=0;k<=n;k++){const t=L.at(-1)*k/n;let i=1;while(i<P.length-1&&L[i]<t)i++;const u=(t-L[i-1])/((L[i]-L[i-1])||1);o.push([P[i-1][0]+(P[i][0]-P[i-1][0])*u,P[i-1][1]+(P[i][1]-P[i-1][1])*u])}return o};
const ds=(p,P)=>{let m=1e9;for(let i=1;i<P.length;i++){const[a,b]=[P[i-1],P[i]],dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/((dx*dx+dy*dy)||1)));m=Math.min(m,H(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy))}return m};
const poly=a=>{if(a.kind==='shape'&&a.shape==='line')return[[a.x0,a.y0],[a.x1,a.y1]];if((a.kind||'ink')==='ink'&&a.tool!=='marker'&&a.pts){const r=[];for(let i=0;i<a.pts.length;i+=3)r.push([a.pts[i],a.pts[i+1]]);return r}};
const T={ax:0,li:[0,0],da:[0,0],do:[0,0],ok:0,strict:0,ex:0};const out={};
for(const n in G){const g=G[n];const I=IN[n];
const r=neatGraph(I);const o=g.axes.origin,S=Math.sqrt(H(g.axes.x_end[0]-o[0],g.axes.x_end[1]-o[1])*H(g.axes.y_end[0]-o[0],g.axes.y_end[1]-o[1]));
if(!r.ok){console.log(n,g.type,'НЕ ТРОНУТ',r.reason);out[n]={no:r.reason};T.li[1]+=g.lines.length;T.da[1]+=g.dashes.length;T.do[1]+=g.dots.length;continue}
let ax=r.add.find(a=>a.shape==='axes'&&H(a.x0-o[0],a.y0-o[1])<.05*S);let aok=!!ax;if(!ax){const A=r.add.filter(a=>a.shape==='arrow');aok=A.some(a=>Math.abs(a.y0-a.y1)<2&&Math.abs(a.y0-o[1])<.05*S)&&A.some(a=>Math.abs(a.x0-a.x1)<2&&Math.abs(a.x0-o[0])<.05*S)}
const R=r.add.map(a=>({a,P:poly(a)})).filter(x=>x.P&&x.P.length>1);const solid=R.filter(x=>!x.a.dash),dash=R.filter(x=>x.a.dash);const tol=.045*S;
const cover=(P,L)=>{const s=samp(P);return s.filter(p=>L.some(x=>ds(p,x.P)<tol)).length/s.length};
const bad=[];let l=0,d=0,q=0;for(const L of g.lines){const c=cover(L.pts,solid);
// прямая должна лежать на одной ровной линии
const one=L.kind!=='прямая'||solid.some(x=>x.P.length===2&&samp(L.pts).filter(p=>ds(p,x.P)<tol).length>=36);if(c>=.88&&one)l++;else bad.push(`${L.name}:${Math.round(c*100)}%${one?'':' не одной'}`)}
const axl=[[o,g.axes.x_end],[o,g.axes.y_end]];
for(const D of g.dashes){if(cover(D,dash)>=.85)d++;else bad.push('пунктир '+D.map(p=>p.map(Math.round)).join('→')+' '+Math.round(100*cover(D,dash))+'%')}
const pts=r.add.filter(a=>a.kind==='pt'||a.shape==='ellipse').map(a=>a.kind==='pt'?[a.x,a.y]:[(a.x0+a.x1)/2,(a.y0+a.y1)/2]);for(const D of g.dots){if(pts.some(p=>H(p[0]-D.at[0],p[1]-D.at[1])<.05*S))q++;else bad.push('точка '+D.at.map(Math.round))}
// лишнее: длинные ровные линии, которых в эталоне нет
const all=[...g.lines.map(L=>L.pts),...g.dashes,...axl].map(P=>({P}));const near=x=>{const c=[(x.P[0][0]+x.P.at(-1)[0])/2,(x.P[0][1]+x.P.at(-1)[1])/2];return c[0]>o[0]-.1*S&&c[0]<g.axes.x_end[0]+.1*S&&c[1]<o[1]+.1*S&&c[1]>g.axes.y_end[1]-.1*S};const ex=R.filter(x=>{if(!near(x))return false;const s=samp(x.P);let len=0;for(let i=1;i<x.P.length;i++)len+=H(x.P[i][0]-x.P[i-1][0],x.P[i][1]-x.P[i-1][1]);return len>.15*S&&s.filter(p=>all.some(y=>ds(p,y.P)<1.3*tol)).length/s.length<.75}).length;
T.li[0]+=l;T.li[1]+=g.lines.length;T.da[0]+=d;T.da[1]+=g.dashes.length;T.do[0]+=q;T.do[1]+=g.dots.length;T.ax+=!!aok;T.ex+=ex;if(aok&&l===g.lines.length){T.ok++;if(d===g.dashes.length&&!ex)T.strict++}
console.log(n,g.type,aok?'':'ОСИ НЕ ТЕ',`линии ${l}/${g.lines.length} пунктир ${d}/${g.dashes.length} точки ${q}/${g.dots.length} лишних ${ex}`,bad.join('; '))}
console.log(JSON.stringify(T));
