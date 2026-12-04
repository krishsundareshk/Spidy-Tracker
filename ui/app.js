(() => {
  const TOKEN = window.__SESSION_TOKEN__ || "";
  const $ = (id) => document.getElementById(id);

  let state = {
    date: todayISO(),
    day: null,
    recent: null,
    habits: [],
    categories: ["Deep Work", "Health", "Learning", "Personal", "Admin", "Side Project"],
    selectedCategory: "Deep Work",
    activeCategoryFilter: "All",
    selectedProvider: "ollama",
    profile: "",
    config: { provider: "ollama", model: "llama3.2", api_key: "", base_url: "http://127.0.0.1:11434" },
    analyzing: false,
  };

  let saveTimer = null;
  let toastTimer = null;

  function todayISO() {
    const d = new Date();
    const off = d.getTimezoneOffset() * 60000;
    return new Date(d.getTime() - off).toISOString().slice(0, 10);
  }

  function shiftDate(iso, deltaDays) {
    const [y, m, d] = iso.split("-").map(Number);
    const dt = new Date(Date.UTC(y, m - 1, d + deltaDays));
    return dt.toISOString().slice(0, 10);
  }

  function computeHours(bed, wake) {
    if (!bed || !wake) return null;
    const [bh, bm] = bed.split(":").map(Number);
    const [wh, wm] = wake.split(":").map(Number);
    if ([bh, bm, wh, wm].some(Number.isNaN)) return null;
    const diff = ((wh * 60 + wm) - (bh * 60 + bm) + 1440) % 1440;
    return Math.round((diff / 60) * 100) / 100;
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderMarkdown(md) {
    if (!md || !md.trim()) return "";
    const lines = md.replace(/\r\n/g, "\n").split("\n");
    let html = "";
    let inList = false;

    const inline = (s) =>
      escapeHtml(s)
        .replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
        .replace(/\*([^*]+)\*/g, "<em>$1</em>")
        .replace(/_([^_]+)_/g, "<em>$1</em>");

    for (const raw of lines) {
      const line = raw.trimEnd();
      const bullet = line.match(/^\s*[-*]\s+(.*)$/);
      if (bullet) {
        if (!inList) {
          html += "<ul>";
          inList = true;
        }
        html += `<li>${inline(bullet[1])}</li>`;
        continue;
      }
      if (inList) {
        html += "</ul>";
        inList = false;
      }
      if (!line.trim()) continue;
      const h = line.match(/^(#{1,3})\s+(.*)$/);
      if (h) {
        const lvl = h[1].length;
        html += `<h${lvl}>${inline(h[2])}</h${lvl}>`;
      } else {
        html += `<p>${inline(line)}</p>`;
      }
    }
    if (inList) html += "</ul>";
    return html;
  }

  function showToast(msg, isError = false) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.toggle("error", isError);
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), isError ? 5500 : 2800);
  }

  function applyTheme(theme) {
    const t = theme === "bnd" ? "bnd" : "tasm";
    document.documentElement.dataset.theme = t;
    localStorage.setItem("spider_log_theme", t);
    $("themeToggleLabel").textContent = t === "tasm" ? "Amazing" : "Brand New Day";
  }

  function switchTab(tabName) {
    document.querySelectorAll(".seg-btn").forEach((b) => {
      const active = b.dataset.tab === tabName;
      b.classList.toggle("active", active);
      b.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".tab-panel").forEach((p) => {
      p.classList.toggle("active", p.id === `tab-${tabName}`);
    });
  }

  async function api(path, options = {}) {
    const res = await fetch(path, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        "X-Session-Token": TOKEN,
        ...(options.headers || {}),
      },
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
    return data;
  }

  async function loadDay(dateStr) {
    state.date = dateStr;
    $("datePicker").value = dateStr;
    const data = await api(`/api/day?date=${encodeURIComponent(dateStr)}`);
    state.day = data.day;
    state.recent = data.recent;
    state.habits = data.habits || [];
    const mergedCats = new Set([...state.categories, ...(data.categories || [])]);
    for (const t of state.day.tasks) mergedCats.add(t.category);
    state.categories = [...mergedCats];
    if (!state.categories.includes(state.selectedCategory)) {
      state.selectedCategory = state.categories[0];
    }
    state.activeCategoryFilter = "All";
    renderAll();
  }

  async function loadProfile() {
    const data = await api("/api/profile");
    state.profile = data.profile || "";
    renderProfile();
  }

  async function loadConfig() {
    state.config = await api("/api/config");
    renderProviderBadge();
  }

  function scheduleSave(immediate = false) {
    $("saveStatus").textContent = "Saving...";
    clearTimeout(saveTimer);
    if (immediate) {
      flushSave();
    } else {
      saveTimer = setTimeout(flushSave, 400);
    }
  }

  async function flushSave() {
    clearTimeout(saveTimer);
    if (!state.day) return;
    try {
      const data = await api("/api/day", {
        method: "POST",
        body: JSON.stringify(state.day),
      });
      state.day = data.day;
      state.recent = data.recent;
      $("saveStatus").textContent = `Saved ${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
      renderHabits();
      renderStats();
      $("streakBadge").textContent = `${state.recent.streak}d streak`;
    } catch (e) {
      $("saveStatus").textContent = "Save failed";
      showToast(e.message, true);
    }
  }

  function renderAll() {
    if (!state.day) return;
    renderFocus();
    renderSleep();
    renderCategoryPicker();
    renderHabits();
    renderTasks();
    renderJournal();
    renderDebrief();
    renderStats();
    $("streakBadge").textContent = `${state.recent?.streak || 0}d streak`;
  }

  function renderFocus() {
    $("topPriorityInput").value = state.day.top_priority || "";
    document.querySelectorAll("#moodPills .chip-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.mood === (state.day.mood || ""));
    });
  }

  function renderSleep() {
    const s = state.day.sleep;
    $("bedtimeInput").value = s.bedtime || "";
    $("waketimeInput").value = s.waketime || "";
    $("sleepHoursInput").value = s.hours ?? "";
    $("sleepHoursBadge").textContent = s.hours != null ? `${s.hours} hrs` : "-- hrs";
    document.querySelectorAll("#qualityPills .q-dot").forEach((btn) => {
      btn.classList.toggle("active", Number(btn.dataset.q) === Number(s.quality || 3));
    });
  }

  function renderCategoryPicker() {
    $("taskCategoryPicker").innerHTML =
      state.categories
        .map(
          (c) =>
            `<button type="button" class="cat-pill ${c === state.selectedCategory ? "active" : ""}" data-cat="${escapeHtml(c)}">${escapeHtml(c)}</button>`
        )
        .join("") +
      `<button type="button" class="cat-pill" data-cat="__custom__">+ New</button>`;
  }

  function renderHabits() {
    const doneSet = new Set(state.day.habits_done || []);
    const streaks = state.recent?.habit_streaks || {};
    const validDone = state.habits.filter((h) => doneSet.has(h.id)).length;
    $("habitCounter").textContent = `${validDone} / ${state.habits.length}`;

    const grid = $("habitsGrid");
    if (!state.habits.length) {
      grid.innerHTML = `<p class="muted" style="margin:4px 0;">No daily habits yet.</p>`;
      return;
    }

    grid.innerHTML = state.habits
      .map((h) => {
        const isDone = doneSet.has(h.id);
        const st = streaks[h.id] || 0;
        return `
        <div class="habit-tile ${isDone ? "done" : ""}" data-hid="${escapeHtml(h.id)}">
          <span class="habit-box">${isDone ? "\u2713" : ""}</span>
          <span class="habit-name">${escapeHtml(h.name)}</span>
          <span class="habit-streak">${st}d</span>
          <button type="button" class="habit-del" title="Remove habit" aria-label="Remove habit">&times;</button>
        </div>`;
      })
      .join("");
  }

  function renderTasks() {
    const tasks = state.day.tasks;
    const done = tasks.filter((t) => t.done).length;
    const total = tasks.length;
    const pct = total ? Math.round((done / total) * 100) : 0;
    $("taskCounter").textContent = `${done} / ${total}`;
    $("taskProgressBar").style.width = `${pct}%`;

    const catsInDay = ["All", ...new Set(tasks.map((t) => t.category))];
    if (!catsInDay.includes(state.activeCategoryFilter)) state.activeCategoryFilter = "All";

    $("categoryFilters").innerHTML = total
      ? catsInDay
          .map((cat) => {
            const count = cat === "All" ? total : tasks.filter((t) => t.category === cat).length;
            const active = cat === state.activeCategoryFilter ? "active" : "";
            return `<button type="button" class="filter-chip ${active}" data-cat="${escapeHtml(cat)}">${escapeHtml(cat)} (${count})</button>`;
          })
          .join("")
      : "";

    const visible =
      state.activeCategoryFilter === "All"
        ? tasks
        : tasks.filter((t) => t.category === state.activeCategoryFilter);

    const sorted = [...visible].sort((a, b) => {
      if (a.done !== b.done) return a.done ? 1 : -1;
      return (a.priority === "high" ? 0 : 1) - (b.priority === "high" ? 0 : 1);
    });

    const list = $("taskList");
    if (!sorted.length) {
      list.innerHTML = `<li class="muted" style="padding:8px 2px;">No plans yet for today.</li>`;
      return;
    }

    list.innerHTML = sorted
      .map(
        (t) => `
      <li class="task-item ${t.done ? "done" : ""} ${t.priority === "high" ? "prio-high" : ""}" data-id="${escapeHtml(t.id)}">
        <input type="checkbox" class="task-check" ${t.done ? "checked" : ""} aria-label="Toggle plan" />
        <span class="task-text">${escapeHtml(t.text)}</span>
        <span class="task-cat">${escapeHtml(t.category)}</span>
        <button type="button" class="task-del" title="Delete plan" aria-label="Delete plan">&times;</button>
      </li>`
      )
      .join("");
  }

  function renderJournal() {
    const text = state.day.journal || "";
    $("journalInput").value = text;
    $("journalCount").textContent = `${text.length} chars`;
  }

  function renderDebrief() {
    const box = $("debriefContent");
    const ts = $("debriefTimestamp");
    if (state.day.ai_debrief && state.day.ai_debrief.trim()) {
      box.innerHTML = renderMarkdown(state.day.ai_debrief);
      ts.textContent = state.day.ai_updated_at || "Analyzed";
    } else {
      box.innerHTML = `<p class="muted">Log your day and press <strong>Send to LLM</strong> to get your debrief and update your behavioral study.</p>`;
      ts.textContent = "Not analyzed yet";
    }
  }

  function renderProfile() {
    $("profileRendered").innerHTML = renderMarkdown(state.profile);
    $("profileEditor").value = state.profile;
  }

  function renderProviderBadge() {
    const c = state.config;
    $("providerIndicator").textContent = `${c.provider} · ${c.model || "default"}`;
  }

  function renderStats() {
    if (!state.recent) return;
    const series = state.recent.series || [];
    const heatmap = state.recent.heatmap || [];

    $("patrolHeatmap").innerHTML = heatmap
      .map((cell) => {
        const isCur = cell.date === state.date ? "current" : "";
        return `
        <button type="button" class="hm-cell lvl-${cell.level} ${isCur}" data-date="${escapeHtml(cell.date)}" title="${escapeHtml(cell.date)} — Activity ${cell.level}/4">
          <div class="hm-date">${escapeHtml(cell.label)}</div>
        </button>`;
      })
      .join("");

    const validSleeps = series.map((s) => s.sleep_hours).filter((v) => v != null);
    const avgSleep = validSleeps.length
      ? (validSleeps.reduce((a, b) => a + b, 0) / validSleeps.length).toFixed(1)
      : "--";
    $("avgSleepBadge").textContent = `Avg ${avgSleep}h`;

    $("sleepChart").innerHTML = series
      .map((s) => {
        const h = s.sleep_hours ?? 0;
        const pct = Math.min(100, Math.round((h / 10) * 100));
        return `
        <div class="bar-col">
          <div class="bar-val">${s.sleep_hours != null ? s.sleep_hours + "h" : "-"}</div>
          <div class="bar-track"><div class="bar-fill" style="height:${pct}%"></div></div>
          <div class="bar-lbl">${escapeHtml(s.label)}</div>
        </div>`;
      })
      .join("");

    const wkDone = series.reduce((a, b) => a + b.tasks_done, 0);
    const wkTotal = series.reduce((a, b) => a + b.tasks_total, 0);
    $("weekTasksBadge").textContent = `${wkDone} / ${wkTotal}`;

    $("tasksChart").innerHTML = series
      .map((s) => {
        const pct = s.tasks_total ? Math.round((s.tasks_done / s.tasks_total) * 100) : 0;
        return `
        <div class="bar-col">
          <div class="bar-val">${s.tasks_done}/${s.tasks_total}</div>
          <div class="bar-track"><div class="bar-fill blue" style="height:${pct}%"></div></div>
          <div class="bar-lbl">${escapeHtml(s.label)}</div>
        </div>`;
      })
      .join("");

    const cats = Object.entries(state.recent.categories || {}).sort((a, b) => b[1].total - a[1].total);
    $("categoryStats").innerHTML = cats.length
      ? cats
          .map(([name, info]) => {
            const pct = info.total ? Math.round((info.done / info.total) * 100) : 0;
            return `
          <div class="cat-stat-box">
            <div class="cat-stat-top"><span>${escapeHtml(name)}</span><span>${info.done}/${info.total}</span></div>
            <div class="progress-bar" style="margin:0;"><div class="progress-fill" style="width:${pct}%"></div></div>
          </div>`;
          })
          .join("")
      : `<p class="muted">Complete categorized plans to see your weekly breakdown.</p>`;
  }

  async function triggerAnalyze() {
    if (state.analyzing || !state.day) return;
    state.analyzing = true;
    const btns = [$("sendLlmHeaderBtn"), $("sendLlmCardBtn")];
    btns.forEach((b) => {
      b.disabled = true;
      b.classList.add("loading");
    });
    $("sendLlmHeaderBtn").querySelector("span:last-child").textContent = "Analyzing...";
    $("sendLlmCardBtn").querySelector("span:last-child").textContent = "Analyzing...";

    try {
      const data = await api("/api/analyze", {
        method: "POST",
        body: JSON.stringify({ day: state.day }),
      });
      state.day = data.day;
      state.profile = data.profile;
      state.recent = data.recent;
      renderDebrief();
      renderProfile();
      renderStats();
      showToast("Debrief ready & Behavioral Study updated.");
    } catch (e) {
      showToast(`LLM Error: ${e.message}`, true);
    } finally {
      state.analyzing = false;
      btns.forEach((b) => {
        b.disabled = false;
        b.classList.remove("loading");
      });
      $("sendLlmHeaderBtn").querySelector("span:last-child").textContent = "Send to LLM";
      $("sendLlmCardBtn").querySelector("span:last-child").textContent = "Analyze Day & Update Study";
    }
  }

  function updateProviderUI(provider) {
    state.selectedProvider = provider;
    document.querySelectorAll("#providerPills .chip-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.provider === provider);
    });
    $("apiKeyField").classList.toggle("hidden", provider === "ollama");
    $("detectOllamaBtn").classList.toggle("hidden", provider !== "ollama");
    const defaults = {
      ollama: { model: "llama3.2", url: "http://127.0.0.1:11434" },
      gemini: { model: "gemini-2.5-flash", url: "" },
      openai: { model: "gpt-4o-mini", url: "https://api.openai.com/v1" },
      anthropic: { model: "claude-sonnet-4-20250514", url: "https://api.anthropic.com" },
    };
    $("cfgModel").placeholder = defaults[provider].model;
    $("cfgBaseUrl").placeholder = defaults[provider].url || "Optional";
  }

  function openSettings() {
    const c = state.config;
    $("cfgModel").value = c.model || "";
    $("cfgApiKey").value = c.api_key || "";
    $("cfgBaseUrl").value = c.base_url || "";
    $("ollamaModelPills").classList.add("hidden");
    updateProviderUI(c.provider || "ollama");
    $("settingsModal").classList.remove("hidden");
  }

  function bindEvents() {
    $("themeToggleBtn").addEventListener("click", () => {
      applyTheme(document.documentElement.dataset.theme === "tasm" ? "bnd" : "tasm");
    });

    document.querySelectorAll(".seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });

    // Date navigation
    $("prevDayBtn").addEventListener("click", async () => {
      await flushSave();
      loadDay(shiftDate(state.date, -1));
    });
    $("nextDayBtn").addEventListener("click", async () => {
      await flushSave();
      loadDay(shiftDate(state.date, 1));
    });
    $("todayBtn").addEventListener("click", async () => {
      await flushSave();
      loadDay(todayISO());
    });
    $("datePicker").addEventListener("change", async (e) => {
      if (!e.target.value) return;
      await flushSave();
      loadDay(e.target.value);
    });

    // Main focus & mood
    $("topPriorityInput").addEventListener("input", (e) => {
      if (!state.day) return;
      state.day.top_priority = e.target.value;
      scheduleSave();
    });
    $("moodPills").addEventListener("click", (e) => {
      if (!state.day) return;
      const btn = e.target.closest(".chip-btn");
      if (!btn) return;
      const chosen = btn.dataset.mood;
      state.day.mood = state.day.mood === chosen ? "" : chosen;
      renderFocus();
      scheduleSave(true);
    });

    // Sleep
    const onTimeChange = () => {
      if (!state.day) return;
      state.day.sleep.bedtime = $("bedtimeInput").value;
      state.day.sleep.waketime = $("waketimeInput").value;
      const calc = computeHours(state.day.sleep.bedtime, state.day.sleep.waketime);
      if (calc != null) {
        state.day.sleep.hours = calc;
        $("sleepHoursInput").value = calc;
        $("sleepHoursBadge").textContent = `${calc} hrs`;
      }
      scheduleSave(true);
    };
    $("bedtimeInput").addEventListener("change", onTimeChange);
    $("waketimeInput").addEventListener("change", onTimeChange);
    $("sleepHoursInput").addEventListener("input", (e) => {
      if (!state.day) return;
      const val = e.target.value === "" ? null : Number(e.target.value);
      state.day.sleep.hours = Number.isFinite(val) ? val : null;
      $("sleepHoursBadge").textContent = state.day.sleep.hours != null ? `${state.day.sleep.hours} hrs` : "-- hrs";
      scheduleSave();
    });
    $("qualityPills").addEventListener("click", (e) => {
      if (!state.day) return;
      const btn = e.target.closest(".q-dot");
      if (!btn) return;
      state.day.sleep.quality = Number(btn.dataset.q);
      renderSleep();
      scheduleSave(true);
    });

    // Category pill picker + inline custom category
    $("taskCategoryPicker").addEventListener("click", (e) => {
      const btn = e.target.closest(".cat-pill");
      if (!btn) return;
      if (btn.dataset.cat === "__custom__") {
        $("customCatRow").classList.remove("hidden");
        $("customCatInput").focus();
        return;
      }
      state.selectedCategory = btn.dataset.cat;
      renderCategoryPicker();
    });

    const addCustomCategory = () => {
      const name = $("customCatInput").value.trim();
      if (name) {
        if (!state.categories.includes(name)) state.categories.push(name);
        state.selectedCategory = name;
        renderCategoryPicker();
      }
      $("customCatInput").value = "";
      $("customCatRow").classList.add("hidden");
    };
    $("confirmCustomCatBtn").addEventListener("click", addCustomCategory);
    $("customCatInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        addCustomCategory();
      }
    });
    $("cancelCustomCatBtn").addEventListener("click", () => {
      $("customCatInput").value = "";
      $("customCatRow").classList.add("hidden");
    });

    // Priority toggle star
    $("newTaskPriorityBtn").addEventListener("click", () => {
      const btn = $("newTaskPriorityBtn");
      const isHigh = btn.dataset.prio === "high";
      btn.dataset.prio = isHigh ? "normal" : "high";
      btn.textContent = isHigh ? "\u2606" : "\u2605";
      btn.classList.toggle("high", !isHigh);
    });

    // Add plan
    $("addTaskForm").addEventListener("submit", (e) => {
      e.preventDefault();
      if (!state.day) return;
      const text = $("newTaskInput").value.trim();
      if (!text) return;
      const priority = $("newTaskPriorityBtn").dataset.prio || "normal";
      state.day.tasks.push({
        id: Math.random().toString(36).slice(2, 10),
        text,
        category: state.selectedCategory || "Personal",
        priority,
        done: false,
      });
      $("newTaskInput").value = "";
      renderTasks();
      scheduleSave(true);
    });

    // Carry-over yesterday
    $("carryOverBtn").addEventListener("click", async () => {
      await flushSave();
      try {
        const res = await api("/api/carry-over", {
          method: "POST",
          body: JSON.stringify({ date: state.date }),
        });
        state.day = res.day;
        state.recent = res.recent;
        renderTasks();
        showToast(res.added ? `Carried over ${res.added} plan(s) from yesterday.` : "No unfinished plans from yesterday.");
      } catch (err) {
        showToast(err.message, true);
      }
    });

    // Filter plans
    $("categoryFilters").addEventListener("click", (e) => {
      const btn = e.target.closest(".filter-chip");
      if (!btn) return;
      state.activeCategoryFilter = btn.dataset.cat;
      renderTasks();
    });

    // Toggle / delete plan
    $("taskList").addEventListener("click", (e) => {
      if (!state.day) return;
      const li = e.target.closest(".task-item");
      if (!li) return;
      const id = li.dataset.id;
      if (e.target.classList.contains("task-del")) {
        state.day.tasks = state.day.tasks.filter((t) => t.id !== id);
        renderTasks();
        scheduleSave(true);
      } else if (e.target.classList.contains("task-check")) {
        const task = state.day.tasks.find((t) => t.id === id);
        if (task) {
          task.done = e.target.checked;
          renderTasks();
          scheduleSave(true);
        }
      }
    });

    // Habits
    $("habitsGrid").addEventListener("click", async (e) => {
      if (!state.day) return;
      const tile = e.target.closest(".habit-tile");
      if (!tile) return;
      const hid = tile.dataset.hid;
      if (e.target.classList.contains("habit-del")) {
        state.habits = state.habits.filter((h) => h.id !== hid);
        try {
          const res = await api("/api/habits", {
            method: "POST",
            body: JSON.stringify({ habits: state.habits, date: state.date }),
          });
          state.habits = res.habits;
          state.recent = res.recent;
          renderHabits();
        } catch (err) {
          showToast(err.message, true);
        }
        return;
      }
      const cur = new Set(state.day.habits_done || []);
      if (cur.has(hid)) cur.delete(hid);
      else cur.add(hid);
      state.day.habits_done = [...cur];
      renderHabits();
      scheduleSave(true);
    });

    $("addHabitForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const name = $("newHabitInput").value.trim();
      if (!name) return;
      const next = [...state.habits, { id: Math.random().toString(36).slice(2, 10), name, category: "Health" }];
      try {
        const res = await api("/api/habits", {
          method: "POST",
          body: JSON.stringify({ habits: next, date: state.date }),
        });
        state.habits = res.habits;
        state.recent = res.recent;
        $("newHabitInput").value = "";
        renderHabits();
        showToast("Daily habit added.");
      } catch (err) {
        showToast(err.message, true);
      }
    });

    // Journal
    $("journalInput").addEventListener("input", (e) => {
      if (!state.day) return;
      state.day.journal = e.target.value;
      $("journalCount").textContent = `${e.target.value.length} chars`;
      scheduleSave();
    });

    // Heatmap click -> open day
    $("patrolHeatmap").addEventListener("click", async (e) => {
      const cell = e.target.closest(".hm-cell");
      if (!cell) return;
      await flushSave();
      await loadDay(cell.dataset.date);
      switchTab("patrol");
    });

    // Analyze buttons
    $("sendLlmHeaderBtn").addEventListener("click", triggerAnalyze);
    $("sendLlmCardBtn").addEventListener("click", triggerAnalyze);

    // Profile edit
    $("toggleEditProfileBtn").addEventListener("click", () => {
      const editing = !$("profileEditor").classList.contains("hidden");
      $("profileEditor").classList.toggle("hidden", editing);
      $("profileRendered").classList.toggle("hidden", !editing);
      $("saveProfileBtn").classList.toggle("hidden", editing);
      $("toggleEditProfileBtn").textContent = editing ? "Edit" : "Preview";
    });
    $("saveProfileBtn").addEventListener("click", async () => {
      try {
        const data = await api("/api/profile", {
          method: "POST",
          body: JSON.stringify({ profile: $("profileEditor").value }),
        });
        state.profile = data.profile;
        renderProfile();
        $("profileEditor").classList.add("hidden");
        $("profileRendered").classList.remove("hidden");
        $("saveProfileBtn").classList.add("hidden");
        $("toggleEditProfileBtn").textContent = "Edit";
        showToast("Behavioral Study saved.");
      } catch (e) {
        showToast(e.message, true);
      }
    });

    // Settings modal
    $("settingsBtn").addEventListener("click", openSettings);
    $("closeSettingsBtn").addEventListener("click", () => $("settingsModal").classList.add("hidden"));
    $("cancelSettingsBtn").addEventListener("click", () => $("settingsModal").classList.add("hidden"));
    $("providerPills").addEventListener("click", (e) => {
      const btn = e.target.closest(".chip-btn");
      if (btn) updateProviderUI(btn.dataset.provider);
    });

    $("detectOllamaBtn").addEventListener("click", async () => {
      const base = $("cfgBaseUrl").value.trim() || "http://127.0.0.1:11434";
      try {
        const data = await api(`/api/ollama-models?base_url=${encodeURIComponent(base)}`);
        if (!data.ok) {
          showToast(`Ollama unreachable: ${data.error}`, true);
          return;
        }
        if (!data.models.length) {
          showToast("No Ollama models found. Run `ollama pull llama3.2`.", true);
          return;
        }
        const wrap = $("ollamaModelPills");
        wrap.innerHTML = data.models
          .map((m) => `<button type="button" class="cat-pill" data-model="${escapeHtml(m)}">${escapeHtml(m)}</button>`)
          .join("");
        wrap.classList.remove("hidden");
        $("cfgModel").value = data.models[0];
        showToast(`Found ${data.models.length} local model(s).`);
      } catch (e) {
        showToast(e.message, true);
      }
    });

    $("ollamaModelPills").addEventListener("click", (e) => {
      const btn = e.target.closest(".cat-pill");
      if (btn) $("cfgModel").value = btn.dataset.model;
    });

    $("settingsForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const saved = await api("/api/config", {
          method: "POST",
          body: JSON.stringify({
            provider: state.selectedProvider,
            model: $("cfgModel").value.trim(),
            api_key: $("cfgApiKey").value.trim(),
            base_url: $("cfgBaseUrl").value.trim(),
          }),
        });
        state.config = saved;
        renderProviderBadge();
        $("settingsModal").classList.add("hidden");
        showToast("Settings saved.");
      } catch (e) {
        showToast(e.message, true);
      }
    });
  }

  async function init() {
    applyTheme(localStorage.getItem("spider_log_theme") || "tasm");
    bindEvents();
    await Promise.all([loadDay(state.date), loadProfile(), loadConfig()]);
  }

  init().catch((e) => showToast(`Init error: ${e.message}`, true));
})();
