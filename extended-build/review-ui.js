/* Standalone binary replay reader and original review interface. No model inference. */
(function(root){
'use strict';
const N=17, neutral=7, MAX=32*1024*1024;
const colors=['#73d9a1','#ef9877','#79b6ef','#edcc77','#b69aee','#e08dc0','#86cfdd','#677880','#df947e','#a6cc73','#b4a1f2','#e1b080','#61c2bd','#d88c9a','#9bb9e7','#d1d176','#ad9bc0'];
const names=['Завершение хода','Найм L1','Найм L2','Найм L3','Найм L4','Ферма','Башня','Укрепление','Посадка дерева','Вырубка','Захват нейтральной клетки','Атака','Перемещение','Налоговая политика','Налоговая политика','Налоговая политика','Экономическая политика','Заём','Возврат займа'];
function share(scores,f){let opponent=0;for(let i=0;i<N;i++)if(i!==f&&i!==neutral)opponent=Math.max(opponent,scores[i]);const total=scores[f]+opponent;return total?Math.round(10000*scores[f]/total):5000}
function parse(buffer){
 if(!(buffer instanceof ArrayBuffer)||buffer.byteLength<12||buffer.byteLength>MAX||buffer.byteLength%4)throw Error('Размер реплея неверен');
 const d=new DataView(buffer);let at=0;const get=()=>{if(at+4>d.byteLength)throw Error('Неполный реплей');const v=d.getInt32(at);at+=4;return v};
 if(get()!==0x41595231)throw Error('Неизвестный формат реплея');const n=get(),slots=get();if(n<1||n>50000||slots<2||slots>N)throw Error('Размер карты неверен');
 const x=new Float64Array(n),y=new Float64Array(n);let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity,previousI=-1,previousJ=-1;
 for(let k=0;k<n;k++){const a=get(),b=get();if(a<0||b<0||a>10000||b>10000||(k&&(a<previousI||(a===previousI&&b<=previousJ))))throw Error('Координаты неверны');previousI=a;previousJ=b;x[k]=1.5*b;y[k]=-Math.sqrt(3)*(a+.5*b);minX=Math.min(minX,x[k]);minY=Math.min(minY,y[k]);maxX=Math.max(maxX,x[k]);maxY=Math.max(maxY,y[k])}
 const frames=[];let lastRound=1;
 while(at<d.byteLength){if(frames.length>=60000||frames.at(-1)?.kind===21)throw Error('Лишние кадры');const actor=get(),kind=get(),src=get(),dst=get(),round=get(),changes=get();if(round<lastRound||round>lastRound+1||src< -1||src>=n||dst< -1||dst>=n||changes<0||changes>n)throw Error('Неверный кадр');
  if(!frames.length){if(actor!==-1||kind!==-1||src!==-1||dst!==-1||round!==1||changes!==n)throw Error('Нет начальной позиции')}
  else if(kind===20||kind===21){if(actor!==-1||src!==-1||dst!==-1)throw Error('Неверная системная позиция')}
  else if(actor<0||actor>=slots||actor===neutral||kind<0||kind>18)throw Error('Неверный ход');
  const scores=new Int32Array(N);for(let i=0;i<N;i++){const v=get();if(v<0||v>4000000||((i===neutral||i>=slots)&&v))throw Error('Неверная оценка');scores[i]=v}
  const offset=at;let prev=-1;for(let i=0;i<changes;i++){const k=get(),v=get(),f=v&31,u=(v>>8)&7;if(k<=prev||k>=n||v<0||v>>11||f>=N||(f>=slots&&f!==neutral)||u>4)throw Error('Неверное изменение карты');prev=k}
  const delta=frames.length&&actor>=0&&kind!==0?share(scores,actor)-share(frames.at(-1).scores,actor):null;
  frames.push({actor,kind,src,dst,round,changes,offset,scores,share:share(scores,0),delta});lastRound=round;
 }
 if(frames.length<2||frames.at(-1).kind!==21)throw Error('Запись не завершена');
 function apply(state,frame){let pos=frame.offset;for(let k=0;k<frame.changes;k++,pos+=8)state[d.getInt32(pos)]=d.getInt32(pos+4)}
 // Bounded seek cache: at most 8 MiB beyond the input and current position.
 const stride=Math.max(128,Math.ceil(frames.length/Math.max(1,Math.floor(8*1024*1024/(4*n))))),anchors=[];let state=new Int32Array(n);
 for(let i=0;i<frames.length;i++){apply(state,frames[i]);if(i%stride===0)anchors.push({i,state:state.slice()})}
 function position(i){i=Math.max(0,Math.min(frames.length-1,Math.trunc(i)));const a=anchors[Math.floor(i/stride)];const s=a.state.slice();for(let j=a.i+1;j<=i;j++)apply(s,frames[j]);return s}
 return {n,slots,x,y,minX,minY,maxX,maxY,frames,position,apply};
}
function classification(f,threshold=50){return f.delta===null?null:f.delta>=threshold?'strong':f.delta<=-threshold?'weak':'normal'}
if(typeof module!=='undefined'&&module.exports)module.exports={parse,share,classification};
if(typeof document==='undefined')return;
const $=id=>document.getElementById(id),put=(id,value)=>{$(id).textContent=value},pct=v=>(v/100).toLocaleString('ru-RU',{maximumFractionDigits:1})+'%',diff=v=>(v>0?'+':'')+(v/100).toLocaleString('ru-RU',{maximumFractionDigits:2})+' п.п.';
const country=f=>f===0?'Ты':'Государство '+(f>neutral?f:f+1);
const mapName=size=>({1:'Small',2:'Medium',4:'Big',9:'Huge',16:'Grand',36:'Vast',64:'World'})[size]||size;
const outcome=d=>({won:'Победа',lost:'Поражение',abandoned:'Прервана'})[d.outcome]||'—';
let archiveOffset=0,archiveTotal=0,listRequest=0,loadRequest=0,controller=null,review=null,selected=null,step=0,state=null,timer=null,zoom=1,pan={x:0,y:0},drag=null;
async function request(url,signal){const r=await fetch(url,{cache:'no-store',signal});if(r.status===401){location.replace('/');throw Error('Требуется вход')}if(!r.ok)throw Error('HTTP '+r.status);return r}
function stop(){if(timer){clearInterval(timer);timer=null}put('reviewPlay','Воспроизвести')}
function bar(id,value){const el=$(id);el.firstElementChild.style.width=Math.max(0,Math.min(100,value/100))+'%';el.setAttribute('aria-valuenow',String(Math.round(value/100)))}
function drawBar(value){bar('reviewBar',value);put('reviewShare',pct(value));put('reviewOpponentShare',pct(10000-value))}
function label(f){return f.kind===-1?'Начало партии':f.kind===20?'Автоматические изменения':f.kind===21?'Финальная позиция':names[f.kind]||'Действие'}
async function list(offset=archiveOffset){
 const ticket=++listRequest;put('reviewListStatus','Загрузка архива…');
 try{const r=await request('/api/reviews?offset='+offset);const d=await r.json();if(ticket!==listRequest)return;archiveOffset=d.offset;archiveTotal=d.total;const body=$('reviewRows');body.replaceChildren();
  for(const entry of d.items){const tr=document.createElement('tr');if(selected?.id===entry.id)tr.classList.add('review-selected');
   for(const v of [new Date(entry.timestamp_ms).toLocaleString('ru-RU'),entry.source==='android'?'Android':'Браузер',outcome(entry),mapName(entry.size),entry.bots,entry.actions,entry.visual?'Карта и действия':'Только статистика']){const td=document.createElement('td');td.textContent=v;tr.append(td)}
   const td=document.createElement('td'),button=document.createElement('button');button.textContent=entry.visual?'Открыть':'Сведения';button.onclick=()=>open(entry);td.append(button);tr.append(td);body.append(tr);
  }
  put('reviewListStatus',archiveTotal?`${archiveOffset+1}–${Math.min(archiveOffset+40,archiveTotal)} из ${archiveTotal} партий`:'Пока нет завершённых записей');$('reviewPrevPage').disabled=archiveOffset===0;$('reviewNextPage').disabled=archiveOffset+40>=archiveTotal;
 }catch(e){if(ticket===listRequest)put('reviewListStatus','Не удалось получить архив: '+e.message)}
}
async function open(entry){
 const ticket=++loadRequest;controller?.abort();controller=new AbortController();stop();selected=entry;review=null;state=null;$('reviewViewer').hidden=false;$('reviewContent').hidden=true;
 put('reviewTitle',`${outcome(entry)} · ${mapName(entry.size)} · соперников: ${entry.bots}`);
 put('reviewMetadata',new Date(entry.timestamp_ms).toLocaleString('ru-RU')+' · '+(entry.source==='android'?'Android':'Браузер')+' · '+entry.actions+' действий игрока · '+(entry.family_rows+entry.spatial_rows)+' обучающих строк');
 if(!entry.visual){put('reviewMessage','Полная карта не была записана этой версией игры. Доступны только исходные сведения; ходов и оценок не восстанавливаем из обучающих признаков.');return}
 put('reviewMessage','Загрузка записанных позиций…');
 try{const r=await request('/api/reviews/'+entry.id,controller.signal);const length=Number(r.headers.get('Content-Length'));if(!Number.isFinite(length)||length<12||length>MAX)throw Error('Неверный размер файла');const decoded=parse(await r.arrayBuffer());if(ticket!==loadRequest)return;review=decoded;zoom=1;pan={x:0,y:0};step=0;state=review.position(0);$('reviewContent').hidden=false;$('reviewSeek').max=String(review.frames.length-1);put('reviewMessage','');show(0);$('reviewViewer').scrollIntoView({block:'nearest'});
 }catch(e){if(ticket===loadRequest&&e.name!=='AbortError')put('reviewMessage','Не удалось открыть сохранённую карту: '+e.message)}
}
function canvas(id){const el=$(id),r=el.getBoundingClientRect(),ratio=Math.min(devicePixelRatio||1,2),w=Math.max(1,r.width),h=Math.max(1,r.height);const W=Math.round(w*ratio),H=Math.round(h*ratio);if(el.width!==W||el.height!==H){el.width=W;el.height=H}const c=el.getContext('2d');c.setTransform(ratio,0,0,ratio,0,0);return {c,w,h}}
function hex(c,x,y,r){c.beginPath();for(let i=0;i<6;i++){let a=Math.PI*i/3;const X=x+Math.cos(a)*r,Y=y+Math.sin(a)*r;if(i)c.lineTo(X,Y);else c.moveTo(X,Y)}c.closePath()}
function drawMap(){if(!review||!state||$('reviewContent').hidden)return;const {c,w,h}=canvas('reviewMap');c.fillStyle='#101c25';c.fillRect(0,0,w,h);const r=review,base=Math.min((w-24)/(r.maxX-r.minX+2),(h-24)/(r.maxY-r.minY+2)),scale=base*zoom,cx=(r.minX+r.maxX)/2,cy=(r.minY+r.maxY)/2;
 const px=i=>w/2+(r.x[i]-cx)*scale+pan.x,py=i=>h/2+(r.y[i]-cy)*scale+pan.y;
 c.lineWidth=.6;c.strokeStyle='#14222a';for(let i=0;i<r.n;i++){const x=px(i),y=py(i);if(x< -scale||x>w+scale||y< -scale||y>h+scale)continue;const v=state[i],f=v&31,o=(v>>5)&7,u=(v>>8)&7;c.fillStyle=colors[f];hex(c,x,y,Math.max(.7,scale-.24));c.fill();if(scale>3)c.stroke();if(scale>6&&(o||u)){c.fillStyle='#14232b';c.font=`bold ${Math.max(8,scale*.95)}px system-ui`;c.textAlign='center';c.textBaseline='middle';c.fillText(u?String(u):['','♠','♣','⌂','▣','†','●','◆'][o],x,y+.4)}}
 const f=r.frames[step];for(const [i,fill] of [[f.src,'#f3d16f'],[f.dst,'#fff']])if(i>=0){c.strokeStyle=fill;c.lineWidth=Math.max(1.7,Math.min(4,scale*.2));hex(c,px(i),py(i),Math.max(2,scale*.95));c.stroke()}
}
function drawChart(){if(!review)return;const {c,w,h}=canvas('reviewChart'),frames=review.frames;const left=12,top=9,gh=h-18,gw=w-24;c.clearRect(0,0,w,h);c.fillStyle='#16242e';c.fillRect(left,top,gw,gh);c.strokeStyle='#52707a';c.setLineDash([4,4]);c.beginPath();c.moveTo(left,top+gh/2);c.lineTo(w-left,top+gh/2);c.stroke();c.setLineDash([]);c.strokeStyle='#8fe2ac';c.lineWidth=1.5;c.beginPath();let last=-1;const stride=Math.max(1,Math.floor(frames.length/(gw*2)));for(let i=0;i<frames.length;i+=stride){const x=left+gw*i/(frames.length-1),y=top+gh*(1-frames[i].share/10000);last<0?c.moveTo(x,y):c.lineTo(x,y);last=i}if(last!==frames.length-1)c.lineTo(w-left,top+gh*(1-frames.at(-1).share/10000));c.stroke();const X=left+gw*step/(frames.length-1);c.strokeStyle='#f8e4a4';c.beginPath();c.moveTo(X,top);c.lineTo(X,top+gh);c.stroke();}
function drawNations(frame){const land=new Int32Array(N);for(const v of state)land[v&31]++;const items=Array.from({length:review.slots},(_,i)=>i).filter(i=>i!==neutral).sort((a,b)=>frame.scores[b]-frame.scores[a]);const list=$('reviewNations');list.replaceChildren();for(const i of items){const row=document.createElement('div'),dot=document.createElement('span'),labelEl=document.createElement('span'),value=document.createElement('b');row.className='review-nation';dot.style.background=colors[i];dot.className='review-dot';labelEl.textContent=country(i)+' · '+land[i]+' кл.';value.textContent=frame.scores[i].toLocaleString('ru-RU');row.append(dot,labelEl,value);list.append(row)}}
function show(i){if(!review)return;const target=Math.max(0,Math.min(review.frames.length-1,Math.trunc(i)));if(target===step+1&&state)review.apply(state,review.frames[target]);else if(target!==step||!state)state=review.position(target);step=target;const f=review.frames[step];$('reviewSeek').value=String(step);put('reviewPosition',`Раунд ${f.round} · ${step+1} / ${review.frames.length}`);put('reviewMove',(f.actor>=0?country(f.actor)+' · ':'')+label(f));drawBar(f.share);
 const mark=classification(f,Number($('reviewSensitivity').value));$('reviewMoveBadge').className='review-mark '+(mark||'');put('reviewMoveBadge',mark==='strong'?'Сильный ход · '+diff(f.delta):mark==='weak'?'Потеря преимущества · '+diff(f.delta):mark==='normal'?'Изменение · '+diff(f.delta):'');
 $('reviewBack').disabled=step===0;$('reviewForward').disabled=step===review.frames.length-1;$('reviewFirst').disabled=step===0;$('reviewLast').disabled=step===review.frames.length-1;drawMap();drawChart();drawNations(f);if(step===review.frames.length-1)stop();
}
function nextMarked(mark){if(!review)return;const i=review.frames.findIndex((f,j)=>j>step&&f.actor===0&&classification(f,Number($('reviewSensitivity').value))===mark);if(i<0){put('reviewMoveNotice','Больше таких ходов нет.');return}put('reviewMoveNotice','');stop();show(i)}
root.reviewOpenTab=()=>{list();if(review){requestAnimationFrame(()=>{drawMap();drawChart()})}};
root.reviewCloseTab=()=>stop();
root.reviewLive=g=>{const el=$('liveReview');const value=g?.review_share;el.hidden=!Number.isFinite(value);if(el.hidden)return;bar('liveReviewBar',value);put('liveReviewValue',pct(value)+' / '+pct(10000-value));const d=g.review_delta,a=g.review_actor;put('liveReviewMove',a>=0&&Number.isFinite(d)?country(a)+' · '+(d>=50?'сильный ход':d<=-50?'потеря преимущества':'изменение позиции')+' '+diff(d):'');};
$('reviewRefresh').onclick=()=>list();$('reviewPrevPage').onclick=()=>list(Math.max(0,archiveOffset-40));$('reviewNextPage').onclick=()=>list(archiveOffset+40);
$('reviewSeek').oninput=e=>{stop();show(Number(e.target.value))};$('reviewFirst').onclick=()=>{stop();show(0)};$('reviewLast').onclick=()=>{stop();show(review.frames.length-1)};$('reviewBack').onclick=()=>{stop();show(step-1)};$('reviewForward').onclick=()=>{stop();show(step+1)};$('reviewStrong').onclick=()=>nextMarked('strong');$('reviewWeak').onclick=()=>nextMarked('weak');
$('reviewPlay').onclick=()=>{if(!review)return;if(timer){stop();return}if(step===review.frames.length-1)show(0);put('reviewPlay','Пауза');timer=setInterval(()=>show(step+1),Number($('reviewSpeed').value))};$('reviewSensitivity').onchange=()=>{if(review)show(step)};$('reviewSpeed').onchange=()=>{if(timer){stop();$('reviewPlay').click()}};
$('reviewChart').onclick=e=>{if(!review)return;const b=e.currentTarget.getBoundingClientRect();stop();show(Math.round(Math.max(0,Math.min(1,(e.clientX-b.left-12)/Math.max(1,b.width-24)))*(review.frames.length-1)))};
function zoomBy(f){zoom=Math.max(1,Math.min(12,zoom*f));if(zoom===1)pan={x:0,y:0};drawMap()}
$('reviewZoomIn').onclick=()=>zoomBy(1.35);$('reviewZoomOut').onclick=()=>zoomBy(1/1.35);$('reviewResetZoom').onclick=()=>{zoom=1;pan={x:0,y:0};drawMap()};$('reviewMap').addEventListener('wheel',e=>{e.preventDefault();zoomBy(e.deltaY<0?1.2:1/1.2)},{passive:false});
$('reviewMap').onpointerdown=e=>{drag={x:e.clientX,y:e.clientY};e.currentTarget.setPointerCapture(e.pointerId)};$('reviewMap').onpointermove=e=>{if(drag&&zoom>1){pan.x+=e.clientX-drag.x;pan.y+=e.clientY-drag.y;drag={x:e.clientX,y:e.clientY};drawMap()}};$('reviewMap').onpointerup=$('reviewMap').onpointercancel=()=>{drag=null};
window.addEventListener('resize',()=>{if(!$('tab-reviews').hidden&&review){drawMap();drawChart()}});
document.addEventListener('keydown',e=>{if($('tab-reviews').hidden||!review||/INPUT|SELECT|BUTTON|TEXTAREA/.test(e.target.tagName))return;if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();stop();show(step+(e.key==='ArrowRight'?1:-1))}});
})(typeof window!=='undefined'?window:globalThis);
