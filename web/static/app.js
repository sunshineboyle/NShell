(() => {
  "use strict";

  const state = {
    appVersion: "1.0.0",
    defaultUpdateRepo: "",
    settings: {},
    connections: [],
    snippets: [],
    highlightRules: [],
    trustedHosts: [],
    uiThemes: {},
    terminalThemes: {},
    logDir: "",
    selectedHostGroup: "全部",
    selectedSnippetGroup: "全部",
    hostViewMode: "card", // "card" | "table"
    activeTabId: "hosts", // "hosts" | session_id
    broadcastEnabled: false,
    sessions: new Map(),
  };

  const SVG_DIR = `<svg class="file-ico dir" viewBox="0 0 16 16" width="14" height="14" fill="currentColor"><path d="M1.8 3.2A1.2 1.2 0 0 1 3 2h3.1c.4 0 .77.2 1 .52l.65.98H13A1.2 1.2 0 0 1 14.2 4.7v7.5A1.2 1.2 0 0 1 13 13.4H3a1.2 1.2 0 0 1-1.2-1.2V3.2z"/></svg>`;
  const SVG_FILE = `<svg class="file-ico" viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"><path d="M3.2 2h6.2l3.4 3.4V14H3.2V2z"/><path d="M9.2 2v3.6h3.6"/></svg>`;
  const SVG_HOSTS = `<svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.45" stroke-linejoin="round"><rect x="2.2" y="2.2" width="4.6" height="4.6" rx="1"/><rect x="9.2" y="2.2" width="4.6" height="4.6" rx="1"/><rect x="2.2" y="9.2" width="4.6" height="4.6" rx="1"/><rect x="9.2" y="9.2" width="4.6" height="4.6" rx="1"/></svg>`;
  const SVG_ALL = `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.45" stroke-linejoin="round"><rect x="2.2" y="2.6" width="11.6" height="4.4" rx="1.2"/><rect x="2.2" y="9" width="11.6" height="4.4" rx="1.2"/><circle cx="4.8" cy="4.8" r="0.8" fill="currentColor" stroke="none"/><circle cx="4.8" cy="11.2" r="0.8" fill="currentColor" stroke="none"/></svg>`;
  const SVG_STAR = `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"><path d="M8 2.1l1.75 3.6 3.95.58-2.85 2.78.68 3.94L8 11.14 4.47 13l.68-3.94L2.3 6.28l3.95-.58L8 2.1z"/></svg>`;
  const SVG_PLAY = `<svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"><path d="M4.6 3.2L12.4 8l-7.8 4.8V3.2z"/></svg>`;
  const SVG_EDIT = `<svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.45" stroke-linecap="round" stroke-linejoin="round"><path d="M11.3 2.5l2.2 2.2-7.8 7.8-2.9.7.7-2.9 7.8-7.8z"/></svg>`;
  const SVG_MORE = `<svg viewBox="0 0 16 16" width="13" height="13" fill="currentColor"><circle cx="3.5" cy="8" r="1.15"/><circle cx="8" cy="8" r="1.15"/><circle cx="12.5" cy="8" r="1.15"/></svg>`;

  const BADGE_PALETTE = ["#5E6AD2", "#10B981", "#0EA5E9", "#F59E0B", "#8B5CF6", "#EC4899"];
  const GROUP_COLORS = ["#EC4899", "#0EA5E9", "#F59E0B", "#8B5CF6", "#10B981", "#6366F1"];

  function hashStr(str) {
    let h = 0;
    for (let i = 0; i < str.length; i++) h = ((h << 5) - h + str.charCodeAt(i)) | 0;
    return Math.abs(h);
  }

  function pickHostBadge(p) {
    const raw = (p.name || p.host || "SH").trim();
    let code = "SH";
    if (/^\d{1,3}(?:\.\d{1,3}){3}$/.test(raw)) {
      const last = raw.split(".").pop();
      code = last.length <= 2 ? `.${last}` : last.slice(0, 3);
    } else {
      const ascii = raw.replace(/[^A-Za-z0-9]/g, "");
      code = ascii.length >= 2 ? ascii.slice(0, 2).toUpperCase() : (raw.slice(0, 2) || "SH");
    }
    const color = BADGE_PALETTE[hashStr(p.id || raw) % BADGE_PALETTE.length];
    return { code, color };
  }

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  const escHtml = (s) =>
    String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");

  function toast(msg, isErr = false) {
    const root = $("#toastRoot");
    const el = document.createElement("div");
    el.className = "toast" + (isErr ? " err" : "");
    el.textContent = msg;
    root.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transition = "opacity 0.22s";
      setTimeout(() => el.remove(), 240);
    }, isErr ? 4200 : 2500);
  }

  function setStatus(msg) {
    const el = $("#statusMessage");
    if (el) el.textContent = msg;
  }

  async function api(url, opts = {}) {
    const init = {
      method: opts.method || "GET",
      headers: opts.headers ? { ...opts.headers } : {},
      credentials: "same-origin",
    };
    if (opts.body !== undefined) {
      if (opts.body instanceof FormData) {
        init.body = opts.body;
      } else {
        init.headers["Content-Type"] = "application/json";
        init.body = JSON.stringify(opts.body);
      }
    }
    const resp = await fetch(url, init);
    if (resp.status === 401) {
      showAuthOverlay();
      throw new Error("请先验证访问口令");
    }
    const ct = resp.headers.get("content-type") || "";
    const data = ct.includes("application/json") ? await resp.json() : await resp.text();
    if (!resp.ok) {
      const detail = typeof data === "object" && data?.detail ? data.detail : String(data || "请求失败");
      throw new Error(detail);
    }
    return data;
  }

  /* ---------- 主题引擎（与桌面版 6 套旗舰皮肤令牌 100% 同步） ---------- */

  function applyUITheme(themeKey) {
    let key = themeKey;
    if (key === "warm_light") key = "light";
    if (key === "forest_ui") key = "emerald";
    const t = state.uiThemes[key] || state.uiThemes.dark;
    if (!t) return;
    const isDark = t.is_dark === "1";
    const root = document.documentElement.style;
    const map = {
      "--bg": t.bg,
      "--chrome": t.chrome || t.rail,
      "--sidebar": t.sidebar || t.surface_alt,
      "--surface": t.surface,
      "--surface-2": t.surface_2 || t.card_hover,
      "--card": t.card || t.surface,
      "--card-hover": t.card_hover,
      "--input-bg": t.input_bg,
      "--border": t.border,
      "--border-strong": t.border_strong || t.border,
      "--text": t.text,
      "--text-strong": t.text_strong,
      "--muted": t.muted,
      "--subtle": t.subtle || t.muted,
      "--sep": t.sep || t.border_strong,
      "--badge-bg": t.badge_bg || t.pill_bg,
      "--badge-border": t.badge_border || t.border,
      "--badge-val": t.badge_val || t.text_strong,
      "--badge-unit": t.badge_unit || t.muted,
      "--accent": t.accent,
      "--accent-hover": t.accent_hover,
      "--accent-soft": t.accent_soft,
      "--accent-border": t.accent_border,
      "--accent-text": t.accent_text,
      "--cta-bg": t.cta_bg || t.accent,
      "--cta-fg": t.cta_fg || "#FFFFFF",
      "--cta-hover": t.cta_hover || t.accent_hover,
      "--cta-pressed": t.cta_pressed || t.accent,
      "--online": t.online || "#34D399",
      "--online-soft": t.online_soft || "rgba(52, 211, 153, 0.14)",
      "--btn-bg": t.btn_bg || t.surface,
      "--btn-hover": t.btn_hover || t.card_hover,
      "--btn-pressed": t.btn_pressed || t.surface,
      "--icon-color": t.icon_color || t.muted,
      "--icon-active": t.icon_active || t.text_strong,
      "--warn-bg": isDark ? "rgba(245,158,11,0.14)" : "#FEF3C7",
      "--warn-fg": isDark ? "#FBBF24" : "#B45309",
      "--danger-bg": isDark ? "rgba(239,68,68,0.14)" : "#FEE2E2",
      "--danger-fg": isDark ? "#F87171" : "#DC2626",
      "--danger-border": isDark ? "rgba(239,68,68,0.36)" : "#FCA5A5",
    };
    for (const [k, v] of Object.entries(map)) {
      if (v !== undefined) root.setProperty(k, v);
    }
  }

  function getTerminalThemeObj(themeKey) {
    const key = themeKey && state.terminalThemes[themeKey] ? themeKey : (state.settings.default_term_theme || "night");
    const raw = state.terminalThemes[key] || state.terminalThemes.night || {};
    const { label, ...xtermTheme } = raw;
    return xtermTheme;
  }

  /* ---------- 口令鉴权 ---------- */

  function showAuthOverlay() {
    $("#authOverlay").classList.remove("hidden");
    setTimeout(() => $("#inpAuthPwd").focus(), 40);
  }

  async function submitAuth() {
    const pwd = $("#inpAuthPwd").value.trim();
    const errEl = $("#authErr");
    errEl.classList.add("hidden");
    try {
      await api("/api/auth/login", { method: "POST", body: { password: pwd } });
      $("#authOverlay").classList.add("hidden");
      await bootstrap();
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  }

  /* ---------- 初始化加载 ---------- */

  async function bootstrap() {
    const data = await api("/api/bootstrap");
    state.appVersion = data.app_version || "1.0.0";
    state.defaultUpdateRepo = data.default_update_repo || "";
    state.settings = data.settings;
    state.connections = data.connections || [];
    state.snippets = data.snippets || [];
    state.highlightRules = data.highlight_rules || [];
    state.trustedHosts = data.trusted_hosts || [];
    state.uiThemes = data.ui_themes || {};
    state.terminalThemes = data.terminal_themes || {};
    state.logDir = data.log_dir || "";

    applyUITheme(state.settings.ui_theme);
    renderTabs();
    renderHostsPage();
    renderSnippetsDrawer();
    updateStatusMetrics();

    for (const s of data.active_sessions || []) {
      if (!state.sessions.has(s.session_id)) {
        mountSessionView(s, false);
      }
    }
    renderTabs();
    renderHostsPage();
  }

  function getOnlineSessions() {
    return Array.from(state.sessions.values()).filter((s) => s.connected);
  }

  function getOnlineProfileIds() {
    const ids = new Set();
    for (const s of state.sessions.values()) {
      if (s.connected && s.profile_id) ids.add(s.profile_id);
    }
    return ids;
  }

  function updateStatusMetrics() {
    const el = $("#statusMetrics");
    if (state.activeTabId === "hosts") {
      el.textContent = `主机 ${state.connections.length} 台 · 在线 ${getOnlineSessions().length} 台`;
    } else {
      const s = state.sessions.get(state.activeTabId);
      el.textContent = s ? `${s.username}@${s.host}:${s.port} · ${s.connected ? "已连接" : "已断开"}` : "";
    }
  }

  /* ---------- 顶栏胶囊标签页（与桌面版 QTabBar 一致） ---------- */

  function renderTabs() {
    const list = $("#tabList");
    list.innerHTML = "";

    const hostTab = document.createElement("div");
    hostTab.className = "tab-item" + (state.activeTabId === "hosts" ? " active" : "");
    hostTab.innerHTML = `${SVG_HOSTS}<span class="tab-title">主机库</span>`;
    hostTab.addEventListener("click", () => switchTab("hosts"));
    list.appendChild(hostTab);

    for (const s of state.sessions.values()) {
      const tab = document.createElement("div");
      tab.className = "tab-item" + (state.activeTabId === s.session_id ? " active" : "");
      tab.innerHTML = `
        <span class="tab-dot ${s.connected ? "online" : "offline"}"></span>
        <span class="tab-title">${escHtml(s.name)}</span>
        <button class="tab-close" title="关闭会话（支持鼠标中键关闭）">×</button>
      `;
      tab.addEventListener("click", (e) => {
        if (e.target.closest(".tab-close")) return;
        switchTab(s.session_id);
      });
      tab.addEventListener("auxclick", (e) => {
        if (e.button === 1) closeSessionTab(s.session_id);
      });
      $(".tab-close", tab).addEventListener("click", (e) => {
        e.stopPropagation();
        closeSessionTab(s.session_id);
      });
      list.appendChild(tab);
    }
  }

  function switchTab(tabId) {
    state.activeTabId = tabId;
    const isHosts = tabId === "hosts";
    $("#hostsPage").classList.toggle("hidden", !isHosts);
    $("#sessionsHost").classList.toggle("hidden", isHosts);

    for (const s of state.sessions.values()) {
      const active = s.session_id === tabId;
      s.el.classList.toggle("hidden", !active);
      if (active) {
        setTimeout(() => {
          s.fitAll();
          s.focusPrimary();
        }, 30);
      }
    }
    renderTabs();
    updateStatusMetrics();
  }

  /* ---------- 主机控制台（212px Vault 左侧栏 + 悬停卡片 / 紧凑表格双视图） ---------- */

  function renderHostsPage() {
    const onlineIds = getOnlineProfileIds();
    const total = state.connections.length;
    const onlineCnt = state.connections.filter((c) => onlineIds.has(c.id)).length;
    const pinnedCnt = state.connections.filter((c) => c.pinned).length;

    const groupCounts = new Map();
    for (const c of state.connections) {
      const g = c.group || "默认分组";
      groupCounts.set(g, (groupCounts.get(g) || 0) + 1);
    }
    const groupNames = Array.from(groupCounts.keys()).sort((a, b) => a.localeCompare(b, "zh"));
    const validKeys = new Set(["全部", "当前在线", "置顶常用", ...groupNames]);
    if (!validKeys.has(state.selectedHostGroup)) state.selectedHostGroup = "全部";

    const addVaultBtn = (container, key, label, count, slotHtml) => {
      const btn = document.createElement("button");
      btn.className = "vault-nav-btn" + (state.selectedHostGroup === key ? " active" : "");
      btn.innerHTML = `<span class="vault-slot">${slotHtml}</span><span class="vault-label">${escHtml(label)}</span><span class="vault-count">${count}</span>`;
      btn.addEventListener("click", () => {
        state.selectedHostGroup = key;
        renderHostsPage();
      });
      container.appendChild(btn);
    };

    const viewsWrap = $("#vaultViews");
    viewsWrap.innerHTML = "";
    addVaultBtn(viewsWrap, "全部", "全部主机", total, SVG_ALL);
    addVaultBtn(viewsWrap, "当前在线", "当前在线", onlineCnt, `<span class="vault-dot" style="background:var(--online);"></span>`);
    addVaultBtn(viewsWrap, "置顶常用", "置顶常用", pinnedCnt, SVG_STAR);

    const groupsWrap = $("#vaultGroups");
    groupsWrap.innerHTML = "";
    groupNames.forEach((g, idx) => {
      const color = GROUP_COLORS[idx % GROUP_COLORS.length];
      addVaultBtn(groupsWrap, g, g, groupCounts.get(g) || 0, `<span class="vault-dot" style="background:${color};"></span>`);
    });

    const kw = ($("#inpHostSearch").value || "").trim().toLowerCase();
    const nameById = new Map(state.connections.map((c) => [c.id, c.name || c.host]));
    const filtered = state.connections.filter((p) => {
      const isOnline = onlineIds.has(p.id);
      if (state.selectedHostGroup === "置顶常用" && !p.pinned) return false;
      if (state.selectedHostGroup === "当前在线" && !isOnline) return false;
      if (!["全部", "置顶常用", "当前在线"].includes(state.selectedHostGroup) && (p.group || "默认分组") !== state.selectedHostGroup) return false;
      const hay = `${p.name} ${p.group} ${p.host} ${p.username} ${p.remark}`.toLowerCase();
      return !kw || hay.includes(kw);
    });

    const titleMap = { 全部: "全部主机", 当前在线: "当前在线", 置顶常用: "置顶常用" };
    $("#hostsTitle").textContent = titleMap[state.selectedHostGroup] || state.selectedHostGroup;
    $("#hostsStatsPill").innerHTML = `<span class="badge-dot"></span><span class="badge-val">${filtered.length}</span><span class="badge-unit">台</span>`;

    const wrap = $("#hostsGridWrap");
    wrap.innerHTML = "";

    if (!filtered.length) {
      wrap.innerHTML = `
        <div class="empty-card">
          <div class="section-title">${kw ? "未找到匹配的服务器主机" : "当前视图暂无主机"}</div>
          <div class="muted-text">点击左侧「+ 新建主机」或按 Ctrl+K 快速输入 user@ip 连接</div>
          <div class="row-actions" style="margin-top:6px;">
            <button id="emptyNewHost" class="btn btn-cta">+ 新建主机</button>
            <button id="emptyQuick" class="btn">快速临时连接</button>
          </div>
        </div>`;
      $("#emptyNewHost", wrap)?.addEventListener("click", () => openConnectionModal());
      $("#emptyQuick", wrap)?.addEventListener("click", () => openConnectionModal(null, true));
      return;
    }

    if (state.hostViewMode === "table") {
      const box = document.createElement("div");
      box.className = "hosts-table-card";
      box.innerHTML = `
        <table class="hosts-table">
          <thead>
            <tr><th>主机名称</th><th>连接地址</th><th>分组 / 跳板</th><th>认证</th><th>操作</th></tr>
          </thead>
          <tbody></tbody>
        </table>
      `;
      const tbody = $("tbody", box);
      for (const p of filtered) {
        const online = onlineIds.has(p.id);
        const jumpName = p.jump_host_id ? (nameById.get(p.jump_host_id) || "") : "";
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td>
            <div class="row-actions" style="gap:8px;">
              <span class="tab-dot ${online ? "online" : ""}"></span>
              <span class="mono-strong">${escHtml(p.name)}</span>
              ${online ? '<span class="pill pill-online">在线</span>' : ""}
            </div>
          </td>
          <td class="mono-muted" style="color:var(--text);">${escHtml(p.username)}@${escHtml(p.host)}:${p.port}</td>
          <td>
            <span class="pill">${escHtml(p.group || "默认分组")}</span>
            ${jumpName ? `<span class="pill pill-accent">跳板: ${escHtml(jumpName)}</span>` : ""}
          </td>
          <td><span class="pill">${p.auth_type === "private_key" ? "私钥" : "密码"}</span></td>
          <td>
            <div class="row-actions">
              <button class="btn btn-mini-primary" data-a="conn">${online ? "进入" : "连接"}</button>
              <button class="btn btn-ghost" data-a="edit">编辑</button>
              <button class="btn btn-ghost" data-a="more">···</button>
            </div>
          </td>
        `;
        tr.addEventListener("dblclick", () => connectOrFocusProfile(p));
        $('[data-a="conn"]', tr).addEventListener("click", (e) => { e.stopPropagation(); connectOrFocusProfile(p); });
        $('[data-a="edit"]', tr).addEventListener("click", (e) => { e.stopPropagation(); openConnectionModal(p, false); });
        $('[data-a="more"]', tr).addEventListener("click", (e) => { e.stopPropagation(); showHostMoreMenu(e.currentTarget, p); });
        tbody.appendChild(tr);
      }
      wrap.appendChild(box);
      return;
    }

    // 卡片视图（与桌面版 HostCard 100% 同源：Monogram 徽章 + 悬停显操作 + 底部分隔线）
    const grid = document.createElement("div");
    grid.className = "cards-grid";
    for (const p of filtered) {
      const online = onlineIds.has(p.id);
      const jumpName = p.jump_host_id ? (nameById.get(p.jump_host_id) || "") : "";
      const { code, color } = pickHostBadge(p);
      const metaParts = [p.group || "默认分组"];
      if (p.remark) metaParts.push(p.remark);

      const card = document.createElement("div");
      card.className = "host-card";
      card.innerHTML = `
        <div class="card-head">
          <div class="host-monogram" style="background:${color}22;color:${color};border:1px solid ${color}40;">
            ${escHtml(code)}
            ${online ? '<span class="online-ring" title="当前在线"></span>' : ""}
          </div>
          <div class="card-id-col">
            <div class="card-name" title="${escHtml(p.name)}">${escHtml(p.name)}</div>
            <div class="card-addr" title="${escHtml(p.username)}@${escHtml(p.host)}:${p.port}">${escHtml(p.username)}@${escHtml(p.host)}:${p.port}</div>
          </div>
          <div class="card-hover-actions">
            <button class="icon-btn-sm" data-a="conn" title="${online ? "切换到会话" : "立即连接"}">${SVG_PLAY}</button>
            <button class="icon-btn-sm" data-a="edit" title="编辑主机">${SVG_EDIT}</button>
            <button class="icon-btn-sm" data-a="more" title="更多操作">${SVG_MORE}</button>
          </div>
        </div>
        <div class="card-divider"></div>
        <div class="card-foot">
          <span class="card-meta" title="${escHtml(metaParts.join(" · "))}">${escHtml(metaParts.join(" · "))}</span>
          <div class="card-tags">
            ${jumpName ? `<span class="pill pill-accent" title="经由跳板机中转">跳板</span>` : ""}
            <span class="pill">${p.auth_type === "private_key" ? "私钥" : "密码"}</span>
          </div>
        </div>
      `;
      card.addEventListener("dblclick", () => connectOrFocusProfile(p));
      $('[data-a="conn"]', card).addEventListener("click", (e) => { e.stopPropagation(); connectOrFocusProfile(p); });
      $('[data-a="edit"]', card).addEventListener("click", (e) => { e.stopPropagation(); openConnectionModal(p, false); });
      $('[data-a="more"]', card).addEventListener("click", (e) => { e.stopPropagation(); showHostMoreMenu(e.currentTarget, p); });
      grid.appendChild(card);
    }
    wrap.appendChild(grid);
  }

  function showHostMoreMenu(anchor, p) {
    showPopoverMenu(anchor, [
      { label: "新开独立会话标签", onClick: () => openProfileSession(p.id) },
      { label: p.pinned ? "取消置顶" : "置顶主机", onClick: () => pinProfile(p.id) },
      { label: "复制配置", onClick: () => duplicateProfile(p.id) },
      { sep: true },
      { label: "删除主机", danger: true, onClick: () => deleteProfile(p) },
    ]);
  }

  async function pinProfile(id) {
    await api(`/api/connections/${id}/pin`, { method: "POST" });
    await bootstrap();
  }

  async function duplicateProfile(id) {
    await api(`/api/connections/${id}/duplicate`, { method: "POST" });
    toast("已复制主机配置");
    await bootstrap();
  }

  async function deleteProfile(p) {
    if (!(await confirmDialog("删除主机确认", `确定删除服务器主机“${p.name}”吗？`, "确认删除", true))) return;
    await api(`/api/connections/${p.id}`, { method: "DELETE" });
    toast(`已删除主机：${p.name}`);
    await bootstrap();
  }

  /* ---------- 智能高亮增强 ---------- */

  function hexToAnsiFg(hex) {
    const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex || "");
    if (!m) return "";
    return `\x1b[38;2;${parseInt(m[1], 16)};${parseInt(m[2], 16)};${parseInt(m[3], 16)}m`;
  }

  function enhanceTerminalOutput(chunk) {
    if (!state.settings.enable_smart_highlight || !chunk) return chunk;
    if (chunk.includes("\x1b[") || chunk.includes("\x1b]")) return chunk;

    let out = chunk;
    for (const r of state.highlightRules || []) {
      if (!r.enabled || !r.pattern) continue;
      try {
        const flags = r.case_sensitive ? "g" : "gi";
        const src = r.is_regex ? r.pattern : r.pattern.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        const fg = hexToAnsiFg(r.color);
        if (fg) out = out.replace(new RegExp(src, flags), (m) => `${fg}${m}\x1b[0m`);
      } catch (_) {}
    }

    const builtIns = [
      [/\b(ERROR|FATAL|CRITICAL|FAILED|CrashLoopBackOff|OOMKilled|Exception|Refused|Panic)\b/gi, "#F87171"],
      [/\b(WARN|WARNING|Terminating|Pending|Timeout)\b/gi, "#FBBF24"],
      [/\b(Running|READY|SUCCESS|ACTIVE|Healthy|Completed)\b/gi, "#34D399"],
      [/\b(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?\b/g, "#4ADE80"],
    ];
    for (const [re, color] of builtIns) {
      const fg = hexToAnsiFg(color);
      out = out.replace(re, (match, _g, offset, str) => {
        const before = str.slice(Math.max(0, offset - 20), offset);
        if (before.lastIndexOf("\x1b[38;") > before.lastIndexOf("\x1b[0m")) return match;
        return `${fg}${match}\x1b[0m`;
      });
    }
    return out;
  }

  /* ---------- 会话工作区（单行融合 HUD + 可拖拽 SFTP 分割线） ---------- */

  async function connectOrFocusProfile(profile) {
    for (const s of state.sessions.values()) {
      if (s.profile_id === profile.id && s.connected) {
        switchTab(s.session_id);
        return;
      }
    }
    await openProfileSession(profile.id);
  }

  async function openProfileSession(profileId) {
    setStatus("正在连接服务器...");
    try {
      const info = await api("/api/sessions/open", { method: "POST", body: { profile_id: profileId } });
      mountSessionView(info, true);
      setStatus(`已连接：${info.name}`);
      await bootstrap();
      switchTab(info.session_id);
    } catch (err) {
      toast(err.message, true);
      setStatus("连接失败：" + err.message);
    }
  }

  async function openQuickSession(payload, saveQuick) {
    setStatus("正在建立快速连接...");
    try {
      const info = await api("/api/sessions/open", { method: "POST", body: { quick: payload, save_quick: saveQuick } });
      mountSessionView(info, true);
      setStatus(`已连接：${info.name}`);
      await bootstrap();
      switchTab(info.session_id);
    } catch (err) {
      toast(err.message, true);
      setStatus("连接失败：" + err.message);
    }
  }

  function mountSessionView(info, switchNow = true) {
    const el = document.createElement("div");
    el.className = "session-view hidden";
    el.innerHTML = `
      <aside class="file-pane">
        <div class="file-pane-hdr">
          <div class="breadcrumb-bar" data-f="breadcrumbs"></div>
          <div class="row-actions" style="gap:1px;">
            <button class="icon-btn-sm" data-f="togglePath" title="手动输入路径">
              <svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.45" stroke-linecap="round" stroke-linejoin="round"><path d="M11.3 2.5l2.2 2.2-7.8 7.8-2.9.7.7-2.9 7.8-7.8z"/></svg>
            </button>
            <button class="icon-btn-sm" data-f="upload" title="上传本地文件">
              <svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 10.6V3M5 5.8L8 2.8l3 3M2.8 11.4v1.4a1 1 0 0 0 1 1h8.4a1 1 0 0 0 1-1v-1.4"/></svg>
            </button>
            <button class="icon-btn-sm" data-f="bookmark" title="目录书签">
              <svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"><path d="M8 2.1l1.75 3.6 3.95.58-2.85 2.78.68 3.94L8 11.14 4.47 13l.68-3.94L2.3 6.28l3.95-.58L8 2.1z"/></svg>
            </button>
            <button class="icon-btn-sm" data-f="refresh" title="刷新目录">
              <svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M13 8a5 5 0 1 1-1.4-3.5M13 2.6v2.8h-2.8"/></svg>
            </button>
            <button class="icon-btn-sm" data-f="more" title="更多文件操作">${SVG_MORE}</button>
          </div>
        </div>
        <div class="file-path-edit hidden" data-f="pathRow">
          <input class="input input-sm" data-f="path" value="${escHtml(info.initial_dir || "/")}" />
          <button class="icon-btn-sm" data-f="up" title="上级目录">↑</button>
        </div>
        <div class="file-table-wrap">
          <table class="file-table">
            <thead><tr><th>名称</th><th style="text-align:right">大小</th></tr></thead>
            <tbody data-f="tbody"></tbody>
          </table>
        </div>
        <div class="file-pane-foot">
          <span data-f="count">加载中...</span>
          <div class="row-actions">
            <button class="btn btn-ghost" data-f="home" style="height:22px;font-size:11.5px;">主目录</button>
            <button class="btn btn-ghost" data-f="cd" style="height:22px;font-size:11.5px;">同步终端</button>
          </div>
        </div>
        <div class="drop-overlay hidden" data-f="drop">
          <div>松开鼠标上传文件或文件夹</div>
          <div class="muted-text" data-f="dropDir"></div>
        </div>
      </aside>

      <div class="split-resizer" data-t="resizer" title="拖动调整文件栏尺寸"></div>

      <section class="term-col">
        <div class="session-mini-bar">
          <span class="state-dot" data-t="stateDot" title="已连接"></span>
          <span class="mono-strong" style="flex-shrink:0;">${escHtml(info.username)}@${escHtml(info.host)}:${info.port}</span>
          <div class="health-gauges" data-t="healthGroup">
            <div class="mini-gauge" data-h="cpu" title="CPU 占用">
              <span class="g-lbl">CPU</span>
              <span class="g-track"><span class="g-fill" style="background:#34D399;"></span></span>
              <span class="g-val">--</span>
            </div>
            <div class="mini-gauge" data-h="mem" title="内存占用">
              <span class="g-lbl">MEM</span>
              <span class="g-track"><span class="g-fill" style="background:#38BDF8;"></span></span>
              <span class="g-val">--</span>
            </div>
            <div class="mini-gauge" data-h="disk" title="根分区磁盘">
              <span class="g-lbl">DSK</span>
              <span class="g-track"><span class="g-fill" style="background:#FBBF24;"></span></span>
              <span class="g-val">--</span>
            </div>
          </div>
          <div class="top-spacer"></div>
          <div class="hud-actions">
            <button class="icon-btn active" data-t="toggleFiles" title="显示或收起 SFTP 文件管理栏 (Ctrl+B)">
              <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.45" stroke-linejoin="round"><rect x="2" y="2.6" width="12" height="10.8" rx="1.6"/><path d="M6.2 2.6v10.8"/></svg>
            </button>
            <button class="icon-btn" data-t="split" title="同页双终端分屏 (Ctrl+\\)">
              <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.45" stroke-linejoin="round"><rect x="2" y="2.6" width="12" height="10.8" rx="1.6"/><path d="M8 2.6v10.8"/></svg>
            </button>
            <button class="icon-btn" data-t="tunnel" title="SSH 端口转发隧道管理">
              <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.45" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 5.5h8.5M8.5 3l2.5 2.5L8.5 8M13.5 10.5H5M7.5 8L5 10.5 7.5 13"/></svg>
            </button>
            <button class="icon-btn" data-t="find" title="搜索终端完整历史输出 (Ctrl+F)">
              <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="7" cy="7" r="4.4"/><path d="M10.4 10.4L13.8 13.8" stroke-linecap="round"/></svg>
            </button>
            <button class="icon-btn shield-on" data-h="shield" title="高危命令安全护盾运行中（点击切换）">
              <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.45" stroke-linejoin="round"><path d="M8 2L3 4v3.8c0 3.2 2.1 5.4 5 6.2 2.9-.8 5-3 5-6.2V4L8 2z"/></svg>
            </button>
            <div class="bar-divider"></div>
            <button class="icon-btn" data-t="opts" title="终端配色、光标样式、分屏布局、重连与断开">${SVG_MORE}</button>
          </div>
        </div>

        <div class="warn-banner hidden" data-t="reconnectBanner">
          <span data-t="reconnectMsg"></span>
          <div class="row-actions">
            <button class="btn btn-mini-primary" data-t="reconnectNow">立即重连</button>
            <button class="btn btn-ghost" data-t="reconnectCancel">取消重连</button>
          </div>
        </div>

        <div class="term-search-bar hidden" data-t="searchBar">
          <input class="input input-sm" data-t="searchInput" placeholder="搜索终端历史 (Enter 下一处 / Esc 关闭)" />
          <button class="btn btn-seg" data-t="searchCase" title="区分大小写">Aa</button>
          <button class="btn btn-ghost" data-t="searchPrev">上一处</button>
          <button class="btn btn-ghost" data-t="searchNext">下一处</button>
          <button class="icon-btn-sm" data-t="searchClose">×</button>
        </div>

        <div class="term-split-area" data-t="splitArea"></div>
        <div class="drop-overlay hidden" data-t="termDrop">
          <div>松开鼠标上传文件或文件夹到当前远程目录</div>
          <div class="muted-text" data-t="termDropDir"></div>
        </div>
      </section>
    `;
    $("#sessionsHost").appendChild(el);

    const initLayout = state.settings.default_layout || "split_h";
    const sObj = {
      ...info,
      el,
      layoutMode: initLayout,
      filesVisible: initLayout !== "terminal_only" && window.innerWidth >= 860,
      showHidden: Boolean(state.settings.show_hidden_files),
      currentDir: info.initial_dir || "/",
      homeDir: info.home_dir || "/",
      panes: [],
      activePaneIdx: 0,
      manualDisconnect: false,
      autoReconnect: state.settings.auto_reconnect !== false,
      reconnectDelays: [3, 5, 8, 12, 20],
      reconnectAttempts: 0,
      reconnectCountdown: 0,
      reconnectTimer: null,
      healthTimer: null,
      searchCase: false,

      fitAll() {
        for (const p of this.panes) {
          try {
            p.fit.fit();
            if (p.ws && p.ws.readyState === WebSocket.OPEN) {
              p.ws.send(JSON.stringify({ type: "resize", cols: p.term.cols, rows: p.term.rows }));
            }
          } catch (_) {}
        }
      },
      focusPrimary() {
        const p = this.panes[this.activePaneIdx] || this.panes[0];
        if (p) p.term.focus();
      },
      applyLayout(mode) {
        this.layoutMode = mode || "split_h";
        const fp = $(".file-pane", this.el);
        const tc = $(".term-col", this.el);
        const rs = $('[data-t="resizer"]', this.el);
        this.el.classList.toggle("layout-split-v", this.layoutMode === "split_v");
        if (this.layoutMode === "terminal_only") {
          this.filesVisible = false;
          fp.classList.add("hidden");
          rs.classList.add("hidden");
          tc.classList.remove("hidden");
        } else if (this.layoutMode === "files_only") {
          this.filesVisible = true;
          fp.classList.remove("hidden");
          fp.style.width = "100%";
          rs.classList.add("hidden");
          tc.classList.add("hidden");
        } else if (this.layoutMode === "split_v") {
          this.filesVisible = true;
          fp.classList.remove("hidden");
          fp.style.width = "";
          rs.classList.remove("hidden");
          tc.classList.remove("hidden");
        } else {
          fp.style.width = fp.style.width && fp.style.width !== "100%" ? fp.style.width : "268px";
          fp.classList.toggle("hidden", !this.filesVisible);
          rs.classList.toggle("hidden", !this.filesVisible);
          tc.classList.remove("hidden");
        }
        $('[data-t="toggleFiles"]', this.el).classList.toggle("active", this.filesVisible);
        setTimeout(() => this.fitAll(), 40);
      },
      applyThemeAndFont() {
        const th = getTerminalThemeObj(this.terminal_theme);
        const fs = state.settings.terminal_font_size || 13;
        const cStyle = state.settings.cursor_style === "block" ? "block" : "bar";
        const area = $('[data-t="splitArea"]', this.el);
        if (area && th.background) area.style.background = th.background;
        for (const p of this.panes) {
          p.term.options.theme = th;
          p.term.options.fontSize = fs;
          p.term.options.cursorStyle = cStyle;
        }
        $('[data-t="healthGroup"]', this.el).classList.toggle("hidden", !state.settings.enable_health_bar);
        const shieldBtn = $('[data-h="shield"]', this.el);
        shieldBtn.classList.toggle("shield-on", Boolean(state.settings.enable_safety_shield));
        shieldBtn.title = state.settings.enable_safety_shield ? "高危命令安全护盾已开启（点击关闭）" : "高危命令安全护盾已关闭（点击开启）";
        this.autoReconnect = state.settings.auto_reconnect !== false;
        this.fitAll();
      },
      sendRaw(text, broadcast = false) {
        const p = this.panes[this.activePaneIdx] || this.panes[0];
        if (!p || !p.ws || p.ws.readyState !== WebSocket.OPEN) return false;
        p.ws.send(JSON.stringify({ type: "input", data: text }));
        if (broadcast && state.broadcastEnabled) {
          for (const other of state.sessions.values()) {
            if (other.session_id !== this.session_id && other.connected) {
              other.sendRaw(text, false);
            }
          }
        }
        return true;
      },
      sendCommandWithShield(cmd, autoRun = true) {
        const suffix = autoRun && !/[\r\n]$/.test(cmd) ? "\r" : "";
        if (!autoRun || !state.settings.enable_safety_shield) {
          return this.sendRaw(cmd + suffix, true);
        }
        checkAndSendCommand(this, cmd, suffix);
        return true;
      },
      openSearch() {
        const bar = $('[data-t="searchBar"]', this.el);
        const inp = $('[data-t="searchInput"]', this.el);
        bar.classList.remove("hidden");
        const p = this.panes[this.activePaneIdx] || this.panes[0];
        const sel = p ? (p.term.getSelection() || "").trim() : "";
        if (sel && !sel.includes("\n") && sel.length <= 80) inp.value = sel;
        inp.focus();
        inp.select();
        this.runSearch(true);
      },
      closeSearch() {
        $('[data-t="searchBar"]', this.el).classList.add("hidden");
        const p = this.panes[this.activePaneIdx] || this.panes[0];
        if (p) {
          try { p.search.clearDecorations(); } catch (_) {}
          p.term.focus();
        }
      },
      runSearch(forward = true) {
        const q = $('[data-t="searchInput"]', this.el).value;
        const p = this.panes[this.activePaneIdx] || this.panes[0];
        if (!p || !q) return;
        const opts = { caseSensitive: this.searchCase };
        if (forward) p.search.findNext(q, opts);
        else p.search.findPrevious(q, opts);
      },
    };

    state.sessions.set(info.session_id, sObj);

    const filePane = $(".file-pane", el);
    const resizer = $('[data-t="resizer"]', el);
    sObj.applyLayout(initLayout);

    // 拖拽调节文件栏与终端比例（兼容左右与上下分屏）
    resizer.addEventListener("mousedown", (ev) => {
      ev.preventDefault();
      resizer.classList.add("dragging");
      const isVert = sObj.layoutMode === "split_v";
      const startPos = isVert ? ev.clientY : ev.clientX;
      const startSize = isVert ? filePane.getBoundingClientRect().height : filePane.getBoundingClientRect().width;
      const onMove = (m) => {
        if (isVert) {
          const nextH = Math.max(140, Math.min(window.innerHeight * 0.65, startSize - (m.clientY - startPos)));
          filePane.style.flex = `0 0 ${nextH}px`;
        } else {
          const nextW = Math.max(200, Math.min(520, startSize + (m.clientX - startPos)));
          filePane.style.width = `${nextW}px`;
        }
        sObj.fitAll();
      };
      const onUp = () => {
        resizer.classList.remove("dragging");
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
        sObj.fitAll();
      };
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    });

    createTerminalPane(sObj, "main");
    sObj.applyThemeAndFont();

    $('[data-t="toggleFiles"]', el).addEventListener("click", () => {
      if (sObj.layoutMode === "terminal_only" || sObj.layoutMode === "files_only") {
        sObj.filesVisible = true;
        sObj.applyLayout("split_h");
      } else {
        sObj.filesVisible = !sObj.filesVisible;
        filePane.classList.toggle("hidden", !sObj.filesVisible);
        resizer.classList.toggle("hidden", !sObj.filesVisible);
        $('[data-t="toggleFiles"]', el).classList.toggle("active", sObj.filesVisible);
        setTimeout(() => sObj.fitAll(), 40);
      }
    });

    $('[data-t="split"]', el).addEventListener("click", () => {
      if (sObj.panes.length >= 2) {
        closeSecondPane(sObj);
      } else {
        createTerminalPane(sObj, "split");
        sObj.applyThemeAndFont();
        toast("已开启单标签双终端分屏");
      }
      $('[data-t="split"]', el).classList.toggle("active", sObj.panes.length >= 2);
    });

    $('[data-h="shield"]', el).addEventListener("click", async () => {
      const nextVal = !state.settings.enable_safety_shield;
      state.settings = await api("/api/settings", { method: "PUT", body: { enable_safety_shield: nextVal } });
      for (const s of state.sessions.values()) s.applyThemeAndFont();
      toast(nextVal ? "已开启高危命令安全护盾" : "已关闭高危命令安全护盾");
    });

    $('[data-t="tunnel"]', el).addEventListener("click", () => openTunnelModal(sObj));
    $('[data-t="find"]', el).addEventListener("click", () => sObj.openSearch());
    $('[data-t="reconnectNow"]', el).addEventListener("click", () => manualReconnectSession(sObj));
    $('[data-t="reconnectCancel"]', el).addEventListener("click", () => cancelAutoReconnect(sObj));

    $('[data-t="opts"]', el).addEventListener("click", (e) => {
      e.stopPropagation();
      const curCursor = state.settings.cursor_style === "block" ? "block" : "bar";
      const items = [
        { label: `布局：${sObj.layoutMode === "split_v" ? "✓ " : "　"}上下分屏（上方终端、下方文件）`, onClick: () => sObj.applyLayout("split_v") },
        { label: `布局：${sObj.layoutMode === "split_h" ? "✓ " : "　"}左右分屏（左侧文件、右侧终端）`, onClick: () => sObj.applyLayout("split_h") },
        { sep: true },
        { label: `光标：${curCursor === "bar" ? "✓ " : "　"}竖线（默认）`, onClick: async () => {
          state.settings = await api("/api/settings", { method: "PUT", body: { cursor_style: "bar" } });
          for (const s of state.sessions.values()) s.applyThemeAndFont();
          toast("已切换光标样式：竖线");
        }},
        { label: `光标：${curCursor === "block" ? "✓ " : "　"}方块`, onClick: async () => {
          state.settings = await api("/api/settings", { method: "PUT", body: { cursor_style: "block" } });
          for (const s of state.sessions.values()) s.applyThemeAndFont();
          toast("已切换光标样式：方块");
        }},
        { sep: true },
        { label: "刷新服务器体检指标", onClick: () => pollSessionHealth(sObj) },
        { label: "清空当前终端屏幕", onClick: () => sObj.panes[sObj.activePaneIdx]?.term.clear() },
        { sep: true },
        ...Object.entries(state.terminalThemes).map(([k, v]) => ({
          label: `配色：${v.label}`,
          onClick: () => {
            sObj.terminal_theme = k;
            sObj.applyThemeAndFont();
          },
        })),
        { sep: true },
        { label: "重新连接", onClick: () => manualReconnectSession(sObj) },
        { label: "断开连接", danger: true, onClick: () => manualDisconnectSession(sObj) },
      ];
      showPopoverMenu(e.currentTarget, items);
    });

    const sInp = $('[data-t="searchInput"]', el);
    sInp.addEventListener("input", () => sObj.runSearch(true));
    sInp.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.preventDefault(); sObj.closeSearch(); }
      else if (e.key === "Enter") { e.preventDefault(); sObj.runSearch(!e.shiftKey); }
    });
    $('[data-t="searchCase"]', el).addEventListener("click", (e) => {
      sObj.searchCase = !sObj.searchCase;
      e.currentTarget.classList.toggle("active", sObj.searchCase);
      sObj.runSearch(true);
    });
    $('[data-t="searchPrev"]', el).addEventListener("click", () => sObj.runSearch(false));
    $('[data-t="searchNext"]', el).addEventListener("click", () => sObj.runSearch(true));
    $('[data-t="searchClose"]', el).addEventListener("click", () => sObj.closeSearch());

    bindFileManager(sObj);
    refreshFiles(sObj, sObj.currentDir);
    setTimeout(() => pollSessionHealth(sObj), 1400);
    sObj.healthTimer = setInterval(() => {
      if (sObj.connected && state.settings.enable_health_bar) {
        pollSessionHealth(sObj);
      }
    }, 8000);

    if (switchNow) switchTab(info.session_id);
  }

  function createTerminalPane(sObj, paneId) {
    const area = $('[data-t="splitArea"]', sObj.el);
    const paneEl = document.createElement("div");
    paneEl.className = "term-pane";
    area.appendChild(paneEl);

    const term = new window.Terminal({
      cursorBlink: true,
      cursorStyle: state.settings.cursor_style === "block" ? "block" : "bar",
      cursorWidth: 2,
      fontFamily: '"JetBrains Mono", "Cascadia Mono", Consolas, "Microsoft YaHei", monospace',
      fontSize: state.settings.terminal_font_size || 13,
      lineHeight: 1.24,
      scrollback: 1000,
      theme: getTerminalThemeObj(sObj.terminal_theme),
      allowProposedApi: true,
    });
    const fit = new window.FitAddon.FitAddon();
    const search = new window.SearchAddon.SearchAddon();
    term.loadAddon(fit);
    term.loadAddon(search);
    term.open(paneEl);

    const paneObj = { paneId, container: paneEl, term, fit, search, ws: null, cmdBuf: "" };
    const myIdx = sObj.panes.length;
    sObj.panes.push(paneObj);

    paneEl.addEventListener("mousedown", () => { sObj.activePaneIdx = myIdx; });

    term.attachCustomKeyEventHandler((ev) => {
      if (ev.type === "keydown" && ev.ctrlKey && !ev.altKey) {
        if (ev.key.toLowerCase() === "f") {
          ev.preventDefault();
          sObj.activePaneIdx = myIdx;
          sObj.openSearch();
          return false;
        }
        if (ev.key.toLowerCase() === "k") {
          ev.preventDefault();
          openCommandPalette();
          return false;
        }
      }
      return true;
    });

    term.onSelectionChange(() => {
      if (!state.settings.auto_copy_on_select) return;
      const sel = term.getSelection();
      if (sel) navigator.clipboard?.writeText(sel).catch(() => {});
    });

    paneEl.addEventListener("contextmenu", async (e) => {
      e.preventDefault();
      sObj.activePaneIdx = myIdx;
      const mode = state.settings.right_click_mode || "smart";
      const sel = term.getSelection();
      if (!e.shiftKey && mode === "smart") {
        if (sel) {
          await navigator.clipboard?.writeText(sel).catch(() => {});
          term.clearSelection();
          toast(`已复制 ${sel.length} 个字符`);
          return;
        }
        const clip = await navigator.clipboard?.readText().catch(() => "");
        if (clip) sObj.sendRaw(clip.replace(/\r?\n/g, "\r"), true);
        return;
      }
      if (!e.shiftKey && mode === "copy" && sel) {
        await navigator.clipboard?.writeText(sel).catch(() => {});
        term.clearSelection();
        toast(`已复制 ${sel.length} 个字符`);
        return;
      }
      showPopoverMenuAt(e.clientX, e.clientY, [
        { label: "复制选中内容", onClick: () => sel && navigator.clipboard?.writeText(sel) },
        { label: "粘贴剪贴板", onClick: async () => {
          const clip = await navigator.clipboard?.readText().catch(() => "");
          if (clip) sObj.sendRaw(clip.replace(/\r?\n/g, "\r"), true);
        }},
        { label: "搜索终端内容 (Ctrl+F)", onClick: () => sObj.openSearch() },
        { sep: true },
        { label: "清空屏幕", onClick: () => term.clear() },
      ]);
    });

    term.onData(async (data) => {
      if (!paneObj.ws || paneObj.ws.readyState !== WebSocket.OPEN) return;

      if (data === "\r" || data === "\n") {
        const cmd = paneObj.cmdBuf.trim();
        paneObj.cmdBuf = "";
        if (cmd) {
          const cdm = /^cd(?:\s+([^\s;&|]+))?$/.exec(cmd);
          if (cdm) {
            const target = cdm[1] ? (cdm[1].startsWith("/") ? cdm[1] : `${sObj.currentDir.replace(/\/$/, "")}/${cdm[1]}`) : sObj.homeDir;
            setTimeout(() => refreshFiles(sObj, target, true), 450);
          }
          if (state.settings.enable_safety_shield) {
            try {
              const chk = await api("/api/safety/check", { method: "POST", body: { command: cmd } });
              if (chk.dangerous) {
                const ok = await showDangerModal(chk, `${sObj.name} (${sObj.host})`);
                paneObj.ws.send(JSON.stringify({
                  type: "audit_event",
                  tag: "安全护盾",
                  message: `${ok ? "用户确认放行" : "已拦截取消"}高危命令：${cmd}`,
                }));
                if (!ok) {
                  paneObj.ws.send(JSON.stringify({ type: "input", data: "\x15" }));
                  toast("安全护盾已拦截高危命令");
                  return;
                }
              }
            } catch (_) {}
          }
        }
      } else if (data === "\x7f" || data === "\b") {
        paneObj.cmdBuf = paneObj.cmdBuf.slice(0, -1);
      } else if (data === "\x03" || data === "\x15") {
        paneObj.cmdBuf = "";
      } else if (!data.startsWith("\x1b") && data.length <= 64) {
        paneObj.cmdBuf += data;
      }

      paneObj.ws.send(JSON.stringify({ type: "input", data }));
      if (state.broadcastEnabled) {
        for (const other of state.sessions.values()) {
          if (other.session_id !== sObj.session_id && other.connected) {
            other.sendRaw(data, false);
          }
        }
      }
    });

    connectPaneWebSocket(sObj, paneObj);
    setTimeout(() => sObj.fitAll(), 50);
  }

  function closeSecondPane(sObj) {
    if (sObj.panes.length < 2) return;
    const p = sObj.panes.pop();
    try { p.ws?.close(); } catch (_) {}
    try { p.term.dispose(); } catch (_) {}
    p.container.remove();
    sObj.activePaneIdx = 0;
    sObj.fitAll();
  }

  function connectPaneWebSocket(sObj, paneObj) {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${location.host}/ws/terminal/${sObj.session_id}/${paneObj.paneId}`);
    paneObj.ws = ws;

    ws.onopen = () => {
      sObj.connected = true;
      updateSessionStateBadge(sObj, "online", "已连接");
      sObj.fitAll();
      renderTabs();
      renderHostsPage();
    };

    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === "output") {
          paneObj.term.write(enhanceTerminalOutput(msg.data));
        } else if (msg.type === "closed") {
          paneObj.term.write(`\r\n\x1b[33m【系统提示】${msg.reason || "远程终端已断开"}\x1b[0m\r\n`);
          if (paneObj.paneId === "main") handleUnexpectedDrop(sObj);
        }
      } catch (_) {}
    };

    ws.onclose = () => {
      if (paneObj.paneId === "main" && !sObj.manualDisconnect && state.sessions.has(sObj.session_id)) {
        handleUnexpectedDrop(sObj);
      }
    };
  }

  function updateSessionStateBadge(sObj, cls, text) {
    const dot = $('[data-t="stateDot"]', sObj.el);
    if (!dot) return;
    dot.className = `state-dot ${cls === "online" ? "" : cls}`;
    dot.title = text;
  }

  function handleUnexpectedDrop(sObj) {
    if (sObj.manualDisconnect || sObj.reconnectTimer) return;
    sObj.connected = false;
    updateSessionStateBadge(sObj, "offline", "已断开");
    renderTabs();
    renderHostsPage();
    if (sObj.autoReconnect) {
      sObj.reconnectAttempts = 0;
      scheduleAutoReconnect(sObj);
    }
  }

  function cancelAutoReconnect(sObj) {
    if (sObj.reconnectTimer) {
      clearInterval(sObj.reconnectTimer);
      sObj.reconnectTimer = null;
    }
    sObj.reconnectAttempts = 0;
    $('[data-t="reconnectBanner"]', sObj.el)?.classList.add("hidden");
  }

  function scheduleAutoReconnect(sObj, lastErr = "") {
    if (sObj.manualDisconnect || !sObj.autoReconnect) return;
    const banner = $('[data-t="reconnectBanner"]', sObj.el);
    const msgEl = $('[data-t="reconnectMsg"]', sObj.el);
    const cancelBtn = $('[data-t="reconnectCancel"]', sObj.el);
    const maxN = sObj.reconnectDelays.length;

    if (sObj.reconnectAttempts >= maxN) {
      msgEl.textContent = `自动重连已尝试 ${maxN} 次未成功${lastErr ? `（${lastErr}）` : ""}，网络恢复后可点击“立即重连”`;
      cancelBtn.classList.add("hidden");
      banner.classList.remove("hidden");
      return;
    }

    const delay = sObj.reconnectDelays[sObj.reconnectAttempts];
    sObj.reconnectAttempts += 1;
    sObj.reconnectCountdown = delay;
    cancelBtn.classList.remove("hidden");
    msgEl.textContent = `连接已意外断开，将在 ${sObj.reconnectCountdown} 秒后自动重连（第 ${sObj.reconnectAttempts}/${maxN} 次）...`;
    banner.classList.remove("hidden");

    sObj.reconnectTimer = setInterval(async () => {
      sObj.reconnectCountdown -= 1;
      if (sObj.reconnectCountdown > 0) {
        msgEl.textContent = `连接已意外断开，将在 ${sObj.reconnectCountdown} 秒后自动重连（第 ${sObj.reconnectAttempts}/${maxN} 次）...`;
        return;
      }
      clearInterval(sObj.reconnectTimer);
      sObj.reconnectTimer = null;
      msgEl.textContent = `正在自动重连服务器（第 ${sObj.reconnectAttempts}/${maxN} 次）...`;
      updateSessionStateBadge(sObj, "connecting", "重连中...");
      try {
        await api(`/api/sessions/${sObj.session_id}/reconnect`, { method: "POST" });
        cancelAutoReconnect(sObj);
        sObj.connected = true;
        for (const p of sObj.panes) {
          p.term.write("\r\n\x1b[32m【系统提示】网络已恢复，自动重连成功！\x1b[0m\r\n");
          connectPaneWebSocket(sObj, p);
        }
        refreshFiles(sObj, sObj.currentDir, true);
        toast(`自动重连成功：${sObj.name}`);
      } catch (err) {
        scheduleAutoReconnect(sObj, err.message);
      }
    }, 1000);
  }

  async function manualReconnectSession(sObj) {
    cancelAutoReconnect(sObj);
    sObj.manualDisconnect = false;
    updateSessionStateBadge(sObj, "connecting", "重连中...");
    try {
      await api(`/api/sessions/${sObj.session_id}/reconnect`, { method: "POST" });
      sObj.connected = true;
      for (const p of sObj.panes) {
        p.term.write("\r\n\x1b[32m【系统提示】已重新连接到服务器。\x1b[0m\r\n");
        connectPaneWebSocket(sObj, p);
      }
      refreshFiles(sObj, sObj.currentDir, true);
      toast(`已重新连接：${sObj.name}`);
    } catch (err) {
      updateSessionStateBadge(sObj, "offline", "连接失败");
      toast(err.message, true);
    }
  }

  function manualDisconnectSession(sObj) {
    sObj.manualDisconnect = true;
    cancelAutoReconnect(sObj);
    sObj.connected = false;
    for (const p of sObj.panes) {
      try { p.ws?.close(); } catch (_) {}
      p.term.write("\r\n\x1b[33m已主动断开与服务器的连接。\x1b[0m\r\n");
    }
    updateSessionStateBadge(sObj, "offline", "已断开");
    renderTabs();
    renderHostsPage();
  }

  async function closeSessionTab(sid) {
    const sObj = state.sessions.get(sid);
    if (!sObj) return;
    sObj.manualDisconnect = true;
    cancelAutoReconnect(sObj);
    if (sObj.healthTimer) clearInterval(sObj.healthTimer);
    for (const p of sObj.panes) {
      try { p.ws?.close(); } catch (_) {}
      try { p.term.dispose(); } catch (_) {}
    }
    sObj.el.remove();
    state.sessions.delete(sid);
    await api(`/api/sessions/${sid}`, { method: "DELETE" }).catch(() => {});
    if (state.activeTabId === sid) {
      const rest = Array.from(state.sessions.keys());
      switchTab(rest.length ? rest[rest.length - 1] : "hosts");
    }
    renderTabs();
    renderHostsPage();
  }

  async function checkAndSendCommand(sObj, cmd, suffix) {
    try {
      const chk = await api("/api/safety/check", { method: "POST", body: { command: cmd } });
      if (chk.dangerous) {
        const ok = await showDangerModal(chk, `${sObj.name} (${sObj.host})`);
        if (!ok) {
          toast("安全护盾已拦截高危命令");
          return;
        }
      }
    } catch (_) {}
    sObj.sendRaw(cmd + suffix, true);
  }

  /* ---------- 微进度条实时体检指标（CPU / MEM / DSK，与桌面版一致） ---------- */

  async function pollSessionHealth(sObj) {
    if (!sObj.connected) return;
    try {
      const h = await api(`/api/sessions/${sObj.session_id}/health`);
      if (!h.available) return;
      const setGauge = (attr, pct, baseColor, tip = "") => {
        const g = $(`[data-h="${attr}"]`, sObj.el);
        if (!g) return;
        const p = Math.max(0, Math.min(100, Math.round(pct || 0)));
        const color = p >= 85 ? "#F87171" : p >= 65 ? "#FBBF24" : baseColor;
        const fill = $(".g-fill", g);
        const val = $(".g-val", g);
        if (fill) { fill.style.width = `${p}%`; fill.style.background = color; }
        if (val) val.textContent = `${p}%`;
        if (tip) g.title = tip;
      };
      setGauge("cpu", h.cpu_percent, "#34D399", `CPU 占用 ${Math.round(h.cpu_percent)}% · 负载 ${h.load_avg || "--"}`);
      setGauge("mem", h.mem_percent, "#38BDF8", `内存已用 ${h.mem_used_text} / 总计 ${h.mem_total_text}`);
      if (h.disk_total_text) {
        setGauge("disk", h.disk_percent, "#FBBF24", `根分区已用 ${h.disk_used_text} / 总计 ${h.disk_total_text}`);
      }
    } catch (_) {}
  }

  function renderBreadcrumbs(sObj, remotePath) {
    const bc = $('[data-f="breadcrumbs"]', sObj.el);
    if (!bc) return;
    bc.innerHTML = "";
    const norm = (remotePath || "/").replace(/\/+/g, "/");
    const parts = norm.split("/").filter(Boolean);

    const addSeg = (label, target, isCur) => {
      const b = document.createElement("button");
      b.className = "bc-btn" + (isCur ? " cur" : "");
      b.textContent = label;
      b.title = target;
      b.addEventListener("click", () => refreshFiles(sObj, target));
      bc.appendChild(b);
    };

    addSeg("/", "/", parts.length === 0);
    let acc = "";
    parts.forEach((seg, idx) => {
      const sep = document.createElement("span");
      sep.className = "bc-sep";
      sep.textContent = "›";
      bc.appendChild(sep);
      acc += "/" + seg;
      addSeg(seg, acc, idx === parts.length - 1);
    });
    bc.scrollLeft = bc.scrollWidth;
  }

  /* ---------- SFTP 文件管理（面包屑路径 + SVG 图标 + 拖拽上传 + ZIP 下载） ---------- */

  function bindFileManager(sObj) {
    const el = sObj.el;
    const pathRow = $('[data-f="pathRow"]', el);
    const pathInp = $('[data-f="path"]', el);

    $('[data-f="togglePath"]', el).addEventListener("click", () => {
      pathRow.classList.toggle("hidden");
      if (!pathRow.classList.contains("hidden")) {
        pathInp.value = sObj.currentDir;
        pathInp.focus();
        pathInp.select();
      }
    });
    pathInp.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        refreshFiles(sObj, pathInp.value.trim());
        pathRow.classList.add("hidden");
      } else if (e.key === "Escape") {
        pathRow.classList.add("hidden");
      }
    });
    $('[data-f="refresh"]', el).addEventListener("click", () => refreshFiles(sObj, sObj.currentDir));
    $('[data-f="home"]', el).addEventListener("click", () => refreshFiles(sObj, sObj.homeDir));
    $('[data-f="up"]', el).addEventListener("click", () => {
      const parts = sObj.currentDir.replace(/\/+$/, "").split("/").filter(Boolean);
      parts.pop();
      refreshFiles(sObj, "/" + parts.join("/"));
    });
    $('[data-f="cd"]', el).addEventListener("click", () => {
      const quoted = `'${sObj.currentDir.replace(/'/g, "'\\''")}'`;
      sObj.sendRaw(`cd ${quoted}\r`, false);
      toast(`终端已进入：${sObj.currentDir}`);
    });
    $('[data-f="upload"]', el).addEventListener("click", () => triggerUploadPicker(sObj));

    $('[data-f="more"]', el).addEventListener("click", (e) => {
      e.stopPropagation();
      showPopoverMenu(e.currentTarget, [
        { label: "新建文件夹...", onClick: async () => {
          const name = await promptDialog("新建文件夹", "请输入新文件夹名称：");
          if (!name) return;
          await api(`/api/sessions/${sObj.session_id}/files/mkdir`, { method: "POST", body: { path: `${sObj.currentDir.replace(/\/$/, "")}/${name}` } });
          refreshFiles(sObj, sObj.currentDir);
          toast(`已创建目录：${name}`);
        }},
        { label: "新建空白文件...", onClick: async () => {
          const name = await promptDialog("新建空白文件", "请输入新文件名称：");
          if (!name) return;
          await api(`/api/sessions/${sObj.session_id}/files/mkfile`, { method: "POST", body: { path: `${sObj.currentDir.replace(/\/$/, "")}/${name}` } });
          refreshFiles(sObj, sObj.currentDir);
        }},
        { label: "返回上级目录", onClick: () => {
          const parts = sObj.currentDir.replace(/\/+$/, "").split("/").filter(Boolean);
          parts.pop();
          refreshFiles(sObj, "/" + parts.join("/"));
        }},
        { sep: true },
        { label: sObj.showHidden ? "隐藏点开头文件" : "显示隐藏文件", onClick: () => {
          sObj.showHidden = !sObj.showHidden;
          refreshFiles(sObj, sObj.currentDir);
        }},
      ]);
    });

    $('[data-f="bookmark"]', el).addEventListener("click", async (e) => {
      e.stopPropagation();
      const scope = sObj.profile_id || `${sObj.username}@${sObj.host}:${sObj.port}`;
      const res = await api(`/api/bookmarks/${encodeURIComponent(scope)}`);
      const bms = res.bookmarks || [];
      const items = [
        { label: `收藏当前目录：${sObj.currentDir}`, onClick: async () => {
          await api(`/api/bookmarks/${encodeURIComponent(scope)}`, { method: "POST", body: { path: sObj.currentDir } });
          toast("已收藏目录");
        }},
      ];
      if (bms.length) {
        items.push({ sep: true });
        for (const bm of bms) items.push({ label: `前往 ${bm}`, onClick: () => refreshFiles(sObj, bm) });
        items.push({ sep: true });
        items.push({ label: "取消收藏当前目录", danger: true, onClick: async () => {
          await api(`/api/bookmarks/${encodeURIComponent(scope)}?path=${encodeURIComponent(sObj.currentDir)}`, { method: "DELETE" });
          toast("已移除书签");
        }});
      }
      showPopoverMenu(e.currentTarget, items);
    });

    const bindDropZone = (zoneEl, overlayEl, dirLabelEl) => {
      let depth = 0;
      zoneEl.addEventListener("dragenter", (e) => {
        if (!e.dataTransfer?.types?.includes("Files")) return;
        e.preventDefault();
        depth++;
        dirLabelEl.textContent = `目标目录：${sObj.currentDir}`;
        overlayEl.classList.remove("hidden");
      });
      zoneEl.addEventListener("dragover", (e) => {
        if (!e.dataTransfer?.types?.includes("Files")) return;
        e.preventDefault();
      });
      zoneEl.addEventListener("dragleave", () => {
        depth = Math.max(0, depth - 1);
        if (depth === 0) overlayEl.classList.add("hidden");
      });
      zoneEl.addEventListener("drop", async (e) => {
        e.preventDefault();
        depth = 0;
        overlayEl.classList.add("hidden");
        const pairs = await extractDroppedFiles(e.dataTransfer);
        if (pairs.length) await uploadFilePairs(sObj, pairs);
      });
    };
    bindDropZone($(".file-pane", el), $('[data-f="drop"]', el), $('[data-f="dropDir"]', el));
    bindDropZone($(".term-col", el), $('[data-t="termDrop"]', el), $('[data-t="termDropDir"]', el));
  }

  async function extractDroppedFiles(dt) {
    const out = [];
    const items = Array.from(dt.items || []);
    const walkEntry = (entry, prefix = "") =>
      new Promise((resolve) => {
        if (entry.isFile) {
          entry.file((f) => { out.push({ file: f, rel: prefix + f.name }); resolve(); }, () => resolve());
        } else if (entry.isDirectory) {
          const reader = entry.createReader();
          const readAll = () => {
            reader.readEntries(async (entries) => {
              if (!entries.length) { resolve(); return; }
              for (const child of entries) await walkEntry(child, prefix + entry.name + "/");
              readAll();
            }, () => resolve());
          };
          readAll();
        } else resolve();
      });

    if (items.length && typeof items[0].webkitGetAsEntry === "function") {
      for (const it of items) {
        const ent = it.webkitGetAsEntry();
        if (ent) await walkEntry(ent, "");
      }
      return out;
    }
    for (const f of Array.from(dt.files || [])) out.push({ file: f, rel: f.webkitRelativePath || f.name });
    return out;
  }

  function triggerUploadPicker(sObj) {
    const inp = $("#hiddenFileInput");
    inp.value = "";
    inp.multiple = true;
    inp.accept = "";
    inp.onchange = async () => {
      const pairs = Array.from(inp.files || []).map((f) => ({ file: f, rel: f.name }));
      if (pairs.length) await uploadFilePairs(sObj, pairs);
    };
    inp.click();
  }

  async function uploadFilePairs(sObj, pairs) {
    setStatus(`正在上传 ${pairs.length} 个文件至 ${sObj.currentDir}...`);
    const fd = new FormData();
    fd.append("remote_dir", sObj.currentDir);
    fd.append("conflict_mode", state.settings.upload_conflict_mode || "overwrite");
    for (const item of pairs) {
      fd.append("files", item.file, item.file.name);
      fd.append("relative_paths", item.rel);
    }
    try {
      const res = await api(`/api/sessions/${sObj.session_id}/files/upload`, { method: "POST", body: fd });
      toast(`已上传 ${res.files.length} 个文件至 ${sObj.currentDir}`);
      setStatus(`上传完成：${res.files.length} 个文件`);
      refreshFiles(sObj, sObj.currentDir);
    } catch (err) {
      toast("上传失败：" + err.message, true);
    }
  }

  async function refreshFiles(sObj, targetPath, silent = false) {
    try {
      const res = await api(`/api/sessions/${sObj.session_id}/files?path=${encodeURIComponent(targetPath || "")}&show_hidden=${sObj.showHidden}`);
      sObj.currentDir = res.path;
      sObj.homeDir = res.home_dir || "/";
      $('[data-f="path"]', sObj.el).value = res.path;
      renderBreadcrumbs(sObj, res.path);
      const tbody = $('[data-f="tbody"]', sObj.el);
      tbody.innerHTML = "";
      for (const entry of res.entries || []) {
        const tr = document.createElement("tr");
        tr.className = "file-row";
        tr.innerHTML = `
          <td><div class="file-name-cell" title="${escHtml(entry.full_path)}">${entry.is_dir ? SVG_DIR : SVG_FILE}<span>${escHtml(entry.name)}</span></div></td>
          <td class="mono-muted" style="text-align:right;">${entry.is_dir ? "DIR" : escHtml(entry.size_text)}</td>
        `;
        tr.addEventListener("dblclick", () => {
          if (entry.is_dir) refreshFiles(sObj, entry.full_path);
          else openTextEditorModal(sObj, entry.full_path);
        });
        tr.addEventListener("contextmenu", (e) => {
          e.preventDefault();
          const menu = [];
          if (entry.is_dir) {
            menu.push({ label: "进入目录", onClick: () => refreshFiles(sObj, entry.full_path) });
            menu.push({ label: "打包下载文件夹 (.zip)", onClick: () => downloadRemote(sObj, entry.full_path) });
          } else {
            menu.push({ label: "在线查看/编辑文本", onClick: () => openTextEditorModal(sObj, entry.full_path) });
            menu.push({ label: "下载文件", onClick: () => downloadRemote(sObj, entry.full_path) });
          }
          menu.push({ sep: true });
          menu.push({ label: "重命名...", onClick: async () => {
            const nw = await promptDialog("重命名", `将“${entry.name}”重命名为：`, entry.name);
            if (!nw || nw === entry.name) return;
            await api(`/api/sessions/${sObj.session_id}/files/rename`, { method: "POST", body: { old_path: entry.full_path, new_path: `${sObj.currentDir.replace(/\/$/, "")}/${nw}` } });
            refreshFiles(sObj, sObj.currentDir);
          }});
          menu.push({ label: `修改权限 (${entry.mode_octal})...`, onClick: () => openChmodModal(sObj, entry) });
          menu.push({ label: "复制远程路径", onClick: () => { navigator.clipboard?.writeText(entry.full_path); toast("已复制路径"); } });
          menu.push({ sep: true });
          menu.push({ label: "删除", danger: true, onClick: async () => {
            if (!(await confirmDialog("删除确认", `确定删除远程${entry.is_dir ? "目录" : "文件"}“${entry.name}”吗？`, "确认删除", true))) return;
            await api(`/api/sessions/${sObj.session_id}/files/delete`, { method: "POST", body: { path: entry.full_path } });
            refreshFiles(sObj, sObj.currentDir);
            toast(`已删除：${entry.name}`);
          }});
          showPopoverMenuAt(e.clientX, e.clientY, menu);
        });
        tbody.appendChild(tr);
      }
      $('[data-f="count"]', sObj.el).textContent = `${res.entries.length} 项 · 拖拽可上传`;
    } catch (err) {
      if (!silent) toast(err.message, true);
    }
  }

  function downloadRemote(sObj, remotePath) {
    const a = document.createElement("a");
    a.href = `/api/sessions/${sObj.session_id}/files/download?path=${encodeURIComponent(remotePath)}`;
    a.download = "";
    document.body.appendChild(a);
    a.click();
    a.remove();
    toast("已开始下载");
  }

  /* ---------- 常用指令右侧抽屉 ---------- */

  function renderSnippetsDrawer() {
    const groups = ["全部"];
    for (const s of state.snippets) {
      const g = s.group || "常用指令";
      if (!groups.includes(g)) groups.push(g);
    }
    if (!groups.includes(state.selectedSnippetGroup)) state.selectedSnippetGroup = "全部";

    const pills = $("#snippetGroupPills");
    pills.innerHTML = "";
    for (const g of groups) {
      const b = document.createElement("button");
      b.className = "btn btn-seg" + (g === state.selectedSnippetGroup ? " active" : "");
      b.style.height = "23px";
      b.style.fontSize = "11px";
      b.textContent = g;
      b.addEventListener("click", () => { state.selectedSnippetGroup = g; renderSnippetsDrawer(); });
      pills.appendChild(b);
    }

    const kw = ($("#inpSnippetSearch").value || "").trim().toLowerCase();
    const list = $("#snippetList");
    list.innerHTML = "";

    for (const s of state.snippets) {
      if (state.selectedSnippetGroup !== "全部" && (s.group || "常用指令") !== state.selectedSnippetGroup) continue;
      if (kw && !`${s.name} ${s.command} ${s.remark}`.toLowerCase().includes(kw)) continue;

      const card = document.createElement("div");
      card.className = "snippet-card";
      card.innerHTML = `
        <div class="snippet-head">
          <span class="snippet-name">${escHtml(s.name)}</span>
          <span class="pill">${escHtml(s.group || "常用")}</span>
        </div>
        <div class="snippet-cmd" title="${escHtml(s.command)}">${escHtml(s.command)}</div>
        <div class="row-actions">
          <button class="btn btn-mini-primary" data-s="run">执行</button>
          <button class="btn btn-ghost" data-s="batch">群发</button>
          <button class="btn btn-ghost" data-s="fill">填充</button>
          <div class="top-spacer"></div>
          <button class="btn btn-ghost" data-s="more">更多</button>
        </div>
      `;
      $('[data-s="run"]', card).addEventListener("click", () => runSnippet(s, true));
      $('[data-s="fill"]', card).addEventListener("click", () => runSnippet(s, false));
      $('[data-s="batch"]', card).addEventListener("click", async () => {
        const cmd = await resolveSnippetCommand(s);
        if (cmd !== null) openBatchInspectModal(cmd, s.name);
      });
      $('[data-s="more"]', card).addEventListener("click", (e) => {
        e.stopPropagation();
        showPopoverMenu(e.currentTarget, [
          { label: "编辑指令...", onClick: () => openSnippetModal(s) },
          { label: "删除指令", danger: true, onClick: async () => {
            if (!(await confirmDialog("删除指令", `确定删除常用指令“${s.name}”吗？`, "确认删除", true))) return;
            await api(`/api/snippets/${s.id}`, { method: "DELETE" });
            await bootstrap();
          }},
        ]);
      });
      list.appendChild(card);
    }
  }

  async function resolveSnippetCommand(snippet) {
    const re = /\{\{\s*([^}:]+?)(?::([^}]*))?\s*\}\}/g;
    const params = [];
    const seen = new Set();
    let m;
    while ((m = re.exec(snippet.command || "")) !== null) {
      const name = m[1].trim();
      const defVal = (m[2] || "").trim();
      if (name && !seen.has(name)) { seen.add(name); params.push({ name, defVal }); }
    }
    if (!params.length) return snippet.command;

    return new Promise((resolve) => {
      const body = document.createElement("div");
      body.className = "form-section";
      const grid = document.createElement("div");
      grid.className = "field-grid";
      const inputs = {};
      for (const p of params) {
        const f = document.createElement("div");
        f.className = "field";
        f.innerHTML = `<label>${escHtml(p.name)}</label><input class="input" value="${escHtml(p.defVal)}" />`;
        inputs[p.name] = $("input", f);
        grid.appendChild(f);
      }
      body.appendChild(grid);
      openModal({
        title: `参数配置 - ${snippet.name}`,
        size: "sm",
        bodyEl: body,
        okText: "确认执行",
        onOk: () => {
          const vals = {};
          for (const p of params) vals[p.name] = inputs[p.name].value.trim() || p.defVal;
          resolve(snippet.command.replace(/\{\{\s*([^}:]+?)(?::([^}]*))?\s*\}\}/g, (_, n, d) => vals[n.trim()] ?? (d || "").trim()));
          return true;
        },
        onCancel: () => resolve(null),
      });
    });
  }

  async function runSnippet(snippet, autoRun) {
    const sObj = state.sessions.get(state.activeTabId);
    if (!sObj || !sObj.connected) { toast("请先切换到一个在线终端标签页", true); return; }
    const cmd = await resolveSnippetCommand(snippet);
    if (cmd === null) return;
    sObj.sendCommandWithShield(cmd, autoRun && snippet.auto_run);
  }

  /* ---------- 通用弹窗与菜单 ---------- */

  function closeAllPopovers() {
    $("#popoverRoot").innerHTML = "";
  }

  function showPopoverMenu(anchorEl, items) {
    const rect = anchorEl.getBoundingClientRect();
    showPopoverMenuAt(rect.left, rect.bottom + 4, items);
  }

  function showPopoverMenuAt(x, y, items) {
    closeAllPopovers();
    const menu = document.createElement("div");
    menu.className = "dropdown-menu";
    menu.style.position = "fixed";
    menu.style.right = "auto";
    menu.style.maxHeight = "72vh";
    menu.style.overflowY = "auto";

    for (const it of items) {
      if (it.sep) {
        const sep = document.createElement("div");
        sep.className = "menu-sep";
        menu.appendChild(sep);
        continue;
      }
      const btn = document.createElement("button");
      if (it.danger) btn.className = "danger-item";
      btn.textContent = it.label;
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        closeAllPopovers();
        it.onClick?.();
      });
      menu.appendChild(btn);
    }
    $("#popoverRoot").appendChild(menu);
    const mw = menu.offsetWidth || 220;
    const mh = menu.offsetHeight || 220;
    menu.style.left = `${Math.max(8, Math.min(x, window.innerWidth - mw - 8))}px`;
    menu.style.top = `${Math.max(8, Math.min(y, window.innerHeight - mh - 8))}px`;
  }

  function openModal({ title, size = "", bodyEl, okText = "确定", cancelText = "取消", dangerOk = false, extraLeftEl = null, onOk, onCancel }) {
    const root = $("#modalRoot");
    const backdrop = document.createElement("div");
    backdrop.className = "modal-backdrop";
    backdrop.innerHTML = `
      <div class="modal-card ${size ? "modal-" + size : ""}">
        <div class="modal-header">
          <span class="section-title">${escHtml(title)}</span>
          <button class="icon-btn" data-m="x">×</button>
        </div>
        <div class="modal-body" data-m="body"></div>
        <div class="modal-footer" data-m="footer"></div>
      </div>
    `;
    const bodyWrap = $('[data-m="body"]', backdrop);
    if (typeof bodyEl === "string") bodyWrap.innerHTML = bodyEl;
    else bodyWrap.appendChild(bodyEl);

    const footer = $('[data-m="footer"]', backdrop);
    if (extraLeftEl) {
      footer.appendChild(extraLeftEl);
      const sp = document.createElement("div");
      sp.className = "top-spacer";
      footer.appendChild(sp);
    }
    const close = (calledCancel = false) => {
      backdrop.remove();
      if (calledCancel) onCancel?.();
    };
    if (cancelText) {
      const btnC = document.createElement("button");
      btnC.className = "btn";
      btnC.textContent = cancelText;
      btnC.addEventListener("click", () => close(true));
      footer.appendChild(btnC);
    }
    if (okText) {
      const btnO = document.createElement("button");
      btnO.className = "btn " + (dangerOk ? "btn-danger" : "btn-primary");
      btnO.textContent = okText;
      btnO.addEventListener("click", async () => {
        const keep = onOk ? await onOk(close) : true;
        if (keep !== false) close(false);
      });
      footer.appendChild(btnO);
    }
    $('[data-m="x"]', backdrop).addEventListener("click", () => close(true));
    backdrop.addEventListener("click", (e) => { if (e.target === backdrop) close(true); });
    root.appendChild(backdrop);
    return { backdrop, close };
  }

  function confirmDialog(title, msg, okText = "确认", danger = false) {
    return new Promise((resolve) => {
      openModal({
        title,
        size: "sm",
        bodyEl: `<div>${escHtml(msg)}</div>`,
        okText,
        dangerOk: danger,
        onOk: () => { resolve(true); return true; },
        onCancel: () => resolve(false),
      });
    });
  }

  function promptDialog(title, msg, defaultVal = "", password = false) {
    return new Promise((resolve) => {
      const wrap = document.createElement("div");
      wrap.innerHTML = `<div style="margin-bottom:8px;">${escHtml(msg)}</div><input class="input" type="${password ? "password" : "text"}" value="${escHtml(defaultVal)}" />`;
      const inp = $("input", wrap);
      const modal = openModal({
        title,
        size: "sm",
        bodyEl: wrap,
        onOk: () => { resolve(inp.value.trim()); return true; },
        onCancel: () => resolve(null),
      });
      setTimeout(() => { inp.focus(); inp.select(); }, 30);
      inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { modal.close(false); resolve(inp.value.trim()); } });
    });
  }

  function showDangerModal(match, hostLabel) {
    return new Promise((resolve) => {
      const body = `
        <div class="form-section" style="background:var(--danger-bg);border-color:var(--danger-border);">
          <div style="color:var(--danger-fg);font-size:13.5px;">${escHtml(match.level)} · ${escHtml(match.title)}</div>
          <div style="font-size:12.5px;">${escHtml(match.reason)}</div>
        </div>
        <div class="muted-text">目标主机：${escHtml(hostLabel)}</div>
        <div class="snippet-cmd" style="white-space:pre-wrap;padding:8px 10px;">${escHtml(match.command)}</div>
      `;
      openModal({
        title: "安全护盾 · 高危命令拦截",
        bodyEl: body,
        okText: "我已核对风险，继续执行",
        cancelText: "取消执行（推荐）",
        dangerOk: true,
        onOk: () => { resolve(true); return true; },
        onCancel: () => resolve(false),
      });
    });
  }

  /* ---------- 右侧 416px 滑出式「新建/编辑/快速连接主机」抽屉（与桌面版完全一致，打开即聚焦服务器地址） ---------- */

  function openConnectionModal(prof = null, quickMode = false) {
    const isEdit = Boolean(prof && prof.id && !quickMode);
    const groups = ["默认分组"];
    for (const c of state.connections) {
      if (c.group && !groups.includes(c.group)) groups.push(c.group);
    }
    const defaultGroup =
      prof?.group ||
      (!["全部", "当前在线", "置顶常用"].includes(state.selectedHostGroup) ? state.selectedHostGroup : "默认分组");
    const jumpOpts = state.connections
      .filter((c) => c.id && (!prof || c.id !== prof.id))
      .map((c) => `<option value="${escHtml(c.id)}" ${prof?.jump_host_id === c.id ? "selected" : ""}>${escHtml(c.name)} (${escHtml(c.username)}@${escHtml(c.host)}:${c.port})</option>`)
      .join("");
    const termThemeOpts = Object.entries(state.terminalThemes)
      .map(([k, v]) => `<option value="${k}" ${prof?.terminal_theme === k ? "selected" : ""}>${escHtml(v.label)}</option>`)
      .join("");

    const backdrop = document.createElement("div");
    backdrop.className = "slide-drawer-backdrop";
    backdrop.innerHTML = `
      <aside class="slide-drawer" role="dialog" aria-modal="true">
        <div class="slide-drawer-header">
          <span class="slide-drawer-title">${quickMode ? "快速临时连接" : (isEdit ? "编辑服务器连接" : "新建服务器连接")}</span>
          <button class="icon-btn" data-c="close" title="关闭 (Esc)">×</button>
        </div>

        <div class="slide-drawer-body">
          <!-- 核心行 #1：服务器地址（打开即自动聚焦！）+ 端口 -->
          <div class="field-grid-3-1">
            <div class="field">
              <div class="field-label-row">
                <label class="strong">服务器地址 *</label>
                <span class="pill pill-accent">默认自动聚焦</span>
              </div>
              <input class="input" data-c="host" value="${escHtml(prof?.host || "")}" placeholder="IP 或域名，例如 10.47.61.10" style="height:34px;" />
            </div>
            <div class="field">
              <label>端口</label>
              <input class="input" type="number" min="1" max="65535" data-c="port" value="${prof?.port || 22}" style="height:34px;" />
            </div>
          </div>

          <!-- 核心行 #2：登录账号 + 认证方式 -->
          <div class="field-grid">
            <div class="field">
              <label class="strong">登录账号 *</label>
              <input class="input" data-c="user" value="${escHtml(prof?.username || "")}" placeholder="例如 root" style="height:34px;" />
            </div>
            <div class="field">
              <label>认证方式</label>
              <div class="auth-seg">
                <button type="button" class="${prof?.auth_type !== "private_key" ? "active" : ""}" data-c="modePw">密码</button>
                <button type="button" class="${prof?.auth_type === "private_key" ? "active" : ""}" data-c="modeKey">私钥</button>
              </div>
            </div>
          </div>

          <!-- 核心行 #3：密码 / 私钥输入 -->
          <div data-c="pwBox" class="field ${prof?.auth_type === "private_key" ? "hidden" : ""}">
            <label>登录密码</label>
            <div class="pw-wrap">
              <input class="input" type="password" data-c="password" placeholder="${isEdit && prof.has_password ? "已加密保存，留空保持不变" : "请输入服务器登录密码"}" style="height:34px;" />
              <button type="button" class="btn btn-ghost" data-c="togglePw" style="height:34px;padding:0 10px;">显示</button>
            </div>
          </div>

          <div data-c="keyBox" class="${prof?.auth_type === "private_key" ? "" : "hidden"}" style="display:flex;flex-direction:column;gap:10px;">
            <div class="field">
              <label>本机私钥路径（选填）</label>
              <input class="input" data-c="keyPath" value="${escHtml(prof?.private_key_path || "")}" placeholder="如 C:\\Users\\...\\.ssh\\id_ed25519" />
            </div>
            <div class="field">
              <label>或直接粘贴私钥内容</label>
              <textarea class="textarea" data-c="keyText" placeholder="${isEdit && prof.has_private_key ? "已加密保存，留空保持不变" : "-----BEGIN OPENSSH PRIVATE KEY-----"}"></textarea>
            </div>
            <div class="field">
              <label>私钥保护口令（无口令留空）</label>
              <input class="input" type="password" data-c="passphrase" placeholder="私钥口令" />
            </div>
          </div>

          <!-- 核心行 #4：连接名称 + 分组 -->
          ${quickMode ? "" : `
            <div class="field-grid">
              <div class="field">
                <label>连接名称（留空同步地址）</label>
                <input class="input" data-c="name" value="${escHtml(prof?.name || "")}" placeholder="留空默认与服务器地址同步" style="height:34px;" />
              </div>
              <div class="field">
                <label>分组（可选/手输）</label>
                <input class="input" data-c="group" list="nshellGroupList" value="${escHtml(defaultGroup)}" placeholder="选择或输入分组" style="height:34px;" />
                <datalist id="nshellGroupList">${groups.map((g) => `<option value="${escHtml(g)}"></option>`).join("")}</datalist>
              </div>
            </div>
          `}

          <!-- 核心行 #5：跳板机 -->
          <div class="field">
            <label>跳板机（ProxyJump）</label>
            <select class="select" data-c="jump" style="height:34px;">
              <option value="">直连（不使用跳板机）</option>
              ${jumpOpts}
            </select>
          </div>

          ${quickMode ? `<label class="check-row"><input type="checkbox" data-c="saveQuick" /> 连接的同时保存到「主机库」</label>` : ""}

          <div><button type="button" class="btn btn-ghost" data-c="advToggle" style="padding-left:0;">展开高级设置（默认目录、终端配色、超时与备注） ▾</button></div>
          <div class="form-section hidden" data-c="advCard">
            <div class="field-grid">
              <div class="field span-2">
                <label>默认远程目录</label>
                <input class="input" data-c="defaultDir" value="${escHtml(prof?.default_dir || "")}" placeholder="留空自动进入登录账号主目录" />
              </div>
              <div class="field">
                <label>终端配色</label>
                <select class="select" data-c="termTheme"><option value="">跟随全局默认配色</option>${termThemeOpts}</select>
              </div>
              <div class="field">
                <label>连接超时（秒）</label>
                <input class="input" type="number" min="3" max="120" data-c="timeout" value="${prof?.timeout_seconds || 15}" />
              </div>
              ${quickMode ? "" : `
                <div class="field span-2">
                  <label>备注说明</label>
                  <input class="input" data-c="remark" value="${escHtml(prof?.remark || "")}" placeholder="选填：记录服务器用途或负责人" />
                </div>
              `}
            </div>
            ${quickMode ? "" : `<label class="check-row"><input type="checkbox" data-c="pinned" ${prof?.pinned ? "checked" : ""} /> 置顶常用</label>`}
          </div>

          <div class="muted-text hidden" data-c="testMsg"></div>
        </div>

        <div class="slide-drawer-footer">
          <button type="button" class="btn" data-c="test">测试连通性</button>
          <div class="top-spacer"></div>
          <button type="button" class="btn" data-c="cancel">取消</button>
          <button type="button" class="btn btn-cta" data-c="save">${quickMode ? "立即连接" : "保存主机"}</button>
        </div>
      </aside>
    `;

    let authType = prof?.auth_type === "private_key" ? "private_key" : "password";
    const nameInp = $('[data-c="name"]', backdrop);
    const hostInp = $('[data-c="host"]', backdrop);
    const pwInp = $('[data-c="password"]', backdrop);
    let nameEdited = Boolean(prof && prof.name && prof.name !== prof.host);
    nameInp?.addEventListener("input", () => { nameEdited = Boolean(nameInp.value.trim()); });
    hostInp.addEventListener("input", () => {
      if (nameInp && !nameEdited) nameInp.value = hostInp.value.trim();
    });

    $('[data-c="togglePw"]', backdrop)?.addEventListener("click", (e) => {
      const showing = pwInp.type === "text";
      pwInp.type = showing ? "password" : "text";
      e.currentTarget.textContent = showing ? "显示" : "隐藏";
    });

    const switchMode = (m) => {
      authType = m;
      $('[data-c="modePw"]', backdrop).classList.toggle("active", m === "password");
      $('[data-c="modeKey"]', backdrop).classList.toggle("active", m === "private_key");
      $('[data-c="pwBox"]', backdrop).classList.toggle("hidden", m !== "password");
      $('[data-c="keyBox"]', backdrop).classList.toggle("hidden", m !== "private_key");
    };
    $('[data-c="modePw"]', backdrop).addEventListener("click", () => switchMode("password"));
    $('[data-c="modeKey"]', backdrop).addEventListener("click", () => switchMode("private_key"));
    $('[data-c="advToggle"]', backdrop).addEventListener("click", (e) => {
      const adv = $('[data-c="advCard"]', backdrop);
      adv.classList.toggle("hidden");
      e.currentTarget.textContent = adv.classList.contains("hidden")
        ? "展开高级设置（默认目录、终端配色、超时与备注） ▾"
        : "收起高级设置 ▴";
    });

    const collectPayload = () => ({
      id: isEdit ? prof.id : "",
      name: (nameInp?.value || "").trim() || hostInp.value.trim(),
      group: ($('[data-c="group"]', backdrop)?.value || "默认分组").trim() || "默认分组",
      host: hostInp.value.trim(),
      port: parseInt($('[data-c="port"]', backdrop).value || "22", 10) || 22,
      username: $('[data-c="user"]', backdrop).value.trim(),
      auth_type: authType,
      password: pwInp.value,
      private_key_path: $('[data-c="keyPath"]', backdrop).value.trim(),
      private_key: $('[data-c="keyText"]', backdrop).value.trim(),
      passphrase: $('[data-c="passphrase"]', backdrop).value,
      jump_host_id: $('[data-c="jump"]', backdrop).value,
      default_dir: $('[data-c="defaultDir"]', backdrop).value.trim(),
      terminal_theme: $('[data-c="termTheme"]', backdrop).value,
      timeout_seconds: parseInt($('[data-c="timeout"]', backdrop).value || "15", 10) || 15,
      remark: ($('[data-c="remark"]', backdrop)?.value || "").trim(),
      pinned: Boolean($('[data-c="pinned"]', backdrop)?.checked),
      keep_existing_secret: isEdit,
    });

    const onEsc = (e) => { if (e.key === "Escape") closeDrawer(); };
    const closeDrawer = () => {
      window.removeEventListener("keydown", onEsc);
      backdrop.remove();
    };
    window.addEventListener("keydown", onEsc);
    $('[data-c="close"]', backdrop).addEventListener("click", closeDrawer);
    $('[data-c="cancel"]', backdrop).addEventListener("click", closeDrawer);
    backdrop.addEventListener("click", (e) => { if (e.target === backdrop) closeDrawer(); });

    const btnTest = $('[data-c="test"]', backdrop);
    btnTest.addEventListener("click", async () => {
      const msg = $('[data-c="testMsg"]', backdrop);
      msg.classList.remove("hidden");
      msg.style.color = "var(--warn-fg)";
      msg.textContent = "正在测试连通性...";
      btnTest.disabled = true;
      try {
        const res = await api("/api/connections/test", { method: "POST", body: collectPayload() });
        msg.style.color = "var(--online)";
        msg.textContent = res.message;
      } catch (err) {
        msg.style.color = "var(--danger-fg)";
        msg.textContent = err.message;
      } finally {
        btnTest.disabled = false;
      }
    });

    $('[data-c="save"]', backdrop).addEventListener("click", async () => {
      const payload = collectPayload();
      if (!payload.host || !payload.username) { toast("请填写服务器地址与登录账号", true); return; }
      try {
        if (quickMode) {
          closeDrawer();
          await openQuickSession(payload, Boolean($('[data-c="saveQuick"]', backdrop)?.checked));
        } else if (isEdit) {
          await api(`/api/connections/${prof.id}`, { method: "PUT", body: payload });
          closeDrawer();
          toast(`已更新主机：${payload.name}`);
          await bootstrap();
        } else {
          await api("/api/connections", { method: "POST", body: payload });
          closeDrawer();
          toast(`已保存主机：${payload.name}`);
          await bootstrap();
        }
      } catch (err) {
        toast(err.message, true);
      }
    });

    $("#modalRoot").appendChild(backdrop);
    // 打开瞬间光标直达「服务器地址」输入框
    setTimeout(() => { hostInp.focus(); hostInp.select(); }, 30);
  }

  /* ---------- 在线编辑 / 权限 / 隧道 / 指令 / 巡检 ---------- */

  async function openTextEditorModal(sObj, remotePath) {
    try {
      const res = await api(`/api/sessions/${sObj.session_id}/files/text?path=${encodeURIComponent(remotePath)}`);
      const wrap = document.createElement("div");
      wrap.innerHTML = `<div class="mono-muted" style="margin-bottom:6px;">${escHtml(res.path)}</div><textarea class="textarea" style="min-height:380px;">${escHtml(res.content)}</textarea>`;
      const ta = $("textarea", wrap);
      openModal({
        title: `在线编辑 - ${remotePath.split("/").pop()}`,
        size: "lg",
        bodyEl: wrap,
        okText: "保存到服务器",
        onOk: async () => {
          await api(`/api/sessions/${sObj.session_id}/files/text`, { method: "PUT", body: { path: res.path, content: ta.value, encoding: res.encoding } });
          toast("远程文件已保存");
          refreshFiles(sObj, sObj.currentDir);
          return true;
        },
      });
    } catch (err) { toast(err.message, true); }
  }

  function openChmodModal(sObj, entry) {
    const mode = (entry.mode_int || 0o644) & 0o777;
    const roles = [["所有者", 6], ["同组用户", 3], ["其他用户", 0]];
    const wrap = document.createElement("div");
    wrap.className = "form-section";
    let html = `<table class="data-table"><thead><tr><th>角色</th><th>读 (4)</th><th>写 (2)</th><th>执行 (1)</th></tr></thead><tbody>`;
    for (const [label, shift] of roles) {
      html += `<tr><td>${label}</td>`;
      for (const bit of [4, 2, 1]) {
        html += `<td><input type="checkbox" data-shift="${shift}" data-bit="${bit}" ${((mode >> shift) & bit) ? "checked" : ""} /></td>`;
      }
      html += `</tr>`;
    }
    html += `</tbody></table><div class="section-title" data-p="octal"></div>`;
    wrap.innerHTML = html;

    const calcMode = () => {
      let val = 0;
      $$('input[type="checkbox"]', wrap).forEach((c) => {
        if (c.checked) val |= (parseInt(c.dataset.bit, 10) << parseInt(c.dataset.shift, 10));
      });
      return val;
    };
    const updatePreview = () => { $('[data-p="octal"]', wrap).textContent = `权限数值：${calcMode().toString(8).padStart(3, "0")}`; };
    $$('input[type="checkbox"]', wrap).forEach((c) => c.addEventListener("change", updatePreview));
    updatePreview();

    openModal({
      title: `修改权限 - ${entry.name}`,
      size: "sm",
      bodyEl: wrap,
      okText: "应用权限",
      onOk: async () => {
        await api(`/api/sessions/${sObj.session_id}/files/chmod`, { method: "POST", body: { path: entry.full_path, mode: calcMode() } });
        toast("权限已修改");
        refreshFiles(sObj, sObj.currentDir);
        return true;
      },
    });
  }

  async function openTunnelModal(sObj) {
    const wrap = document.createElement("div");
    wrap.style.display = "flex";
    wrap.style.flexDirection = "column";
    wrap.style.gap = "10px";

    const renderList = async () => {
      const data = await api(`/api/sessions/${sObj.session_id}/tunnels`);
      wrap.innerHTML = `
        <div class="form-section">
          <div style="display:grid;grid-template-columns:1fr 90px 1fr 90px auto;gap:8px;">
            <input class="input input-sm" data-tn="name" placeholder="名称(如 MySQL)" />
            <input class="input input-sm" type="number" data-tn="lport" value="13306" placeholder="本地端口" />
            <input class="input input-sm" data-tn="rhost" value="127.0.0.1" placeholder="远端地址" />
            <input class="input input-sm" type="number" data-tn="rport" value="3306" placeholder="远端端口" />
            <button class="btn btn-mini-primary" data-tn="add">添加</button>
          </div>
        </div>
        <div class="form-section">
          <table class="data-table">
            <thead><tr><th>名称</th><th>本地映射</th><th>远端目标</th><th>状态</th><th>操作</th></tr></thead>
            <tbody>
              ${(data.tunnels || []).map((t) => `
                <tr>
                  <td>${escHtml(t.name)}</td>
                  <td class="mono-muted">127.0.0.1:${t.local_port}</td>
                  <td class="mono-muted">${escHtml(t.remote_host)}:${t.remote_port}</td>
                  <td><span class="pill ${t.running ? "pill-online" : ""}">${t.running ? "转发中" : "已停止"}</span></td>
                  <td>
                    <button class="btn btn-mini-primary" data-toggle="${t.id}">${t.running ? "停止" : "启动"}</button>
                    <button class="btn btn-mini-danger" data-del="${t.id}">删除</button>
                  </td>
                </tr>
              `).join("") || '<tr><td colspan="5" class="muted-text" style="text-align:center;">暂无端口转发规则</td></tr>'}
            </tbody>
          </table>
        </div>
      `;
      $('[data-tn="add"]', wrap).addEventListener("click", async () => {
        try {
          await api("/api/tunnels", {
            method: "POST",
            body: {
              profile_id: data.scope,
              name: $('[data-tn="name"]', wrap).value.trim(),
              local_port: parseInt($('[data-tn="lport"]', wrap).value, 10),
              remote_host: $('[data-tn="rhost"]', wrap).value.trim() || "127.0.0.1",
              remote_port: parseInt($('[data-tn="rport"]', wrap).value, 10),
            },
          });
          await renderList();
        } catch (err) { toast(err.message, true); }
      });
      $$("[data-toggle]", wrap).forEach((b) => b.addEventListener("click", async () => {
        try {
          await api(`/api/sessions/${sObj.session_id}/tunnels/${b.dataset.toggle}/toggle`, { method: "POST" });
          await renderList();
        } catch (err) { toast(err.message, true); }
      }));
      $$("[data-del]", wrap).forEach((b) => b.addEventListener("click", async () => {
        await api(`/api/tunnels/${b.dataset.del}`, { method: "DELETE" });
        await renderList();
      }));
    };

    await renderList();
    openModal({ title: `端口转发隧道 - ${sObj.name}`, size: "lg", bodyEl: wrap, okText: "", cancelText: "关闭" });
  }

  function openSnippetModal(snip = null) {
    const wrap = document.createElement("div");
    wrap.className = "form-section";
    wrap.innerHTML = `
      <div class="field-grid">
        <div class="field"><label>指令名称</label><input class="input" data-sn="name" value="${escHtml(snip?.name || "")}" placeholder="例如：查看容器日志" /></div>
        <div class="field"><label>所属分组</label><input class="input" data-sn="group" value="${escHtml(snip?.group || "系统巡检")}" /></div>
        <div class="field span-2"><label>指令内容（支持 {{参数名:默认值}}）</label><textarea class="textarea" data-sn="cmd">${escHtml(snip?.command || "")}</textarea></div>
        <div class="field span-2"><label>备注说明</label><input class="input" data-sn="remark" value="${escHtml(snip?.remark || "")}" /></div>
      </div>
      <label class="check-row"><input type="checkbox" data-sn="autorun" ${snip ? (snip.auto_run ? "checked" : "") : "checked"} /> 点击执行时自动追加回车</label>
    `;
    openModal({
      title: snip ? "编辑常用指令" : "新增常用指令",
      bodyEl: wrap,
      okText: "保存指令",
      onOk: async () => {
        const body = {
          name: $('[data-sn="name"]', wrap).value.trim(),
          group: $('[data-sn="group"]', wrap).value.trim() || "常用指令",
          command: $('[data-sn="cmd"]', wrap).value.trim(),
          remark: $('[data-sn="remark"]', wrap).value.trim(),
          auto_run: $('[data-sn="autorun"]', wrap).checked,
        };
        if (!body.name || !body.command) { toast("请填写指令名称和内容", true); return false; }
        if (snip?.id) await api(`/api/snippets/${snip.id}`, { method: "PUT", body });
        else await api("/api/snippets", { method: "POST", body });
        await bootstrap();
        toast("常用指令已保存");
        return true;
      },
    });
  }

  function openBatchInspectModal(initialCmd = "", title = "") {
    const online = getOnlineSessions();
    if (!online.length) { toast("请先至少连接一台在线主机", true); return; }

    const wrap = document.createElement("div");
    wrap.style.display = "flex";
    wrap.style.flexDirection = "column";
    wrap.style.gap = "10px";
    wrap.innerHTML = `
      <div style="display:flex;gap:8px;">
        <input class="input" data-b="cmd" value="${escHtml(initialCmd)}" placeholder="输入要在全部选中主机并发执行的巡检命令，例如：df -h" />
        <button class="btn btn-primary" data-b="run">并发执行</button>
      </div>
      <div class="pill-wrap" data-b="hosts">
        ${online.map((s) => `<label class="check-row pill"><input type="checkbox" checked value="${s.session_id}" /> ${escHtml(s.name)}</label>`).join("")}
      </div>
      <div class="inspect-grid" data-b="grid"></div>
    `;

    const doRun = async () => {
      const cmd = $('[data-b="cmd"]', wrap).value.trim();
      const sids = $$('[data-b="hosts"] input:checked', wrap).map((i) => i.value);
      if (!cmd || !sids.length) { toast("请输入命令并勾选目标主机", true); return; }
      const grid = $('[data-b="grid"]', wrap);
      grid.innerHTML = '<div class="muted-text">正在并发执行巡检...</div>';
      try {
        const res = await api("/api/sessions/batch-exec", { method: "POST", body: { session_ids: sids, command: cmd } });
        grid.innerHTML = (res.results || []).map((r) => `
          <div class="inspect-card">
            <div class="inspect-hdr">
              <span>${escHtml(r.label)}</span>
              <span class="pill ${r.ok ? "pill-online" : "pill-danger"}">${r.ok ? "OK" : "ERR"} · ${r.elapsed_ms}ms</span>
            </div>
            <pre class="inspect-pre">${escHtml(r.output)}</pre>
          </div>
        `).join("");
      } catch (err) {
        grid.innerHTML = `<div class="error-text">${escHtml(err.message)}</div>`;
      }
    };

    $('[data-b="run"]', wrap).addEventListener("click", doRun);
    $('[data-b="cmd"]', wrap).addEventListener("keydown", (e) => { if (e.key === "Enter") doRun(); });
    openModal({ title: title ? `多机并发巡检 - ${title}` : "多机并发巡检对比", size: "xl", bodyEl: wrap, okText: "", cancelText: "关闭" });
    if (initialCmd) doRun();
  }

  /* ---------- 4 分页系统设置弹窗 ---------- */

  function openSettingsModal() {
    const st = { ...state.settings };
    const rules = state.highlightRules.map((r) => ({ ...r }));
    const colorPresets = [
      ["珊瑚红", "#F43F5E"], ["琥珀黄", "#FBBF24"], ["翡翠绿", "#34D399"],
      ["天空蓝", "#38BDF8"], ["紫罗兰", "#C084FC"], ["亮橙色", "#FB923C"], ["玫粉色", "#EC4899"],
    ];

    const wrap = document.createElement("div");
    wrap.style.display = "flex";
    wrap.style.flexDirection = "column";
    wrap.style.gap = "12px";
    wrap.innerHTML = `
      <div class="pill-wrap" data-st="tabs">
        <button class="btn btn-seg active" data-tab="0">常规与外观</button>
        <button class="btn btn-seg" data-tab="1">终端与交互</button>
        <button class="btn btn-seg" data-tab="2">高亮规则</button>
        <button class="btn btn-seg" data-tab="3">文件与安全</button>
      </div>

      <div data-page="0" class="form-section">
        <div class="field-grid">
          <div class="field">
            <label>界面主题</label>
            <select class="select" data-s="ui_theme">${Object.entries(state.uiThemes).map(([k, v]) => `<option value="${k}" ${st.ui_theme === k ? "selected" : ""}>${escHtml(v.label)}</option>`).join("")}</select>
          </div>
          <div class="field">
            <label>终端配色</label>
            <select class="select" data-s="default_term_theme">${Object.entries(state.terminalThemes).map(([k, v]) => `<option value="${k}" ${st.default_term_theme === k ? "selected" : ""}>${escHtml(v.label)}</option>`).join("")}</select>
          </div>
          <div class="field">
            <label>终端字号（px）</label>
            <input class="input" type="number" min="10" max="24" data-s="terminal_font_size" value="${st.terminal_font_size || 13}" />
          </div>
          <div class="field">
            <label>光标样式</label>
            <select class="select" data-s="cursor_style">
              <option value="bar" ${st.cursor_style !== "block" ? "selected" : ""}>竖线（默认）</option>
              <option value="block" ${st.cursor_style === "block" ? "selected" : ""}>方块</option>
            </select>
          </div>
          <div class="field span-2">
            <label>默认布局</label>
            <select class="select" data-s="default_layout">
              <option value="split_h" ${(st.default_layout || "split_h") === "split_h" ? "selected" : ""}>左右分屏（左侧文件、右侧终端）</option>
              <option value="split_v" ${st.default_layout === "split_v" ? "selected" : ""}>上下分屏（上方终端、下方文件）</option>
              <option value="terminal_only" ${st.default_layout === "terminal_only" ? "selected" : ""}>仅显示远程终端</option>
              <option value="files_only" ${st.default_layout === "files_only" ? "selected" : ""}>仅显示远程文件管理</option>
            </select>
          </div>
          <div class="field span-2" style="padding-top:6px;border-top:1px solid var(--border);">
            <div class="field-label-row">
              <label class="strong">软件更新（当前 v${escHtml(state.appVersion)}）</label>
              <button type="button" class="btn btn-mini-primary" data-s="checkUpd">检查新版本</button>
            </div>
            <input class="input" data-s="update_repo" value="${escHtml(st.update_repo || "")}" placeholder="${escHtml(state.defaultUpdateRepo || "例如：用户名/NShell（留空使用发行内置仓库）")}" />
            <div class="muted-text hidden" data-s="updMsg"></div>
          </div>
        </div>
      </div>

      <div data-page="1" class="hidden" style="display:flex;flex-direction:column;gap:10px;">
        <div class="form-section">
          <div class="section-title">智能增强与断线重连</div>
          <label class="check-row"><input type="checkbox" data-s="enable_health_bar" ${st.enable_health_bar ? "checked" : ""} /> 在会话顶部展示免安装服务器实时体检指标（CPU / MEM / DISK / LOAD）</label>
          <label class="check-row"><input type="checkbox" data-s="enable_safety_shield" ${st.enable_safety_shield ? "checked" : ""} /> 开启高危命令安全护盾（误删根目录、格式化、删库拦截确认）</label>
          <label class="check-row"><input type="checkbox" data-s="enable_smart_highlight" ${st.enable_smart_highlight ? "checked" : ""} /> 开启终端智能日志与自定义关键词高亮</label>
          <label class="check-row"><input type="checkbox" data-s="auto_reconnect" ${st.auto_reconnect !== false ? "checked" : ""} /> 开启网络异常断线自动重连</label>
        </div>
        <div class="form-section">
          <div class="section-title">复制、右键与日志归档</div>
          <label class="check-row"><input type="checkbox" data-s="auto_copy_on_select" ${st.auto_copy_on_select ? "checked" : ""} /> 鼠标划选终端文字松手后自动复制到剪贴板</label>
          <div class="field">
            <label>终端右键行为</label>
            <select class="select" data-s="right_click_mode">
              <option value="smart" ${st.right_click_mode === "smart" ? "selected" : ""}>智能模式（有选中复制，无选中粘贴）</option>
              <option value="copy" ${st.right_click_mode === "copy" ? "selected" : ""}>右键直接复制选中内容</option>
              <option value="menu" ${st.right_click_mode === "menu" ? "selected" : ""}>右键弹出操作菜单</option>
            </select>
          </div>
          <label class="check-row"><input type="checkbox" data-s="auto_archive_logs" ${st.auto_archive_logs ? "checked" : ""} /> 开启会话操作日志自动落盘（当前目录：${escHtml(state.logDir)}）</label>
          <input class="input" data-s="log_archive_dir" value="${escHtml(st.log_archive_dir || "")}" placeholder="自定义日志归档目录（留空使用默认目录）" />
        </div>
      </div>

      <div data-page="2" class="hidden" style="display:flex;flex-direction:column;gap:10px;">
        <div class="form-section">
          <div style="display:flex;gap:8px;">
            <input class="input" data-hl="pat" placeholder="输入关键词或正则，例如：OutOfMemory、prod-db" />
            <select class="select" data-hl="col" style="width:110px;">${colorPresets.map(([n, h]) => `<option value="${h}">${n}</option>`).join("")}</select>
            <button type="button" class="btn btn-mini-primary" data-hl="add">添加</button>
          </div>
          <div class="row-actions" style="gap:14px;">
            <label class="check-row"><input type="checkbox" data-hl="regex" /> 正则表达式</label>
            <label class="check-row"><input type="checkbox" data-hl="case" /> 区分大小写</label>
          </div>
        </div>
        <div class="form-section">
          <table class="data-table"><thead><tr><th>关键词 / 正则</th><th>颜色</th><th>方式</th><th>操作</th></tr></thead><tbody data-hl="tbody"></tbody></table>
        </div>
      </div>

      <div data-page="3" class="hidden" style="display:flex;flex-direction:column;gap:10px;">
        <div class="form-section">
          <div class="field">
            <label>上传重名处理策略</label>
            <select class="select" data-s="upload_conflict_mode">
              <option value="overwrite" ${st.upload_conflict_mode !== "skip" ? "selected" : ""}>直接覆盖同名远程文件</option>
              <option value="skip" ${st.upload_conflict_mode === "skip" ? "selected" : ""}>自动跳过同名远程文件</option>
            </select>
          </div>
          <label class="check-row"><input type="checkbox" data-s="show_hidden_files" ${st.show_hidden_files ? "checked" : ""} /> 远程文件列表默认显示隐藏文件</label>
          <label class="check-row"><input type="checkbox" data-s="auto_trust_host_key" ${st.auto_trust_host_key ? "checked" : ""} /> 主机指纹变动时自动更新已信任指纹</label>
        </div>
        <div class="form-section">
          <div class="section-title">已信任服务器指纹</div>
          <table class="data-table">
            <thead><tr><th>服务器地址</th><th>指纹摘要</th><th>操作</th></tr></thead>
            <tbody data-th="tbody"></tbody>
          </table>
        </div>
      </div>
    `;

    $$('[data-st="tabs"] button', wrap).forEach((b) => {
      b.addEventListener("click", () => {
        const idx = b.dataset.tab;
        $$('[data-st="tabs"] button', wrap).forEach((x) => x.classList.toggle("active", x.dataset.tab === idx));
        $$("[data-page]", wrap).forEach((p) => p.classList.toggle("hidden", p.dataset.page !== idx));
      });
    });

    const renderRules = () => {
      const tb = $('[data-hl="tbody"]', wrap);
      tb.innerHTML = rules.map((r, i) => `
        <tr>
          <td style="color:${escHtml(r.color)}">${escHtml(r.pattern)}</td>
          <td style="color:${escHtml(r.color)}">● ${escHtml(r.color)}</td>
          <td>${r.is_regex ? "正则" : "关键词"}${r.case_sensitive ? " · 区分大小写" : ""}</td>
          <td><button type="button" class="btn btn-mini-danger" data-rdel="${i}">删除</button></td>
        </tr>
      `).join("") || '<tr><td colspan="4" class="muted-text" style="text-align:center;">暂无自定义高亮规则</td></tr>';
      $$("[data-rdel]", tb).forEach((b) => b.addEventListener("click", () => {
        rules.splice(parseInt(b.dataset.rdel, 10), 1);
        renderRules();
      }));
    };
    renderRules();

    $('[data-hl="add"]', wrap).addEventListener("click", () => {
      const pat = $('[data-hl="pat"]', wrap).value.trim();
      if (!pat) return;
      rules.push({
        pattern: pat,
        color: $('[data-hl="col"]', wrap).value,
        is_regex: $('[data-hl="regex"]', wrap).checked,
        case_sensitive: $('[data-hl="case"]', wrap).checked,
        enabled: true,
      });
      $('[data-hl="pat"]', wrap).value = "";
      renderRules();
    });

    const renderTrusted = () => {
      const tb = $('[data-th="tbody"]', wrap);
      tb.innerHTML = (state.trustedHosts || []).map((h) => `
        <tr>
          <td class="mono-muted" style="color:var(--text);">${escHtml(h.address)}</td>
          <td class="mono-muted">${escHtml(h.fingerprint)}</td>
          <td><button type="button" class="btn btn-mini-danger" data-tdel="${escHtml(h.address)}">移除</button></td>
        </tr>
      `).join("") || '<tr><td colspan="3" class="muted-text" style="text-align:center;">暂无已信任主机指纹</td></tr>';
      $$("[data-tdel]", tb).forEach((b) => b.addEventListener("click", async () => {
        await api(`/api/trusted-hosts/${encodeURIComponent(b.dataset.tdel)}`, { method: "DELETE" });
        state.trustedHosts = state.trustedHosts.filter((x) => x.address !== b.dataset.tdel);
        renderTrusted();
      }));
    };
    renderTrusted();

    $('[data-s="checkUpd"]', wrap)?.addEventListener("click", async () => {
      const msg = $('[data-s="updMsg"]', wrap);
      const repoVal = ($('[data-s="update_repo"]', wrap)?.value || "").trim();
      msg.classList.remove("hidden");
      msg.textContent = "正在连接 GitHub Releases 检查更新...";
      try {
        const res = await api(`/api/updates/check?repo=${encodeURIComponent(repoVal)}`);
        if (!res.configured) {
          msg.textContent = res.message || "尚未配置 GitHub 更新仓库";
        } else if (!res.has_update) {
          msg.textContent = `当前已是最新版本 v${res.current_version}`;
        } else {
          const rel = res.release;
          msg.innerHTML = `发现新版本 <strong>v${escHtml(rel.version)}</strong>（${escHtml(rel.published_at || "")}） · <a href="${escHtml(rel.html_url)}" target="_blank" rel="noopener" style="color:var(--accent-text);">前往下载</a>`;
        }
      } catch (err) {
        msg.textContent = `检查失败：${err.message}`;
      }
    });

    openModal({
      title: "系统设置",
      size: "lg",
      bodyEl: wrap,
      okText: "保存设置",
      onOk: async () => {
        const next = {
          ui_theme: $('[data-s="ui_theme"]', wrap).value,
          default_term_theme: $('[data-s="default_term_theme"]', wrap).value,
          terminal_font_size: parseInt($('[data-s="terminal_font_size"]', wrap).value || "13", 10),
          cursor_style: $('[data-s="cursor_style"]', wrap).value === "block" ? "block" : "bar",
          default_layout: $('[data-s="default_layout"]', wrap).value || "split_h",
          update_repo: ($('[data-s="update_repo"]', wrap)?.value || "").trim(),
          enable_health_bar: $('[data-s="enable_health_bar"]', wrap).checked,
          enable_safety_shield: $('[data-s="enable_safety_shield"]', wrap).checked,
          enable_smart_highlight: $('[data-s="enable_smart_highlight"]', wrap).checked,
          auto_reconnect: $('[data-s="auto_reconnect"]', wrap).checked,
          auto_copy_on_select: $('[data-s="auto_copy_on_select"]', wrap).checked,
          right_click_mode: $('[data-s="right_click_mode"]', wrap).value,
          auto_archive_logs: $('[data-s="auto_archive_logs"]', wrap).checked,
          log_archive_dir: $('[data-s="log_archive_dir"]', wrap).value.trim(),
          upload_conflict_mode: $('[data-s="upload_conflict_mode"]', wrap).value,
          show_hidden_files: $('[data-s="show_hidden_files"]', wrap).checked,
          auto_trust_host_key: $('[data-s="auto_trust_host_key"]', wrap).checked,
        };
        state.settings = await api("/api/settings", { method: "PUT", body: next });
        state.highlightRules = await api("/api/highlight-rules", { method: "PUT", body: rules });
        applyUITheme(state.settings.ui_theme);
        for (const s of state.sessions.values()) {
          s.applyThemeAndFont();
          s.applyLayout(state.settings.default_layout);
        }
        toast("系统设置已保存并立即生效");
        return true;
      },
    });
  }

  /* ---------- Ctrl+K 全局命令面板 ---------- */

  function openCommandPalette() {
    const entries = [];
    const onlineIds = getOnlineProfileIds();
    for (const c of state.connections) {
      entries.push({
        cat: onlineIds.has(c.id) ? "在线主机" : "主机",
        title: c.name,
        sub: `${c.username}@${c.host}:${c.port} · ${c.group}`,
        key: `${c.name} ${c.host} ${c.username} ${c.group} ${c.remark}`.toLowerCase(),
        run: () => connectOrFocusProfile(c),
      });
    }
    for (const s of state.snippets) {
      entries.push({
        cat: "指令",
        title: s.name,
        sub: s.remark || s.command,
        key: `${s.name} ${s.command} ${s.group}`.toLowerCase(),
        run: () => runSnippet(s, true),
      });
    }
    entries.push(
      { cat: "功能", title: "新建服务器主机", sub: "保存新主机并加密凭据", key: "新建 主机", run: () => openConnectionModal() },
      { cat: "功能", title: "快速临时连接", sub: "直接输入地址与密码秒连", key: "快速 连接", run: () => openConnectionModal(null, true) },
      { cat: "功能", title: "多机并发巡检", sub: "一条指令并发巡检全部在线主机", key: "多机 巡检", run: () => openBatchInspectModal() },
      { cat: "功能", title: "打开系统设置", sub: "皮肤、终端配色、高亮规则、日志归档与自动重连", key: "设置 主题 高亮", run: () => openSettingsModal() }
    );

    const backdrop = document.createElement("div");
    backdrop.className = "modal-backdrop";
    backdrop.innerHTML = `
      <div class="palette-card">
        <div class="palette-input-wrap">
          <input class="input" placeholder="输入主机名、IP、常用指令，或直接输入 root@10.0.0.1 回车秒连..." />
        </div>
        <div class="palette-list"></div>
      </div>
    `;
    const inp = $("input", backdrop);
    const listEl = $(".palette-list", backdrop);
    let filtered = [];
    let selIdx = 0;

    const close = () => backdrop.remove();
    const render = () => {
      const raw = inp.value.trim();
      const kw = raw.toLowerCase();
      filtered = entries.filter((e) => !kw || e.key.includes(kw));
      const directMatch = /^([^@\s]+)@([^\s:]+)(?::(\d+))?$/.exec(raw);
      if (directMatch) {
        filtered.unshift({
          cat: "秒连",
          title: `快速连接到 ${directMatch[1]}@${directMatch[2]}:${directMatch[3] || 22}`,
          sub: "按回车直接打开快速连接表单",
          run: () => openConnectionModal({ username: directMatch[1], host: directMatch[2], port: parseInt(directMatch[3] || "22", 10) }, true),
        });
      }
      selIdx = Math.max(0, Math.min(selIdx, filtered.length - 1));
      listEl.innerHTML = filtered.slice(0, 12).map((e, i) => `
        <div class="palette-item ${i === selIdx ? "selected" : ""}" data-pi="${i}">
          <span class="pill ${e.cat === "在线主机" ? "pill-online" : ""}">${escHtml(e.cat)}</span>
          <div style="flex:1;min-width:0;">
            <div style="color:var(--text-strong);">${escHtml(e.title)}</div>
            <div class="muted-text" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escHtml(e.sub)}</div>
          </div>
        </div>
      `).join("") || '<div class="muted-text" style="padding:18px;text-align:center;">未找到匹配项</div>';
      $$("[data-pi]", listEl).forEach((el) => el.addEventListener("click", () => {
        const item = filtered[parseInt(el.dataset.pi, 10)];
        close();
        item?.run();
      }));
    };

    inp.addEventListener("input", () => { selIdx = 0; render(); });
    inp.addEventListener("keydown", (e) => {
      if (e.key === "Escape") close();
      else if (e.key === "ArrowDown") { e.preventDefault(); selIdx = Math.min(filtered.length - 1, selIdx + 1); render(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); selIdx = Math.max(0, selIdx - 1); render(); }
      else if (e.key === "Enter" && filtered[selIdx]) { e.preventDefault(); const it = filtered[selIdx]; close(); it.run(); }
    });
    backdrop.addEventListener("click", (e) => { if (e.target === backdrop) close(); });
    $("#modalRoot").appendChild(backdrop);
    render();
    inp.focus();
  }

  /* ---------- 导入 / 导出 ---------- */

  async function handleIOAction(action) {
    closeAllPopovers();
    if (action === "ssh-local") {
      try {
        const res = await api("/api/import/ssh-config", { method: "POST", body: { use_local: true } });
        toast(`成功导入 ${res.imported} 台主机（跳过 ${res.skipped} 台重复）`);
        await bootstrap();
      } catch (err) { toast(err.message, true); }
    } else if (action === "ssh-file") {
      const inp = $("#hiddenFileInput");
      inp.value = "";
      inp.multiple = false;
      inp.accept = "";
      inp.onchange = async () => {
        const f = inp.files?.[0];
        if (!f) return;
        try {
          const res = await api("/api/import/ssh-config", { method: "POST", body: { use_local: false, content: await f.text() } });
          toast(`成功导入 ${res.imported} 台主机（跳过 ${res.skipped} 台重复）`);
          await bootstrap();
        } catch (err) { toast(err.message, true); }
      };
      inp.click();
    } else if (action === "backup-export") {
      const pwd = await promptDialog("导出加密配置备份", "请设置备份文件保护口令（至少 4 位）：", "", true);
      if (!pwd) return;
      try {
        const bundle = await api("/api/backup/export", { method: "POST", body: { passphrase: pwd } });
        const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "NShell配置备份.nshell";
        a.click();
        URL.revokeObjectURL(url);
        toast("加密备份文件已导出");
      } catch (err) { toast(err.message, true); }
    } else if (action === "backup-import") {
      const inp = $("#hiddenFileInput");
      inp.value = "";
      inp.multiple = false;
      inp.accept = ".nshell,.json";
      inp.onchange = async () => {
        const f = inp.files?.[0];
        if (!f) return;
        let bundle;
        try { bundle = JSON.parse(await f.text()); } catch (_) { toast("备份文件格式无效", true); return; }
        const pwd = await promptDialog("解密导入备份", "请输入导出该备份文件时设置的口令：", "", true);
        if (!pwd) return;
        try {
          const res = await api("/api/backup/import", { method: "POST", body: { passphrase: pwd, bundle } });
          toast(`导入成功：主机 ${res.hosts} 台、指令 ${res.snippets} 条、高亮规则 ${res.rules} 条`);
          await bootstrap();
        } catch (err) { toast(err.message, true); }
      };
      inp.click();
    }
  }

  /* ---------- 全局事件 ---------- */

  function bindGlobalEvents() {
    document.addEventListener("click", (e) => {
      if (!e.target.closest("#popoverRoot") && !e.target.closest("#btnImportSSH") && !e.target.closest("#btnBackupMenu")) {
        closeAllPopovers();
      }
    });

    $("#btnAuthSubmit").addEventListener("click", submitAuth);
    $("#inpAuthPwd").addEventListener("keydown", (e) => { if (e.key === "Enter") submitAuth(); });

    $("#brandHome").addEventListener("click", () => switchTab("hosts"));

    $("#btnViewCard").addEventListener("click", () => {
      state.hostViewMode = "card";
      $("#btnViewCard").classList.add("active");
      $("#btnViewTable").classList.remove("active");
      renderHostsPage();
    });
    $("#btnViewTable").addEventListener("click", () => {
      state.hostViewMode = "table";
      $("#btnViewTable").classList.add("active");
      $("#btnViewCard").classList.remove("active");
      renderHostsPage();
    });

    $("#navSnippets").addEventListener("click", () => {
      $("#snippetDrawer").classList.toggle("hidden");
      $("#navSnippets").classList.toggle("active", !$("#snippetDrawer").classList.contains("hidden"));
      setTimeout(() => state.sessions.get(state.activeTabId)?.fitAll(), 40);
    });
    $("#btnCloseSnippets").addEventListener("click", () => {
      $("#snippetDrawer").classList.add("hidden");
      $("#navSnippets").classList.remove("active");
      setTimeout(() => state.sessions.get(state.activeTabId)?.fitAll(), 40);
    });
    $("#btnAddSnippet").addEventListener("click", () => openSnippetModal());
    $("#inpSnippetSearch").addEventListener("input", renderSnippetsDrawer);

    $("#navTheme").addEventListener("click", (e) => {
      e.stopPropagation();
      const entries = Object.entries(state.uiThemes);
      const items = [];
      entries.forEach(([k, v], idx) => {
        if (idx === 3) items.push({ sep: true });
        items.push({
          label: (state.settings.ui_theme === k ? "✓ " : "　") + v.label,
          onClick: async () => {
            state.settings = await api("/api/settings", { method: "PUT", body: { ui_theme: k } });
            applyUITheme(k);
          },
        });
      });
      showPopoverMenu(e.currentTarget, items);
    });
    $("#navSettings").addEventListener("click", openSettingsModal);

    $("#btnPlusTab").addEventListener("click", (e) => {
      e.stopPropagation();
      const items = [
        { label: "新建并保存主机...", onClick: () => openConnectionModal(null, false) },
        { label: "快速临时连接...", onClick: () => openConnectionModal(null, true) },
      ];
      if (state.connections.length) {
        items.push({ sep: true });
        for (const c of state.connections.slice(0, 10)) {
          items.push({ label: `${c.name}（${c.host}）`, onClick: () => connectOrFocusProfile(c) });
        }
      }
      showPopoverMenu(e.currentTarget, items);
    });

    $("#btnOpenPalette").addEventListener("click", openCommandPalette);
    $("#btnBatchInspect").addEventListener("click", () => openBatchInspectModal());
    $("#btnQuickConnect").addEventListener("click", () => openConnectionModal(null, true));
    $("#btnNewHost").addEventListener("click", () => openConnectionModal(null, false));
    $("#inpHostSearch").addEventListener("input", renderHostsPage);

    $("#btnImportSSH").addEventListener("click", (e) => {
      e.stopPropagation();
      showPopoverMenu(e.currentTarget, [
        { label: "从本机 ~/.ssh/config 导入", onClick: () => handleIOAction("ssh-local") },
        { label: "选择 SSH Config 文件导入...", onClick: () => handleIOAction("ssh-file") },
      ]);
    });
    $("#btnBackupMenu").addEventListener("click", (e) => {
      e.stopPropagation();
      showPopoverMenu(e.currentTarget, [
        { label: "导出 NShell 加密备份 (.nshell)...", onClick: () => handleIOAction("backup-export") },
        { label: "导入 NShell 加密备份 (.nshell)...", onClick: () => handleIOAction("backup-import") },
      ]);
    });

    const toggleBroadcast = (on) => {
      if (on && getOnlineSessions().length < 2) { toast("至少需要同时在线 2 台主机才能开启同步输入", true); return; }
      state.broadcastEnabled = on;
      $("#btnBroadcast").classList.toggle("active", on);
      $("#broadcastBanner").classList.toggle("hidden", !on);
      if (on) $("#broadcastInfo").textContent = `多机同步输入已开启：当前终端敲入的指令将实时同步到全部 ${getOnlineSessions().length} 台在线主机`;
      setTimeout(() => state.sessions.get(state.activeTabId)?.fitAll(), 40);
    };
    $("#btnBroadcast").addEventListener("click", () => toggleBroadcast(!state.broadcastEnabled));
    $("#btnStopBroadcast").addEventListener("click", () => toggleBroadcast(false));

    window.addEventListener("resize", () => state.sessions.get(state.activeTabId)?.fitAll());
    window.addEventListener("keydown", (e) => {
      if (!e.ctrlKey || e.altKey) return;
      const k = e.key.toLowerCase();
      if (k === "k") {
        e.preventDefault();
        openCommandPalette();
      } else if (k === "f") {
        const s = state.sessions.get(state.activeTabId);
        if (s) { e.preventDefault(); s.openSearch(); }
      } else if (k === "b") {
        const s = state.sessions.get(state.activeTabId);
        if (s) { e.preventDefault(); $('[data-t="toggleFiles"]', s.el)?.click(); }
      } else if (e.key === "\\") {
        const s = state.sessions.get(state.activeTabId);
        if (s) { e.preventDefault(); $('[data-t="split"]', s.el)?.click(); }
      } else if (k >= "1" && k <= "9") {
        const idx = parseInt(k, 10) - 1;
        const tabIds = ["hosts", ...Array.from(state.sessions.keys())];
        if (idx < tabIds.length) { e.preventDefault(); switchTab(tabIds[idx]); }
      }
    });
  }

  async function init() {
    bindGlobalEvents();
    try {
      const st = await api("/api/auth/status");
      if (st.auth_required && !st.authenticated) showAuthOverlay();
      else await bootstrap();
    } catch (err) {
      toast("初始化失败：" + err.message, true);
    }
  }

  init();
})();
