"use strict";
let guest=false, guestStep=0, sound=false, audioCtx, holdInstall;
const pref=(key,val)=>{try{if(val===undefined)return localStorage.getItem("cs."+key);localStorage.setItem("cs."+key,val);}catch{}};
function turnSound(){
  if(!sound || !window.AudioContext)return;
  try{
    audioCtx ||= new AudioContext();
    const c=audioCtx, b=c.createBuffer(1,c.sampleRate*.27,c.sampleRate),v=b.getChannelData(0);
    for(let i=0;i<v.length;i++)v[i]=(Math.random()-.5)*Math.sin(Math.PI*i/v.length)**2*.14;
    const s=c.createBufferSource(),f=c.createBiquadFilter();s.buffer=b;f.type="bandpass";f.frequency.setValueAtTime(1900,c.currentTime);f.frequency.exponentialRampToValueAtTime(480,c.currentTime+.25);s.connect(f).connect(c.destination);s.start();
  }catch{}
}
function theme35(){
 document.documentElement.classList.toggle("night",pref("theme")==="night");
 $("#theme35").textContent=pref("theme")==="night"?"☀ Светлая":"☾ Тёмная";
 $("#sound35").textContent=sound?"Звук включён":"Звук выключен";
}
function mount35(){
 sound=pref("sound")==="yes";theme35();
 $("#theme35").onclick=()=>{pref("theme",pref("theme")==="night"?"light":"night");theme35()};
 $("#sound35").onclick=()=>{sound=!sound;pref("sound",sound?"yes":"no");theme35();turnSound()};
 $("#faqSearch").oninput=e=>document.querySelectorAll("#faq details").forEach(d=>d.hidden=!d.textContent.toLowerCase().includes(e.target.value.trim().toLowerCase()));
 $("#albumSearch").oninput=fillIndex;
 $("#albumSort").onchange=fillIndex;
 $("#albumExpand").onclick=()=>{
  const el=$("#gallery"), full=el.classList.toggle("studyMode");
  $("#albumExpand").textContent=full?"Свернуть":"На весь экран";
  document.body.classList.toggle("freeze35",full);
 };
 document.addEventListener("keydown",e=>{if(e.key==="Escape" && !document.querySelector("dialog[open]") && $("#gallery").classList.contains("studyMode"))$("#albumExpand").click()});
 const h=$(".hero");h.onpointermove=e=>{const r=h.getBoundingClientRect();h.style.setProperty("--penAngle",(e.clientX/r.width-.5)*13+"deg")};
 window.addEventListener("beforeinstallprompt",e=>{e.preventDefault();holdInstall=e;$("#install35").hidden=false});
 $("#install35").onclick=()=>{holdInstall?.prompt();$("#install35").hidden=true};
 document.addEventListener("click",e=>{if(e.target.closest(".albumNext,.albumPrev,.albumOpen,[data-do=next],[data-do=back]"))turnSound()});
}
function fillIndex(){
 const q=$("#albumSearch").value.trim().toLowerCase();
 const found=conf.gallery.filter(v=>(v.title||styles.std).toLowerCase().includes(q)||String(v.id)===q);
 if($("#albumSort").value==="pop")found.sort((a,b)=>(b.uses||0)-(a.uses||0));
 if($("#albumSort").value==="new")found.sort((a,b)=>b.id-a.id);
 $("#albumIndex").innerHTML=found.map(v=>button("jump35:"+v.id,esc(v.title||styles.std)+" · №"+v.id+(v.uses?" · "+Number(v.uses)+" заказ.":""),"border")).join("")||"Почерки не найдены";
}
function home35(){
 fillIndex();
 $("#promo35").hidden=!conf.banner;$("#promo35").textContent=conf.banner||"";
 const visit=$("#visit35");
 let earliest="";
 if(conf.today&&!conf.paused){
   const date=new Date(conf.today+"T12:00:00Z");
   for(let j=0;j<14;j++){
     const iso=date.toISOString().slice(0,10),day=iso.split("-").reverse().join(".");
     if(!conf.blocked.includes(day)&&!conf.blocked.includes(iso)&&(!conf.capacity||(conf.load?.[day]||0)<conf.capacity)){earliest=day;break}
     date.setUTCDate(date.getUTCDate()+1);
   }
 }
 visit.innerHTML=(earliest?'<p>Ближайшая открытая дата · '+esc(earliest)+'<br><small>Срок зависит от объёма заказа</small></p>':"")+(conf.hours?'<p>Уфа · '+esc(conf.hours)+'</p>':"")+
  (conf.mapLink?.startsWith("https://")?'<a target="_blank" rel="noopener" href="'+esc(conf.mapLink)+'">Пункт выдачи на карте ↗</a>':"")+
  (conf.videoId?'<video controls playsinline preload="none" aria-label="Работа станка" src="/site/gallery/'+Number(conf.videoId)+'"></video>':"");
 $("#facts35").innerHTML=[[conf.completed,"выдано заказов"],[conf.pages_done,"страниц исходного текста"],[conf.gallery.length,"образцов почерка"]].filter(x=>x[0]).map(([v,n])=>'<div><strong>'+Number(v)+'</strong>'+n+'</div>').join("");
 $("#verified35").innerHTML=(conf.verified||[]).map(r=>'<blockquote>★ '+Number(r.stars)+' · Подтверждённый заказ<p>'+esc(r.text)+'</p></blockquote>').join("");
 for(const el of [$("#reviewInfo"),$("#reviewList"),$(".turns")])el.hidden=!!conf.verified?.length;
 const name=me?.name;
 $("#hello35").textContent=name?"Добро пожаловать, "+name:"Студия рукописных работ"+(window.demo35?" · Демо":"");
 const kind=location.pathname.split("/services/")[1];if(Object.hasOwn(kinds,kind))$(".hero [data-do=order]")?.setAttribute("data-do","kind:"+kind);
}
function profile35(){
 const saved=me.orders.reduce((a,x)=>a+(x.paid?(x.bill.off||0)+(x.details.usedPoints||0):0),0);
 const collection=(me.samples||[]).map((s,i)=>'<div class="box"><strong>'+esc(s.label)+'</strong>'+link("select35:"+i,"Сделать основным")+link("removeInk35:"+i,"Убрать из коллекции")+'</div>').join("");
 const history=[...new Set(me.orders.map(o=>o.details.studioTitle).filter(Boolean))];
 return '<div class="identity35">' +(me.avatar?picture(me.avatar):'<span>✒</span>')+'<div><strong>'+esc(me.name||"Мой профиль")+'</strong><br>'+esc(me.phone)+'</div></div>'+
 '<details><summary>Имя и фотография</summary><input maxlength="35" placeholder="Ваше имя" id="alias35" value="'+esc(me.name)+'">'+button("name35","Сохранить имя","soft")+uploadField("avatar35","Загрузить фотографию")+(me.avatar?link("noavatar35","Удалить фото"):"")+'</details>'+
 '<details><summary>Мои устройства</summary>'+(me.sessions||[]).map(s=>line(s.label,s.since)+(s.current?"Текущий сеанс":link("end35:"+s.code,"Выйти на этом устройстве"))).join("")+'</details>'+
 (me.sample||collection?'<details><summary>Мои образцы почерка</summary>'+collection+(me.sample?'<input id="label35" maxlength="40" placeholder="Название текущего образца">'+button("keep35","В коллекцию","soft"):"")+'<p>Для нового заказа выберите основной образец. Оцифровку другого почерка согласуйте со студией.</p></details>':"")+
 (conf.push&&"PushManager" in window&&navigator.serviceWorker?button("push35",me.pushOn?"Отключить уведомления браузера":"Включить уведомления браузера","soft full"):"")+
 (history.length?line("Выбранные почерки",history.join(", ")):"")+
 (me.orders.some(o=>["done","cancel"].includes(o.status))?button("archive35","Архив работ","soft full"):"")+
 line("Сэкономлено",money(saved))+(me.template?button("use35","Заказать по моему шаблону","primary full"):"")+
 (me.orders.length?button("detail:"+me.orders[0].id,"Последний заказ · "+esc(me.orders[0].label),"soft full"):"");
}
function dialog35(o){
 const messages=o.messages||[];
 const pending=messages.find(x=>x.kind==="proof"&&!x.decision);
 if(messages.some(x=>x.side==="staff"&&!x.seen))void api("seen",{id:o.id}).catch(()=>{});
 const thread=messages.map(x=>'<div class="bubble35 '+(x.side==="client"?"mine35":"")+'"><small>'+esc(x.side==="staff"?"Студия":"Вы")+' · '+esc(x.ts)+(x.side==="client"&&x.seen?" · прочитано":"")+'</small>'+
 (x.image?'<img class="preview" alt="Фото · заказ '+o.id+'" src="'+esc(x.image)+'">':"")+
 '<p>'+esc(x.body)+'</p>'+(x.decision?'<b>'+({ok:"Согласовано",change:"Запрошены правки",old:"Заменено"}[x.decision]||"")+'</b>':"")+'</div>').join("");
 return '<details class="dialog35" '+(pending||messages.length?'open':'')+'><summary>'+(pending?"Согласование первой страницы":"Чат со студией")+'</summary><div id="thread35">'+thread+'</div><textarea maxlength="750" id="body35" placeholder="Вопрос или комментарий к заказу"></textarea>'+
 (pending?'<div class="proof35">'+button("approve35:"+pending.id,"Всё устраивает","primary full")+button("fix35:"+pending.id,"Нужны изменения","border full")+'</div>':"")+
 '<div class="chatrow35">'+button("send35","Отправить","soft")+uploadField("chat35","Фото")+'</div></details>'+
 '<details><summary>Поделиться статусом</summary><p>Ссылка на 24 часа. Видно только состояние заказа.</p>'+button("share35","Создать ссылку","soft")+link("unshare35","Отозвать")+'<div id="shareBox35"></div></details>'+
 (o.consentReview?link("unpublish35","Отозвать согласие на публикацию отзыва"):"");
}
function model35(){
 return '<div class="paperScene"><div class="paper35" tabindex="0"><div class="sheet35"><i></i><span>Заметки</span><p>Каждая строчка<br>хранит свой ритм.<br>И почерк узнаётся<br>с первого слова.</p></div></div><div class="modelCaption"></div></div>'+
 '<details><summary>Поля, буквы и заголовки</summary>'+field("margin35","Поля",{"":"По умолчанию",left:"Слева",right:"Справа",none:"Без полей"})+field("size35","Размер букв",{"":"Средний",small:"Мелкий",big:"Крупный"})+field("heading35","Заголовок",{"":"Обычный",center:"По центру",line:"Подчеркнуть"})+'</details>';
}
function paint35(){
 const model=$(".paper35");if(!model)return;
 const a=draft.paper==="a4", count=(a?Math.ceil(draft.pages/2):draft.pages);
 model.className="paper35 "+draft.paper+(draft.sleeve?" film35":"");
 model.style.setProperty("--thick",Math.max(3,Math.min(16,Number(count)/2))+"px");
 model.style.setProperty("--writing",draft.ink==="blue"?"#254d99":"#2e2925");
 const sheet=model.querySelector(".sheet35");sheet.className="sheet35 "+(draft.margin35||"right")+" "+(draft.heading35||"")+" "+(draft.size35||"");
 const v=conf.gallery.find(x=>x.id===draft.studioId&&!x.video);
 const sample=draft.style==="std"&&v;
 sheet.querySelector("p").innerHTML=sample?'<img alt="" src="'+inkUrl(v)+'">':"Каждая строчка<br>хранит свой ритм.<br>И почерк узнаётся<br>с первого слова.";
 $(".modelCaption").textContent="Макет · "+styleName(draft)+" · листов "+count+(sample?". Цвет фото исходный":"");
 model.onpointermove=e=>{const r=model.getBoundingClientRect();model.style.setProperty("--turn",((e.clientX-r.left)/r.width-.5)*28+"deg")};
}
const inkUrl=item=>window.demo35?"note"+(item.id-1)+".webp":"/site/gallery/"+item.id;
function wishes(){
 return [draft.wish,({left:"Поля слева",right:"Поля справа",none:"Без полей"})[draft.margin35],({small:"Мелкие буквы",big:"Крупные буквы"})[draft.size35],({center:"Заголовок по центру",line:"Подчеркнуть заголовок"})[draft.heading35]].filter(Boolean).join(" · ");
}
async function extra35(a,b){
 const pos=panel.scrollTop;
 if(a==="push35"){
   const reg=await navigator.serviceWorker.ready;
   let subscription=await reg.pushManager.getSubscription();
   if(me.pushOn){if(subscription)await subscription.unsubscribe();subscription=null}
   else if(!subscription){
    const key=conf.push.replace(/-/g,"+").replace(/_/g,"/");
    subscription=await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:Uint8Array.from(atob(key),ch=>ch.charCodeAt(0))})
   }
   await api("push",{subscription});await loadMe();return profile()
 }
 if(["keep35","select35","removeInk35"].includes(a)){
    if(a==="keep35")await api("library",{key:me.sample.key,label:$("#label35").value.trim()});
    else if(a==="select35")await api("sample",{key:me.samples[+b].key});
    else await api("library",{key:me.samples[+b].key,remove:true});
    await loadMe();return profile();
 }
 if(a==="archive35")return list("archive");
 if(a==="pdf35"){
   const files=b==="all"?draft.files:[draft.files[Number(b)]];
   const r=await api("pdf",{files:files.map(f=>({key:f.key,range:f.range||""}))});
   if(b==="all")draft.files=[r];else draft.files[Number(b)]=r;
   save();wizard(0);panel.scrollTop=pos;return say("PDF подготовлен · "+r.n+" стр.");
 }
 if(a==="jump35"){window.studioAlbum.jump(+b);$("#albumFinder").open=false;$(".albumSpace").scrollIntoView({block:"center"});return}
 if(a==="theme35")return $("#theme35").click();
 if(a==="use35"){incoming=me.template;return go("order")}
 if(a==="template35"){await api("card",{template:draft});return say("Параметры сохранены в профиле")}
 if(a==="wait35"){await api("wait",{day:b,n:draft.pages*(draft.paper==="a4"?1:2)});return say("Сообщим в Telegram, когда место освободится")}
 if(a==="name35"||a==="noavatar35"||a==="end35"){
  if(a==="end35")await api("revoke",{code:b});else await api("card",a==="name35"?{name:$("#alias35").value}:{avatar:null});
  await loadMe();profile();home35();return
 }
 if(a==="up35"||a==="down35"){
  const i=+b,j=i+(a==="up35"?-1:1);
  if(!draft.files[j])return;
  [draft.files[i],draft.files[j]]=[draft.files[j],draft.files[i]];save();wizard(0);panel.scrollTop=pos;return
 }
 if(a==="share35"){
  const r=await api("share",{id:active});
  $("#shareBox35").innerHTML='<input readonly aria-label="Ссылка на статус">';
  $("#shareBox35 input").value=location.origin+location.pathname+"#status="+r.code;$("#shareBox35 input").select();return
 }
 if(a==="unshare35"||a==="unpublish35")await api(a.slice(0,-2),{id:active});
 else {
  const body=$("#body35").value.trim();
  if(a==="send35")await api("message",{id:active,body});
  else await api("decision",{id:active,mid:+b,body,decision:a==="approve35"?"ok":"change"});
 }
 await loadMe();detail(active);panel.scrollTop=pos;
}
