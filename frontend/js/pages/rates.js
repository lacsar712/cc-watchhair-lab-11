/* 钟表游丝校准台 · 走时走字（watchhair-11 void2 · 走字席） */
(function () {
  "use strict";
  const api = "/api/rates";
  const title = "走时走字";
  const $ = (id) => document.getElementById(id);

  function esc(v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[ch]);
  }
  function chip(text, kind) {
    return `<span class="chip ${kind || ""}">${esc(text)}</span>`;
  }

  async function loadQuota() {
    const box = $("quota-box");
    if (!box) return;
    const q = await WH.get("/api/rates/quota");
    const t = q.totals || { locked: 0, returned: 0 };
    const rows = q.items || [];
    const tiles = `<div class="quota-totals">
      <div class="quota-tile locked"><b>${esc(t.locked)}</b><span>名额锁定中</span></div>
      <div class="quota-tile returned"><b>${esc(t.returned)}</b><span>作废已退回</span></div>
      <div class="quota-tile"><b>${esc(rows.length)}</b><span>锁账总行</span></div>
    </div>`;
    if (!rows.length) {
      box.innerHTML = tiles + '<p class="muted">暂无走字名额锁（检定签签发后在此锁名额）</p>';
      return;
    }
    const table = `<table id="quota-table"><thead><tr>
      <th>lock#</th><th>rate_no</th><th>cert</th><th>锁态</th><th>签态</th>
      <th>作废主账</th><th>锁定时间</th><th>退回时间</th></tr></thead><tbody>` +
      rows.map((r) => {
        const locked = r.quota_state === "locked";
        const sealOff = r.seal_state === "熄" || r.cert_status === "已作废";
        return `<tr${locked ? "" : ' class="row-voided"'}>
          <td>${esc(r.lock_id)}</td>
          <td class="mono">${esc(r.rate_no)}</td>
          <td class="mono">#${esc(r.cert_id)} ${esc(r.cert_no || "")}</td>
          <td>${locked ? chip("locked 锁定", "warn") : chip("returned 已退回", "ok")}</td>
          <td>${sealOff ? '<span class="seal-badge off">熄</span>' : '<span class="seal-badge lit">亮</span>'}
              ${r.void_state && r.void_state !== "正常" ? chip(r.void_state, "warn") : ""}</td>
          <td>${r.void_no ? `<span class="mono">${esc(r.void_no)}</span> ${chip(r.void_mode || "", r.void_mode === "beta" ? "warn" : "ok")} → void#${esc(r.quota_void_id)}` : '<span class="muted">—</span>'}</td>
          <td class="mono">${esc(r.locked_at || "")}</td>
          <td class="mono">${esc(r.returned_at || "—")}</td>
        </tr>`;
      }).join("") + "</tbody></table>";
    box.innerHTML = tiles + table;
  }

  async function refresh() {
    const rows = await WH.get(api);
    WH.renderTable($("data-table"), rows.items || [], ["id", "status", "note"]);
    const sum = await WH.get(api + "/summary");
    $("summary-box").textContent = JSON.stringify(sum, null, 2);
    await loadQuota().catch((e) => { $("quota-box").textContent = "名额账加载失败: " + e.message; });
  }

  function bind() {
    WH.wireChrome();
    $("btn-refresh").onclick = () => refresh().catch((e) => WH.flash(e, true));
    const qb = $("btn-quota-refresh");
    if (qb) qb.onclick = () => loadQuota().catch((e) => WH.flash(e, true));
    $("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await WH.post(api, body);
        WH.flash(title + "已写入", false);
        e.target.reset();
        await refresh();
      } catch (ex) { WH.flash(ex, true); }
    };
    $("btn-cross").onclick = async () => {
      try {
        const ref = $("cross-ref").value.trim();
        const out = await WH.get("/api/gate/snapshot?ref=" + encodeURIComponent(ref));
        $("cross-out").textContent = JSON.stringify(out, null, 2);
        WH.renderReadiness($("readiness-box"), out.readiness);
      } catch (ex) { WH.flash(ex, true); }
    };
  }
  function start() {
    bind();
    setTimeout(async () => {
      try { await WH.boot(title); await refresh(); }
      catch (e) { WH.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
