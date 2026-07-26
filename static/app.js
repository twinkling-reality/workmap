const $ = (sel, el = document) => el.querySelector(sel);

const state = {
  profiles: [],
  projects: [],
  themeFor: null,
};

function fmtMb(mb) {
  if (mb == null) return "—";
  if (mb >= 1024) return `${(mb / 1024).toFixed(1)}G`;
  return `${mb}M`;
}

async function api(path, body) {
  const res = await fetch(path, {
    method: body ? "POST" : "GET",
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

function closeThemePop() {
  const pop = $("#theme-pop");
  pop.hidden = true;
  state.themeFor = null;
  document.querySelectorAll(".project.open-theme").forEach((el) => el.classList.remove("open-theme"));
}

function openThemePop(projectName, anchorBtn) {
  const pop = $("#theme-pop");
  const list = $("#theme-list");
  const project = state.projects.find((p) => p.name === projectName);
  state.themeFor = projectName;
  document.querySelectorAll(".project").forEach((el) => {
    el.classList.toggle("open-theme", el.dataset.name === projectName);
  });

  list.innerHTML = "";
  for (const p of state.profiles) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "theme-opt" + (project && project.profile === p.name ? " active" : "");
    btn.innerHTML = `<span class="theme-swatch" style="background:${p.swatch.rail}"></span><span>${escapeHtml(p.name)}</span>`;
    btn.addEventListener("click", async () => {
      try {
        await api("/api/theme", { project: projectName, profile: p.name });
        closeThemePop();
        await refresh();
      } catch (e) {
        alert(e.message);
      }
    });
    list.appendChild(btn);
  }

  pop.hidden = false;
  const rect = anchorBtn.getBoundingClientRect();
  const popW = pop.offsetWidth;
  const popH = pop.offsetHeight;
  let left = rect.left;
  let top = rect.bottom + 8;
  if (left + popW > window.innerWidth - 12) left = window.innerWidth - popW - 12;
  if (top + popH > window.innerHeight - 12) top = rect.top - popH - 8;
  pop.style.left = `${Math.max(12, left)}px`;
  pop.style.top = `${Math.max(12, top)}px`;
}

function escapeHtml(s) {
  return String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function sessionRow(s) {
  const li = document.createElement("li");
  li.className = `session ${s.kind}`;
  const kind = s.kind === "bg" ? `<span class="session-kind">bg</span>` : `<span class="session-kind">win</span>`;
  li.innerHTML = `
    <span class="session-label" title="${escapeHtml(s.title || s.label)}">${kind}${escapeHtml(s.label)}</span>
    <span class="session-mb">${fmtMb(s.mb)}</span>
  `;
  if (s.window_id != null) {
    li.addEventListener("click", async () => {
      try {
        await api("/api/focus", { window_id: s.window_id });
      } catch (e) {
        alert(e.message);
      }
    });
  }
  return li;
}

function renderProject(p) {
  const el = document.createElement("section");
  el.className = "project";
  el.dataset.name = p.name;
  el.style.setProperty("--rail", p.swatch.rail);
  el.style.setProperty("--tint", p.swatch.bg);

  const winLabel = p.window_count ? `${p.window_count} window${p.window_count === 1 ? "" : "s"}` : "no windows";
  const bgCount = p.session_count - p.window_count;
  const bgLabel = bgCount > 0 ? ` · ${bgCount} bg` : "";

  el.innerHTML = `
    <div class="project-head">
      <div class="project-title">
        <h2 class="project-name">${escapeHtml(p.name)}</h2>
        <div class="project-meta">${winLabel}${bgLabel} · ${escapeHtml(p.profile)}</div>
      </div>
      <div class="project-ram">${fmtMb(p.mb)}</div>
      <div class="actions">
        <button type="button" class="btn btn-primary" data-act="focus" ${p.window_count ? "" : "disabled"}>Focus</button>
        <button type="button" class="btn" data-act="gather" ${p.window_count ? "" : "disabled"}>Gather</button>
        <button type="button" class="btn" data-act="color"><span class="dot"></span>Color</button>
      </div>
    </div>
  `;

  const sessions = document.createElement("ul");
  sessions.className = "sessions";
  for (const s of p.sessions) sessions.appendChild(sessionRow(s));
  el.appendChild(sessions);

  if (p.hidden_count > 0) {
    const more = document.createElement("button");
    more.type = "button";
    more.className = "more";
    more.textContent = `+${p.hidden_count} more session${p.hidden_count === 1 ? "" : "s"}`;
    more.addEventListener("click", () => el.classList.toggle("expanded"));

    const hidden = document.createElement("ul");
    hidden.className = "sessions hidden-block";
    for (const s of p.hidden_sessions) hidden.appendChild(sessionRow(s));

    el.appendChild(more);
    el.appendChild(hidden);
  }

  el.querySelector('[data-act="focus"]').addEventListener("click", async (e) => {
    e.stopPropagation();
    try {
      await api("/api/focus", { project: p.name });
    } catch (err) {
      alert(err.message);
    }
  });
  el.querySelector('[data-act="gather"]').addEventListener("click", async (e) => {
    e.stopPropagation();
    try {
      await api("/api/gather", { project: p.name });
    } catch (err) {
      alert(err.message);
    }
  });
  el.querySelector('[data-act="color"]').addEventListener("click", (e) => {
    e.stopPropagation();
    if (state.themeFor === p.name) closeThemePop();
    else openThemePop(p.name, e.currentTarget);
  });

  return el;
}

function render(data) {
  state.profiles = data.profiles || [];
  state.projects = data.projects || [];

  $("#tracked").textContent = fmtMb(data.tracked_mb);
  $("#free").textContent = data.mem?.free_mb != null ? fmtMb(data.mem.free_mb) : "—";
  const swap = parseFloat(data.mem?.swap_mb);
  $("#swap").textContent = data.mem?.swap_mb != null ? `${data.mem.swap_mb}M` : "—";
  $("#swap-wrap").classList.toggle("warn", !Number.isNaN(swap) && swap > 3000);

  const root = $("#projects");
  root.innerHTML = "";
  if (!state.projects.length) {
    root.innerHTML = `<div class="empty">Nothing running under your project roots right now.</div>`;
    return;
  }
  for (const p of state.projects) root.appendChild(renderProject(p));
}

async function refresh() {
  try {
    const data = await api("/api/state");
    render(data);
  } catch (e) {
    console.error(e);
  }
}

$("#refresh").addEventListener("click", refresh);
document.addEventListener("click", (e) => {
  if (!$("#theme-pop").hidden && !e.target.closest("#theme-pop") && !e.target.closest('[data-act="color"]')) {
    closeThemePop();
  }
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeThemePop();
});

refresh();
setInterval(refresh, 2500);
