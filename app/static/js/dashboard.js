const state = {
  profile: null,
  tasks: [],
  reminders: [],
  approvals: [],
  settings: null,
  memories: [],
  conversations: [],
  clarifications: [],
  notifications: [],
  resumes: [],
  candidateProfile: null,
};

const OPERATOR_TOKEN_KEY = "vision_api_token";

function getOperatorToken() {
  return window.sessionStorage.getItem(OPERATOR_TOKEN_KEY) || "";
}

function updateOperatorTokenUI() {
  const statusEl = document.getElementById("operatorTokenStatus");
  const inputEl = document.getElementById("operatorTokenInput");
  const hasToken = Boolean(getOperatorToken());
  if (statusEl) {
    statusEl.textContent = hasToken ? "Session token active" : "Not set (local mode)";
    statusEl.className = hasToken ? "text-success" : "text-secondary";
  }
  if (inputEl && !hasToken) {
    inputEl.value = "";
  }
}

function saveOperatorToken() {
  const inputEl = document.getElementById("operatorTokenInput");
  const token = (inputEl?.value || "").trim();
  if (!token) {
    showToast("Enter an operator token before saving.", "warning");
    return;
  }
  window.sessionStorage.setItem(OPERATOR_TOKEN_KEY, token);
  if (inputEl) inputEl.value = "";
  updateOperatorTokenUI();
  showToast("Operator token saved for this browser session.", "success");
  loadAll();
}

function clearOperatorToken() {
  window.sessionStorage.removeItem(OPERATOR_TOKEN_KEY);
  updateOperatorTokenUI();
  showToast("Operator token cleared from session.", "info");
}

function buildAuthHeaders(extraHeaders = {}) {
  const token = getOperatorToken();
  const headers = { ...extraHeaders };
  if (token) {
    headers["X-Vision-Token"] = token;
  }
  return headers;
}

async function apiFetch(url, options = {}) {
  const res = await fetch(url, {
    ...options,
    headers: buildAuthHeaders({ "Content-Type": "application/json", ...(options.headers || {}) }),
  });
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401 || res.status === 403) {
      throw new Error(
        data.detail ||
          `Authentication required (${res.status}): enter a valid Operator Token in the sidebar.`
      );
    }
    throw new Error(data.detail || `Request failed (${res.status})`);
  }
  return data;
}

function showToast(message, type = "info") {
  const box = document.getElementById("toastBox");
  box.className = `alert alert-${type} py-2 px-3 mb-3`;
  box.textContent = message;
  box.classList.remove("d-none");
  setTimeout(() => box.classList.add("d-none"), 4500);
}

function switchTab(tabId) {
  document.querySelectorAll(".vision-tab").forEach((el) => el.classList.add("d-none"));
  const target = document.getElementById(`tab-${tabId}`);
  if (target) target.classList.remove("d-none");

  document.querySelectorAll("[data-tab]").forEach((btn) => {
    const isActive = btn.getAttribute("data-tab") === tabId;
    btn.classList.toggle("active", isActive);
    if (isActive) btn.setAttribute("aria-current", "page");
    else btn.removeAttribute("aria-current");
    if (isActive) {
      const titleEl = document.getElementById("mobileSectionTitle");
      if (titleEl) titleEl.textContent = (btn.querySelector("span") || btn).textContent.trim();
    }
  });
}

function closeMobileSidebar() {
  const sidebar = document.getElementById("visionSidebar");
  if (!sidebar || !sidebar.classList.contains("show") || !window.bootstrap?.Offcanvas) return;
  window.bootstrap.Offcanvas.getInstance(sidebar)?.hide();
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function renderKPIs() {
  const pendingTasks = state.tasks.filter((t) => t.status === "pending" || t.status === "in_progress").length;
  const pendingApprovals = state.approvals.filter((a) => a.status === "PENDING_APPROVAL").length;
  document.getElementById("kpiPendingTasks").textContent = pendingTasks;
  document.getElementById("kpiReminders").textContent = state.reminders.length;
  document.getElementById("kpiApprovals").textContent = pendingApprovals;

  if (state.profile) {
    document.getElementById("kpiPrimaryExam").textContent = state.profile.primary_exam;
    document.getElementById("homeStatusBadge").textContent = state.profile.current_status;
  }
}

function renderTasks() {
  const filter = (document.getElementById("taskSearch")?.value || "").toLowerCase();
  const tbody = document.getElementById("tasksTableBody");
  const rows = state.tasks
    .filter((t) => t.title.toLowerCase().includes(filter) || t.category.toLowerCase().includes(filter))
    .map((t) => {
      const done = t.status === "completed";
      return `
        <tr>
          <td>
            <div class="fw-semibold ${done ? "text-decoration-line-through text-secondary" : ""}">${escapeHtml(t.title)}</div>
            <small class="text-secondary">${escapeHtml(t.description || "")}</small>
          </td>
          <td><span class="badge text-bg-secondary">${escapeHtml(t.category)}</span></td>
          <td><span class="badge text-bg-${t.priority === "urgent" ? "danger" : t.priority === "high" ? "warning" : "info"}">${escapeHtml(t.priority)}</span></td>
          <td><span class="badge text-bg-${done ? "success" : "primary"}">${escapeHtml(t.status)}</span></td>
          <td class="text-end">
            <button class="btn btn-sm btn-outline-success me-1" onclick="toggleTaskStatus(${t.id}, '${done ? "pending" : "completed"}')">
              ${done ? "Reopen" : "Complete"}
            </button>
            <button class="btn btn-sm btn-outline-danger" onclick="deleteTask(${t.id})">Delete</button>
          </td>
        </tr>`;
    })
    .join("");
  tbody.innerHTML = rows || `<tr><td colspan="5" class="text-center text-secondary py-3">No tasks yet. Add your first task above.</td></tr>`;
}

function renderReminders() {
  const list = document.getElementById("remindersList");
  const items = state.reminders
    .map(
      (r) => {
        const effTime = r.snoozed_until || r.remind_at;
        const badgeColor = r.status === "COMPLETED" ? "success" : r.status === "DISMISSED" ? "secondary" : r.status === "SNOOZED" ? "warning" : "info";
        const isOpen = r.status === "ACTIVE" || r.status === "SNOOZED";
        return `
        <div class="border-bottom border-secondary-subtle py-2">
          <div class="d-flex flex-wrap justify-content-between align-items-start gap-2">
            <div>
              <div class="fw-semibold">
                <span class="badge text-bg-${badgeColor} me-1">${escapeHtml(r.status)}</span>
                ${escapeHtml(r.title)}
              </div>
              <small class="text-secondary">${new Date(effTime).toLocaleString()} &bull; ${escapeHtml(r.recurrence)} &bull; ${escapeHtml(r.priority)}</small>
            </div>
            <button class="btn btn-sm btn-outline-danger" onclick="deleteReminder(${r.id})">Delete</button>
          </div>
          ${isOpen ? `
          <div class="d-flex flex-wrap gap-1 mt-2">
            <button class="btn btn-sm btn-outline-warning" onclick="snoozeReminder(${r.id}, 15)">Snooze 15m</button>
            <button class="btn btn-sm btn-outline-info" onclick="rescheduleReminderPrompt(${r.id})">Reschedule</button>
            <button class="btn btn-sm btn-outline-success" onclick="completeReminder(${r.id})">Complete</button>
            <button class="btn btn-sm btn-outline-secondary" onclick="dismissReminder(${r.id})">Dismiss</button>
          </div>` : ""}
        </div>`;
      }
    )
    .join("");
  list.innerHTML = items || `<div class="text-secondary py-2">No reminders in this view.</div>`;
}

function renderApprovals() {
  const tbody = document.getElementById("approvalsTableBody");
  const rows = state.approvals
    .map((a) => {
      const badgeMap = {
        DRAFT: "secondary",
        PENDING_APPROVAL: "warning",
        APPROVED: "info",
        EXECUTING: "primary",
        COMPLETED: "success",
        REJECTED: "danger",
        EXPIRED: "dark",
      };
      const color = badgeMap[a.status] || "secondary";
      const canDecide = a.status === "PENDING_APPROVAL" || a.status === "DRAFT";
      const canExec = a.status === "APPROVED";
      return `
        <tr>
          <td>
            <div class="fw-semibold">${escapeHtml(a.summary)}</div>
            <small class="text-secondary">${escapeHtml(a.action_type)} &rarr; ${escapeHtml(a.target)}</small>
          </td>
          <td><span class="badge text-bg-${color}">${escapeHtml(a.status)}</span></td>
          <td><small class="text-secondary">${new Date(a.expires_at).toLocaleString()}</small></td>
          <td class="text-end">
            ${canDecide ? `<button class="btn btn-sm btn-success me-1" onclick="decideApproval(${a.id}, 'approve')">Approve</button>` : ""}
            ${canDecide ? `<button class="btn btn-sm btn-outline-danger me-1" onclick="decideApproval(${a.id}, 'reject')">Reject</button>` : ""}
            ${canExec ? `<button class="btn btn-sm btn-primary" onclick="executeApproval(${a.id})">Execute</button>` : ""}
          </td>
        </tr>`;
    })
    .join("");
  tbody.innerHTML = rows || `<tr><td colspan="4" class="text-center text-secondary py-3">No approval requests yet.</td></tr>`;
}

function populateProfileForm() {
  const p = state.profile;
  if (!p) return;
  document.getElementById("profFullName").value = p.full_name;
  document.getElementById("profEducation").value = p.education;
  document.getElementById("profStatus").value = p.current_status;
  document.getElementById("profGradYear").value = p.expected_graduation;
  document.getElementById("profPrimaryExam").value = p.primary_exam;
  document.getElementById("profStudyHours").value = p.daily_exam_study_hours;
  document.getElementById("profSalary").value = p.salary_preference;
  document.getElementById("profCareerInterests").value = p.career_interests;
  document.getElementById("profJobPref").value = p.job_preference;
  document.getElementById("profExamInterests").value = p.government_exam_interests;
  document.getElementById("profSkills").value = p.skills;
}

function renderSettings() {
  const s = state.settings;
  if (!s) return;
  document.getElementById("settingsHost").textContent = `${s.host}:${s.port} (${s.app_env})`;
  document.getElementById("settingsTimezone").textContent = s.timezone;
  document.getElementById("settingsAiMode").textContent = s.gemini_configured
    ? `Gemini Live (${s.gemini_model})`
    : "Safe Fallback / Demo Mode (GEMINI_API_KEY not set)";
  document.getElementById("settingsTelegram").textContent = s.telegram_status;
  document.getElementById("settingsDb").textContent = s.database_backend;

  const badge = document.getElementById("chatProviderBadge");
  if (badge) {
    badge.textContent = s.gemini_configured ? `Gemini: ${s.gemini_model}` : "local-safe-fallback";
    badge.className = `badge text-bg-${s.gemini_configured ? "info text-dark" : "secondary"}`;
  }
}

function renderMemories() {
  const filter = (document.getElementById("memorySearch")?.value || "").toLowerCase();
  const tbody = document.getElementById("memoriesTableBody");
  if (!tbody) return;
  const rows = state.memories
    .filter(
      (m) =>
        m.memory_key.toLowerCase().includes(filter) ||
        m.memory_value.toLowerCase().includes(filter) ||
        m.category.toLowerCase().includes(filter)
    )
    .map(
      (m) => `
      <tr>
        <td>
          <div class="fw-semibold">${m.is_pinned ? '<span class="badge text-bg-warning me-1">PIN</span>' : ""}${escapeHtml(m.memory_key)}</div>
          <div class="small text-secondary">${escapeHtml(m.memory_value)}</div>
        </td>
        <td><span class="badge text-bg-secondary">${escapeHtml(m.category)}</span></td>
        <td class="text-end">
          <button class="btn btn-sm btn-outline-warning me-1" onclick="togglePinMemory(${m.id}, ${!m.is_pinned})">${m.is_pinned ? "Unpin" : "Pin"}</button>
          <button class="btn btn-sm btn-outline-info me-1" onclick="editMemoryPrompt(${m.id})">Edit</button>
          <button class="btn btn-sm btn-outline-danger" onclick="deleteMemoryItem(${m.id})">Delete</button>
        </td>
      </tr>`
    )
    .join("");
  tbody.innerHTML = rows || `<tr><td colspan="3" class="text-center text-secondary py-3">No long-term memories stored.</td></tr>`;
}

function renderConversationsAndClarifications() {
  const convBox = document.getElementById("conversationsList");
  if (convBox) {
    convBox.innerHTML =
      state.conversations
        .map(
          (c) => `<div class="border-bottom border-secondary-subtle py-2">
            <span class="badge text-bg-${c.channel === "telegram" ? "info text-dark" : "secondary"} me-1">${escapeHtml(c.channel)}</span>
            <strong>${escapeHtml(c.role)}:</strong> ${escapeHtml(c.content)}
          </div>`
        )
        .join("") || `<div class="text-secondary">No conversation history yet.</div>`;
  }

  const clarBox = document.getElementById("clarificationsList");
  if (clarBox) {
    clarBox.innerHTML =
      state.clarifications
        .map(
          (cl) => `<div class="border-bottom border-secondary-subtle py-2">
            <span class="badge text-bg-${cl.status === "PENDING" ? "warning" : "success"} me-1">${escapeHtml(cl.status)}</span>
            <strong>${escapeHtml(cl.original_request)}</strong>
            <div class="text-secondary">${escapeHtml(cl.question_asked)}</div>
          </div>`
        )
        .join("") || `<div class="text-secondary">No clarifications recorded.</div>`;
  }
}

async function loadAll() {
  try {
    const remView = document.getElementById("remViewFilter")?.value || "all";
    const [profile, tasks, reminders, approvals, settings, logs, memories, conversations, clarifications] = await Promise.all([
      apiFetch("/api/v1/profile"),
      apiFetch("/api/v1/tasks"),
      apiFetch(`/api/v1/reminders?view=${encodeURIComponent(remView)}`),
      apiFetch("/api/v1/approvals"),
      apiFetch("/api/v1/settings"),
      apiFetch("/api/v1/audit-logs?limit=10"),
      apiFetch("/api/v1/memory"),
      apiFetch("/api/v1/conversations?limit=30"),
      apiFetch("/api/v1/clarifications"),
    ]);
    state.profile = profile;
    state.tasks = tasks;
    state.reminders = reminders;
    state.approvals = approvals;
    state.settings = settings;
    state.memories = memories;
    state.conversations = conversations;
    state.clarifications = clarifications;

    renderKPIs();
    renderTasks();
    renderReminders();
    renderApprovals();
    populateProfileForm();
    renderSettings();
    renderMemories();
    renderConversationsAndClarifications();
    await loadNotifications();
    await loadJobIntelligence();

    const logList = document.getElementById("recentAuditList");
    logList.innerHTML =
      logs
        .map(
          (l) => `<li class="list-group-item bg-transparent text-light border-secondary-subtle px-0 py-2">
            <span class="badge text-bg-dark me-2">${escapeHtml(l.actor)}</span>
            <strong>${escapeHtml(l.action)}</strong>
            <div class="small text-secondary">${escapeHtml(l.details)}</div>
          </li>`
        )
        .join("") || `<li class="list-group-item bg-transparent text-secondary px-0">No activity recorded yet.</li>`;
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function toggleTaskStatus(id, nextStatus) {
  try {
    await apiFetch(`/api/v1/tasks/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ status: nextStatus }),
    });
    await loadAll();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function deleteTask(id) {
  try {
    await apiFetch(`/api/v1/tasks/${id}`, { method: "DELETE" });
    await loadAll();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function deleteReminder(id) {
  try {
    await apiFetch(`/api/v1/reminders/${id}`, { method: "DELETE" });
    await loadAll();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function snoozeReminder(id, minutes) {
  try {
    await apiFetch(`/api/v1/reminders/${id}/snooze`, {
      method: "POST",
      body: JSON.stringify({ minutes }),
    });
    showToast(`Reminder snoozed for ${minutes} minutes.`, "warning");
    await loadAll();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function rescheduleReminderPrompt(id) {
  const nextIso = window.prompt("Enter new date & time (YYYY-MM-DD HH:MM in IST):");
  if (!nextIso || !nextIso.trim()) return;
  try {
    const formatted = nextIso.trim().replace(" ", "T");
    await apiFetch(`/api/v1/reminders/${id}/reschedule`, {
      method: "POST",
      body: JSON.stringify({ remind_at: formatted }),
    });
    showToast("Reminder rescheduled.", "success");
    await loadAll();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function completeReminder(id) {
  try {
    await apiFetch(`/api/v1/reminders/${id}/complete`, { method: "POST" });
    showToast("Reminder completed.", "success");
    await loadAll();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function dismissReminder(id) {
  try {
    await apiFetch(`/api/v1/reminders/${id}/dismiss`, { method: "POST" });
    showToast("Reminder dismissed.", "info");
    await loadAll();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function decideApproval(id, action) {
  try {
    await apiFetch(`/api/v1/approvals/${id}/${action}`, {
      method: "POST",
      body: JSON.stringify({ decision_note: `Decided via dashboard (${action})` }),
    });
    showToast(`Approval #${id} ${action}d.`, "success");
    await loadAll();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function executeApproval(id) {
  try {
    await apiFetch(`/api/v1/approvals/${id}/execute`, { method: "POST" });
    showToast(`Approval #${id} verified and executed safely.`, "success");
    await loadAll();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function togglePinMemory(id, pinned) {
  try {
    await apiFetch(`/api/v1/memory/${id}`, {
      method: "PUT",
      body: JSON.stringify({ is_pinned: pinned }),
    });
    await loadAll();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function editMemoryPrompt(id) {
  const item = state.memories.find((m) => m.id === id);
  if (!item) return;
  const nextVal = window.prompt(`Update value for "${item.memory_key}":`, item.memory_value);
  if (nextVal === null || !nextVal.trim()) return;
  try {
    await apiFetch(`/api/v1/memory/${id}`, {
      method: "PUT",
      body: JSON.stringify({ memory_value: nextVal.trim() }),
    });
    showToast("Memory fact updated.", "success");
    await loadAll();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function deleteMemoryItem(id) {
  try {
    await apiFetch(`/api/v1/memory/${id}`, { method: "DELETE" });
    showToast("Memory fact deleted.", "info");
    await loadAll();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function clearMemories() {
  if (!window.confirm("Clear ALL long-term memory facts? Conversation history will remain untouched.")) return;
  try {
    await apiFetch("/api/v1/memory", { method: "DELETE" });
    showToast("All long-term memories cleared.", "warning");
    await loadAll();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function clearConversations() {
  if (!window.confirm("Clear ALL conversation history? Long-term memories will remain untouched.")) return;
  try {
    await apiFetch("/api/v1/conversations", { method: "DELETE" });
    showToast("Conversation history cleared.", "warning");
    await loadAll();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function loadNotifications() {
  const loadingEl = document.getElementById("notificationsLoading");
  const errorEl = document.getElementById("notificationsError");
  const listEl = document.getElementById("notificationsList");
  if (!listEl) return;

  const filterMode = document.getElementById("notifFilterMode")?.value || "all";
  const priority = document.getElementById("notifPriorityFilter")?.value || "";
  const qs = new URLSearchParams({ filter_mode: filterMode });
  if (priority) qs.set("priority", priority);

  loadingEl?.classList.remove("d-none");
  errorEl?.classList.add("d-none");

  try {
    const items = await apiFetch(`/api/v1/notifications?${qs.toString()}`);
    state.notifications = items;

    const unreadCount = items.filter((n) => !n.is_read).length;
    const badge = document.getElementById("navUnreadBadge");
    if (badge) {
      badge.textContent = unreadCount;
      badge.classList.toggle("d-none", unreadCount === 0);
    }

    const prioColors = { urgent: "danger", high: "warning", medium: "info", low: "secondary" };
    const statusColors = {
      SENT: "success",
      QUEUED: "primary",
      RETRYING: "warning",
      FAILED: "danger",
      SUPPRESSED_QUIET_HOURS: "secondary",
      UNCERTAIN: "warning",
    };

    listEl.innerHTML =
      items
        .map((n) => {
          const pColor = prioColors[n.priority] || "secondary";
          const sColor = statusColors[n.status] || "secondary";
          const historyHtml = (n.deliveries || [])
            .map(
              (d) =>
                `<div class="text-secondary">Attempt #${d.attempt_no} (${escapeHtml(d.channel)}): <strong>${escapeHtml(d.status)}</strong> ${d.error_message ? `&mdash; ${escapeHtml(d.error_message)}` : ""}</div>`
            )
            .join("");
          return `
          <div class="vision-card p-3 ${n.is_read ? "opacity-75" : "border-info"}">
            <div class="d-flex flex-wrap justify-content-between align-items-start gap-2">
              <div>
                <span class="badge text-bg-${pColor} me-1">${escapeHtml(n.priority.toUpperCase())}</span>
                <span class="badge text-bg-${sColor} me-1">${escapeHtml(n.status)}</span>
                <span class="badge text-bg-dark border border-secondary me-1">${escapeHtml(n.channel)}</span>
                <span class="badge text-bg-dark border border-secondary">${escapeHtml(n.source_agent)}</span>
                <h6 class="mt-2 mb-1 ${n.is_read ? "" : "text-info"}">${escapeHtml(n.title)}</h6>
                <div class="small mb-2" style="white-space: pre-wrap;">${escapeHtml(n.message)}</div>
                <div class="small text-secondary">Created: ${new Date(n.created_at).toLocaleString()} &bull; Retries: ${n.retry_count}/${n.max_retries}</div>
              </div>
              <div class="d-flex flex-wrap gap-1">
                <button class="btn btn-sm btn-outline-${n.is_read ? "secondary" : "info"}" onclick="toggleNotificationRead(${n.id}, ${!n.is_read})">
                  ${n.is_read ? "Mark Unread" : "Mark Read"}
                </button>
                ${n.status === "FAILED" ? `<button class="btn btn-sm btn-warning text-dark fw-semibold" onclick="retryNotification(${n.id})">Retry</button>` : ""}
              </div>
            </div>
            ${historyHtml ? `<div class="mt-2 pt-2 border-top border-secondary-subtle small">${historyHtml}</div>` : ""}
          </div>`;
        })
        .join("") || `<div class="vision-card p-4 text-center text-secondary">No notifications match the selected filters.</div>`;
  } catch (err) {
    if (errorEl) {
      errorEl.textContent = err.message;
      errorEl.classList.remove("d-none");
    }
  } finally {
    loadingEl?.classList.add("d-none");
  }
}

async function toggleNotificationRead(id, markRead) {
  try {
    await apiFetch(`/api/v1/notifications/${id}/${markRead ? "read" : "unread"}`, { method: "POST" });
    await loadNotifications();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function markAllNotificationsRead() {
  try {
    await apiFetch("/api/v1/notifications/read-all", { method: "POST" });
    showToast("All notifications marked as read.", "success");
    await loadNotifications();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function retryNotification(id) {
  try {
    await apiFetch(`/api/v1/notifications/${id}/retry`, { method: "POST" });
    showToast(`Retry triggered for notification #${id}.`, "info");
    await loadNotifications();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function loadJobIntelligence() {
  try {
    const [resumes, cand] = await Promise.all([
      apiFetch("/api/v1/resumes"),
      apiFetch("/api/v1/candidate-profile"),
    ]);
    state.resumes = resumes;
    state.candidateProfile = cand;
    renderResumes();
    populateCandidateProfile(cand);
    await loadJobs();
    await loadJobDiscovery();
    await loadApplications();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function loadApplications() {
  const box = document.getElementById("applicationsList");
  if (!box) return;
  try {
    const apps = await apiFetch("/api/v1/applications");
    const colorMap = {
      DRAFT: "secondary",
      PENDING_APPROVAL: "warning",
      APPROVED: "info text-dark",
      SUBMITTING: "primary",
      SUBMITTED: "success",
      NEEDS_USER_ACTION: "warning",
      FAILED: "danger",
      REJECTED: "danger",
    };
    box.innerHTML =
      apps
        .map((a) => {
          const missing = (a.missing_fields || []).length
            ? `<div class="text-warning">Missing fields: ${escapeHtml(a.missing_fields.join(", "))}</div>`
            : "";
          const actionBox = a.action_required_reason
            ? `<div class="text-warning">Action Required: ${escapeHtml(a.action_required_reason)}</div>`
            : "";
          return `
          <div class="border border-secondary-subtle rounded p-2">
            <div class="d-flex flex-wrap justify-content-between align-items-start gap-2">
              <div>
                <span class="badge text-bg-${colorMap[a.status] || "secondary"} me-1">${escapeHtml(a.status)}</span>
                <strong>${escapeHtml(a.role_title)}</strong> at <strong>${escapeHtml(a.company)}</strong>
                <div class="text-secondary">Resume v${a.tailored_resume_version} &bull; Cover Letter v${a.cover_letter_version} &bull; Snapshot: <code>${escapeHtml(a.snapshot_hash.slice(0, 10))}</code></div>
                ${a.application_url ? `<div><a href="${escapeHtml(a.application_url)}" target="_blank" rel="noopener noreferrer" class="link-info">Official Application URL</a></div>` : ""}
                ${missing}${actionBox}
              </div>
              <div class="d-flex flex-wrap gap-1">
                ${a.status === "DRAFT" ? `<button class="btn btn-sm btn-outline-warning" onclick="prepareAppApproval(${a.id})">Request Approval</button>` : ""}
                ${a.status === "PENDING_APPROVAL" ? `<button class="btn btn-sm btn-success" onclick="decideApp(${a.id}, 'approve', '${escapeHtml(a.snapshot_hash)}')">Approve</button>` : ""}
                ${a.status === "PENDING_APPROVAL" ? `<button class="btn btn-sm btn-outline-danger" onclick="decideApp(${a.id}, 'reject', '')">Reject</button>` : ""}
                ${a.status === "APPROVED" ? `<button class="btn btn-sm btn-primary" onclick="executeApp(${a.id})">Execute</button>` : ""}
                <button class="btn btn-sm btn-outline-secondary" onclick="editCoverLetterPrompt(${a.id})">Edit Cover Letter</button>
                <button class="btn btn-sm btn-outline-info" onclick="scheduleAppFollowUp(${a.id}, 7)">Follow-up +7d</button>
              </div>
            </div>
          </div>`;
        })
        .join("") || `<div class="text-secondary py-2">No application drafts yet. Click "Prepare Draft" on a job above.</div>`;
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function createAppDraft(oppId) {
  try {
    await apiFetch("/api/v1/applications/draft", {
      method: "POST",
      body: JSON.stringify({ opportunity_id: oppId }),
    });
    showToast("Application draft prepared (Approval Gate still required before submission).", "success");
    await loadApplications();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function prepareAppApproval(id) {
  try {
    await apiFetch(`/api/v1/applications/${id}/prepare`, { method: "POST", body: JSON.stringify({ expires_in_hours: 24 }) });
    showToast("Submitted to Approval Gate (PENDING_APPROVAL).", "warning");
    await loadApplications();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function decideApp(id, action, snapHash) {
  try {
    await apiFetch(`/api/v1/applications/${id}/${action}`, {
      method: "POST",
      body: JSON.stringify({ decision_note: `Decided via dashboard (${action})`, expected_snapshot_hash: snapHash || null }),
    });
    showToast(`Application #${id} ${action}d.`, "success");
    await loadApplications();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function executeApp(id) {
  try {
    const res = await apiFetch(`/api/v1/applications/${id}/execute`, { method: "POST" });
    showToast(`Application #${id} status: ${res.status}`, res.status === "SUBMITTED" ? "success" : "warning");
    await loadApplications();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function editCoverLetterPrompt(id) {
  try {
    const app = await apiFetch(`/api/v1/applications/${id}`);
    const nextText = window.prompt("Edit Cover Letter (editing after approval invalidates approval):", app.cover_letter_text);
    if (nextText === null || !nextText.trim()) return;
    await apiFetch(`/api/v1/applications/${id}`, {
      method: "PUT",
      body: JSON.stringify({ cover_letter_text: nextText }),
    });
    showToast("Cover letter updated.", "info");
    await loadApplications();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function scheduleAppFollowUp(id, daysAfter) {
  try {
    await apiFetch(`/api/v1/applications/${id}/follow-up`, {
      method: "POST",
      body: JSON.stringify({ days_after: daysAfter, note: "Check application status" }),
    });
    showToast(`Follow-up reminder scheduled for +${daysAfter} days.`, "success");
    await loadAll();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function loadJobDiscovery() {
  const srcBox = document.getElementById("jobSourcesList");
  const runBox = document.getElementById("jobDiscoveryRunsList");
  if (!srcBox || !runBox) return;
  try {
    const [sources, runs] = await Promise.all([
      apiFetch("/api/v1/job-sources"),
      apiFetch("/api/v1/job-discovery/status?limit=5"),
    ]);
    srcBox.innerHTML =
      sources
        .map(
          (s) => `<div class="border-bottom border-secondary-subtle py-1 d-flex flex-wrap justify-content-between gap-2">
            <span><strong>${escapeHtml(s.name)}</strong> (${escapeHtml(s.access_method)}) &mdash; <span class="badge text-bg-${s.compliance_status === "PERMITTED" ? "success" : "warning"}">${escapeHtml(s.compliance_status)}</span></span>
            <span class="text-secondary">${escapeHtml(s.last_scan_status)}</span>
          </div>`
        )
        .join("") || `<div class="text-secondary">No job sources configured.</div>`;
    runBox.innerHTML =
      runs.length > 0
        ? `Recent scan: ${escapeHtml(runs[0].status)} (found=${runs[0].jobs_found}, new=${runs[0].new_jobs}, dup=${runs[0].duplicate_jobs})`
        : "No discovery scans run yet.";
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function triggerJobDiscoveryScan() {
  try {
    await apiFetch("/api/v1/job-discovery/scan", { method: "POST", body: JSON.stringify({ force: false }) });
    showToast("Job discovery scan completed.", "info");
    await loadJobDiscovery();
    await loadJobs();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function loadJobs() {
  const box = document.getElementById("jobsList");
  if (!box) return;
  const search = document.getElementById("jobSearchInput")?.value.trim() || "";
  const elig = document.getElementById("jobEligFilter")?.value || "";
  const qs = new URLSearchParams();
  if (search) qs.set("search", search);
  if (elig) qs.set("eligibility_status", elig);
  try {
    const rows = await apiFetch(`/api/v1/jobs?${qs.toString()}`);
    const statusColor = {
      ELIGIBLE: "success",
      INELIGIBLE: "danger",
      NEEDS_CLARIFICATION: "warning",
      INSUFFICIENT_INFORMATION: "secondary",
    };
    box.innerHTML =
      rows
        .map((row) => {
          const o = row.opportunity;
          const ev = row.evaluation;
          const bd = ev.score_breakdown || {};
          const cov = bd._coverage;
          const parts = Object.entries(bd)
            .filter(([k]) => k !== "_coverage")
            .map(([k, v]) => `<span class="badge text-bg-dark border border-secondary me-1">${escapeHtml(k)}: ${v.score}/${v.max} (${escapeHtml(v.status || "")})</span>`)
            .join("");
          const covBadge = cov ? `<span class="badge text-bg-secondary me-1">Coverage: ${cov.coverage_pct}%</span>` : "";
          return `
          <div class="border border-secondary-subtle rounded p-2">
            <div class="d-flex flex-wrap justify-content-between align-items-start gap-2">
              <div>
                <span class="badge text-bg-${statusColor[ev.status] || "secondary"} me-1">${escapeHtml(ev.status)}</span>
                <span class="badge text-bg-${ev.is_recommended ? "info text-dark" : "dark border border-secondary"} me-1">${escapeHtml(ev.suitability_verdict)}</span>
                <strong>${escapeHtml(o.role_title)}</strong> at <strong>${escapeHtml(o.company)}</strong>
                <div class="text-secondary">${escapeHtml(o.location || "Location unspecified")} &bull; ${escapeHtml(o.domain || "General")} &bull; Score: <strong>${ev.score_total}/100</strong></div>
              </div>
              <div>
                <button class="btn btn-sm btn-outline-info" onclick="createAppDraft(${o.id})">Prepare Draft</button>
              </div>
            </div>
            <div class="mt-2">${covBadge}${parts}</div>
            <div class="mt-1 text-secondary">${escapeHtml(ev.explanation)}</div>
          </div>`;
        })
        .join("") || `<div class="text-secondary py-2">No job opportunities added yet.</div>`;
  } catch (err) {
    showToast(err.message, "danger");
  }
}

function renderResumes() {
  const box = document.getElementById("resumesList");
  if (!box) return;
  box.innerHTML =
    state.resumes
      .map((r) => {
        const statusColor = r.parsing_status === "PARSED" ? "success" : r.parsing_status === "SCANNED_NO_OCR" ? "warning" : "danger";
        return `
        <div class="border-bottom border-secondary-subtle py-2">
          <div class="d-flex flex-wrap justify-content-between align-items-start gap-2">
            <div>
              ${r.is_primary ? '<span class="badge text-bg-info text-dark me-1">PRIMARY</span>' : ""}
              <span class="badge text-bg-${statusColor} me-1">${escapeHtml(r.parsing_status)}</span>
              <strong>${escapeHtml(r.label)}</strong>
              <div class="text-secondary">${escapeHtml(r.original_filename)} (${Math.round(r.file_size / 1024)} KB)</div>
              ${r.parsing_error ? `<div class="text-warning">${escapeHtml(r.parsing_error)}</div>` : ""}
            </div>
            <div class="d-flex flex-wrap gap-1">
              ${!r.is_primary ? `<button class="btn btn-sm btn-outline-info" onclick="setPrimaryResume(${r.id})">Set Primary</button>` : ""}
              <button class="btn btn-sm btn-outline-secondary" onclick="previewResume(${r.id})">Preview</button>
              <button class="btn btn-sm btn-outline-warning" onclick="reprocessResume(${r.id})">Reprocess</button>
              <button class="btn btn-sm btn-outline-danger" onclick="deleteResumeItem(${r.id})">Delete</button>
            </div>
          </div>
        </div>`;
      })
      .join("") || `<div class="text-secondary py-2">No resumes uploaded yet.</div>`;
}

function populateCandidateProfile(c) {
  if (!c) return;
  document.getElementById("candStatusBanner").textContent = `${c.qualification} • ${c.academic_status} (Expected ${c.expected_graduation_year})`;
  document.getElementById("candName").value = c.name || "";
  document.getElementById("candEmail").value = c.email || "";
  document.getElementById("candPhone").value = c.phone || "";
  document.getElementById("candQual").value = c.qualification || "";
  document.getElementById("candSpec").value = c.specialization || "";
  document.getElementById("candAcadStatus").value = c.academic_status || "";
  document.getElementById("candGradYear").value = c.expected_graduation_year || 2027;
  document.getElementById("candExp").value = c.experience_level || "Fresher";
  document.getElementById("candSalary").value = c.minimum_salary_inr || 20000;
  document.getElementById("candCollege").value = c.college || "";
  document.getElementById("candUniversity").value = c.university || "";
  document.getElementById("candTechSkills").value = (c.technical_skills || []).join(", ");
  document.getElementById("candProgSkills").value = (c.programming_skills || []).join(", ");
  document.getElementById("candProjects").value = (c.projects || []).join(", ");
  document.getElementById("candDomains").value = (c.preferred_domains || []).join(", ");
  document.getElementById("candLocations").value = (c.preferred_locations || []).join(", ");
}

async function setPrimaryResume(id) {
  try {
    await apiFetch(`/api/v1/resumes/${id}/set-primary`, { method: "POST" });
    showToast("Primary resume updated.", "success");
    await loadJobIntelligence();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function reprocessResume(id) {
  try {
    await apiFetch(`/api/v1/resumes/${id}/reprocess`, { method: "POST" });
    showToast("Resume reprocessed.", "info");
    await loadJobIntelligence();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function deleteResumeItem(id) {
  try {
    await apiFetch(`/api/v1/resumes/${id}`, { method: "DELETE" });
    showToast("Resume deleted.", "info");
    await loadJobIntelligence();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

function previewResume(id) {
  const r = state.resumes.find((x) => x.id === id);
  if (!r) return;
  const corrected = window.prompt(
    `Extracted Data for "${r.label}" (edit JSON if needed, or Cancel):`,
    JSON.stringify(r.extracted_data || {}, null, 2)
  );
  if (corrected === null) return;
  try {
    const parsed = JSON.parse(corrected);
    apiFetch(`/api/v1/resumes/${id}`, {
      method: "PUT",
      body: JSON.stringify({ extracted_data: parsed }),
    }).then(() => {
      showToast("Extracted resume data updated.", "success");
      loadJobIntelligence();
    });
  } catch {
    showToast("Invalid JSON format.", "danger");
  }
}

async function exportUserData() {
  try {
    const data = await apiFetch("/api/v1/memory/export");
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `vision_export_${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    URL.revokeObjectURL(url);
    showToast("Exported profile, memories, and conversations.", "success");
  } catch (err) {
    showToast(err.message, "danger");
  }
}

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      switchTab(btn.getAttribute("data-tab"));
      closeMobileSidebar();
    });
  });

  document.getElementById("taskSearch")?.addEventListener("input", renderTasks);
  document.getElementById("memorySearch")?.addEventListener("input", renderMemories);

  document.getElementById("memoryForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/memory", {
        method: "POST",
        body: JSON.stringify({
          agent_name: "orchestrator",
          memory_key: document.getElementById("memKey").value.trim(),
          memory_value: document.getElementById("memValue").value.trim(),
          category: document.getElementById("memCategory").value,
          is_pinned: document.getElementById("memPinned").checked,
          source_channel: "dashboard",
        }),
      });
      e.target.reset();
      showToast("Long-term memory saved.", "success");
      await loadAll();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  document.getElementById("taskForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/tasks", {
        method: "POST",
        body: JSON.stringify({
          title: document.getElementById("taskTitle").value.trim(),
          category: document.getElementById("taskCategory").value,
          priority: document.getElementById("taskPriority").value,
          description: document.getElementById("taskDesc").value.trim(),
        }),
      });
      e.target.reset();
      showToast("Task added.", "success");
      await loadAll();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  document.getElementById("remViewFilter")?.addEventListener("change", loadAll);
  document.getElementById("notifFilterMode")?.addEventListener("change", loadNotifications);
  document.getElementById("notifPriorityFilter")?.addEventListener("change", loadNotifications);
  document.getElementById("jobSearchInput")?.addEventListener("input", loadJobs);
  document.getElementById("jobEligFilter")?.addEventListener("change", loadJobs);

  document.getElementById("addJobForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fyVal = document.getElementById("jobFinalYear").value;
    const salRaw = document.getElementById("jobSalaryMin").value;
    const skills = document
      .getElementById("jobSkills")
      .value.split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    try {
      const res = await apiFetch("/api/v1/jobs", {
        method: "POST",
        body: JSON.stringify({
          company: document.getElementById("jobCompany").value.trim(),
          role_title: document.getElementById("jobRole").value.trim(),
          location: document.getElementById("jobLocation").value.trim(),
          domain: document.getElementById("jobDomain").value.trim(),
          salary_min_inr: salRaw ? Number(salRaw) : null,
          required_qualification: document.getElementById("jobQual").value.trim(),
          mandatory_skills: skills,
          final_year_accepted: fyVal === "true" ? true : fyVal === "false" ? false : null,
          requires_completed_degree: fyVal === "false" ? true : null,
          fresher_accepted: true,
          application_url: document.getElementById("jobUrl").value.trim(),
        }),
      });
      e.target.reset();
      showToast(
        res.is_duplicate
          ? "Duplicate job detected — linked to existing listing."
          : `Job added & scored (${res.evaluation.score_total}/100, ${res.evaluation.status}).`,
        res.is_duplicate ? "warning" : "success"
      );
      await loadJobs();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  document.getElementById("resumeUploadForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fileInput = document.getElementById("resFile");
    if (!fileInput.files.length) return;
    const formData = new FormData();
    formData.append("file", fileInput.files[0]);
    formData.append("label", document.getElementById("resLabel").value.trim());
    formData.append("is_primary", document.getElementById("resPrimary").checked ? "true" : "false");
    try {
      const res = await fetch("/api/v1/resumes", {
        method: "POST",
        headers: buildAuthHeaders(),
        body: formData,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "Upload failed");
      e.target.reset();
      showToast(`Resume uploaded (${data.parsing_status}).`, "success");
      await loadJobIntelligence();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  document.getElementById("candidateProfileForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const splitCsv = (id) =>
      document
        .getElementById(id)
        .value.split(",")
        .map((s) => s.trim())
        .filter(Boolean);
    try {
      await apiFetch("/api/v1/candidate-profile", {
        method: "PUT",
        body: JSON.stringify({
          name: document.getElementById("candName").value.trim(),
          email: document.getElementById("candEmail").value.trim(),
          phone: document.getElementById("candPhone").value.trim(),
          qualification: document.getElementById("candQual").value.trim(),
          specialization: document.getElementById("candSpec").value.trim(),
          academic_status: document.getElementById("candAcadStatus").value.trim(),
          expected_graduation_year: Number(document.getElementById("candGradYear").value),
          experience_level: document.getElementById("candExp").value.trim(),
          minimum_salary_inr: Number(document.getElementById("candSalary").value),
          college: document.getElementById("candCollege").value.trim(),
          university: document.getElementById("candUniversity").value.trim(),
          technical_skills: splitCsv("candTechSkills"),
          programming_skills: splitCsv("candProgSkills"),
          projects: splitCsv("candProjects"),
          preferred_domains: splitCsv("candDomains"),
          preferred_locations: splitCsv("candLocations"),
        }),
      });
      showToast("Candidate profile saved.", "success");
      await loadJobIntelligence();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  document.getElementById("eligibilityForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const toBoolOrNull = (v) => (v === "true" ? true : v === "false" ? false : null);
    const splitVal = (id) =>
      document
        .getElementById(id)
        .value.split(",")
        .map((s) => s.trim())
        .filter(Boolean);
    const minExpRaw = document.getElementById("eligMinExp").value;
    try {
      const res = await apiFetch("/api/v1/eligibility/evaluate", {
        method: "POST",
        body: JSON.stringify({
          required_qualification: document.getElementById("eligQual").value.trim(),
          requires_completed_degree: toBoolOrNull(document.getElementById("eligCompletedDegree").value),
          final_year_accepted: toBoolOrNull(document.getElementById("eligFinalYear").value),
          min_experience_years: minExpRaw === "" ? null : Number(minExpRaw),
          mandatory_skills: splitVal("eligMandatorySkills"),
          preferred_skills: splitVal("eligPreferredSkills"),
        }),
      });
      const box = document.getElementById("eligibilityResultBox");
      const colorMap = {
        ELIGIBLE: "success",
        INELIGIBLE: "danger",
        NEEDS_CLARIFICATION: "warning",
        INSUFFICIENT_INFORMATION: "secondary",
      };
      box.className = `mt-3 alert alert-${colorMap[res.status] || "secondary"} small`;
      box.innerHTML = `
        <div><strong>Status:</strong> ${escapeHtml(res.status)}</div>
        <div><strong>Explanation:</strong> ${escapeHtml(res.explanation)}</div>
        <div><strong>Matched:</strong> ${escapeHtml((res.matched_requirements || []).join("; ") || "None")}</div>
        <div><strong>Failed:</strong> ${escapeHtml((res.failed_requirements || []).join("; ") || "None")}</div>
        <div><strong>Missing:</strong> ${escapeHtml((res.missing_information || []).join("; ") || "None")}</div>`;
      box.classList.remove("d-none");
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  document.getElementById("reminderNlForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("remNlText");
    try {
      const res = await apiFetch("/api/v1/reminders/parse", {
        method: "POST",
        body: JSON.stringify({ text: input.value.trim(), channel: "dashboard" }),
      });
      if (res.requires_clarification) {
        showToast(res.question, "warning");
      } else {
        input.value = "";
        showToast(res.created ? "Reminder parsed and scheduled." : "Duplicate reminder prevented.", "success");
      }
      await loadAll();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  document.getElementById("reminderForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const localDt = document.getElementById("remAt").value;
      await apiFetch("/api/v1/reminders", {
        method: "POST",
        body: JSON.stringify({
          title: document.getElementById("remTitle").value.trim(),
          remind_at: new Date(localDt).toISOString(),
          recurrence: document.getElementById("remRecurrence").value,
          priority: document.getElementById("remPriority")?.value || "medium",
        }),
      });
      e.target.reset();
      showToast("Reminder scheduled.", "success");
      await loadAll();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  document.getElementById("approvalForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/approvals", {
        method: "POST",
        body: JSON.stringify({
          action_type: document.getElementById("appActionType").value,
          target: document.getElementById("appTarget").value.trim(),
          summary: document.getElementById("appSummary").value.trim(),
          payload: { note: "Created from dashboard" },
          submit_for_approval: true,
        }),
      });
      e.target.reset();
      showToast("Approval request created in PENDING_APPROVAL state.", "warning");
      await loadAll();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  document.getElementById("profileForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/profile", {
        method: "PUT",
        body: JSON.stringify({
          full_name: document.getElementById("profFullName").value.trim(),
          education: document.getElementById("profEducation").value.trim(),
          current_status: document.getElementById("profStatus").value.trim(),
          expected_graduation: Number(document.getElementById("profGradYear").value),
          primary_exam: document.getElementById("profPrimaryExam").value,
          daily_exam_study_hours: Number(document.getElementById("profStudyHours").value),
          salary_preference: document.getElementById("profSalary").value.trim(),
          career_interests: document.getElementById("profCareerInterests").value.trim(),
          job_preference: document.getElementById("profJobPref").value.trim(),
          government_exam_interests: document.getElementById("profExamInterests").value.trim(),
          skills: document.getElementById("profSkills").value.trim(),
        }),
      });
      showToast("Profile updated successfully.", "success");
      await loadAll();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  document.getElementById("chatForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("chatInput");
    const msg = input.value.trim();
    if (!msg) return;
    const chatBox = document.getElementById("chatBox");
    chatBox.innerHTML += `<div class="chat-msg-user"><strong>You:</strong> ${escapeHtml(msg)}</div>`;
    input.value = "";
    chatBox.scrollTop = chatBox.scrollHeight;
    try {
      const res = await apiFetch("/api/v1/assistant/chat", {
        method: "POST",
        body: JSON.stringify({ message: msg, channel: "dashboard" }),
      });
      chatBox.innerHTML += `<div class="chat-msg-bot"><strong>VISION (${escapeHtml(res.mode)} / ${escapeHtml(res.intent)}):</strong>\n${escapeHtml(res.reply)}</div>`;
      chatBox.scrollTop = chatBox.scrollHeight;
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  updateOperatorTokenUI();
  loadAll();
});
