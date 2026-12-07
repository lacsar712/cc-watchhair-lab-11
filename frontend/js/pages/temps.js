/* 钟表游丝校准台 · 温度补偿（watchhair-11 void2 · 温补席作废联读） */
(function () {
  "use strict";
  const api = "/api/temps";
  const title = "温度补偿";
  const $ = (id) => document.getElementById(id);

  function esc(v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[ch]);
  }
  function chip(text, kind) {
    return `<span class="chip ${kind || ""}">${esc(text)}</span>`;
  }

  async function loadVoidView() {
    const box = $("voidview-box");
    if (!box) return;
    const data = await WH.get("/api/temps/void-view");
    const items = data.items || [];
    const vcount = data.voided_count || 0;
    const head = `<div class="quota-totals">
      <div class="quota-tile"><b>${esc(items.length)}</b><span>温补联读行</span></div>
      <div class="quota-tile returned"><b>${esc(items.length - vcount)}</b><span>有效</span></div>
      <div class="quota-tile locked"><b>${esc(vcount)}</b><span>作废空</span></div>
    </div>`;
    if (!items.length) { box.innerHTML = head + '<p class="muted">暂无温补记录</p>'; return; }
    box.innerHTML = head + `<table id="voidview-table"><thead><tr>
      <th>temp_no</th><th>bal_no</th><th>comp_ppm</th><th>走字 rate</th>
      <th>检定签</th><th>签态</th><th>作废主账</th><th>温补读态</th></tr></thead><tbody>` +
      items.map((r) => {
        const voided = !!r.voided;
        return `<tr${voided ? ' class="row-voided"' : ""}>
          <td class="mono">${esc(r.temp_no)}</td>
          <td class="mono">${esc(r.bal_no)}</td>
          <td>${esc(r.comp_ppm)}</td>
          <td class="mono">${esc(r.rate_no || "—")}</td>
          <td class="mono">#${esc(r.cert_id || "—")} ${esc(r.cert_no || "")}
              ${r.cert_status ? `<div class="muted">${esc(r.cert_status)}${r.void_state && r.void_state !== "正常" ? " / " + esc(r.void_state) : ""}</div>` : ""}</td>
          <td>${r.seal_state === "熄" ? '<span class="seal-badge off">熄</span>' : '<span class="seal-badge lit">亮</span>'}</td>
          <td>${r.void_no ? `<span class="mono">${esc(r.void_no)}</span>` : '<span class="muted">—</span>'}</td>
          <td>${voided ? chip("作废空", "warn") : chip("有效", "ok")}</td>
        </tr>`;
      }).join("") + "</tbody></table>";
  }

  async function refresh() {
    const rows = await WH.get(api);
    WH.renderTable($("data-table"), rows.items || [], ["id", "status", "note"]);
    const sum = await WH.get(api + "/summary");
    $("summary-box").textContent = JSON.stringify(sum, null, 2);
    await loadVoidView().catch((e) => { $("voidview-box").textContent = "作废联读加载失败: " + e.message; });
  }

  function bind() {
    WH.wireChrome();
    $("btn-refresh").onclick = () => refresh().catch((e) => WH.flash(e, true));
    const vb = $("btn-voidview-refresh");
    if (vb) vb.onclick = () => loadVoidView().catch((e) => WH.flash(e, true));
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
