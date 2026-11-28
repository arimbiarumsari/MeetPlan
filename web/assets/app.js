const state = { token: localStorage.getItem("meetplan_token"), user: null, events: [], currentEvent: null, tab: "overview", filter: "all", authMode: "login" };
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

function toast(message, error = false) {
  const node = $("#toast");
  node.textContent = message;
  node.className = `toast show${error ? " error" : ""}`;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => node.className = "toast", 3200);
}

async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  const response = await fetch(path, { ...options, headers });
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && state.token) logout(false);
    throw new Error(data.detail || "Permintaan gagal");
  }
  return data;
}

function escapeHtml(value = "") {
  return String(value).replace(/[&<>'"]/g, char => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" }[char]));
}
function formatDate(value) { if (!value) return "Belum ditentukan"; return new Intl.DateTimeFormat("id-ID", { dateStyle: "medium", timeStyle: "short" }).format(new Date(value)); }
function initials(name) { return name.split(/\s+/).slice(0, 2).map(part => part[0]).join("").toUpperCase(); }
function statusLabel(value) { return ({ draft: "Draft", active: "Aktif", finalized: "Final", cancelled: "Dibatalkan" })[value] || value; }

function setAuthMode(mode) {
  state.authMode = mode;
  const register = mode === "register";
  $("#name-field").classList.toggle("hidden", !register);
  $("#auth-name").required = register;
  $("#auth-title").textContent = register ? "Buat akun baru" : "Masuk ke akunmu";
  $("#auth-copy").textContent = register ? "Mulai menyusun rencana bersama kelompokmu." : "Lanjutkan merencanakan waktu bersama tim.";
  $("#auth-action").textContent = register ? "Daftar" : "Masuk";
  $("#switch-question").textContent = register ? "Sudah punya akun?" : "Belum punya akun?";
  $("#auth-switch").textContent = register ? "Masuk di sini" : "Daftar sekarang";
}

async function authenticate(event) {
  event.preventDefault();
  const payload = { email: $("#auth-email").value, password: $("#auth-password").value };
  if (state.authMode === "register") payload.name = $("#auth-name").value;
  try {
    const result = await api(`/api/auth/${state.authMode}`, { method: "POST", body: JSON.stringify(payload) });
    state.token = result.token;
    localStorage.setItem("meetplan_token", state.token);
    await startApp();
    toast(state.authMode === "register" ? "Akun berhasil dibuat" : "Selamat datang kembali");
  } catch (error) { toast(error.message, true); }
}

async function startApp() {
  try {
    state.user = await api("/api/me");
    $("#auth-screen").classList.add("hidden");
    $("#app-shell").classList.remove("hidden");
    $("#user-name").textContent = state.user.name;
    $("#user-email").textContent = state.user.email;
    $("#user-avatar").textContent = initials(state.user.name);
    await loadEvents();
    showView("dashboard");
  } catch { logout(false); }
}

async function logout(remote = true) {
  if (remote && state.token) await api("/api/auth/logout", { method: "POST" }).catch(() => {});
  state.token = null; state.user = null; localStorage.removeItem("meetplan_token");
  $("#app-shell").classList.add("hidden"); $("#auth-screen").classList.remove("hidden");
}

function showView(view) {
  $$(".view").forEach(node => node.classList.add("hidden"));
  $(`#${view}-view`).classList.remove("hidden");
  $$(".nav-item[data-view]").forEach(node => node.classList.toggle("active", node.dataset.view === view));
  $("#page-title").textContent = view === "dashboard" ? "Dashboard" : view === "events" ? "Semua Acara" : state.currentEvent?.name || "Acara";
  $(".sidebar").classList.remove("open");
}

async function loadEvents() {
  state.events = await api("/api/events");
  renderEvents();
}

function eventCard(event) {
  return `<article class="event-card"><button data-open-event="${event.event_id}"><div class="card-top"><span class="status ${event.status}">${statusLabel(event.status)}</span><span>→</span></div><h4>${escapeHtml(event.name)}</h4><p>${escapeHtml(event.description || "Belum ada deskripsi.")}</p><div class="event-meta"><span>♙ ${event.member_count} peserta</span><span>${event.is_organizer ? "Organizer" : "Member"}</span></div></button></article>`;
}

function renderEvents() {
  const empty = `<div class="empty-state"><h3>Belum ada acara</h3><p class="muted">Buat acara atau tunggu undangan dari temanmu.</p><button class="btn btn-primary create-empty">Buat acara</button></div>`;
  $("#event-grid").innerHTML = state.events.length ? state.events.slice(0, 6).map(eventCard).join("") : empty;
  const filtered = state.filter === "all" ? state.events : state.events.filter(item => item.status === state.filter || (state.filter === "active" && item.status === "draft"));
  $("#all-event-grid").innerHTML = filtered.length ? filtered.map(eventCard).join("") : empty;
  $$('[data-open-event]').forEach(button => button.addEventListener("click", () => openEvent(button.dataset.openEvent)));
  $$(".create-empty").forEach(button => button.addEventListener("click", openEventDialog));
}

function openEventDialog() { $("#event-dialog").showModal(); }
async function createEvent(event) {
  event.preventDefault();
  try {
    const created = await api("/api/events", { method: "POST", body: JSON.stringify({ name: $("#event-name").value, description: $("#event-description").value, duration_minutes: Number($("#event-duration").value) }) });
    $("#event-dialog").close(); event.target.reset(); await loadEvents(); await openEvent(created.event_id); toast("Acara berhasil dibuat");
  } catch (error) { toast(error.message, true); }
}

async function openEvent(eventId) {
  try {
    state.currentEvent = await api(`/api/events/${eventId}`);
    state.tab = "overview";
    renderEventHeader(); showView("event"); await renderTab();
  } catch (error) { toast(error.message, true); }
}

function renderEventHeader() {
  const event = state.currentEvent;
  $("#event-header").innerHTML = `<div><span class="status ${event.status}">${statusLabel(event.status)}</span><h1>${escapeHtml(event.name)}</h1><p>${escapeHtml(event.description || "Tambahkan deskripsi agar semua anggota memahami tujuan acara.")}</p></div><div class="info-card"><small>Durasi</small><strong>${event.duration_minutes} menit</strong><small>${event.member_count} peserta</small></div>`;
  $("#page-title").textContent = event.name;
}

async function renderTab() {
  $$("#event-tabs button").forEach(button => button.classList.toggle("active", button.dataset.tab === state.tab));
  const handlers = { overview: renderOverview, availability: renderAvailability, recommendations: renderRecommendations, polls: renderPolls, members: renderMembers, cancel: renderCancel, finalize: renderFinalize };
  try { await handlers[state.tab](); } catch (error) { $("#event-content").innerHTML = `<div class="empty-state"><h3>Tidak dapat memuat bagian ini</h3><p>${escapeHtml(error.message)}</p></div>`; }
}

async function renderOverview() {
  const event = state.currentEvent;
  let summary = null; if (["finalized", "cancelled"].includes(event.status)) summary = await api(`/api/events/${event.event_id}/summary`);
  const invitation = event.membership_status === "invited" ? `<div class="info-card invitation-card"><div><small>UNDANGAN MENUNGGU</small><strong>Apakah kamu akan bergabung?</strong><p class="muted">Terima undangan untuk ikut mengisi ketersediaan dan polling.</p></div><div class="button-row"><button id="accept-invite" class="btn btn-primary">Terima</button><button id="decline-invite" class="btn btn-secondary">Tolak</button></div></div>` : "";
  $("#event-content").innerHTML = `${invitation}<div class="panel-head"><div><span class="eyebrow ink">OVERVIEW</span><h3>${summary ? "Hasil akhir acara" : "Langkah berikutnya"}</h3></div></div>${summary ? summaryMarkup(summary) : `<div class="grid-two"><div class="info-card"><small>1. Ketersediaan</small><strong>Isi waktu yang cocok untukmu</strong><p class="muted">Gunakan available, tentative, atau busy.</p></div><div class="info-card"><small>2. Rekomendasi</small><strong>Hitung kandidat terbaik</strong><p class="muted">Busy menjadi hard constraint.</p></div><div class="info-card"><small>3. Polling</small><strong>Pilih tempat dan aktivitas</strong><p class="muted">Setiap anggota memiliki satu suara.</p></div><div class="info-card"><small>4. Finalisasi</small><strong>Tetapkan hasil akhir</strong><p class="muted">Organizer memilih keputusan final.</p></div></div>`}`;
  $("#accept-invite")?.addEventListener("click", () => answerInvitation("joined"));
  $("#decline-invite")?.addEventListener("click", () => answerInvitation("declined"));
}

async function answerInvitation(decision) {
  try {
    await api(`/api/events/${state.currentEvent.event_id}/membership`, { method: "POST", body: JSON.stringify({ decision }) });
    toast(decision === "joined" ? "Undangan diterima" : "Undangan ditolak");
    await loadEvents();
    if (decision === "joined") await openEvent(state.currentEvent.event_id); else showView("events");
  } catch (error) { toast(error.message, true); }
}

function summaryMarkup(summary) {
  return `<div class="summary-card"><span class="status ${summary.status}">${statusLabel(summary.status)}</span><h2>${escapeHtml(summary.name)}</h2><div class="grid-two"><div><small>Waktu</small><strong>${formatDate(summary.final_time)}</strong></div><div><small>Lokasi</small><strong>${escapeHtml(summary.final_location || "—")}</strong></div><div><small>Aktivitas</small><strong>${escapeHtml(summary.final_activity || "—")}</strong></div><div><small>Peserta</small><strong>${summary.participants.map(escapeHtml).join(", ")}</strong></div></div></div>`;
}

async function renderAvailability() {
  const entries = await api(`/api/events/${state.currentEvent.event_id}/availability`);
  $("#event-content").innerHTML = `<div class="panel-head"><div><span class="eyebrow ink">AVAILABILITY</span><h3>Kapan kamu bisa hadir?</h3><p class="muted">Semua anggota perlu mengisi slot yang sama agar dapat dinilai.</p></div></div><form id="availability-form" class="inline-form"><label>Waktu<input id="availability-slot" type="datetime-local" required></label><label>Status<select id="availability-state"><option value="available">Available</option><option value="tentative">Tentative</option><option value="busy">Busy</option></select></label><button class="btn btn-primary">Simpan</button></form><div class="section-heading"><h3>Respons anggota</h3></div><div class="list">${entries.length ? entries.map(item => `<div class="list-item"><div><strong>${escapeHtml(item.name)}</strong><p>${formatDate(item.slot)}</p></div><span class="state-badge ${item.state}">${item.state}</span></div>`).join("") : `<div class="empty-state">Belum ada availability.</div>`}</div>`;
  $("#availability-form").addEventListener("submit", saveAvailability);
}
async function saveAvailability(event) { event.preventDefault(); try { await api(`/api/events/${state.currentEvent.event_id}/availability`, { method: "POST", body: JSON.stringify({ slot: new Date($("#availability-slot").value).toISOString(), state: $("#availability-state").value }) }); toast("Availability tersimpan"); await renderAvailability(); } catch (error) { toast(error.message, true); } }

async function renderRecommendations() {
  const items = await api(`/api/events/${state.currentEvent.event_id}/recommendations`);
  $("#event-content").innerHTML = `<div class="panel-head"><div><span class="eyebrow ink">SMART SCHEDULER</span><h3>Kandidat waktu terbaik</h3><p class="muted">Skor 1,0 berarti seluruh peserta tersedia.</p></div>${state.currentEvent.is_organizer ? `<button id="calculate-times" class="btn btn-primary">Hitung ulang</button>` : ""}</div><div class="list">${items.length ? items.map((item, index) => `<div class="list-item"><div><strong>#${index + 1} · ${formatDate(item.slot)}</strong><p>${item.available_count} available · ${item.tentative_count} tentative</p></div><span class="score">${Math.round(item.score * 100)}%</span></div>`).join("") : `<div class="empty-state"><h3>Belum ada kandidat</h3><p>Isi availability, lalu hitung rekomendasi.</p></div>`}</div>`;
  $("#calculate-times")?.addEventListener("click", async () => { try { await api(`/api/events/${state.currentEvent.event_id}/recommendations`, { method: "POST" }); toast("Rekomendasi diperbarui"); await renderRecommendations(); } catch (error) { toast(error.message, true); } });
}

async function renderPolls() {
  const polls = await api(`/api/events/${state.currentEvent.event_id}/polls`);
  const form = state.currentEvent.is_organizer ? `<details class="info-card"><summary><strong>＋ Buat polling baru</strong></summary><form id="poll-form" class="form-stack"><label>Judul<input id="poll-title" required placeholder="Pilih tempat makan"></label><label>Jenis<select id="poll-type"><option value="location">Lokasi</option><option value="activity">Aktivitas</option></select></label><label>Pilihan (pisahkan dengan koma)<input id="poll-options" required placeholder="Kafe A, Kafe B, Kafe C"></label><button class="btn btn-primary">Buat polling</button></form></details>` : "";
  $("#event-content").innerHTML = `<div class="panel-head"><div><span class="eyebrow ink">POLLING</span><h3>Ambil keputusan bersama</h3></div></div>${form}<div class="list" style="margin-top:1rem">${polls.length ? polls.map(pollMarkup).join("") : `<div class="empty-state">Belum ada polling.</div>`}</div>`;
  $("#poll-form")?.addEventListener("submit", createPoll);
  $$('[data-vote]').forEach(button => button.addEventListener("click", () => castVote(button.dataset.poll, button.dataset.vote)));
}
function pollMarkup(poll) { const total = poll.options.reduce((sum, option) => sum + option.votes, 0); return `<article class="poll"><span class="state-badge">${poll.poll_type}</span><h3>${escapeHtml(poll.title)}</h3><div class="poll-options">${poll.options.map(option => `<div class="poll-option"><button class="${option.selected ? "selected" : ""}" data-poll="${poll.poll_id}" data-vote="${option.option_id}"><strong>${escapeHtml(option.label)}</strong><div class="progress"><span style="width:${total ? option.votes / total * 100 : 0}%"></span></div></button><span>${option.votes}</span></div>`).join("")}</div></article>`; }
async function createPoll(event) { event.preventDefault(); try { await api(`/api/events/${state.currentEvent.event_id}/polls`, { method: "POST", body: JSON.stringify({ title: $("#poll-title").value, poll_type: $("#poll-type").value, options: $("#poll-options").value.split(",") }) }); toast("Polling dibuat"); await renderPolls(); } catch (error) { toast(error.message, true); } }
async function castVote(pollId, optionId) { try { await api(`/api/polls/${pollId}/vote`, { method: "POST", body: JSON.stringify({ option_id: optionId }) }); toast("Suara tersimpan"); await renderPolls(); } catch (error) { toast(error.message, true); } }

async function renderMembers() {
  const members = await api(`/api/events/${state.currentEvent.event_id}/members`);
  $("#event-content").innerHTML = `<div class="panel-head"><div><span class="eyebrow ink">ANGGOTA</span><h3>Siapa yang ikut?</h3></div></div>${state.currentEvent.is_organizer ? `<form id="invite-form" class="inline-form" style="grid-template-columns:1fr auto"><label>Email anggota<input id="invite-email" type="email" required placeholder="teman@email.com"></label><button class="btn btn-primary">Kirim undangan</button></form>` : ""}<div class="list" style="margin-top:1rem">${members.map(member => `<div class="list-item"><div style="display:flex;align-items:center;gap:.7rem"><span class="avatar">${initials(member.name)}</span><div><strong>${escapeHtml(member.name)}</strong><p>${escapeHtml(member.email || "Organizer acara")}</p></div></div><span class="state-badge">${member.status}</span></div>`).join("")}</div>`;
  $("#invite-form")?.addEventListener("submit", inviteMember);
}
async function inviteMember(event) { event.preventDefault(); try { await api(`/api/events/${state.currentEvent.event_id}/invite`, { method: "POST", body: JSON.stringify({ email: $("#invite-email").value }) }); toast("Undangan dikirim"); await renderMembers(); } catch (error) { toast(error.message, true); } }

async function renderCancel() {
  const info = await api(`/api/events/${state.currentEvent.event_id}/cancel-status`); const percent = info.total_members ? info.cancel_count / info.total_members * 100 : 0;
  $("#event-content").innerHTML = `<div class="panel-head"><div><span class="eyebrow ink">PENGEN CANCEL</span><h3>Keputusan privat, hasil kolektif</h3></div></div><div class="cancel-card"><p class="muted">Identitas pemilih tidak pernah ditampilkan. Acara hanya dibatalkan jika seluruh peserta memilih cancel.</p><div class="cancel-meter" style="--progress:${percent}%"><strong>${info.cancel_count}/${info.total_members}</strong></div><button id="cancel-choice" class="btn ${info.my_choice ? "btn-secondary" : "btn-primary"}">${info.my_choice ? "Batalkan pilihan cancel" : "Saya pengen cancel"}</button><p class="muted">Status acara: <strong>${statusLabel(info.status)}</strong></p></div>`;
  $("#cancel-choice").addEventListener("click", async () => { try { const result = await api(`/api/events/${state.currentEvent.event_id}/cancel-request`, { method: "POST", body: JSON.stringify({ is_cancel: !info.my_choice }) }); state.currentEvent.status = result.status; renderEventHeader(); toast("Pilihan anonim diperbarui"); await renderCancel(); } catch (error) { toast(error.message, true); } });
}

async function renderFinalize() {
  if (!state.currentEvent.is_organizer) { $("#event-content").innerHTML = `<div class="empty-state"><h3>Finalisasi oleh organizer</h3><p>Hasil akhir akan tampil setelah organizer menetapkannya.</p></div>`; return; }
  const candidates = await api(`/api/events/${state.currentEvent.event_id}/recommendations`);
  $("#event-content").innerHTML = `<div class="panel-head"><div><span class="eyebrow ink">FINALISASI</span><h3>Tetapkan rencana akhir</h3></div></div><form id="finalize-form" class="form-stack"><label>Kandidat waktu<select id="final-candidate"><option value="">Masukkan waktu manual</option>${candidates.map(item => `<option value="${item.candidate_id}">${formatDate(item.slot)} · ${Math.round(item.score * 100)}%</option>`).join("")}</select></label><label>Waktu manual<input id="final-time" type="datetime-local"></label><label>Lokasi<input id="final-location" required placeholder="Nama tempat atau alamat"></label><label>Aktivitas<input id="final-activity" required placeholder="Agenda utama"></label><button class="btn btn-primary">Finalisasi acara</button></form>`;
  $("#finalize-form").addEventListener("submit", finalizeEvent);
}
async function finalizeEvent(event) { event.preventDefault(); const manual = $("#final-time").value; try { const result = await api(`/api/events/${state.currentEvent.event_id}/finalize`, { method: "POST", body: JSON.stringify({ candidate_id: $("#final-candidate").value || null, final_time: manual ? new Date(manual).toISOString() : null, final_location: $("#final-location").value, final_activity: $("#final-activity").value }) }); state.currentEvent = { ...state.currentEvent, ...result }; renderEventHeader(); toast("Acara berhasil difinalisasi"); state.tab = "overview"; await renderTab(); await loadEvents(); } catch (error) { toast(error.message, true); } }

function wireEvents() {
  $("#auth-form").addEventListener("submit", authenticate);
  $("#auth-switch").addEventListener("click", () => setAuthMode(state.authMode === "login" ? "register" : "login"));
  $("#logout-button").addEventListener("click", () => logout());
  $$("[data-view]").forEach(button => button.addEventListener("click", () => showView(button.dataset.view)));
  $$('[data-view-link]').forEach(button => button.addEventListener("click", () => showView(button.dataset.viewLink)));
  $("#new-event-button").addEventListener("click", openEventDialog); $("#hero-create").addEventListener("click", openEventDialog);
  $$(".dialog-close").forEach(button => button.addEventListener("click", () => $("#event-dialog").close()));
  $("#event-form").addEventListener("submit", createEvent);
  $("#mobile-menu").addEventListener("click", () => $(".sidebar").classList.toggle("open"));
  $("#back-events").addEventListener("click", () => showView("events"));
  $$("#event-tabs button").forEach(button => button.addEventListener("click", async () => { state.tab = button.dataset.tab; await renderTab(); }));
  $$("[data-filter]").forEach(button => button.addEventListener("click", () => { state.filter = button.dataset.filter; $$("[data-filter]").forEach(item => item.classList.toggle("active", item === button)); renderEvents(); }));
}

wireEvents();
if (state.token) startApp();
