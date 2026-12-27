(() => {
  "use strict";
  const root = document.querySelector("#examples"),
    find = (s) => root.querySelector(s);
  const paper = find("#albumPaper"),
    ctx = paper.getContext("2d"),
    lid = find(".albumLid canvas"),
    tap = find(".albumTap"),
    video = find("video"),
    nav = find(".albumNav"),
    openButton = find(".albumOpen"),
    hint = find(".albumHint"),
    prev = find(".albumPrev"),
    next = find(".albumNext");
  const W = 332,
    H = 482,
    A = Math.PI,
    ink = "#512e20",
    gold = "#ad7742";
  const fold = document.createElement("canvas");
  fold.width = 864;
  fold.height = 1254;
  fold.className = "albumFold";
  fold.hidden = true;
  find(".album3d").append(fold);
  const g = fold.getContext("2d");
  function surf(w = W, h = H) {
    let a = document.createElement("canvas");
    a.width = w * 2;
    a.height = h * 2;
    let z = a.getContext("2d");
    z.scale(2, 2);
    return z;
  }
  function grad(z, x, y, b, d, ...cs) {
    let f = z.createLinearGradient(x, y, b, d);
    cs.forEach((v, i) => f.addColorStop(i / (cs.length - 1), v));
    return f;
  }
  function box(z, x, y, w, h, r, c) {
    z.fillStyle = c;
    z.beginPath();
    z.roundRect(x, y, w, h, r);
    z.fill();
  }
  function line(z, x, y, b, d, c, l = 1) {
    z.strokeStyle = c;
    z.lineWidth = l;
    z.beginPath();
    z.moveTo(x, y);
    z.lineTo(b, d);
    z.stroke();
  }
  function type(z, t, x, y, font, c = ink, sp = 0) {
    z.font = font;
    z.fillStyle = c;
    z.textAlign = "center";
    z.letterSpacing = sp + "px";
    z.fillText(t, x, y);
    z.letterSpacing = "0px";
  }
  function rule(z, x, y, w, c) {
    for (let j of [-1, 1]) line(z, x + j * w, y, x + j * 9, y, c, 0.65);
    z.save();
    z.translate(x, y);
    z.rotate(0.785);
    box(z, -3, -3, 6, 6, 0, c);
    z.restore();
  }
  function grain(z, n) {
    let a = z.getImageData(0, 0, z.canvas.width, z.canvas.height);
    for (let i = 0; i < a.data.length; i += 4) {
      let v = (Math.random() + Math.random() - 1) * n;
      for (let j = 0; j < 3; j++) a.data[i + j] += v;
    }
    z.putImageData(a, 0, 0);
  }
  function shadow(z, n) {
    z.shadowColor = "#43200e66";
    z.shadowBlur = n * 2;
    z.shadowOffsetY = n * 1.6;
  }
  function cover() {
    let z = surf();
    box(z, 0, 0, W, H, 7, grad(z, 0, 0, W, H, "#864a34", "#69311e", "#472014"));
    grain(z, 30);
    box(
      z,
      0,
      0,
      30,
      H,
      5,
      grad(
        z,
        0,
        0,
        30,
        0,
        "#311308bb",
        "#c790673b",
        "#25080036",
        "#180300a0",
        "#ecaf7040",
        "#370a0000",
      ),
    );
    let c = grad(
      z,
      50,
      45,
      272,
      455,
      "#be874b",
      "#fae2a8",
      "#d7a260",
      "#ffe5a8",
      "#c88b45",
    );
    z.strokeStyle = c;
    for (let i of [0, 4]) {
      z.lineWidth = i ? 0.6 : 1.35;
      z.strokeRect(34 + i, 17 + i, 280 - 2 * i, H - 34 - i * 2);
    }
    for (let x of [38, 310])
      for (let y of [21, H - 21]) {
        z.save();
        z.translate(x, y);
        z.scale(x > 100 ? -1 : 1, y > 100 ? -1 : 1);
        for (let r of [7, 20, 23]) {
          z.beginPath();
          z.arc(0, 0, r, 0, A / 2);
          z.stroke();
        }
        z.restore();
      }
    for (let y of [54, 68, 414, 428])
      box(
        z,
        1,
        y,
        18,
        6,
        1,
        grad(z, 0, y, 0, y + 6, "#2d110a", "#bd864f", "#381108"),
      );
    z.save();
    z.translate(174, 151);
    z.rotate(0.62);
    z.fillStyle = c;
    z.fill(
      new Path2D(
        "M0 49 C-3 15 -35 5 0 -62 C28 -22 14 -14 11 -9 L19 -16 Q18 6 6 17 L12 14 Q11 23 0 42 Z",
      ),
    );
    z.strokeStyle = "#6b3223";
    z.lineWidth = 1.5;
    z.stroke(new Path2D("M0 47 Q-5 5 0 -51"));
    for (let i = -38; i < 29; i += 5) {
      line(z, -1, i, -15, i - 17, "#662c2299", 0.7);
      line(z, 0, i, 15, i - 20, "#662c2277", 0.65);
    }
    line(z, 0, 35, 3, 68, c, 2);
    z.restore();
    type(z, "Книга", 174, 257, "42px Print", c);
    type(z, "почерков", 174, 307, "43px Print", c);
    rule(z, 174, 340, 65, c);
    type(z, "CALLIGRAPHER", 174, 401, "700 10px Plain", c, 2.4);
    type(z, "S T U D I O", 174, 419, "700 8px Plain", c, 1.3);
    return z.canvas;
  }
  function leaf(im, name, num) {
    let z = surf();
    box(z, 0, 0, W, H, 4, grad(z, 0, 0, W, H, "#faf0dc", "#fffbf2", "#f7eedc"));
    grain(z, 9);
    type(
      z,
      "О Б Р А З Е Ц    " + String(num).padStart(2, "0"),
      171,
      40,
      "700 10px Plain",
      gold,
      1.1,
    );
    z.font = "25px Print";
    z.fillStyle = ink;
    if (z.measureText(name).width <= 294) z.fillText(name, 171, 79);
    else {
      z.font = "18px Print";
      let chars = Array.from(name),
        split = Math.ceil(chars.length / 2);
      for (let i = 0; i < 6; i++) {
        let pos = [split + i, split - i].find((j) => chars[j] === " ");
        if (pos) {
          split = pos;
          break;
        }
      }
      z.fillText(chars.slice(0, split).join("").trim(), 171, 65, 295);
      z.fillText(chars.slice(split).join("").trim(), 171, 88, 295);
    }
    rule(z, 171, 99, 63, gold);
    z.save();
    shadow(z, 6);
    box(z, 29, 118, 284, 285, 1, "#fffdf7");
    z.restore();
    if (im) {
      let f = Math.min(272 / im.width, 273 / im.height);
      z.drawImage(
        im,
        171 - (im.width * f) / 2,
        260 - (im.height * f) / 2,
        im.width * f,
        im.height * f,
      );
    }
    for (let x of [29, 313])
      for (let y of [118, 403]) {
        z.save();
        z.translate(x, y);
        z.scale(x > 100 ? -1 : 1, y > 200 ? -1 : 1);
        z.fillStyle = grad(z, 0, 0, 16, 16, "#704328", "#b78755", "#744020");
        z.fill(new Path2D("M-1 -1 H25 L-1 25Z"));
        line(z, 0, 20, 20, 0, "#e6be84", 0.6);
        z.restore();
      }
    rule(z, 171, 440, 32, gold);
    box(
      z,
      0,
      0,
      53,
      H,
      1,
      grad(z, 0, 0, 53, 0, "#39170688", "#75501c30", "#93652e09", "#0000"),
    );
    return z.canvas;
  }
  function flip(tex, p, hard) {
    let angle = A * p,
      s = Math.sin(angle),
      X = 0,
      Z = 0,
      x = 0,
      m = 1,
      strips = [];
    for (let u = 0; u < W; u += 2) {
      let t = angle + (hard ? 0 : 0.73 * s * (1 - (2 * u) / W));
      X += Math.cos(t) * 2;
      Z += Math.sin(t) * 2;
      let k = 1420 / (1420 - Z),
        b = 157 + (X - 157) * k;
      strips.push({ u, x, b, m, k, Z, t });
      x = b;
      m = k;
    }
    strips.sort((a, b) => a.Z - b.Z);
    for (let { u, x, b, m, k, Z, t } of strips) {
      let w = b - x;
      if (Math.abs(w) < 0.002 || Math.max(x, b) < -60) continue;
      let rev = w < 0,
        z = rev ? back : tex,
        v = Math.abs(w) + 0.45,
        h = (H * (m + k)) / 2;
      g.save();
      g.transform(
        1,
        ((m - k) * H) / 2 / w,
        0,
        1,
        Math.min(x, b),
        (H / 2) * (1 - (rev ? k : m)) - Z * 0.05,
      );
      g.drawImage(z, 2 * (rev ? W - u - 2 : u), 0, 4, H * 2, 0, 0, v, h);
      g.fillStyle =
        "rgba(40,13,2," + s * (0.04 + 0.28 * Math.abs(Math.sin(t))) + ")";
      g.fillRect(0, 0, v, h);
      g.restore();
    }
  }
  const back = surf().canvas,
    bctx = back.getContext("2d");
  box(
    bctx,
    0,
    0,
    W,
    H,
    4,
    grad(bctx, 0, 0, W, 0, "#c8af88", "#fff9ec", "#f5e9d4", "#a4825c"),
  );
  grain(bctx, 8);
  let list = [],
    index = -1,
    turning = false,
    signature = "",
    contact = "",
    revision = 0,
    visible = false,
    fetching = false;
  const url = (item) => "/site/gallery/" + item.id;
  const title = (item) => item.title || "Почерк студии";
  const cache = new Map();
  function load(item) {
    if (!item || item.video || cache.has(item.id)) return;
    const image = new Image(),
      record = { state: "loading", image };
    cache.set(item.id, record);
    const finish = (state) => {
      if (cache.get(item.id) !== record) return;
      record.state = state;
      if (!turning && list[index]?.id === item.id) render();
    };
    image.onload = () => finish("ready");
    image.onerror = () => finish("error");
    image.src = url(item);
  }
  function texture(i) {
    const item = list[i],
      data = cache.get(item.id);
    const c = leaf(
      data?.state === "ready" ? data.image : null,
      title(item),
      item.id,
    );
    if (!item.video && data?.state !== "ready") {
      let z = c.getContext("2d");
      type(
        z,
        data?.state === "error"
          ? "Нажмите, чтобы повторить"
          : "Загружаем образец…",
        171,
        260,
        "15px Plain",
      );
    }
    return c;
  }
  function stopVideo() {
    if (video.hasAttribute("src")) {
      video.pause();
      video.removeAttribute("src");
      video.load();
    }
    video.hidden = true;
  }
  function render() {
    let item = list[index];
    albumActions(item);
    document.querySelector("#variants35").innerHTML=(item?.variants||[]).map(v=>'<figure><img class="preview" loading="lazy" src="'+(window.demo35?"note"+v.id+".webp":url(item)+"?variant="+v.id)+'" alt="'+esc(v.label)+'"><figcaption>'+esc(v.label)+'</figcaption></figure>').join("");
    root.classList.toggle("opened", !!item);
    openButton.hidden = !!item;
    nav.hidden = !item;
    hint.classList.remove("withZoom");
    hint.textContent = "";
    if (!item) {
      stopVideo();
      tap.setAttribute("aria-label", "Открыть книгу");
      if (!list.length) {
        openButton.hidden = true;
        tap.setAttribute("aria-label", "Образцы готовятся к публикации");
        hint.textContent = "Образцы готовятся к публикации. ";
        if (contact) {
          let a = document.createElement("a");
          a.textContent = "Запросить у студии";
          a.href = contact;
          hint.append(a);
        }
      } else if (visible) load(list[0]);
      return;
    }
    const neighbours = list.slice(Math.max(0, index - 1), index + 2);
    for (let id of cache.keys())
      if (!neighbours.some((x) => x.id === id)) cache.delete(id);
    neighbours.forEach(load);
    ctx.drawImage(texture(index), 0, 0);
    nav.querySelector("span").textContent = index + 1 + " / " + list.length;
    prev.setAttribute(
      "aria-label",
      index ? "Предыдущая страница" : "Закрыть книгу",
    );
    next.disabled = index === list.length - 1;
    tap.setAttribute(
      "aria-label",
      title(item) + (item.video ? " · видео" : " · увеличить"),
    );
    tap.title = title(item);
    if (item.video) {
      video.hidden = false;
      video.setAttribute("aria-label", title(item));
      if (video.getAttribute("src") !== url(item)) video.src = url(item);
      hint.textContent = title(item);
    } else {
      stopVideo();
      if (cache.get(item.id)?.state === "ready") {
        hint.classList.add("withZoom");
        hint.innerHTML = '<button type="button">⊕ &nbsp; Нажмите на фото, чтобы приблизить</button>';
        hint.firstChild.onclick = inspect;
      } else hint.textContent = title(item);
    }
  }
  function update(items, link) {
    contact = link;
    const key = JSON.stringify(items);
    if (key === signature) return;
    signature = key;
    const selected = list[index]?.id;
    list = items;if(window.studioAlbum){conf.gallery=items;fillIndex();}
    if (selected != null) {
      let i = list.findIndex((a) => a.id === selected);
      index = i < 0 ? Math.min(index, list.length - 1) : i;
    }
    for (let id of cache.keys())
      if (!list.some((a) => a.id === id)) cache.delete(id);
    const modal = document.querySelector("#photo");
    if (
      modal.open &&
      modal.dataset.sample &&
      !list.some((a) => String(a.id) === modal.dataset.sample)
    )
      modal.close();
    revision++;
    turning = false;
    fold.hidden = true;
    render();
  }
  document
    .querySelector("#photo")
    .addEventListener("close", (e) => delete e.target.dataset.sample);
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  function move(to) {
    if (turning || to < -1 || to >= list.length || to === index) return;
    if (index < 0 || to < 0 || reduced.matches) {
      index = to;
      render();
      return;
    }
    stopVideo();
    load(list[to]);
    const forward = to > index,
      rev = revision;
    const sheet = texture(forward ? index : to);
    if (forward) ctx.drawImage(texture(to), 0, 0);
    turning = true;
    fold.hidden = false;
    const start = performance.now();
    function frame(time) {
      if (rev !== revision) return;
      const f = Math.min(1, Math.max(0, (time - start) / 820));
      if (f >= 1) {
        index = to;
        turning = false;
        fold.hidden = true;
        render();
        return;
      }
      const p = 0.5 - 0.5 * Math.cos(A * f);
      g.setTransform(1, 0, 0, 1, 0, 0);
      g.clearRect(0, 0, fold.width, fold.height);
      g.setTransform(2, 0, 0, 2, 100, 145);
      const t = forward ? p : 1 - p;
      const x = Math.max(0, W * Math.cos(A * t));
      box(
        g,
        x,
        0,
        W - x,
        H,
        0,
        grad(g, x, 0, x + 130, 0, "#35190066", "#35190000"),
      );
      flip(sheet, t, false);
      requestAnimationFrame(frame);
    }
    frame(start);
  }
  function inspect() {
    if (turning) return;
    if (index < 0) return move(0);
    let item = list[index];
    if (item.video) return;
    let r = cache.get(item.id);
    if (r?.state === "error") {
      cache.delete(item.id);
      render();
      return;
    }
    if (r?.state !== "ready") return;
    const modal = document.querySelector("#photo"),
      im = modal.querySelector("img");
    im.src = r.image.src;
    im.alt = title(item);
    modal.dataset.sample = String(item.id);
    modal.showModal();
  }
  openButton.onclick = () => {metric("gallery");move(0);};
  prev.onclick = () => move(index - 1);
  next.onclick = () => move(index + 1);
  let startPoint,
    suppress = 0;
  tap.onpointerdown = (e) => {
    startPoint = [e.clientX, e.clientY];
    tap.setPointerCapture(e.pointerId);
  };
  function relax(){root.style.setProperty("--pull","0deg");startPoint=null}
  tap.onpointermove=e=>{if(startPoint)root.style.setProperty("--pull",Math.max(-15,Math.min(15,(e.clientX-startPoint[0])/7))+"deg")};
  tap.onpointercancel = relax;
  tap.onpointerup = (e) => {
    if (!startPoint) return;
    let dx = e.clientX - startPoint[0],
      dy = e.clientY - startPoint[1];
    relax();
    if (Math.abs(dx) > Math.max(32, Math.abs(dy))) {
      suppress = performance.now() + 350;
      move(index + (dx < 0 ? 1 : -1));
    }
  };
  tap.onclick = (e) => {
    if (!e.detail || performance.now() > suppress) inspect();
  };
  root.addEventListener("keydown", (e) => {
    if (e.target === video) return;
    if (["ArrowRight", "ArrowLeft", "Escape"].includes(e.key)) {
      e.preventDefault();
      move(e.key === "Escape" ? -1 : index + (e.key === "ArrowRight" ? 1 : -1));
    }
  });
  function paint() {
    lid.getContext("2d").drawImage(cover(), 0, 0);
    if (!turning) render();
  }
  paint();
  if (document.fonts)
    Promise.all([
      document.fonts.load("25px Print"),
      document.fonts.load("700 10px Plain"),
    ])
      .then(paint)
      .catch(() => {});
  window.studioAlbum = { update, jump(id){const n=list.findIndex(x=>x.id===id);if(n>=0)move(n)} };
  async function refresh() {
    if (
      fetching ||
      !visible ||
      document.hidden ||
      location.protocol === "file:"
    )
      return;
    fetching = true;
    const rev = revision;
    try {
      const res = await fetch("/site/config", { cache: "no-store" });
      if (!res.ok) return;
      const cfg = await res.json();
      if (rev === revision && Array.isArray(cfg.gallery))
        update(cfg.gallery, cfg.contact);
    } catch {
    } finally {
      fetching = false;
    }
  }
  if ("IntersectionObserver" in window)
    new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      if (visible) {
        if (index < 0) load(list[0]);
        refresh();
      }
    }).observe(root);
  else visible = true;
  document.addEventListener("visibilitychange", refresh);
  setInterval(refresh, 15000);
})();
