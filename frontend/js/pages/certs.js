/* 钟表游丝校准台 · 出厂检定签（watchhair-11 void2）
 * 三灯之一·签章席：作废同事务三写（熄签 + 双人复核边 + 原因码）。
 * 甲案 POST /api/certs/<id>/void（缺件 400 整笔撤回）；
 * 乙案 POST /api/certs/void-intents + .../promote（沉账/冻结/升正/归档）；
 * 联读 /api/certs/voids | void-intents | void-archive | void-reconcile。
 */
(function () {
  "use strict";
  const title = "出厂检定签";
  let canWrite = false;
  let certRows = [];

  const $ = (id) => document.getElementById(id);

  function esc(v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[ch]);
  }

  function chip(text, kind) {
    return `<span class="chip ${kind || ""}">${esc(text)}</span>`;
  }

  /* 带完整错误体的 JSON 请求（WH.post 会吞掉 missing 结构，作废钉项需要原文） */
  async function jsonFetch(method, url, body) {
    const r = await fetch(url, {
      method,
      credentials: "same-origin",
      headers: WH.headers({ "Content-Type": "application/json" }),
      body: body == null ? undefined : JSON.stringify(body),
    });
    let data = null;
    try { data = await r.json(); } catch (_) { data = { _raw: await r.text().catch(() => "") }; }
    return { status: r.status, data };
  }

  function pin(html, kind) {
    const box = $("void-pin");
    if (!box) return;
    box.classList.remove("hidden", "err", "ok", "info");
    box.classList.add(kind || "info");
    box.innerHTML = html;
  }
  function clearPin() {
    const box = $("void-pin");
    if (box) { box.classList.add("hidden"); box.innerHTML = ""; }
  }

  /* ------------------------------------------------------------ 签发列表 */
  function sealBadge(cert) {
    const off = cert && (cert.seal_state === "熄" || cert.status === "已作废");
    return `<span class="seal-badge ${off ? "off" : "lit"}">${off ? "熄" : "亮"}</span>`;
  }
  function voidStateChip(cert) {
    const vs = cert.void_state || "正常";
    if (vs === "已作废") return chip("作废完成", "warn");
    if (vs === "冻结待升正") return chip("冻结待升正", "warn");
    if (cert.status === "已作废") return chip("已作废", "warn");
    return chip("正常", "ok");
  }

  async function refreshCerts() {
    const data = await WH.get("/api/certs");
    certRows = data.items || [];
    const el = $("data-table");
    if (!certRows.length) { el.innerHTML = '<p class="muted">暂无数据</p>'; }
    else {
      el.innerHTML =
        '<table><thead><tr><th>id</th><th>cert_no</th><th>rate_no</th><th>seal_code</th>' +
        "<th>状态</th><th>签徽</th><th>作废态</th><th>操作</th></tr></thead><tbody>" +
        certRows.map((c) => {
          const dead = c.status === "已作废" || c.seal_state === "熄" || c.void_state === "已作废";
          return `<tr${dead ? ' class="row-voided"' : ""}>
            <td>${esc(c.id)}</td><td class="mono">${esc(c.cert_no)}</td>
            <td class="mono">${esc(c.rate_no)}</td><td class="mono">${esc(c.seal_code)}</td>
            <td>${esc(c.status)}</td><td>${sealBadge(c)}</td><td>${voidStateChip(c)}</td>
            <td>${dead
              ? '<span class="muted">已作废</span>'
              : `<button type="button" class="mini-btn" data-pick-cert="${c.id}"${canWrite ? "" : " disabled"}>选入作废口</button>`}</td>
          </tr>`;
        }).join("") + "</tbody></table>";
    }

    const sel = $("void-cert-select");
    const cur = sel.value;
    sel.innerHTML = certRows.length
      ? certRows.map((c) => {
          const dead = c.status === "已作废" || c.seal_state === "熄" || c.void_state === "已作废";
          return `<option value="${c.id}"${dead ? " disabled" : ""}>#${c.id} ${esc(c.cert_no)} · ${esc(c.status)} · 签${esc(c.seal_state || "亮")}${dead ? "（已作废）" : ""}</option>`;
        }).join("")
      : '<option value="">无可作废签</option>';
    if (cur && [...sel.options].some((o) => o.value === cur && !o.disabled)) sel.value = cur;
    else if (sel.options.length && !sel.options[0].disabled) sel.selectedIndex = 0;

    const sum = await WH.get("/api/certs/summary");
    $("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  /* 选中签时联查详情，把齐套清单钉在写口旁（监控点②：详情钉出缺项） */
  async function pinCertDetail(certId) {
    if (!certId) return;
    try {
      const d = await WH.get("/api/certs/void-detail?cert_id=" + encodeURIComponent(certId));
      const cl = d.checklist || {};
      const items = [
        `双人复核边：${cl.dual_review ? chip("齐（两人且不同）", "ok") : chip("缺复核人/同一人", "err")}`,
        `作废原因码：${cl.reason_code ? chip("齐", "ok") : chip("缺原因码", "err")}`,
      ].join("　");
      let extra = "";
      if (d.void) extra = `　正式作废主账 <b class="mono">${esc(d.void.void_no)}</b>（${esc(d.void.mode)}）`;
      else if (d.intent) extra = `　最近意图 <b class="mono">${esc(d.intent.intent_no)}</b> 状态=${esc(d.intent.state)}`;
      pin(`<div class="pin-title">签 #${esc(certId)} 作废凭证详情钉项</div><div class="pin-checks">${items}${extra}</div>`, "info");
    } catch (_) { /* 详情钉项失败不阻塞写口 */ }
  }

  /* ------------------------------------------------------------ 复核附页 */
  async function loadVoids() {
    const box = $("void-list");
    const data = await WH.get("/api/certs/voids");
    const items = data.items || [];
    if (!items.length) { box.innerHTML = '<p class="muted">暂无正式作废台账（齐套作废成功后在此落复核边与原因进度）</p>'; return; }
    box.innerHTML = items.map((v) => {
      const rv = v.review || {};
      const rs = v.reason || {};
      const c = v.cert || {};
      return `<div class="void-card">
        <div class="void-card-head">
          <b class="mono">${esc(v.void_no)}</b>
          ${chip(v.mode === "beta" ? "乙案·升正" : "甲案·原子", v.mode === "beta" ? "warn" : "ok")}
          ${chip("已落账", "ok")}
          <span class="muted">${esc(v.created_at || "")}</span>
        </div>
        <div class="void-grid">
          <div><span class="k">检定签</span> <span class="mono">${esc(v.cert_no)}</span> #${esc(v.cert_id)} / rate <span class="mono">${esc(v.rate_no)}</span>
            状态=${esc(c.status || v.status)} 签徽=${sealBadge(c)}</div>
          <div><span class="k">双人复核边</span> <span class="mono">${esc(rv.edge_kind || "双人复核")}</span>：
            甲 <b>${esc(rv.reviewer_a || v.reviewer_a)}</b> ／ 乙 <b>${esc(rv.reviewer_b || v.reviewer_b)}</b>
            ${rv.edge_token ? ` · token <span class="mono">${esc(String(rv.edge_token).slice(0, 12))}…</span>` : ""}</div>
          <div><span class="k">原因码</span> ${chip(rs.reason_code || v.reason_code || "", "warn")}
            <span class="muted">${esc(rs.reason_text || v.reason_text || "")}</span>
            ${rs.voucher_no ? `· 凭证 <span class="mono">${esc(rs.voucher_no)}</span>` : ""}</div>
          <div><span class="k">名额账</span> lock#${esc(v.quota_lock_id || "—")} → 已退回（void_id=#${esc(v.id)}）
            ${v.intent_no ? `· 来源意图 <span class="mono">${esc(v.intent_no)}</span>` : ""} · 经办 ${esc(v.actor || "")}</div>
        </div>
      </div>`;
    }).join("");
  }

  /* ------------------------------------------------------------ 乙案账册 */
  function intentStateChip(state) {
    if (state === "promoted") return chip("已升正", "ok");
    if (state === "archived") return chip("残作废·已归档", "err");
    return chip("冻结待升正", "warn");
  }

  async function loadIntents() {
    const box = $("intent-list");
    const data = await WH.get("/api/certs/void-intents");
    const items = data.items || [];
    if (!items.length) { box.innerHTML = '<p class="muted">暂无意图账册</p>'; return; }
    box.innerHTML = "<table><thead><tr><th>intent_no</th><th>签</th><th>状态</th><th>复核/原因</th><th>操作</th></tr></thead><tbody>" +
      items.map((i) => {
        const rc = i.reason_code || (() => { try { return JSON.parse(i.payload_json || "{}").reason_code || ""; } catch (_) { return ""; } })();
        return `<tr>
          <td class="mono">${esc(i.intent_no)}</td>
          <td class="mono">#${esc(i.cert_id)} ${esc(i.cert_no || "")}</td>
          <td>${intentStateChip(i.state)}${i.missing_json ? `<div class="muted">${esc(i.missing_json)}</div>` : ""}</td>
          <td>${esc(i.reviewer_a || "—")} / ${esc(i.reviewer_b || "—")}<br>${chip(rc || "无原因码", rc ? "warn" : "err")}</td>
          <td>${i.state === "pending"
            ? `<button type="button" class="mini-btn" data-promote="${esc(i.intent_no)}"${canWrite ? "" : " disabled"}>升正切换读集</button>`
            : (i.state === "promoted" ? `<span class="muted">void#${esc(i.void_id)}</span>` : '<span class="muted">禁止升正</span>')}</td>
        </tr>`;
      }).join("") + "</tbody></table>";
  }

  async function loadArchive() {
    const box = $("archive-list");
    const data = await WH.get("/api/certs/void-archive");
    const items = data.items || [];
    if (!items.length) { box.innerHTML = '<p class="muted">归档为空（残作废在此只读留存）</p>'; return; }
    box.innerHTML = "<table><thead><tr><th>archive_no</th><th>intent_no</th><th>签</th><th>残类</th><th>缺项</th></tr></thead><tbody>" +
      items.map((a) => `<tr>
        <td class="mono">${esc(a.archive_no)}</td>
        <td class="mono">${esc(a.intent_no)}</td>
        <td class="mono">#${esc(a.cert_id)} ${esc(a.cert_no || "")}</td>
        <td>${chip(a.residual_kind || "残作废", "err")}</td>
        <td>${esc(a.missing_zh || a.missing_json || "")}</td>
      </tr>`).join("") + "</tbody></table>";
  }

  /* ------------------------------------------------------------ 对账 */
  async function loadReconcile() {
    const box = $("reconcile-box");
    box.textContent = "对账中…";
    const rec = await WH.get("/api/certs/void-reconcile");
    const c = rec.counts || {};
    const countHtml = [
      ["正式作废主账", c.formal_voids], ["复核边", c.review_edges], ["原因凭证", c.reason_vouchers],
      ["待升正意图", c.intents_pending], ["归档意图", c.intents_archived], ["归档行", c.archive_rows],
      ["名额锁定", c.quota_locked], ["名额退回", c.quota_returned],
    ].map(([k, v]) => `<div class="rc-count"><b>${esc(v)}</b><span>${k}</span></div>`).join("");
    const bad = (rec.items || []).filter((it) => !it.ok);
    const detail = (rec.items || []).length
      ? rec.items.map((it) => `<li>${it.ok ? chip("平", "ok") : chip("不平", "err")} ` +
          `<span class="mono">#${esc(it.cert_id)} ${esc(it.void_no || "—")} ${esc(it.mode || "")}</span>` +
          (it.mismatches && it.mismatches.length ? `：${it.mismatches.map(esc).join("；")}` : "") + "</li>").join("")
      : '<li class="muted">暂无作废记录</li>';
    box.innerHTML =
      `<div class="rc-head">${rec.ok ? chip("账实对平 · 三灯齐绿", "ok") : chip("账实不符 · 存在挂红", "err")}</div>` +
      `<div class="rc-counts">${countHtml}</div><ul class="rc-items">${detail}</ul>`;
    return rec;
  }

  async function refreshBoards() {
    await Promise.all([loadVoids().catch((e) => { $("void-list").textContent = "附页加载失败: " + e.message; }),
      loadIntents().catch((e) => { $("intent-list").textContent = "账册加载失败: " + e.message; }),
      loadArchive().catch((e) => { $("archive-list").textContent = "归档加载失败: " + e.message; })]);
  }

  async function refreshAll() {
    await refreshCerts();
    await refreshBoards();
    try { await loadReconcile(); } catch (e) { $("reconcile-box").textContent = "对账失败: " + e.message; }
  }

  /* ------------------------------------------------------------ 写口动作 */
  function collectPayload() {
    const fd = new FormData($("void-form"));
    const certId = Number(fd.get("cert_id"));
    return {
      cert_id: certId,
      reviewer_a: String(fd.get("reviewer_a") || "").trim(),
      reviewer_b: String(fd.get("reviewer_b") || "").trim(),
      reason_code: String(fd.get("reason_code") || "").trim(),
      reason_text: String(fd.get("reason_text") || "").trim(),
    };
  }

  function renderIncomplete(errData, prefix) {
    const labels = errData.missing_labels && errData.missing_labels.length
      ? errData.missing_labels
      : (errData.missing || []).map((m) => (m === "dual_review" ? "双人复核边" : "作废原因码"));
    const chips = labels.map((l) => chip("缺：" + l, "err")).join("　");
    let extra = "";
    if (errData.archive_no) {
      extra = `<div class="pin-sub">乙案残作废已沉只读归档：<b class="mono">${esc(errData.archive_no)}</b>` +
        (errData.intent_no ? `（意图 <span class="mono">${esc(errData.intent_no)}</span>）` : "") +
        "；正式签未熄、名额仍锁。</div>";
    }
    pin(`<div class="pin-title">${prefix}作废不成立 · 整笔撤回（签徽未熄 / 名额未退）</div>
      <div class="pin-checks">${chips}</div>
      <div class="pin-sub">${esc(errData.error || "缺少双人复核边或原因码")}</div>${extra}`, "err");
    WH.flash("作废被拒：复核/原因不齐，整笔撤回", true);
  }

  async function submitAlpha(ev) {
    ev.preventDefault();
    const p = collectPayload();
    if (!p.cert_id) { pin('<div class="pin-title">请先选择检定签</div>', "err"); return; }
    const btn = $("btn-void-submit");
    btn.disabled = true;
    try {
      const { status, data } = await jsonFetch("POST", `/api/certs/${p.cert_id}/void`, p);
      if (status === 200 && data.ok) {
        clearPin();
        WH.flash(`甲案作废成立：${data.void_no || (data.void && data.void.void_no) || ""}（熄签+复核边+原因码同事务落账，名额已退回）`, false);
        $("void-form").reset();
        await refreshAll();
        return;
      }
      if (data.code === "VOID_INCOMPLETE") renderIncomplete(data, "甲案");
      else if (data.code === "VOID_CONFLICT") pin(`<div class="pin-title">并发冲突 · 该签已有作废路落成</div><div class="pin-sub">${esc(data.error)}</div>`, "err");
      else pin(`<div class="pin-title">作废写口拒绝（HTTP ${status}）</div><div class="pin-sub">${esc(data.error || JSON.stringify(data))}</div>`, "err");
      await refreshCerts();
    } catch (e) {
      pin(`<div class="pin-title">请求失败</div><div class="pin-sub">${esc(e.message)}</div>`, "err");
      WH.flash(e, true);
    } finally {
      btn.disabled = false;
    }
  }

  async function submitIntent() {
    const p = collectPayload();
    if (!p.cert_id) { pin('<div class="pin-title">请先选择检定签</div>', "err"); return; }
    const btn = $("btn-void-intent");
    btn.disabled = true;
    try {
      const { status, data } = await jsonFetch("POST", "/api/certs/void-intents", p);
      if (status === 200 && data.ok) {
        clearPin();
        WH.flash(`乙案意图已沉账并冻结：${data.intent.intent_no}（签仍亮、名额仍锁；请在账册点「升正切换读集」）`, false);
        await refreshAll();
        return;
      }
      if (data.code === "VOID_INCOMPLETE") renderIncomplete(data, "乙案");
      else if (data.code === "VOID_CONFLICT") pin(`<div class="pin-title">意图冲突</div><div class="pin-sub">${esc(data.error)}</div>`, "err");
      else pin(`<div class="pin-title">意图写口拒绝（HTTP ${status}）</div><div class="pin-sub">${esc(data.error || JSON.stringify(data))}</div>`, "err");
      await refreshBoards();
    } catch (e) {
      pin(`<div class="pin-title">请求失败</div><div class="pin-sub">${esc(e.message)}</div>`, "err");
      WH.flash(e, true);
    } finally {
      btn.disabled = false;
    }
  }

  async function promote(intentNo, btn) {
    if (btn) btn.disabled = true;
    try {
      const { status, data } = await jsonFetch("POST",
        `/api/certs/void-intents/${encodeURIComponent(intentNo)}/promote`, {});
      if (status === 200 && data.ok) {
        WH.flash(`升正完成：${data.void_no || (data.void && data.void.void_no) || intentNo}；走字/温补/签三席已改读作废集合`, false);
        clearPin();
        await refreshAll();
      } else {
        WH.flash(data.error || ("升正失败 HTTP " + status), true);
        pin(`<div class="pin-title">升正被拒（HTTP ${status}）</div><div class="pin-sub">${esc(data.error || JSON.stringify(data))}</div>`, "err");
        await refreshBoards();
      }
    } catch (e) {
      WH.flash(e, true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  /* ------------------------------------------------------------ 绑定 */
  function bind() {
    WH.wireChrome();
    $("btn-refresh").onclick = () => refreshAll().catch((e) => WH.flash(e, true));
    $("btn-reconcile").onclick = () => loadReconcile().catch((e) => WH.flash(e, true));
    $("void-form").addEventListener("submit", submitAlpha);
    $("btn-void-intent").onclick = () => submitIntent().catch((e) => WH.flash(e, true));

    $("void-cert-select").addEventListener("change", (e) => pinCertDetail(e.target.value));

    /* 列表内事件委托：选入作废口 / 升正 */
    $("data-table").addEventListener("click", (e) => {
      const pick = e.target.closest("[data-pick-cert]");
      if (pick) {
        $("void-cert-select").value = pick.dataset.pickCert;
        pinCertDetail(pick.dataset.pickCert);
        $("void-form-card").scrollIntoView({ behavior: "smooth", block: "center" });
        const a = $("void-form").querySelector('[name="reviewer_a"]');
        if (a && !a.disabled) a.focus();
      }
    });
    $("intent-list").addEventListener("click", (e) => {
      const b = e.target.closest("[data-promote]");
      if (b) promote(b.dataset.promote, b);
    });

    /* 既有通用写入表单 */
    $("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await WH.post("/api/certs", body);
        WH.flash(title + "已写入", false);
        e.target.reset();
        await refreshAll();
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

  async function start() {
    bind();
    try {
      await WH.boot(title);
      try { const me = await WH.get("/api/me"); canWrite = me && me.user && me.user.role === "dispatcher"; }
      catch (_) { canWrite = false; }
      await refreshAll();
      const sel = $("void-cert-select");
      if (sel && sel.value) pinCertDetail(sel.value);
    } catch (e) { WH.flash(e, true); }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
