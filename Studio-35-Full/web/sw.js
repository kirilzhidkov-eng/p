const name35="cs-offline-35";
self.addEventListener("install",event=>event.waitUntil((async()=>{
 const cache=await caches.open(name35);
 await cache.add("/offline.html");
 await self.skipWaiting();
})()));
self.addEventListener("activate",event=>event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", e=>{
 const req=e.request,url=new URL(req.url);
 if(req.method!=="GET"||url.origin!==self.location.origin||req.mode!=="navigate"||url.pathname.startsWith("/site/")||url.pathname.startsWith("/api/"))return;
 e.respondWith(fetch(req).catch(async()=>{
   const cache=await caches.open(name35),offline=await cache.match("/offline.html"),prices=await cache.match("/offline-prices");
   if(!prices)return offline;
   const rates=await prices.json();
   const lines=Object.entries({side:"Тетрадная страница",double:"А4 с двух сторон",book:"Тетрадь",pen:"Ручка",new:"Внесение почерка"}).filter(([k])=>Number.isFinite(rates[k])).map(([k,l])=>"<p>"+l+" · "+rates[k]+" ₽</p>").join("");
   return new Response((await offline.text()).replace("</main>","<h2>Последние сохранённые цены</h2>"+lines+"<small>Проверьте стоимость при подключении.</small></main>"),{headers:{"Content-Type":"text/html; charset=utf-8"}});
 }));
});
self.addEventListener("message",e=>{
 if(e.data?.type!=="prices"||!e.source||new URL(e.source.url).origin!==self.location.origin)return;
 const items={};for(const k of ["side","double","book","pen","new"])if(Number.isFinite(e.data.values?.[k]))items[k]=e.data.values[k];
 e.waitUntil(caches.open(name35).then(c=>c.put("/offline-prices",new Response(JSON.stringify(items)))));
});
self.addEventListener("push",e=>e.waitUntil(self.registration.showNotification("Calligrapher Studio",{body:"В вашем заказе есть изменения",icon:"/icon192.png",tag:"studio-update"})));
self.addEventListener("notificationclick",e=>{e.notification.close();e.waitUntil(self.clients.openWindow("/?profile=1"))});
