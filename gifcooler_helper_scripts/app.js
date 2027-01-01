const BASE=location.pathname.replace(/\/+$/,'');
let curBox=()=>null, curTrim=()=>({}), smaller='quality', dirty=false, bgmode='none', bgcolor='#000000', items=[], current=null, S=360, mode='crop', pos=50, secs=60, t0=performance.now(), raf=null, D=null;
const $=id=>document.getElementById(id);
const GONE='GIFcooler is no longer running in the background. Close this window and open it again.';
class AppError extends Error{} // its message is already in plain words
async function api(path,opts){let r;try{r=await fetch(BASE+path,opts);}catch(e){throw new AppError(GONE);}
  if(!r.ok){let t='';try{t=(await r.json()).error}catch(e){}throw new AppError(t||'GIFcooler had a problem. Close this window and open it again.');}return r.json();}
const plain=e=>e instanceof AppError?e.message:'Something went wrong in this window. Close it and open GIFcooler again.';
function notice(text,button,action,kind){const d=document.createElement('div');d.className='notice'+(kind?' '+kind:'');
  const s=document.createElement('span');s.textContent=text;d.append(s);
  if(button){const b=document.createElement('button');b.textContent=button;b.onclick=()=>{d.remove();action&&action();};d.append(b);}
  return d;}
function showError(text){$('errors').replaceChildren(notice(text,'Close',null,'error'));}
window.addEventListener('unhandledrejection',e=>showError(plain(e.reason)));
window.addEventListener('error',e=>{if(e.error)showError(plain(e.error));});
function post(path,body){return api(path,{method:'POST',body:JSON.stringify(body||{})});}
const pinger=setInterval(()=>fetch(BASE+'/api/ping',{method:'POST'}).catch(()=>{}),5000);
async function load(select){
  const data=await api('/api/library'); items=data.items;
  const list=$('list'), y=$('main').scrollTop; thumbs.disconnect(); list.innerHTML='';
  $('library').hidden=!items.length; $('count').textContent=items.length?'('+items.length+')':'';
  items.forEach(it=>{
    const d=document.createElement('div'); d.className='item'+(it.id===current?' sel':''); d.title=it.id;
    d.onclick=async()=>{await openItem(it.id); $('main').scrollTo({top:0,behavior:'smooth'});};
    if(it.url&&it.kind==='video'){const e=document.createElement('video'); e.muted=true;e.loop=true;e.preload='metadata';
      e.dataset.src=BASE+it.url+'#t=0.1'; d.onmouseenter=()=>e.play().catch(()=>{});d.onmouseleave=()=>{e.pause();};
      d.appendChild(e); thumbs.observe(e);}
    else if(it.url){const e=document.createElement('img'); e.loading='lazy'; e.alt=it.id; e.src=BASE+it.url; d.appendChild(e);}
    else{d.innerHTML='<div class="ph">no preview yet</div>';}
    const b=document.createElement('div');
    if(it.playing){b.className='badge play';b.textContent='on screen';}
    else if(!it.saved){b.className='badge warn';b.textContent='not playing yet';}
    else if(!it.hasOriginal){b.className='badge';b.textContent='no original';}
    if(b.textContent)d.appendChild(b);
    const x=document.createElement('button'); x.className='xbtn'; x.textContent='\u00d7'; x.title='Delete';
    x.onclick=async ev=>{ev.stopPropagation(); if(!confirm('Delete "'+it.id+'"? This removes the saved video and its original.'))return;
      if(!await remove(it.id))return; if(current===it.id){current=null;D=null;stop();}
      await load(); if(!current){ if(items.length)openItem(items[0].id); else showEmpty(); }};
    d.appendChild(x); list.appendChild(d);});
  $('main').scrollTop=y;
  if(!items.length && !current) showEmpty();
  if(select)openItem(select);
}
// videos are only loaded while their tile is near the view, so a big library stays quick
const thumbs=new IntersectionObserver(entries=>entries.forEach(en=>{const v=en.target;
  if(en.isIntersecting){if(!v.getAttribute('src'))v.src=v.dataset.src;}
  else if(v.getAttribute('src')){v.removeAttribute('src');v.load();}}),{root:$('main'),rootMargin:'400px'});
// the biggest preview that fits both pictures side by side
function previewSize(){
  const room=$('content').clientWidth, shape=D.w/D.h||1;
  const sideBySide=(room-18-8)/(shape+1); // too small for that: one above the other
  return Math.round(Math.min(360,sideBySide>=160?sideBySide:Math.max(160,room-4)));
}
let resizeTimer=null;
window.addEventListener('resize',()=>{clearTimeout(resizeTimer);resizeTimer=setTimeout(()=>{if(D&&current&&!dirty&&$('stage'))render();},200);});
async function remove(id){
  try{const r=await post('/api/delete',{id});if(r.kept)showError(r.kept);return true;}catch(e){showError('Could not delete '+id+': '+plain(e));return false;}
}
function clearEditor(){stop();curTrim=()=>({});$('controls').innerHTML='';}
function showEmpty(){clearEditor();dirty=false;$('content').innerHTML='<div id="empty"><div>Drag a GIF onto this window<br><span style="font-size:14px">or</span><br><button class="add" id="addfirst">+ Add GIF</button></div></div>';
  $('addfirst').onclick=()=>$('file').click();}
function stop(){if(raf){cancelAnimationFrame(raf);raf=null;}}
async function openItem(id){
  current=id; stop();
  let data;
  try{data=await api('/api/item?id='+encodeURIComponent(id));}catch(e){if(current===id){clearEditor();$('content').textContent=plain(e);}return;}
  if(current!==id)return; // another one was clicked while this was loading
  D=data;
  document.querySelectorAll('.item').forEach((el,i)=>el.classList.toggle('sel',items[i]&&items[i].id===id));
  render();
}
function media(src,kind){const e=document.createElement(kind==='video'?'video':'img');
  if(kind==='video'){e.muted=true;e.loop=true;e.autoplay=true;e.playsInline=true;e.src=src;e.play&&e.play().catch(()=>{});}else e.src=src;return e;}
function fmt(x){return x>=60?(Math.floor(x/60)+' min '+(x%60?x%60+' s':'')).trim():x+' s';}
function render(){
  const y=$('main').scrollTop, c=$('content'); clearEditor(); c.innerHTML='';
  S=previewSize();
  const h=document.createElement('h2'); h.textContent=D.id; c.appendChild(h);
  const m=document.createElement('div'); m.className='meta'; c.appendChild(m);
  if(!D.hasOriginal){
    dirty=false;
    m.textContent=(D.problem||'This one has no saved original, so it cannot be re-cropped.')+(D.saved?' You can still show it on the screen or delete it.':D.previewFailed?'':' You can still delete it.');
    const row=document.createElement('div'); row.className='row'; c.appendChild(row);
    const p=document.createElement('div'); p.className='panel'; row.appendChild(p);
    const st=document.createElement('div'); st.className='stage'; st.style.width=st.style.height=S+'px'; p.appendChild(st);
    if(D.outputUrl) st.appendChild(Object.assign(media(BASE+D.outputUrl,D.outputKind),{})), st.firstChild.style.width=st.firstChild.style.height=S+'px';
    if(D.previewFailed && !D.saved){const b=document.createElement('button'); b.className='b main'; b.textContent='Show it anyway (middle of the picture)';
      b.onclick=async()=>{b.disabled=true; b.textContent='Cleaning... one moment';
        try{await post('/api/save',{id:D.id,mode:'crop',position:50,seconds:60}); await load(D.id);}catch(e){showError('Could not convert '+D.id+': '+plain(e)); b.disabled=false; b.textContent='Show it anyway (middle of the picture)';}};
      $('controls').appendChild(b);}
    actions($('controls'),false); $('main').scrollTop=y; return;
  }
  const short=Math.min(D.w,D.h), long=Math.max(D.w,D.h), wide=D.w>=D.h;
  mode=D.mode; pos=D.position; secs=D.seconds; t0=performance.now();
  if(D.still && mode==='pan') mode='crop';
  m.textContent=D.w+'x'+D.h+(D.w===D.h?' - already square':' - the screen is square: Crop fills it, Fit keeps all of it');
  const row=document.createElement('div'); row.className='row'; c.appendChild(row);
  const f=Math.min(S/D.h,($('content').clientWidth-4)/D.w), wholeHeight=D.h*f;
  row.insertAdjacentHTML('beforeend',
   '<div class="panel"><div class="stage" id="whole"><div class="box" id="box"></div></div><div class="cap" id="wholecap">The whole picture. The yellow square is what the screen shows.</div></div>'+
   '<div class="panel"><div class="stage" id="stage"></div><div class="cap">What the screen shows</div></div>');
  $('controls').innerHTML=
   '<label class="opt" id="optCrop"><input type="radio" name="mode" value="crop"> <b>Crop</b> (still)<div class="hint">Drag the yellow square on the left picture to choose what shows. Use zoom to get closer.</div><input type="range" id="zoom" min="100" max="400" step="5"><div>Zoom: <span class="val" id="zoomv"></span></div></label>'+
   '<label class="opt" id="optFit"><input type="radio" name="mode" value="fit"> <b>Fit</b> (show all of it)<div class="hint">Nothing is cut off. Pick a background for the empty sides.</div></label><label class="opt" id="optPan"><input type="radio" name="mode" value="pan"> <b>Super slow pan</b><div class="hint">Drifts across slowly, then eases back.</div><input type="range" id="secs" min="20" max="300" step="5"><div>One trip every <span class="val" id="secsv"></span></div></label>'+
   '<div class="opt" id="optTrim" style="display:none"><b>Trim</b><div class="hint" id="trimhint"></div><input type="range" id="tstart" min="0" step="0.5"><div>Starts at <span class="val" id="tstartv"></span></div><input type="range" id="tlen" min="1" step="0.5"><div>Length <span class="val" id="tlenv"></span></div><div class="hint">If the file comes out too big:</div><div class="bgopts"><label><input type="radio" name="smaller" value="quality"> Keep the length, lower the quality</label><label><input type="radio" name="smaller" value="length"> Keep it sharp, make it shorter</label></div></div><div class="warn" id="warn" style="display:none"><b id="warntitle">Background</b> <span id="warntext">Fills see-through parts, and the empty sides when you use Fit:</span><div class="bgopts"><label><input type="radio" name="bg" value="none"> None (see-through GIFs may flash)</label><label><input type="radio" name="bg" value="solid"> Color <input type="color" id="bgcolor" value="#000000"></label><label><input type="radio" name="bg" value="rainbow"> Rainbow flow</label></div></div><div id="acts"></div><div id="msg"></div>';
  const stage=$('stage'), whole=$('whole'), box=$('box');
  stage.style.width=stage.style.height=S+'px';
  const m1=media(BASE+D.src,D.kind); stage.appendChild(m1);
  whole.style.width=(D.w*f)+'px'; whole.style.height=wholeHeight+'px';
  document.querySelectorAll('.cap').forEach(el=>el.style.maxWidth=Math.max(180,S)+'px');
  const m2=media(BASE+D.src,D.kind); whole.insertBefore(m2,box); m2.style.width=(D.w*f)+'px'; m2.style.height=wholeHeight+'px';
  const s=S/short; m1.style.width=(D.w*s)+'px'; m1.style.height=(D.h*s)+'px';
  box.style.width=box.style.height=(short*f)+'px';
  if(D.still) $('optPan').style.display='none';
  let zoom=1, bx=0, by=0;
  if(D.box){zoom=1/Math.max(.05,D.box.ns); bx=D.box.nx*D.w*f; by=D.box.ny*D.h*f;}
  else{ if(wide) bx=(D.w-short)*f*pos/100; else by=(D.h-short)*f*pos/100; }
  function clampBox(){const side=short/zoom*f; bx=Math.max(0,Math.min(bx,D.w*f-side)); by=Math.max(0,Math.min(by,D.h*f-side));}
  function setZoom(z){const side0=short/zoom*f, cxp=bx+side0/2, cyp=by+side0/2; zoom=z; const side=short/zoom*f; bx=cxp-side/2; by=cyp-side/2; clampBox();}
  curBox=()=>{clampBox(); return {nx:bx/f/D.w, ny:by/f/D.h, ns:1/zoom};};
  $('zoom').value=Math.round(zoom*100); $('secs').value=secs;
  let drag=null;
  box.onpointerdown=e=>{drag={x:e.clientX,y:e.clientY,bx,by};box.setPointerCapture(e.pointerId);mode='crop';document.querySelector('input[name=mode][value=crop]').checked=true;ui();e.preventDefault();};
  box.onpointermove=e=>{if(!drag)return;bx=drag.bx+(e.clientX-drag.x);by=drag.by+(e.clientY-drag.y);clampBox();dirty=true;};
  box.onpointerup=()=>{drag=null;};
  $('zoom').oninput=e=>{setZoom(+e.target.value/100);mode='crop';document.querySelector('input[name=mode][value=crop]').checked=true;dirty=true;ui();};
  document.querySelectorAll('input[name=mode]').forEach(r=>{r.checked=(r.value===mode);r.onchange=()=>{mode=r.value;dirty=true;t0=performance.now();ui();}});
  $('secs').oninput=e=>{secs=+e.target.value;dirty=true;t0=performance.now();ui();};
  function ui(){
    $('optCrop').classList.toggle('on',mode==='crop'); $('optPan').classList.toggle('on',mode==='pan'); $('optFit').classList.toggle('on',mode==='fit');
    box.style.display=mode==='fit'?'none':'';
    $('wholecap').textContent=mode==='fit'?'The whole picture. All of it shows on the screen.':'The whole picture. The yellow square is what the screen shows.';
    $('secsv').textContent=fmt(secs);
    $('zoomv').textContent=(Math.round(zoom*100)/100)+'x';
    $('zoom').disabled=(mode!=='crop'); $('secs').disabled=(mode!=='pan');
  }
  ui();
  const total=Math.min(D.duration||0,D.trimLimit), trimmable=D.kind==='video' && total>1.5;
  let from=Math.min(D.start||0,Math.max(0,total-1)), keep=Math.min(D.length||D.maxSeconds,D.maxSeconds);
  smaller=D.smaller||'quality';
  document.querySelectorAll('input[name=smaller]').forEach(r=>{r.checked=(r.value===smaller);r.onchange=()=>{smaller=r.value;dirty=true;};});
  if(trimmable){
    $('optTrim').style.display='block';
    $('trimhint').textContent='This one is '+fmt(Math.round(D.duration*10)/10)+' long. Keep any part of it, up to '+D.maxSeconds+' s (not with Pan). The limit is '+D.maxMb+' MB.';
    const paint=()=>{keep=Math.max(1,Math.min(keep,D.maxSeconds,total-from));
      $('tstart').max=Math.floor((total-1)*2)/2; $('tlen').max=Math.min(D.maxSeconds,Math.ceil(total*2)/2); $('tstart').value=from; $('tlen').value=keep;
      $('tstartv').textContent=fmt(Math.round(from*10)/10); $('tlenv').textContent=fmt(Math.round(keep*10)/10);};
    $('tstart').oninput=e=>{from=+e.target.value;dirty=true;paint();[m1,m2].forEach(v=>v.currentTime=from);};
    $('tlen').oninput=e=>{keep=+e.target.value;dirty=true;paint();};
    paint(); curTrim=()=>({start:from,length:keep,smaller});
  }
  bgmode=D.bgmode||(D.transparent?'solid':'none'); dirty=false; bgcolor=D.bgcolor||'#000000';
  $('warn').style.display='block';
  if(D.transparent){$('warntitle').textContent='See-through GIF.';$('warntext').textContent='The empty parts can flash black and white on the screen. Pick a background:';}
  $('bgcolor').value=bgcolor;
  document.querySelectorAll('input[name=bg]').forEach(r=>{r.checked=(r.value===bgmode);r.onchange=()=>{bgmode=r.value;dirty=true;paintbg();};});
  $('bgcolor').oninput=e=>{bgcolor=e.target.value;bgmode='solid';dirty=true;document.querySelector('input[name=bg][value=solid]').checked=true;paintbg();};
  function paintbg(){[stage,whole].forEach(el=>{el.classList.toggle('rainbow',bgmode==='rainbow');el.style.background=bgmode==='solid'?bgcolor:(bgmode==='rainbow'?'':'#000');});}
  paintbg();
  function frame(now){
    $('tstart').disabled=$('tlen').disabled=(mode==='pan');
    if(trimmable && mode!=='pan') [m1,m2].forEach(v=>{if(v.readyState&&!v.seeking&&(v.currentTime<from-0.3||v.currentTime>from+keep))v.currentTime=from;});
    if(mode==='pan'){
      const p=(1-Math.cos(2*Math.PI*((now-t0)/1000)/secs))/2*100;
      const sp=S/short; m1.style.width=(D.w*sp)+'px'; m1.style.height=(D.h*sp)+'px';
      const off=(long*sp-S)*p/100; m1.style.transform=wide?`translate(${-off}px,0)`:`translate(0,${-off}px)`;
      const bo=(long-short)*f*p/100; box.style.width=box.style.height=(short*f)+'px'; box.style.left=(wide?bo:0)+'px'; box.style.top=(wide?0:bo)+'px';
    } else if(mode==='fit'){
      const k=S/long; m1.style.width=(D.w*k)+'px'; m1.style.height=(D.h*k)+'px';
      m1.style.transform=`translate(${(S-D.w*k)/2}px,${(S-D.h*k)/2}px)`;
    } else {
      clampBox(); const sidePx=short/zoom, k=S/sidePx;
      m1.style.width=(D.w*k)+'px'; m1.style.height=(D.h*k)+'px';
      m1.style.transform=`translate(${-(bx/f)*k}px,${-(by/f)*k}px)`;
      box.style.width=box.style.height=(sidePx*f)+'px'; box.style.left=bx+'px'; box.style.top=by+'px';
    }
    raf=requestAnimationFrame(frame);}
  raf=requestAnimationFrame(frame);
  actions($('acts'),true);
  $('main').scrollTop=y;
}
// says so when something had to give to get under the size limit
const fitNote=notes=>(notes||[]).filter(n=>/to fit under|fits under|compressed harder/.test(n)).map(n=>' '+n[0].toUpperCase()+n.slice(1)+'.').join('');
function actions(host,canEdit){
  const wrap=document.createElement('div'); host.appendChild(wrap);
  if(canEdit){const s=document.createElement('button'); s.className='b main'; s.textContent=D.saved?'Save changes and show on screen':'Save and show on screen';
    s.onclick=async()=>{const msg=$('msg')||wrap; msg.textContent='Cleaning... one moment'; s.disabled=true;
      try{const r=await post('/api/save',{id:D.id,mode,position:pos,seconds:secs,bgmode:bgmode,bgcolor,box:curBox(),...curTrim()}); $('errors').replaceChildren(); msg.textContent=(r.shown?'Saved. It is on the screen now.':'Saved, but the screen cannot show it yet. See the status at the top.')+fitNote(r.notes); dirty=false; await load(); const id=current, data=id&&await api('/api/item?id='+encodeURIComponent(id)); if(data&&current===id)D=data;}
      catch(e){msg.textContent='Problem: '+plain(e);} s.disabled=false;};
    wrap.appendChild(s);}
  if(D.saved){const sh=document.createElement('button'); sh.className='b'; sh.textContent='Show on screen';
    sh.onclick=async()=>{const el=$('msg'); try{const r=await post('/api/show',{id:D.id}); if(el)el.textContent=r.shown?'Showing it now.':'The screen cannot show it yet. See the status at the top.'; load();}catch(e){if(el)el.textContent='Problem: '+plain(e);}}; wrap.appendChild(sh);}
  const del=document.createElement('button'); del.className='b red'; del.textContent='Delete';
  del.onclick=async()=>{if(!confirm('Delete "'+D.id+'"? This removes the saved video and its original.'))return; if(!await remove(D.id))return; current=null; D=null; stop(); await load(); if(!items.length)showEmpty(); else openItem(items[0].id);};
  wrap.appendChild(del);
}
// an iPhone Live Photo is a still plus a short MOV with the same name: only the moving one is wanted
const baseName=f=>f.name.replace(/\.[^.]*$/,'').toLowerCase();
function pairLivePhotos(files){
  const stills=new Map(), moving=new Set(files.filter(f=>/\.mov$/i.test(f.name)).map(baseName));
  const wanted=files.filter(f=>{if(!/\.(heic|heif|jpe?g)$/i.test(f.name)||!moving.has(baseName(f)))return true; stills.set(baseName(f),f); return false;});
  return {wanted,stills};
}
async function upload(picked){
  const {wanted,stills}=pairLivePhotos(picked), queue=[...wanted], problems=[];
  let last=null, paired=stills.size;
  $('errors').replaceChildren();
  for(const f of queue){
    const moving=/\.mov$/i.test(f.name), still=moving&&stills.get(baseName(f));
    try{
      if(f.size>500*1024*1024)throw new AppError('the file is over 500 MB. Trim it first with any video or GIF editor');
      clearEditor(); $('content').innerHTML='<div id="empty"><div></div></div>'; const still_picture=/\.(png|jpe?g|bmp|heic|heif)$/i.test(f.name), cleaning='Cleaning '+(still_picture?'picture':'GIF')+': '+f.name+' ...';
      $('empty').firstChild.textContent=cleaning; $('savemsg').style.color='var(--good)'; $('savemsg').textContent=cleaning;
      const r=await api('/api/add?name='+encodeURIComponent(f.name),{method:'POST',body:f}); last=r.id;
    }catch(e){
      if(still){queue.push(still); stills.delete(baseName(f)); paired--; problems.push('The video part of '+f.name+' could not be used, so the still photo is being added instead: '+plain(e));}
      else problems.push('Could not add '+f.name+': '+plain(e));
    }
  }
  $('savemsg').textContent='';
  if(problems.length)showError(problems.join('\n'));
  if(paired){$('savemsg').style.color='var(--good)'; $('savemsg').textContent='Live Photo: used the moving MOV and skipped the matching still'+(paired>1?'s':'')+'.';}
  await load(last||current); // if nothing could be added, go back to what was open
}
$('add').onclick=()=>$('file').click();
$('file').onchange=e=>{if(e.target.files.length)upload([...e.target.files]);e.target.value='';};
let dragDepth=0;
window.addEventListener('dragenter',e=>{e.preventDefault();dragDepth++;$('drop').style.display='flex';});
window.addEventListener('dragover',e=>e.preventDefault());
window.addEventListener('dragleave',e=>{dragDepth=Math.max(0,dragDepth-1);if(!dragDepth)$('drop').style.display='none';});
window.addEventListener('drop',e=>{e.preventDefault();dragDepth=0;$('drop').style.display='none';
  const files=[...(e.dataTransfer.files||[])]; if(files.length)upload(files);});
function cycleText(){const o=$('cycle').selectedOptions[0];return $('cycle').value==='0'?'GIF stays on one (no cycling)':'GIF changes every '+o.textContent.replace(' (recommended)','');}
function noteSaved(){$('cyclenote').textContent='Saved: '+cycleText();}
function paintNote(){const v=+$('cycle').value;$('memnote').classList.toggle('amber',v>0&&v<15);}
function showInterval(minutes){ // a time typed into settings.json by hand gets its own entry
  const c=$('cycle'), v=String(minutes);
  if(![...c.options].some(o=>o.value===v)) c.add(new Option(v+' minutes',v));
  c.value=v; paintNote();}
api('/api/settings').then(r=>{showInterval(r.interval_minutes);$('screenoff').checked=!!r.screen_off_when_pc_off;noteSaved();});
$('screenoff').onchange=async()=>{const m=$('savemsg');m.style.color='var(--good)';try{await post('/api/settings',{interval_minutes:+$('cycle').value,screen_off_when_pc_off:$('screenoff').checked});m.textContent='Saved. '+($('screenoff').checked?'Screen turns off when the PC is off.':'Screen stays on when the PC is off.');}catch(e){m.style.color='var(--bad)';m.textContent='Problem: '+plain(e);}};
let cycleDirty=false;
$('cycle').onchange=async()=>{const m=$('savemsg');m.style.color='var(--good)';paintNote();
  try{await post('/api/settings',{interval_minutes:+$('cycle').value});cycleDirty=false;noteSaved();m.textContent='Saved. '+cycleText()+'.';}
  catch(e){m.style.color='var(--bad)';m.textContent='Problem saving timer: '+plain(e);}};
$('saveall').onclick=async()=>{const b=$('saveall'),m=$('savemsg');b.disabled=true;m.style.color='var(--good)';m.textContent='Saving...';
  try{await post('/api/settings',{interval_minutes:+$('cycle').value});
    if(D&&D.hasOriginal&&(dirty||!D.saved)){await post('/api/save',{id:D.id,mode,position:pos,seconds:secs,bgmode,bgcolor,box:curBox(),...curTrim()});dirty=false;await load();}
    cycleDirty=false;noteSaved();m.textContent='All saved. '+cycleText()+'. You can close the app now.';}
  catch(e){m.style.color='var(--bad)';m.textContent='Problem: '+plain(e);} b.disabled=false;};
window.addEventListener('beforeunload',e=>{if(cycleDirty||dirty){e.preventDefault();e.returnValue='';}});
function showStatus(screen){$('statusbar').className=screen.level;$('statustitle').textContent=screen.title;$('statusadvice').textContent=screen.advice;
  const m=$('msg'); if(m&&screen.level==='bad'&&/^(Showing it now|Saved\. It is on the screen)/.test(m.textContent))m.textContent='The screen cannot show it yet. See the status at the top.';}
let warningsShown='';
function showWarnings(list,hidden){
  const link=$('unhide'); link.hidden=!hidden; link.textContent='Show '+hidden+' hidden warning'+(hidden>1?'s':'');
  const now=JSON.stringify(list); if(now===warningsShown)return; warningsShown=now; // leave the buttons alone unless something changed
  $('warnings').replaceChildren(...list.map(w=>notice(w.text,w.keys.length?"Don't show again":'',
    async()=>{try{await post('/api/warnings/hide',{keys:w.keys});}catch(e){showError(plain(e));}warningsShown='';checkStatus();})));
}
let screensShown='';
async function showScreens(){
  const s=await api('/api/screens'), list=$('screenlist'), now=JSON.stringify(s);
  if(now===screensShown||document.activeElement===list)return; screensShown=now; // never redraw a list that is open
  list.replaceChildren(...s.screens.map(x=>new Option(x.label,x.id)));
  if(!s.screens.length)list.append(new Option('No screen found',''));
  list.value=s.chosen; list.disabled=!s.screens.length;
}
$('screenlist').onchange=async e=>{e.target.blur();
  try{await post('/api/screen',{id:e.target.value});}catch(err){showError(plain(err));}
  screensShown='';checkStatus();};
let onScreen, gallery;
async function checkStatus(){
  try{const s=await api('/api/status');showStatus(s.screen);showWarnings(s.warnings,s.hidden);
    await showScreens();
    // moves the "on screen" badge, and drops GIFs deleted from the folder
    if(onScreen!==undefined && (s.playing!==onScreen || s.gallery!==gallery)){
      await load();
      if(current && !items.some(x=>x.id===current)){current=null;D=null;dirty=false;stop(); if(items.length)openItem(items[0].id); else showEmpty();}}
    onScreen=s.playing; gallery=s.gallery;}
  catch(e){showStatus({level:'bad',title:'GIFcooler has stopped answering',advice:plain(e)});}}
$('unhide').onclick=async e=>{e.preventDefault();try{await post('/api/warnings/restore');}catch(err){showError(plain(err));}warningsShown='';checkStatus();};
const statusTimer=setInterval(checkStatus,4000);checkStatus();
$('uninstall').onclick=async()=>{
  if(!confirm('Would you like to uninstall GIFcooler?'))return;
  try{await post('/api/uninstall');}catch(e){showError('Could not uninstall: '+plain(e));return;}
  clearInterval(pinger);clearInterval(statusTimer);stop();dirty=false;cycleDirty=false;
  const bye=document.createElement('div');bye.id='goodbye';bye.textContent='Follow the uninstall window. You can close this one.';document.body.replaceChildren(bye);};
function showFolder(f){$('folder').textContent=f.path;}
api('/api/folder').then(showFolder);
$('folder').onclick=async e=>{e.preventDefault();try{await post('/api/folder/open');}catch(err){showError(plain(err));}};
$('opengallery').onclick=async()=>{try{await post('/api/gallery/open');}catch(err){showError(plain(err));}};
$('changefolder').onclick=async()=>{const b=$('changefolder'),m=$('savemsg');b.disabled=true;
  try{const picked=await post('/api/folder/pick');
    const path=picked.available?picked.path:prompt('Type the full path of the folder to keep your GIFs in:',$('folder').textContent);
    if(path){m.style.color='var(--good)';m.textContent='Moving your originals...';const r=await post('/api/folder',{path});showFolder(r);m.textContent=r.message;await load();if(current&&!dirty)await openItem(current);}}
  catch(e){m.textContent='';showError(plain(e));} b.disabled=false;checkStatus();};
load().then(()=>{if(items.length)openItem((items.find(i=>i.playing)||items[0]).id);});
// light or dark, remembered in a cookie because the app's address changes every time it opens. Dark unless chosen
function setTheme(light){document.documentElement.classList.toggle('light',light); $('theme').textContent=light?'Dark mode':'Light mode';}
setTheme(/(^|; )theme=light/.test(document.cookie));
$('theme').onclick=()=>{const light=!document.documentElement.classList.contains('light'); document.cookie='theme='+(light?'light':'dark')+';path=/;max-age=31536000;SameSite=Strict'; setTheme(light);};
