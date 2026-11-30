const state = {
  profile: null,
  tasks: [],
  reminders: [],
  approvals: [],
  settings: null,
};

async function apiFetch(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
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
    btn.classList.toggle("active", btn.getAttribute("data-tab") === tabId);
  });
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
      (r) => `
      <div class="d-flex justify-content-between align-items-center border-bottom border-secondary-subtle py-2">
        <div>
          <div class="fw-semibold">${escapeHtml(r.title)}</div>
          <small class="text-secondary">${new Date(r.remind_at).toLocaleString()} (${escapeHtml(r.recurrence)})</small>
        </div>
        <button class="btn btn-sm btn-outline-danger" onclick="deleteReminder(${r.id})">Delete</button>
      </div>`
    )
    .join("");
  list.innerHTML = items || `<div class="text-secondary py-2">No reminders scheduled.</div>`;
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
}

async function loadAll() {
  try {
    const [profile, tasks, reminders, approvals, settings, logs] = await Promise.all([
      apiFetch("/api/v1/profile"),
      apiFetch("/api/v1/tasks"),
      apiFetch("/api/v1/reminders"),
      apiFetch("/api/v1/approvals"),
      apiFetch("/api/v1/settings"),
      apiFetch("/api/v1/audit-logs?limit=10"),
    ]);
    state.profile = profile;
    state.tasks = tasks;
    state.reminders = reminders;
    state.approvals = approvals;
    state.settings = settings;

    renderKPIs();
    renderTasks();
    renderReminders();
    renderApprovals();
    populateProfileForm();
    renderSettings();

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

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.getAttribute("data-tab")));
  });

  document.getElementById("taskSearch")?.addEventListener("input", renderTasks);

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

  loadAll();
});
