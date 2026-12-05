/* Stripwatch web app. No framework: plain JS so it loads fast on a cheap phone and a slow network. */
(() => {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s);
  const main = $("#main");
  const live = $("#live");
  const store = {
    get(k, d) { try { const v = localStorage.getItem("sw." + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem("sw." + k, JSON.stringify(v)); } catch { /* private mode */ } },
  };
  const state = {
    lang: store.get("lang", (navigator.language || "en").startsWith("hi") ? "hi" : (navigator.language || "").startsWith("ta") ? "ta" : "en"),
    results: store.get("results", []),
    stats: null,
    insight: null,
    talk: false,
  };

  // ------------------------------------------------------------------ text
  const t = (k, vars = {}) => {
    const s = (I18N[state.lang] && I18N[state.lang][k]) || I18N.en[k] || k;
    return s.replace(/\{(\w+)\}/g, (_, n) => (vars[n] ?? ""));
  };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const MONTHS = { en: "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec", hi: "जन फ़र मार्च अप्रैल मई जून जुलाई अग सित अक्टू नव दिस", ta: "ஜன பிப் மார் ஏப் மே ஜூன் ஜூலை ஆக செப் அக் நவ டிச" };
  const ym = (s) => { if (!s) return ""; const [y, m] = s.split("-"); return MONTHS[state.lang].split(" ")[+m - 1] + " " + y; };
  const num = (n) => new Intl.NumberFormat(state.lang === "en" ? "en-IN" : state.lang + "-IN").format(n);
  const announce = (msg) => { live.textContent = ""; setTimeout(() => (live.textContent = msg), 50); };

  function applyLang() {
    document.documentElement.lang = state.lang;
    document.documentElement.dataset.lang = state.lang;
    document.querySelectorAll("[data-i18n]").forEach((el) => (el.textContent = t(el.dataset.i18n)));
    document.querySelectorAll(".langs button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.lang === state.lang)));
  }
  document.querySelectorAll(".langs button").forEach((b) => b.addEventListener("click", () => {
    state.lang = b.dataset.lang; store.set("lang", state.lang); applyLang(); route();
  }));

  // ------------------------------------------------------------------ api
  async function api(path, opts = {}) {
    const r = await fetch("/api" + path, {
      method: opts.method || "GET",
      headers: opts.body ? { "content-type": "application/json" } : {},
      body: opts.body ? JSON.stringify(opts.body) : undefined,
    });
    const isJson = (r.headers.get("content-type") || "").includes("json");
    const data = isJson ? await r.json() : await r.blob();
    if (!r.ok) { const e = new Error((data && data.message) || r.statusText); e.code = data && data.error; e.status = r.status; throw e; }
    return data;
  }

  // ------------------------------------------------------------------ voice
  const audio = new Audio();
  async function speak(text) {
    if (!text) return;
    try { speechSynthesis.cancel(); } catch { /* none */ }
    audio.pause();
    if (state.lang !== "ta") {
      try {
        const blob = await api("/speak", { method: "POST", body: { text, lang: state.lang } });
        audio.src = URL.createObjectURL(blob);
        await audio.play();
        return;
      } catch { /* fall back to the phone's voice */ }
    }
    if ("speechSynthesis" in window) {
      const u = new SpeechSynthesisUtterance(text);
      u.lang = { en: "en-IN", hi: "hi-IN", ta: "ta-IN" }[state.lang];
      const v = speechSynthesis.getVoices().find((x) => x.lang && x.lang.toLowerCase().startsWith(u.lang.toLowerCase().slice(0, 2)));
      if (v) u.voice = v;
      u.rate = 0.92;
      speechSynthesis.speak(u);
    }
  }
  const buzz = (p) => { try { navigator.vibrate && navigator.vibrate(p); } catch { /* none */ } };

  // ------------------------------------------------------------------ image
  async function shrink(file, max = 1600) {
    const bmp = await createImageBitmap(file, { imageOrientation: "from-image" }).catch(() => null);
    if (!bmp) return btoa(String.fromCharCode(...new Uint8Array(await file.arrayBuffer())));
    const k = Math.min(1, max / Math.max(bmp.width, bmp.height));
    const c = document.createElement("canvas");
    c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
    c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
    const blob = await new Promise((res) => c.toBlob(res, "image/jpeg", 0.88));
    const buf = new Uint8Array(await blob.arrayBuffer());
    let s = ""; for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
    return btoa(s);
  }

  // ------------------------------------------------------------------ views
  function view(html, focus = true) {
    main.innerHTML = html;
    if (focus) main.focus({ preventScroll: true });
    window.scrollTo({ top: 0 });
  }

  async function loadStats() {
    if (!state.insight) state.insight = await fetch("insight.json").then((r) => r.json()).catch(() => null);
    if (!state.stats) state.stats = await api("/stats").catch(() => null);
  }

  async function home() {
    view(`<section class="hero">
      <p class="kicker">${esc(t("heroKicker"))}</p>
      <h1>${esc(t("heroTitle"))}</h1>
      <p class="lede">${esc(t("heroBody"))}</p>
      <div class="counter" id="counter" aria-live="polite"><span class="big">…</span><span class="label">${esc(t("counterLabel"))}</span><span class="note"></span></div>
      <div class="actions">
        <a class="btn primary xl" href="#/scan"><span aria-hidden="true">📷</span> ${esc(t("scanBtn"))}</a>
        <a class="btn xl" href="#/type"><span aria-hidden="true">⌨️</span> ${esc(t("typeBtn"))}</a>
        <a class="btn ghost xl" href="#/talk"><span aria-hidden="true">🔊</span> ${esc(t("talkBtn"))}</a>
      </div>
    </section>
    <section class="why card" id="why"></section>
    <section class="how">
      <h2>${esc(t("howTitle"))}</h2>
      <ol class="steps" id="steps"></ol>
    </section>
    <section id="myboxes"></section>`);
    await loadStats();
    const s = state.stats, ins = state.insight;
    if (s) {
      $("#counter .big").textContent = num(s.still_in_date);
      $("#counter .note").textContent = t("counterNote", { lists: ins ? ins.months : "", first: ym(s.first_list), latest: ym(s.latest_list) });
    } else {
      $("#counter").hidden = true;
    }
    if (ins) {
      $("#why").innerHTML = `<h2>${esc(t("whyTitle"))}</h2>
        <div class="timeline" aria-hidden="true"><span class="tl-made">🏭</span><span class="tl-bar"><i style="width:${Math.round(100 * ins.median_lag / (ins.median_lag + ins.median_left))}%"></i></span><span class="tl-exp">⌛</span></div>
        <ul class="facts"><li><b>${esc(ins.median_lag)}</b> ${esc(t("why1", { lag: ins.median_lag }))}</li>
        <li><b>${esc(ins.share_pct)}%</b> ${esc(t("why2", { share: ins.share_pct + "%" }))}</li>
        <li><b>${esc(ins.median_left)}</b> ${esc(t("why3", { left: ins.median_left }))}</li></ul>`;
    } else $("#why").hidden = true;
    $("#steps").innerHTML = ["how1", "how2", "how3"].map((k) => `<li>${esc(t(k, { first: s ? ym(s.first_list) : "" }))}</li>`).join("");
    const boxes = store.get("boxes", []);
    if (boxes.length) $("#myboxes").innerHTML = `<a class="btn wide" href="#/box/${esc(boxes[0])}">💊 ${esc(t("boxTitle"))}</a>`;
  }

  function scan(talk = false) {
    state.talk = talk;
    view(`<section class="panel">
      <a class="back" href="#/">← ${esc(t("back"))}</a>
      <h1>${esc(talk ? t("talkTitle") : t("scanTitle"))}</h1>
      <p class="lede">${esc(talk ? t("talkIntro") : t("scanHelp"))}</p>
      <label class="${talk ? "talkpad" : "btn primary xl wide"}" id="pick">
        <input id="file" type="file" accept="image/*" capture="environment" hidden>
        <span>${talk ? "🔊<br>" + esc(t("talkTap")) : "📷 " + esc(t("takePhoto"))}</span>
      </label>
      ${talk ? "" : `<svg class="guide" viewBox="0 0 320 140" aria-hidden="true"><rect x="10" y="20" width="300" height="100" rx="14" fill="none" stroke="currentColor" stroke-width="3" stroke-dasharray="10 8"/><g fill="currentColor" opacity=".55"><circle cx="60" cy="70" r="16"/><circle cx="110" cy="70" r="16"/><circle cx="160" cy="70" r="16"/></g><text x="200" y="62" font-size="15" fill="currentColor" font-family="Inter">B.No. AB1234</text><text x="200" y="86" font-size="15" fill="currentColor" font-family="Inter">EXP. 04/2027</text></svg>`}
      <div id="status" role="status"></div>
    </section>`);
    if (talk) speak(t("talkIntro"));
    $("#file").addEventListener("change", async (e) => {
      const f = e.target.files[0];
      if (!f) return;
      const st = $("#status");
      st.innerHTML = `<div class="spinner" aria-hidden="true"></div><p>${esc(t("reading"))}</p>`;
      const slow = setTimeout(() => { st.querySelector("p").textContent = t("readingSlow"); }, 7000);
      buzz(30);
      try {
        const out = await api("/read", { method: "POST", body: { image: await shrink(f) } });
        clearTimeout(slow);
        if (!out.strips.length) {
          const msg = out.quality !== "ok" ? t("quality_" + out.quality) : t("noneRead");
          st.innerHTML = `<p class="warn">${esc(msg)}</p><a class="btn" href="#/type">⌨️ ${esc(t("typeBtn"))}</a>`;
          if (talk) speak(talk ? t("talkSay_unread") : msg);
          return;
        }
        state.results = out.strips.map((s) => ({ ...s, src: "photo" }));
        state.readBy = out.model ? t("readBy", { model: out.model.replace(/^(apac|global|us|eu)\./, ""), s: (out.ms / 1000).toFixed(1) }) : "";
        store.set("results", state.results);
        location.hash = "#/results";
        if (talk) sayResults();
      } catch (err) {
        clearTimeout(slow);
        st.innerHTML = `<p class="warn">${esc(err.message || t("errGeneric"))}</p><a class="btn" href="#/type">⌨️ ${esc(t("typeBtn"))}</a>`;
      }
    });
  }

  function sayResults() {
    const kindText = (k) => t("k_" + (k || "nsq"));
    const lines = state.results.map((r) => {
      const v = r.check.verdict;
      if (!r.batch) return t("talkSay_unread");
      return t("talkSay_" + v, { product: r.product || r.check.record?.product || "", batch: r.batch.split("").join(" "), kind: kindText(r.check.record?.kind) });
    });
    if (state.results.some((r) => r.check.verdict === "match")) buzz([200, 100, 200, 100, 400]); else buzz(60);
    speak(lines.join(" "));
  }

  function typeForm() {
    view(`<section class="panel">
      <a class="back" href="#/">← ${esc(t("back"))}</a>
      <h1>${esc(t("typeTitle"))}</h1>
      <p class="lede">${esc(t("typeHelp"))}</p>
      <form id="tf" class="form" autocomplete="off">
        <label>${esc(t("fProduct"))}<input name="product" maxlength="80" placeholder="PAN-40"></label>
        <label>${esc(t("fBatch"))}<input name="batch" required maxlength="30" autocapitalize="characters" spellcheck="false" placeholder="25444650" class="mono"></label>
        <label>${esc(t("fExp"))}<input name="exp" maxlength="10" inputmode="numeric" placeholder="05/2028"></label>
        <button class="btn primary xl wide" type="submit">${esc(t("checkBtn"))}</button>
      </form>
    </section>`);
    $("#tf").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = Object.fromEntries(new FormData(e.target));
      try {
        const out = await api("/check", { method: "POST", body: { items: [fd] } });
        state.results = out.results.map((r) => ({ ...r, src: "typed" }));
        state.readBy = "";
        store.set("results", state.results);
        location.hash = "#/results";
      } catch (err) { announce(err.message || t("errGeneric")); }
    });
  }

  function card(r, i, opts = {}) {
    const c = r.check || { verdict: "none" };
    const rec = c.record;
    const v = c.verdict;
    const icon = { match: "⛔", possible: "⚠️", none: "🛡️" }[v];
    const details = rec ? `<dl class="rec">
        <div><dt>${esc(t("listed"))}</dt><dd>${esc(t("k_" + rec.kind))} · ${esc(ym(rec.report_month))}</dd></div>
        <div><dt>${esc(t("reason"))}</dt><dd>${esc(rec.result || "—")}</dd></div>
        <div><dt>${esc(t("lab"))}</dt><dd>${esc(rec.lab || "—")}</dd></div>
        <div><dt>${esc(t("maker"))}</dt><dd>${esc(rec.maker || "—")}</dd></div>
        <div><dt>${esc(t("expires"))}</dt><dd>${esc(ym(rec.exp) || "—")}</dd></div>
        ${rec.source_url ? `<div><dt>${esc(t("source"))}</dt><dd><a href="${esc(rec.source_url)}" target="_blank" rel="noopener">${esc(new URL(rec.source_url).hostname)}</a></dd></div>` : ""}
      </dl>` : "";
    const ask = v === "possible" && rec && c.evidence && c.evidence.batch === "exact" && c.evidence.product_overlap < 0.5
      ? `<div class="ask"><p>${esc(t("isThisYours", { product: rec.product }))}</p><button class="btn small" data-yes="${i}">${esc(t("yesMine"))}</button> <button class="btn small ghost" data-no="${i}">${esc(t("notMine"))}</button></div>` : "";
    return `<article class="result ${v}" data-i="${i}">
      <header><span class="vicon" aria-hidden="true">${icon}</span><div><h3>${esc(r.product || rec?.product || "—")}</h3>
      <p class="verdict">${esc(t("v_" + v))}</p></div></header>
      <p class="batch">${esc(t("batchLabel"))}: <button class="mono editb" data-edit="${i}" aria-label="${esc(t("edit"))} ${esc(r.batch)}">${esc(r.batch || "?")} ✎</button>${r.exp ? ` · ${esc(t("expires"))}: ${esc(r.exp)}` : ""}${r.confidence && r.confidence !== "high" && r.src === "photo" ? ` <span class="conf">(${esc(r.confidence)})</span>` : ""}</p>
      <p class="sub">${esc(t("v_" + v + "_sub"))}</p>
      ${ask}${details}
      ${opts.remove ? `<button class="btn small ghost" data-remove="${esc(r.id)}">${esc(t("remove"))}</button>` : ""}
    </article>`;
  }

  async function recheck(i, patch) {
    const r = { ...state.results[i], ...patch };
    const out = await api("/check", { method: "POST", body: { items: [r] } });
    state.results[i] = { ...out.results[0], src: r.src };
    store.set("results", state.results);
    renderResults();
  }

  function renderResults() {
    const rs = state.results;
    if (!rs.length) { location.hash = "#/scan"; return; }
    const order = { match: 0, possible: 1, none: 2 };
    const idx = rs.map((r, i) => i).sort((a, b) => order[rs[a].check.verdict] - order[rs[b].check.verdict]);
    view(`<section class="panel">
      <a class="back" href="#/">← ${esc(t("home"))}</a>
      <h1>${esc(t("resultsTitle"))}</h1>
      <p class="muted">${esc(t("resultsNote"))}${state.readBy ? " · " + esc(state.readBy) : ""}</p>
      <button class="btn ghost" id="say">🔊 ${esc(t("speak"))}</button>
      <div class="results">${idx.map((i) => card(rs[i], i)).join("")}</div>
      <section class="card save">
        <h2>${esc(t("saveTitle"))}</h2>
        <p>${esc(t("saveBody"))}</p>
        <form id="sf" class="form">
          <label>${esc(t("email"))}<input type="email" name="email" autocomplete="email" maxlength="120"></label>
          <label class="check"><input type="checkbox" name="consent" required> <span>${esc(t("consent"))}</span></label>
          <button class="btn primary xl wide" type="submit">${esc(t("saveBtn"))}</button>
        </form>
      </section>
      <a class="btn wide" href="#/scan">📷 ${esc(t("tryAgain"))}</a>
    </section>`);
    $("#say").addEventListener("click", sayResults);
    main.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => {
      const i = +b.dataset.edit;
      const nb = prompt(t("fBatch"), state.results[i].batch || "");
      if (nb !== null && nb.trim()) recheck(i, { batch: nb.trim() });
    }));
    main.querySelectorAll("[data-yes]").forEach((b) => b.addEventListener("click", () => {
      const i = +b.dataset.yes; recheck(i, { product: state.results[i].check.record.product });
    }));
    main.querySelectorAll("[data-no]").forEach((b) => b.addEventListener("click", () => b.closest(".ask").remove()));
    $("#sf").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const items = state.results.filter((r) => r.batch).map(({ product, batch, exp }) => ({ product, batch, exp }));
      try {
        const out = await api("/shelf", { method: "POST", body: { items, email: fd.get("email") || "", consent: !!fd.get("consent"), lang: state.lang } });
        const token = out.shelf + "." + out.key;
        const boxes = store.get("boxes", []).filter((b) => b !== token); boxes.unshift(token); store.set("boxes", boxes.slice(0, 5));
        state.justSaved = { link: out.link, email: out.email };
        location.hash = "#/box/" + token;
      } catch (err) { announce(err.message || t("errGeneric")); alert(err.message || t("errGeneric")); }
    });
    const worst = rs.find((r) => r.check.verdict === "match");
    announce(worst ? t("v_match") + ": " + (worst.product || worst.batch) : t("v_" + rs[0].check.verdict));
  }

  async function box(token) {
    const [id, key] = token.split(".");
    view(`<section class="panel"><div class="spinner" aria-hidden="true"></div></section>`);
    let data;
    try { data = await api(`/shelf/${encodeURIComponent(id)}?k=${encodeURIComponent(key || "")}`); }
    catch { view(`<section class="panel"><h1>${esc(t("boxTitle"))}</h1><p class="warn">${esc(t("boxMissing"))}</p><a class="btn" href="#/">${esc(t("home"))}</a></section>`); return; }
    await loadStats();
    const link = location.origin + "/#/box/" + token;
    const saved = state.justSaved; state.justSaved = null;
    state.results = data.items.map((it) => ({ ...it, src: "box" }));
    const when = data.last_checked ? new Date(data.last_checked * 1000).toLocaleString(state.lang + "-IN", { dateStyle: "medium", timeStyle: "short" }) : "—";
    view(`<section class="panel">
      <a class="back" href="#/">← ${esc(t("home"))}</a>
      <h1>${esc(t("boxTitle"))}</h1>
      ${saved ? `<div class="card ok"><h2>✅ ${esc(t("saved"))}</h2><p>${esc(t("savedBody"))}</p>
        ${saved.email === "sent" ? `<p>📧 ${esc(t("emailSent"))}</p>` : saved.email === "pending" || saved.email === "not_configured" ? `<p>📧 ${esc(t("emailPending"))}</p>` : ""}</div>` : ""}
      <div class="sharebar">
        <input class="mono linkbox" readonly value="${esc(link)}" aria-label="link">
        <button class="btn small" id="copy">${esc(t("copy"))}</button>
        <a class="btn small wa" target="_blank" rel="noopener" href="https://wa.me/?text=${encodeURIComponent(t("shareText") + " " + link)}">${esc(t("share"))}</a>
      </div>
      <p class="muted">${esc(t("boxChecked", { n: state.stats ? num(state.stats.batches) : "" }))} ${esc(t("lastList", { when }))}</p>
      <h2>${esc(t("alertsTitle"))}</h2>
      ${data.alerts.length ? data.alerts.map((a) => `<div class="alert">⛔ ${esc(a.record.product)} · ${esc(a.record.batch)} · ${esc(t("k_" + a.record.kind))} · ${esc(ym(a.record.report_month))}</div>`).join("") : `<p class="muted">${esc(t("noAlerts"))}</p>`}
      <div class="results">${state.results.map((r, i) => card(r, i, { remove: true })).join("")}</div>
      <details class="card"><summary>➕ ${esc(t("addMore"))}</summary>
        <form id="af" class="form">
          <label>${esc(t("fProduct"))}<input name="product" maxlength="80"></label>
          <label>${esc(t("fBatch"))}<input name="batch" required maxlength="30" class="mono" autocapitalize="characters"></label>
          <label>${esc(t("fExp"))}<input name="exp" maxlength="10"></label>
          <button class="btn primary" type="submit">${esc(t("addMore"))}</button>
        </form></details>
      <button class="btn ghost" id="say">🔊 ${esc(t("speak"))}</button>
    </section>`);
    $("#copy").addEventListener("click", async () => { try { await navigator.clipboard.writeText(link); } catch { $(".linkbox").select(); document.execCommand("copy"); } $("#copy").textContent = t("copied"); });
    $("#say").addEventListener("click", sayResults);
    main.querySelectorAll("[data-remove]").forEach((b) => b.addEventListener("click", async () => {
      await api(`/shelf/${id}/items/${b.dataset.remove}?k=${encodeURIComponent(key)}`, { method: "DELETE" }); box(token);
    }));
    main.querySelectorAll("[data-edit]").forEach((b) => b.disabled = true);
    $("#af").addEventListener("submit", async (e) => {
      e.preventDefault();
      await api(`/shelf/${id}/items?k=${encodeURIComponent(key)}`, { method: "POST", body: Object.fromEntries(new FormData(e.target)) });
      box(token);
    });
    // Live watch: while this page is open, re-check every 10 s; a new alert buzzes, speaks and re-renders.
    clearInterval(state.poll);
    const seen = data.alerts.length;
    state.poll = setInterval(async () => {
      if (!location.hash.includes(token)) { clearInterval(state.poll); return; }
      try {
        const fresh = await api(`/shelf/${encodeURIComponent(id)}?k=${encodeURIComponent(key)}`);
        if (fresh.alerts.length > seen) {
          clearInterval(state.poll);
          const a = fresh.alerts[fresh.alerts.length - 1];
          buzz([300, 120, 300, 120, 600]);
          await box(token);
          const banner = document.createElement("div");
          banner.className = "alert live"; banner.setAttribute("role", "alert");
          banner.textContent = "⛔ " + t("v_match") + ": " + a.record.product + " · " + a.record.batch;
          main.prepend(banner);
          speak(t("talkSay_match", { product: a.record.product, batch: String(a.record.batch).split("").join(" "), kind: t("k_" + a.record.kind) }));
        }
      } catch { /* keep polling */ }
    }, 10000);
  }

  function about() {
    const ins = state.insight;
    view(`<section class="panel prose">
      <a class="back" href="#/">← ${esc(t("home"))}</a>
      <h1>${esc(t("aboutTitle"))}</h1>
      <p>Every month the Central Drugs Standard Control Organisation (CDSCO) and state drug laboratories publish the batches of medicines that failed quality tests ("Not of Standard Quality"), or were found to be fake, wrongly labelled or adulterated. India has no binding law that forces these batches out of homes, and the lists are long tables that ordinary families never see.</p>
      <p>Stripwatch turns those tables into a searchable index${ins ? ` (${num(ins.records)} records from ${ins.months} monthly lists)` : ""} and keeps it up to date with a daily job. When you photograph your medicines, an AI model on Amazon Bedrock only transcribes the printed name, batch and dates. Whether a batch is on a list is decided by plain, tested rules: the batch code must match exactly (after removing spaces and dashes), and the medicine name or expiry must agree. Look-alike characters (O and 0, S and 5) only ever produce "possible match", never a confident answer.</p>
      <p><b>What Stripwatch cannot tell you:</b> whether a medicine is safe or genuine. "Not on any list" means only that the batch has not been reported. Never stop a prescribed medicine on your own; ask your chemist or doctor.</p>
      <p>Source code, data and method: <a href="https://github.com/hannielvinu/stripwatch" target="_blank" rel="noopener">github.com/hannielvinu/stripwatch</a></p>
    </section>`);
  }

  function presenter() {
    const boxes = store.get("boxes", []);
    view(`<section class="panel"><h1>Presenter</h1>
      <p class="muted">Replays a real, already-published government list through the alert loop, as the daily job does when a new list arrives.</p>
      <form id="pf" class="form">
        <label>Presenter token<input name="token" value="${esc(store.get("ptoken", ""))}" class="mono"></label>
        <label>List month (YYYY-MM)<input name="month" value="2026-10" class="mono"></label>
        <label>Box (optional; default: all boxes)<input name="shelf" value="${esc((boxes[0] || "").split(".")[0])}" class="mono"></label>
        <button class="btn primary xl wide">Replay this list now</button>
      </form><pre id="pout" class="muted"></pre></section>`);
    $("#pf").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = Object.fromEntries(new FormData(e.target)); store.set("ptoken", fd.token);
      const r = await fetch("/api/admin/replay", { method: "POST", headers: { "content-type": "application/json", "x-selftest-token": fd.token },
        body: JSON.stringify({ month: fd.month, shelf: fd.shelf || undefined }) });
      $("#pout").textContent = JSON.stringify(await r.json(), null, 1);
    });
  }

  // ------------------------------------------------------------------ router
  function route() {
    applyLang();
    const h = location.hash.replace(/^#\/?/, "");
    if (!h) return home();
    if (h === "scan") return scan(false);
    if (h === "talk") return scan(true);
    if (h === "type") return typeForm();
    if (h === "results") return renderResults();
    if (h === "about") return about();
    if (h === "presenter") return presenter();
    if (h.startsWith("box/")) return box(h.slice(4));
    if (h.startsWith("verified/")) {
      const ok = h.endsWith("ok");
      return view(`<section class="panel"><h1>${ok ? "✅" : "⚠️"}</h1><p class="lede">${esc(t(ok ? "verifiedOk" : "verifiedFail"))}</p><a class="btn" href="#/">${esc(t("home"))}</a></section>`);
    }
    home();
  }
  window.addEventListener("hashchange", route);
  route();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
})();
