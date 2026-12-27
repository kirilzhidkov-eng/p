"use strict";
let compared=[], campaign="", invite="";
try {
  const ref=new URLSearchParams(location.search).get("ref");
  if(ref)sessionStorage.setItem("studio.ref",ref.slice(0,32));
  invite=sessionStorage.getItem("studio.ref")||"";
  const src = new URLSearchParams(location.search).get("src");
  if (src && /^[a-zA-Z0-9_-]{1,32}$/.test(src)) sessionStorage.setItem("studio.src",src);
  campaign=sessionStorage.getItem("studio.src") || "";
} catch {}
function metric(event){ if(ready) api("metric",{event,src:campaign}).catch(()=>{}); }
function albumActions(item){
  const area=document.querySelector("#albumTools");
  if(!area)return;
  area.hidden=!item;
  area.innerHTML=item ?
    button("orderSample:"+item.id,"Выбрать для заказа","primary")+
    button("saveInk:"+item.id,"♡ Избранное","border")+
    button("compareInk:"+item.id,"Сравнить"+(compared.length?" · 1/2":""),"border"):"";
}
function galleryCard(item){
  const url="/site/gallery/"+item.id;
  const name=esc(item.title||styles.std);
  return '<article class="inkCard">'+(item.video?'<video controls playsinline src="'+url+'"></video>':
    '<img class="preview" alt="'+name+'" src="'+url+'">')+'<b>'+name+' · №'+item.id+'</b>'+
    button("orderSample:"+item.id,"Выбрать бесплатно","border")+'</article>';
}
async function clientAction(a,b){
  const id=Number(b);
  if(a==="devices"){
    await api("devices",{}); await loadMe(); profile(); return say("Другие сеансы завершены");
  }
  const item=conf.gallery.find(x=>x.id===id);
  if(!item) throw Error("Список обновился. Откройте книгу заново.");
  if(a==="orderSample"){
    incoming={style:"std",studioId:id,studioTitle:item.title||styles.std};
    return go("order");
  }
  if(a==="saveInk"){
    if(!await loadMe())return auth("profile");
    const add=!me.favorites.includes(id);
    await api("favorite",{id,add});await loadMe();
    if(screen==="profile")profile();
    return say(add?"Сохранено в профиле":"Удалено из избранного");
  }
  if(compared.includes(id)){compared=[];albumActions(item);return say("Сравнение отменено");}
  compared.push(id);
  if(compared.length===1){albumActions(item);return say("Перелистните книгу и нажмите «Сравнить» у другого образца");}
  const cards=conf.gallery.filter(x=>compared.includes(x.id));
  compared=[];albumActions(item);
  show("compare","Сравните почерки",'<p>Нажмите на фото, чтобы приблизить</p><div class="inkGrid">'+cards.map(galleryCard).join("")+'</div>');
}
function accountExtras(){
  const favorites=conf.gallery.filter(x=>me.favorites?.includes(x.id));
  const p=me.points;
  const rewards=p?'<div class="box">'+line("Бонусы",p.balance)+
    (p.rate?line("После выдачи",p.rate+"% бонусами"):"")+
    (p.gift?'<p>За первый выданный заказ друга вы получите '+p.gift+' бонусов.</p><input readonly aria-label="Ссылка для друга" value="'+esc(location.origin+"/?ref="+p.code)+'">':"")+'</div>':"";
  return rewards+(favorites.length?'<h3>Избранные почерки</h3><div class="inkGrid">'+favorites.map(x=>'<div>'+galleryCard(x)+link("saveInk:"+x.id,"Убрать")+'</div>').join("")+'</div>':"")+
  line("Активных сеансов",me.devices)+(me.devices>1?button("devices","Завершить другие сеансы","soft full"):"");
}
function scheduleStrip(){
  const start=new Date(conf.today+"T12:00:00Z");
  let s='<div class="dayStrip">';
  for(let i=0;i<14;i++){
    const iso=start.toISOString().slice(0,10), label=iso.split("-").reverse().join(".");
    const left=conf.capacity-(conf.load?.[label]||0);
    const closed=conf.blocked.includes(iso)||conf.blocked.includes(label)|| (conf.capacity && left<draft.pages*(draft.paper==="a4"?1:2));
    s+='<button type="button" '+(closed?'data-do="wait35:'+label:'data-do="day:'+iso)+'">'+label.slice(0,5)+'<small>'+(closed?"В лист ожидания":conf.capacity?left+" стр.":"Выбрать")+'</small></button>';
    start.setUTCDate(start.getUTCDate()+1);
  }
  return s+'</div><small>Желаемая дата. Срок подтвердит студия.</small>';
}
function updateEstimate(){
  const el=$("#liveEstimate");
  if(!el)return;
  const pages=draft.without?draft.pages:draft.files.reduce((s,f)=>s+Number(f.n||0),0);
  el.textContent=pages?"До скидок ≈ "+money(estimate({...draft,pages}).total):"Добавьте материалы для расчёта";
}
function ticketCard(o){
  let s="";
  if(o.status==="ready")s='<section class="ticket"><h3>Талон на выдачу</h3><img src="/site/ticket/'+o.id+'" alt="QR-код заказа"><p>Покажите сотруднику при получении. Не пересылайте талон.</p></section>';
  if(o.status==="work"&&o.progress!=null)s+=line("Выполнено сторон",o.progress+" из "+o.sides)+'<progress max="'+o.sides+'" value="'+o.progress+'"></progress>';
  return s;
}
