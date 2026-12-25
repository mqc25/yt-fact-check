// Index page: render, filter and sort the review list from embedded JSON.
(function () {
  const dataEl = document.getElementById("data");
  if (dataEl) initIndex(JSON.parse(dataEl.textContent));
  decorateReport();
  openTarget();
  window.addEventListener("hashchange", openTarget);
  document.querySelectorAll(".jump a").forEach((a) => a.addEventListener("click", () => openTarget(a.hash)));
  if (location.protocol.startsWith("http")) {
    setInterval(refresh, 15000);
    document.addEventListener("visibilitychange", refresh);
  }

  // Open the summary box that a link points to: browsers scroll to a closed one without opening it.
  function openTarget(hash) {
    const id = (typeof hash === "string" ? hash : location.hash).slice(1);
    const box = /^(summary|detail)$/.test(id) && document.getElementById(id);
    if (box) box.open = true;
  }

  // Reload an open page when the server has a newer one (the site is rebuilt when the review data changes).
  async function refresh() {
    if (document.hidden || /^(INPUT|SELECT)$/.test(document.activeElement?.tagName)) return;
    try {
      const r = await fetch(location.pathname, { method: "HEAD", cache: "no-store" });
      const newest = r.ok && r.headers.get("Last-Modified");
      if (!newest || new Date(newest) <= new Date(document.lastModified)) return;
      if (sessionStorage.getItem("reloaded") === location.pathname + newest) return; // once per version
      sessionStorage.setItem("reloaded", location.pathname + newest);
      location.reload();
    } catch { /* server unreachable: try again next time */ }
  }

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  // Exact accuracy (rubric v4) uses the cutoffs where v3's rounding to 0.5 flipped: 3.75 and 2.75.
  function lvl(x, acc) { const [hi, mid] = acc ? [3.75, 2.75] : [4, 3]; return x == null ? "" : x >= hi ? "hi" : x >= mid ? "mid" : "lo"; }
  function pill(label, x, suffix) {
    return `<span class="pill ${suffix ? "" : lvl(x, label === "Acc")}">${label} <b>${x == null ? "NA" : x + (suffix || "")}</b></span>`;
  }
  function mini(c) {
    if (!c.total) return "";
    const keys = [["ok", "✅"], ["imprecise", "🟡"], ["wrong", "❌"], ["unverifiable", "❓"]];
    const segs = keys.filter(([k]) => c[k]).map(([k]) => `<span class="seg ${k}" style="flex:${c[k]}"></span>`).join("");
    const lg = keys.filter(([k]) => c[k]).map(([k, m]) => `<span>${m} ${c[k]}</span>`).join("");
    return `<div class="mini"><div class="cbar">${segs}</div><div class="legend">${lg}</div></div>`;
  }

  function initIndex(items) {
    const q = document.getElementById("q"), fv = document.getElementById("fv"),
      fc = document.getElementById("fc"), sort = document.getElementById("sort"),
      list = document.getElementById("list"), count = document.getElementById("count");
    const params = new URLSearchParams(location.hash.slice(1));
    q.value = params.get("q") || ""; fv.value = params.get("v") || "";
    fc.value = params.get("c") || ""; sort.value = params.get("s") || "reviewed";

    const sorters = {
      reviewed: (a, b) => b.reviewed.localeCompare(a.reviewed) || b.seq - a.seq,
      upload: (a, b) => b.upload.localeCompare(a.upload),
      acc: (a, b) => (b.acc ?? -1) - (a.acc ?? -1),
      "acc-": (a, b) => (a.acc ?? 99) - (b.acc ?? 99),
      ai: (a, b) => (b.ai ?? -1) - (a.ai ?? -1),
      bal: (a, b) => (a.bal ?? 99) - (b.bal ?? 99), // reviews from before rubric v5 have none: last
      wrong: (a, b) => b.claims.wrong - a.claims.wrong,
    };
    ["acc_core", "acc_precision", "acc_framing", "acc_sourcing"].forEach((k) => {
      sorters[k] = (a, b) => (a.subs[k] ?? 99) - (b.subs[k] ?? 99);
    });
    function subline(s) {
      if (!s || Object.values(s).every((x) => x == null)) return "";
      const f = (x) => (x == null ? "–" : x);
      return `<div class="subline">core ${f(s.acc_core)} · precision ${f(s.acc_precision)} · framing ${f(s.acc_framing)} · sourcing ${f(s.acc_sourcing)}</div>`;
    }

    function render() {
      const term = q.value.trim().toLowerCase();
      const rows = items
        .filter((it) => !fv.value || it.verdict === fv.value)
        .filter((it) => !fc.value || it.channel === fc.value)
        .filter((it) => !term || [it.title, it.channel, it.topic, it.note].join(" ").toLowerCase().includes(term))
        .sort(sorters[sort.value]);
      count.textContent = `${rows.length} of ${items.length}`;
      list.innerHTML = rows.length ? rows.map((it) => `
        <a class="row ${it.vclass}" href="v/${encodeURIComponent(it.id)}.html">
          <img src="https://i.ytimg.com/vi/${esc(it.id)}/mqdefault.jpg" alt="" loading="lazy">
          <div>
            <h3>${esc(it.title)}</h3>
            <div class="sub">${esc(it.channel)} · ${esc(it.upload)} · ${esc(it.duration)} · ${esc(it.topic)}${it.summary ? ' <span class="has-summary">Summary</span>' : ""}</div>
            <div class="note">${esc(it.note)}</div>
          </div>
          <div class="right">
            <span class="badge ${it.vclass}">${esc(it.verdict)}${it.rev !== "0" ? " · rev " + esc(it.rev) : ""}</span>
            <div class="pills">${pill("Acc", it.acc)}${it.bal == null ? "" : pill("Bal", it.bal)}${pill("Auth", it.auth)}${pill("Nov", it.nov)}${pill("AI", it.ai, "%")}</div>
            ${subline(it.subs)}
            ${mini(it.claims)}
          </div>
        </a>`).join("") : `<div class="empty">No reviews match.</div>`;
      const h = new URLSearchParams();
      if (q.value) h.set("q", q.value); if (fv.value) h.set("v", fv.value);
      if (fc.value) h.set("c", fc.value); if (sort.value !== "reviewed") h.set("s", sort.value);
      history.replaceState(null, "", h.toString() ? "#" + h : location.pathname);
    }
    [q, fv, fc, sort].forEach((el) => el.addEventListener("input", render));
    render();
  }

  // Report pages: wrap tables for scrolling, tint claim rows by verdict.
  function decorateReport() {
    document.querySelectorAll('.report a[href^="http"]').forEach((a) => {
      a.target = "_blank"; a.rel = "noopener";
      a.classList.add("ext");
    });
    document.querySelectorAll(".report table").forEach((t) => {
      const w = document.createElement("div"); w.className = "tablewrap";
      t.parentNode.insertBefore(w, t); w.appendChild(t);
      const heads = [...t.querySelectorAll("th")].map((th) => th.textContent.trim().toLowerCase());
      const vi = heads.indexOf("verdict"), ci = heads.indexOf("core?");
      if (vi < 0) return;
      t.querySelectorAll("tbody tr").forEach((tr) => {
        const v = tr.children[vi]?.textContent || "";
        if (v.includes("✅")) tr.classList.add("c-ok");
        else if (v.includes("🟡")) tr.classList.add("c-imprecise");
        else if (v.includes("❌")) tr.classList.add("c-wrong");
        if (ci >= 0 && /core/i.test(tr.children[ci]?.textContent || "")) tr.classList.add("c-core");
      });
    });
  }
})();
