const state = { token: localStorage.getItem("meetplan_token"), user: null, events: [], currentEvent: null, tab: "overview", filter: "all", authMode: "login" };
const placeState = { area: "", shown: [], seen: new Set(), candidates: new Map() };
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
    const detail = Array.isArray(data.detail) ? data.detail.map(item => `${item.loc?.slice(1).join(" / ") || "Input"}: ${item.msg}`).join("; ") : data.detail;
    throw new Error(typeof detail === "string" ? detail : "Permintaan gagal. Periksa input lalu coba lagi.");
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
    startNotifications();
    const today = new Date();
    $(".calendar-card span").textContent = today.toLocaleDateString("id-ID", { month: "short" });
    $(".calendar-card strong").textContent = today.getDate();
    $(".calendar-card small").textContent = today.toLocaleDateString("id-ID", { weekday: "long" });
    showView("dashboard");
  } catch { logout(false); }
}

async function logout(remote = true) {
  stopChat();
  stopNotifications();
  if (remote && state.token) await api("/api/auth/logout", { method: "POST" }).catch(() => {});
  state.token = null; state.user = null; localStorage.removeItem("meetplan_token");
  $("#app-shell").classList.add("hidden"); $("#auth-screen").classList.remove("hidden");
}

function showView(view) {
  stopChat();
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
// Durasi acara disimpan dalam menit, ditampilkan sebagai jam dan menit.
function formatDuration(minutes) {
  const hours = Math.floor(minutes / 60), rest = minutes % 60;
  if (!hours) return `${rest} menit`;
  return rest ? `${hours} jam ${rest} menit` : `${hours} jam`;
}
function readDuration(hoursId, minutesId) {
  const hours = Number($(hoursId).value || 0), minutes = Number($(minutesId).value || 0);
  if (!Number.isInteger(hours) || !Number.isInteger(minutes) || hours < 0 || minutes < 0 || minutes > 59) throw new Error("Isi jam dan menit dengan bilangan bulat, menit 0 sampai 59.");
  const total = hours * 60 + minutes;
  if (total < 15 || total > 1440) throw new Error("Durasi minimal 15 menit dan maksimal 24 jam.");
  return total;
}

async function createEvent(event) {
  event.preventDefault();
  try {
    const duration = readDuration("#event-hours", "#event-minutes");
    const created = await api("/api/events", { method: "POST", body: JSON.stringify({ name: $("#event-name").value, description: $("#event-description").value, duration_minutes: duration }) });
    $("#event-dialog").close(); event.target.reset(); await loadEvents(); await openEvent(created.event_id); toast("Acara berhasil dibuat");
  } catch (error) { toast(error.message, true); }
}

async function openEvent(eventId) {
  try {
    if (state.currentEvent?.event_id !== eventId) { placeState.area = ""; placeState.shown = []; placeState.seen.clear(); placeState.candidates.clear(); }
    state.currentEvent = await api(`/api/events/${eventId}`);
    state.tab = "overview";
    renderEventHeader(); showView("event"); await renderTab();
  } catch (error) { toast(error.message, true); }
}

function renderEventHeader() {
  const event = state.currentEvent;
  $("#event-header").innerHTML = `<div><span class="status ${event.status}">${statusLabel(event.status)}</span><h1>${escapeHtml(event.name)}</h1><p>${escapeHtml(event.description || "Tambahkan deskripsi agar semua anggota memahami tujuan acara.")}</p></div><div class="info-card"><small>Durasi</small><strong>${formatDuration(event.duration_minutes)}</strong><small>${event.member_count} peserta</small></div>`;
  $("#page-title").textContent = event.name;
}

async function renderTab() {
  stopChat();
  $$("#event-tabs button").forEach(button => button.classList.toggle("active", button.dataset.tab === state.tab));
  const handlers = { overview: renderOverview, availability: renderAvailability, recommendations: renderRecommendations, places: renderPlaces, polls: renderPolls, members: renderMembers, chat: renderChat, cancel: renderCancel, finalize: renderFinalize, settings: renderSettings };
  if (state.currentEvent.membership_status === "invited" && state.tab !== "overview") {
    $("#event-content").innerHTML = '<div class="empty-state"><h3>Terima undangan terlebih dahulu</h3><p>Buka Ringkasan untuk menerima atau menolak undangan.</p></div>'; return;
  }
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
  const editable = ["draft", "active"].includes(state.currentEvent.status);
  $("#availability-form").classList.toggle("hidden", !editable);
  $("#availability-form label").childNodes[0].textContent = "Mulai";
  const endLabel = document.createElement("label");
  endLabel.innerHTML = 'Selesai<input id="availability-end" type="datetime-local" required>';
  $("#availability-form").insertBefore(endLabel, $("#availability-form").children[1]);
  $("#availability-slot").addEventListener("change", () => {
    if (!$("#availability-end").value) {
      const end = new Date(new Date($("#availability-slot").value).getTime() + state.currentEvent.duration_minutes * 60000);
      $("#availability-end").value = new Date(end.getTime() - end.getTimezoneOffset() * 60000).toISOString().slice(0,16);
    }
  });
  $("#event-content .muted").textContent = "Isi rentang waktu dalam zona waktu perangkatmu. Busy selalu menghalangi rekomendasi; tentatif masih dapat dipilih. Kamu dapat memperbarui atau menghapus jadwalmu.";
  $$(".list-item", $("#event-content")).forEach((node, index) => {
    const item = entries[index];
    $("p", node).textContent = `${formatDate(item.slot)} — ${formatDate(item.end_slot || new Date(new Date(item.slot).getTime() + state.currentEvent.duration_minutes * 60000).toISOString())}`;
    if (editable && item.user_id === state.user.user_id) {
      const button = document.createElement("button"); button.className = "text-button danger"; button.textContent = "Hapus";
      button.addEventListener("click", async () => { try { await api(`/api/events/${state.currentEvent.event_id}/availability/${item.availability_id}`, { method: "DELETE" }); await renderAvailability(); toast("Ketersediaan dihapus"); } catch (error) { toast(error.message, true); } });
      node.append(button);
    }
  });
  if (entries.length) {
    const board = document.createElement("div"); board.className = "schedule-board";
    board.innerHTML = '<h3>Kalender respons</h3><p class="muted">Rentang jadwal seluruh peserta, dikelompokkan per hari.</p>';
    const days = new Map();
    entries.forEach(item => { const day = new Date(item.slot).toLocaleDateString("id-ID", { weekday:"long", day:"numeric", month:"long" }); if (!days.has(day)) days.set(day, []); days.get(day).push(item); });
    for (const [day, items] of days) {
      const section = document.createElement("section"); section.className = "schedule-day";
      section.innerHTML = `<h4>${escapeHtml(day)}</h4>${items.map(item => `<div class="schedule-entry ${item.state}"><strong>${escapeHtml(item.name)}</strong><span>${new Date(item.slot).toLocaleTimeString("id-ID",{hour:"2-digit",minute:"2-digit"})} – ${item.end_slot ? new Date(item.end_slot).toLocaleTimeString("id-ID",{hour:"2-digit",minute:"2-digit"}) : "selesai"}</span><small>${item.state}</small></div>`).join("")}`;
      board.append(section);
    }
    $("#event-content").append(board);
  }
}
async function saveAvailability(event) { event.preventDefault(); try { await api(`/api/events/${state.currentEvent.event_id}/availability`, { method: "POST", body: JSON.stringify({ slot: new Date($("#availability-slot").value).toISOString(), end_slot: new Date($("#availability-end").value).toISOString(), state: $("#availability-state").value }) }); toast("Availability tersimpan"); await renderAvailability(); } catch (error) { toast(error.message, true); } }

async function renderRecommendations() {
  const items = await api(`/api/events/${state.currentEvent.event_id}/recommendations`);
  $("#event-content").innerHTML = `<div class="panel-head"><div><span class="eyebrow ink">SMART SCHEDULER</span><h3>Kandidat waktu terbaik</h3><p class="muted">Skor 1,0 berarti seluruh peserta tersedia.</p></div>${state.currentEvent.is_organizer ? `<div class="panel-actions">${items.length >= 2 ? `<button id="time-poll" class="btn btn-secondary">Buat polling waktu</button>` : ""}<button id="calculate-times" class="btn btn-primary">Hitung ulang</button></div>` : ""}</div><div class="list">${items.length ? items.map((item, index) => `<div class="list-item"><div><strong>#${index + 1} · ${formatDate(item.slot)}</strong><p>${item.available_count} available · ${item.tentative_count} tentative</p></div><span class="score">${Math.round(item.score * 100)}%</span></div>`).join("") : `<div class="empty-state"><h3>Belum ada kandidat</h3><p>Isi availability, lalu hitung rekomendasi.</p></div>`}</div>`;
  $("#time-poll")?.addEventListener("click", async () => { try { await api(`/api/events/${state.currentEvent.event_id}/polls`, { method: "POST", body: JSON.stringify({ title: "Pilih waktu acara", poll_type: "time", options: items.slice(0, 5).map(item => item.slot) }) }); toast("Polling waktu dibuat"); state.tab = "polls"; await renderTab(); } catch (error) { toast(error.message, true); } });
  $("#calculate-times")?.addEventListener("click", async () => { try { await api(`/api/events/${state.currentEvent.event_id}/recommendations`, { method: "POST" }); toast("Rekomendasi diperbarui"); await renderRecommendations(); } catch (error) { toast(error.message, true); } });
  $("#event-content .muted").textContent = `Rekomendasi memeriksa seluruh durasi ${formatDuration(state.currentEvent.duration_minutes)}. Available berbobot 1, tentatif 0,5; busy dan waktu tanpa respons tidak dipilih.`;
  if (!["draft", "active"].includes(state.currentEvent.status)) { $("#calculate-times")?.remove(); $("#time-poll")?.remove(); }
}

async function renderPlaces() {
  const event = state.currentEvent;
  const selected = await api(`/api/events/${event.event_id}/selected-place`);
  const editable = event.is_organizer && ["draft", "active"].includes(event.status);
  const selectedMarkup = selected ? `<div class="selected-place"><span class="eyebrow ink">TEMPAT DIPILIH ORGANIZER</span><h4>${escapeHtml(selected.name)}</h4><p>${escapeHtml(selected.address)}</p><a href="${escapeHtml(selected.map_url)}" target="_blank" rel="noopener noreferrer">Lihat di OpenStreetMap ↗</a>${editable ? `<button id="place-poll" class="btn btn-secondary">Jadikan pilihan polling</button>` : ""}</div>` : "";
  const cards = placeState.shown.map(place => `<article class="place-card"><div><span class="state-badge">${escapeHtml(place.category.replaceAll("_", " "))}</span><h4>${escapeHtml(place.name)}</h4><p>${escapeHtml(place.address)}</p><small>${escapeHtml(place.reason)}${place.distance_km == null ? "" : ` · ${String(place.distance_km).replace(".", ",")} km dari pusat area`}</small></div><div class="place-actions"><a href="${escapeHtml(place.map_url)}" target="_blank" rel="noopener noreferrer">Lihat peta ↗</a><button class="btn btn-primary" data-choose-place="${escapeHtml(place.osm_id)}" ${editable ? "" : "disabled"}>Pilih</button></div></article>`).join("");
  $("#event-content").innerHTML = `<div class="panel-head"><div><span class="eyebrow ink">REKOMENDASI TEMPAT</span><h3>Tempat untuk agenda ini</h3><p class="muted">Model AI lokal mencocokkan agenda dengan jenis tempat. Lokasi berasal dari OpenStreetMap; periksa ketersediaan tempat sebelum memutuskan.</p></div></div>${selectedMarkup}${editable ? `<form id="place-search-form" class="place-search"><label>Kota atau area pencarian<input id="place-area" required minlength="3" maxlength="120" value="${escapeHtml(placeState.area)}" placeholder="Contoh: Sleman, Yogyakarta, Indonesia"></label><button class="btn btn-primary">Cari tempat</button></form>` : ""}<div class="place-results">${cards || `<div class="empty-state"><h4>Belum ada saran tempat</h4><p>${editable ? "Masukkan area, lalu cari tempat untuk agenda acara." : "Organizer belum mencari tempat."}</p></div>`}</div>${editable && placeState.seen.size ? `<button id="place-refresh" class="btn btn-secondary">↻ Saran lain</button>` : ""}<p class="place-attribution">Data tempat © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap contributors</a> (ODbL).</p>`;
  $("#place-search-form")?.addEventListener("submit", async e => { e.preventDefault(); placeState.area = $("#place-area").value.trim(); placeState.seen.clear(); placeState.candidates.clear(); await loadPlaceSuggestions(); });
  $("#place-refresh")?.addEventListener("click", loadPlaceSuggestions);
  $$('[data-choose-place]').forEach(button => button.addEventListener("click", async () => {
    try { await api(`/api/events/${event.event_id}/selected-place`, { method: "POST", body: JSON.stringify({ area: placeState.area, osm_id: button.dataset.choosePlace }) }); toast("Tempat pilihan tersimpan"); await renderPlaces(); }
    catch (error) { toast(error.message, true); }
  }));
  $("#place-poll")?.addEventListener("click", async () => {
    const options = [selected.name];
    const categories = new Set();
    const alternatives = [...placeState.candidates.values()].filter(place => place.osm_id !== selected.osm_id);
    for (const place of alternatives) {
      if (options.length >= 4) break;
      if (categories.has(place.category) || options.includes(place.name)) continue;
      options.push(place.name);
      categories.add(place.category);
    }
    if (options.length < 2) {
      for (const place of alternatives) {
        if (options.length >= 4) break;
        if (!options.includes(place.name)) options.push(place.name);
      }
    }
    if (options.length < 2) { toast("Cari sedikitnya satu alternatif tempat sebelum membuat polling.", true); return; }
    try { await api(`/api/events/${event.event_id}/polls`, { method: "POST", body: JSON.stringify({ title: "Pilih lokasi pertemuan", poll_type: "location", options }) }); toast("Polling lokasi dibuat"); state.tab = "polls"; await renderTab(); }
    catch (error) { toast(error.message, true); }
  });
}

async function loadPlaceSuggestions() {
  const button = $("#place-refresh") || $("#place-search-form button");
  if (button) button.disabled = true;
  try {
    const result = await api(`/api/events/${state.currentEvent.event_id}/place-suggestions`, { method: "POST", body: JSON.stringify({ area: placeState.area, seen_ids: [...placeState.seen] }) });
    if (!result.suggestions.length) { toast("Belum ada saran baru di area ini. Coba area lain."); return; }
    placeState.shown = result.suggestions;
    for (const place of result.suggestions) { placeState.seen.add(place.osm_id); placeState.candidates.set(place.osm_id, place); }
    await renderPlaces();
  } catch (error) { toast(error.message, true); }
  finally { if (button?.isConnected) button.disabled = false; }
}

async function renderPolls() {
  const polls = await api(`/api/events/${state.currentEvent.event_id}/polls`);
  const form = state.currentEvent.is_organizer ? `<details class="info-card"><summary><strong>＋ Buat polling baru</strong></summary><form id="poll-form" class="form-stack"><label>Judul<input id="poll-title" required placeholder="Pilih tempat makan"></label><label>Jenis<select id="poll-type"><option value="location">Lokasi</option><option value="activity">Aktivitas</option><option value="time">Waktu</option></select></label><label id="poll-text-field">Pilihan (pisahkan dengan koma)<input id="poll-options" required placeholder="Kafe A, Kafe B, Kafe C"></label><div id="poll-time-field" class="form-stack hidden"><label>Pilihan waktu 1<input class="poll-time" type="datetime-local"></label><label>Pilihan waktu 2<input class="poll-time" type="datetime-local"></label><button type="button" id="add-poll-time" class="btn btn-secondary">＋ Tambah pilihan waktu</button></div><button class="btn btn-primary">Buat polling</button></form></details>` : "";
  $("#event-content").innerHTML = `<div class="panel-head"><div><span class="eyebrow ink">POLLING</span><h3>Ambil keputusan bersama</h3></div></div>${form}<div class="list" style="margin-top:1rem">${polls.length ? polls.map(pollMarkup).join("") : `<div class="empty-state">Belum ada polling.</div>`}</div>`;
  $("#poll-form")?.addEventListener("submit", createPoll);
  $("#poll-type")?.addEventListener("change", syncPollType);
  $("#add-poll-time")?.addEventListener("click", addPollTime);
  $$('[data-vote]').forEach(button => button.addEventListener("click", () => castVote(button.dataset.poll, button.dataset.vote)));
  if (!["draft", "active"].includes(state.currentEvent.status)) {
    $("#poll-form")?.closest("details").remove();
    $$('[data-vote]').forEach(button => button.disabled = true);
  }
}
function syncPollType() {
  const isTime = $("#poll-type").value === "time";
  $("#poll-text-field").classList.toggle("hidden", isTime);
  $("#poll-time-field").classList.toggle("hidden", !isTime);
  $("#poll-options").required = !isTime;
  if (isTime && !$("#poll-title").value.trim()) $("#poll-title").value = "Pilih waktu acara";
}
function addPollTime() {
  const inputs = $$(".poll-time"); if (inputs.length >= 10) { toast("Maksimal 10 pilihan waktu", true); return; }
  inputs[inputs.length - 1].closest("label").insertAdjacentHTML("afterend", `<label>Pilihan waktu ${inputs.length + 1}<input class="poll-time" type="datetime-local"></label>`);
}
function toLocalInput(iso) {
  const date = new Date(iso), pad = number => String(number).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}
function pollMarkup(poll) { const total = poll.options.reduce((sum, option) => sum + option.votes, 0); return `<article class="poll"><span class="state-badge">${({ location: "lokasi", activity: "aktivitas", time: "waktu" })[poll.poll_type] || poll.poll_type}</span><h3>${escapeHtml(poll.title)}</h3><div class="poll-options">${poll.options.map(option => `<div class="poll-option"><button class="${option.selected ? "selected" : ""}" data-poll="${poll.poll_id}" data-vote="${option.option_id}"><strong>${poll.poll_type === "time" ? formatDate(option.label) : escapeHtml(option.label)}</strong><div class="progress"><span style="width:${total ? option.votes / total * 100 : 0}%"></span></div></button><span>${option.votes}</span></div>`).join("")}</div></article>`; }
async function createPoll(event) { event.preventDefault(); try { const isTime = $("#poll-type").value === "time"; const options = isTime ? [...new Set($$(".poll-time").map(input => input.value).filter(Boolean).map(value => new Date(value).toISOString()))] : [...new Set($("#poll-options").value.split(",").map(value => value.trim()).filter(Boolean))]; if (options.length < 2 || options.length > 10) throw new Error(isTime ? "Isi 2–10 pilihan waktu yang berbeda." : "Isi 2–10 pilihan unik, dipisahkan dengan koma. Contoh: Kampus, Kafe"); await api(`/api/events/${state.currentEvent.event_id}/polls`, { method: "POST", body: JSON.stringify({ title: $("#poll-title").value, poll_type: $("#poll-type").value, options }) }); toast("Polling dibuat"); await renderPolls(); } catch (error) { toast(error.message, true); } }
async function castVote(pollId, optionId) { try { await api(`/api/polls/${pollId}/vote`, { method: "POST", body: JSON.stringify({ option_id: optionId }) }); toast("Suara tersimpan"); await renderPolls(); } catch (error) { toast(error.message, true); } }

async function renderMembers() {
  const members = await api(`/api/events/${state.currentEvent.event_id}/members`);
  $("#event-content").innerHTML = `<div class="panel-head"><div><span class="eyebrow ink">ANGGOTA</span><h3>Siapa yang ikut?</h3></div></div>${state.currentEvent.is_organizer ? `<form id="invite-form" class="inline-form" style="grid-template-columns:1fr auto"><label>Email anggota<input id="invite-email" type="email" required placeholder="teman@email.com"></label><button class="btn btn-primary">Kirim undangan</button></form>` : ""}<div class="list" style="margin-top:1rem">${members.map(member => `<div class="list-item"><div style="display:flex;align-items:center;gap:.7rem"><span class="avatar">${initials(member.name)}</span><div><strong>${escapeHtml(member.name)}</strong><p>${escapeHtml(member.email || "Organizer acara")}</p></div></div><span class="state-badge">${member.status}</span></div>`).join("")}</div>`;
  $("#invite-form")?.addEventListener("submit", inviteMember);
  if (!["draft", "active"].includes(state.currentEvent.status)) $("#invite-form")?.remove();
}
async function inviteMember(event) { event.preventDefault(); try { await api(`/api/events/${state.currentEvent.event_id}/invite`, { method: "POST", body: JSON.stringify({ email: $("#invite-email").value }) }); toast("Undangan dikirim"); await renderMembers(); } catch (error) { toast(error.message, true); } }

const chat = { last: 0, timer: null };
function stopChat() { clearInterval(chat.timer); chat.timer = null; }
function chatTime(value) { return new Intl.DateTimeFormat("id-ID", { hour: "2-digit", minute: "2-digit" }).format(new Date(value)); }

function appendMessages(items, initial = false, force = false) {
  const log = $("#chat-log"); if (!log) return;
  if (initial && !items.length) log.innerHTML = '<p class="chat-empty muted">Belum ada pesan. Mulai obrolan!</p>';
  if (!items.length) return;
  $(".chat-empty", log)?.remove();
  const stick = initial || force || log.scrollHeight - log.scrollTop - log.clientHeight < 80;
  items.forEach(item => {
    if (item.message_id <= chat.last) return;
    chat.last = item.message_id;
    log.insertAdjacentHTML("beforeend", `<div class="chat-msg ${item.mine ? "mine" : ""}"><small>${item.mine ? "Kamu" : escapeHtml(item.name)} · ${chatTime(item.created_at)}</small><p>${escapeHtml(item.body)}</p></div>`);
  });
  if (stick) log.scrollTop = log.scrollHeight;
}

async function pollChat(initial = false) {
  if (state.tab !== "chat" || !state.currentEvent || (document.hidden && !initial)) return;
  const eventId = state.currentEvent.event_id;
  try {
    const items = await api(`/api/events/${eventId}/messages?after=${chat.last}`);
    if (state.tab === "chat" && state.currentEvent?.event_id === eventId) appendMessages(items, initial);
  } catch (error) { if (initial) throw error; }
}

async function sendChat(event) {
  event.preventDefault();
  const input = $("#chat-input"), body = input.value.trim(); if (!body) return;
  input.value = "";
  try {
    const message = await api(`/api/events/${state.currentEvent.event_id}/messages`, { method: "POST", body: JSON.stringify({ body }) });
    appendMessages([message], false, true);
  } catch (error) { input.value = body; toast(error.message, true); }
}

async function renderChat() {
  const closed = state.currentEvent.status === "cancelled";
  chat.last = 0;
  $("#event-content").innerHTML = `<div class="panel-head"><div><span class="eyebrow ink">CHAT GRUP</span><h3>Diskusi acara</h3><p class="muted">Hanya organizer dan anggota yang sudah bergabung yang bisa membaca dan menulis di sini.</p></div></div><div id="chat-log" class="chat-log" aria-live="polite"></div><form id="chat-form" class="chat-form"><input id="chat-input" maxlength="1000" autocomplete="off" placeholder="${closed ? "Acara dibatalkan, chat ditutup" : "Tulis pesan…"}" ${closed ? "disabled" : ""}><button class="btn btn-primary" ${closed ? "disabled" : ""}>Kirim</button></form>`;
  await pollChat(true);
  $("#chat-form").addEventListener("submit", sendChat);
  chat.timer = setInterval(() => pollChat(false), 3000);
}

function launchConfetti() {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const canvas = $("#confetti"), ctx = canvas.getContext("2d"), dpr = window.devicePixelRatio || 1;
  canvas.width = innerWidth * dpr; canvas.height = innerHeight * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const colors = ["#09cdcd", "#81459e", "#a0e5d9", "#002d72"];
  const pieces = Array.from({ length: 180 }, (_, i) => ({
    x: innerWidth * (i % 2 ? .2 : .8), y: innerHeight * .6, vx: (i % 2 ? 1 : -1) * (3 + Math.random() * 9), vy: -(8 + Math.random() * 12),
    w: 6 + Math.random() * 6, h: 4 + Math.random() * 6, r: Math.random() * 6.28, vr: (Math.random() - .5) * .4, c: colors[i % colors.length]
  }));
  const start = performance.now();
  (function frame(now) {
    const elapsed = now - start; ctx.clearRect(0, 0, innerWidth, innerHeight);
    pieces.forEach(p => { p.vy += .32; p.vx *= .985; p.x += p.vx; p.y += p.vy; p.r += p.vr; ctx.save(); ctx.globalAlpha = Math.max(0, 1 - elapsed / 4500); ctx.translate(p.x, p.y); ctx.rotate(p.r); ctx.fillStyle = p.c; ctx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h); ctx.restore(); });
    if (elapsed < 4500 && !$("#hooray").classList.contains("hidden")) requestAnimationFrame(frame); else ctx.clearRect(0, 0, innerWidth, innerHeight);
  })(start);
}

function showHooray() { $("#hooray").classList.remove("hidden"); launchConfetti(); $("#hooray-ok").focus(); }

async function submitCancel(isCancel) {
  try {
    const result = await api(`/api/events/${state.currentEvent.event_id}/cancel-request`, { method: "POST", body: JSON.stringify({ is_cancel: isCancel }) });
    state.currentEvent.status = result.status; renderEventHeader();
    if (result.status === "cancelled" && isCancel) showHooray(); else toast("Pilihan anonim diperbarui");
    await renderCancel();
  } catch (error) { toast(error.message, true); }
}

async function renderCancel() {
  const info = await api(`/api/events/${state.currentEvent.event_id}/cancel-status`);
  $("#event-content").innerHTML = `<div class="panel-head"><div><span class="eyebrow ink">PENGEN CANCEL</span><h3>Keputusan privat</h3></div></div><div class="cancel-card"><div class="cancel-lock" aria-hidden="true">🔒</div><p class="muted">Jumlah peserta yang ingin cancel dirahasiakan dan identitas pemilih tidak pernah ditampilkan. Acara baru diketahui batal jika seluruh peserta memilih cancel.</p><p><strong>Pilihanmu: ${info.my_choice ? "Pengen cancel" : "Belum memilih cancel"}</strong></p><button id="cancel-choice" class="btn ${info.my_choice ? "btn-secondary" : "btn-danger"}">${info.my_choice ? "Tarik pilihan cancel" : "Saya pengen cancel"}</button>${info.status === "cancelled" ? '<p class="hooray-note">🎉 <strong>Hooray! Semua anggota memilih cancel!</strong> Acara resmi dibatalkan.</p>' : ""}<p class="muted">Status acara: <strong>${statusLabel(info.status)}</strong></p></div>`;
  $("#cancel-choice").addEventListener("click", () => { if (info.my_choice) submitCancel(false); else $("#cancel-dialog").showModal(); });
  if (info.status === "cancelled") $("#cancel-choice").disabled = true;
}

async function renderFinalize() {
  if (!["draft", "active"].includes(state.currentEvent.status)) { $("#event-content").innerHTML = '<div class="empty-state">Keputusan acara sudah ditetapkan. Lihat Ringkasan untuk hasilnya.</div>'; return; }
  if (!state.currentEvent.is_organizer) { $("#event-content").innerHTML = `<div class="empty-state"><h3>Finalisasi oleh organizer</h3><p>Hasil akhir akan tampil setelah organizer menetapkannya.</p></div>`; return; }
  const candidates = await api(`/api/events/${state.currentEvent.event_id}/recommendations`);
  const selectedPlace = await api(`/api/events/${state.currentEvent.event_id}/selected-place`);
  const polls = await api(`/api/events/${state.currentEvent.event_id}/polls`);
  const timePoll = polls.find(poll => poll.poll_type === "time" && poll.options.some(option => option.votes > 0));
  const leader = timePoll ? timePoll.options.reduce((best, option) => option.votes > best.votes ? option : best) : null;
  $("#event-content").innerHTML = `<div class="panel-head"><div><span class="eyebrow ink">FINALISASI</span><h3>Tetapkan rencana akhir</h3></div></div>${leader ? `<p class="muted">Hasil polling waktu: <strong>${formatDate(leader.label)}</strong> (${leader.votes} suara) sudah diisi pada Waktu manual. Pilih kandidat di bawah jika ingin menggantinya.</p>` : ""}<form id="finalize-form" class="form-stack"><label>Kandidat waktu<select id="final-candidate"><option value="">Masukkan waktu manual</option>${candidates.map(item => `<option value="${item.candidate_id}">${formatDate(item.slot)} · ${Math.round(item.score * 100)}%</option>`).join("")}</select></label><label>Waktu manual<input id="final-time" type="datetime-local" value="${leader ? toLocalInput(leader.label) : ""}"></label><label>Lokasi<input id="final-location" required value="${escapeHtml(selectedPlace?.name || "")}" placeholder="Nama tempat atau alamat"></label><label>Aktivitas<input id="final-activity" required placeholder="Agenda utama"></label><button class="btn btn-primary">Finalisasi acara</button></form>`;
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

async function renderSettings() {
  const item = state.currentEvent;
  if (!item.is_organizer) {
    $("#event-content").innerHTML = '<h3>Keanggotaan</h3><p>Keluar akan menghapus ketersediaan dan suara milikmu.</p><button id="leave-event" class="btn btn-secondary">Keluar dari acara</button>';
    $("#leave-event").disabled = !["draft", "active"].includes(item.status);
    $("#leave-event").onclick = async () => { if (confirm("Keluar dari acara ini?")) await answerInvitation("declined"); }; return;
  }
  $("#event-content").innerHTML = `<h3>Pengaturan acara</h3><form id="settings-form" class="form-stack"><label>Nama acara<input id="settings-name" required minlength="2" maxlength="150" value="${escapeHtml(item.name)}"></label><label>Deskripsi<textarea id="settings-description" maxlength="2000">${escapeHtml(item.description)}</textarea></label><div class="duration-field"><span class="duration-label">Durasi</span><div class="duration-row"><label>Jam<input id="settings-hours" type="number" min="0" max="24" step="1" required value="${Math.floor(item.duration_minutes / 60)}"></label><label>Menit<input id="settings-minutes" type="number" min="0" max="59" step="1" required value="${item.duration_minutes % 60}"></label></div><small class="muted">Minimal 15 menit, maksimal 24 jam.</small></div><button class="btn btn-primary">Simpan perubahan</button></form><hr><p>Menghapus acara juga menghapus respons dan suara seluruh peserta.</p><button id="delete-event" class="btn btn-secondary danger">Hapus acara</button>`;
  if (!["draft", "active"].includes(item.status)) $$("input, textarea, button", $("#settings-form")).forEach(node => node.disabled = true);
  $("#settings-form").onsubmit = async event => { event.preventDefault(); try { const duration = readDuration("#settings-hours", "#settings-minutes"); state.currentEvent = await api(`/api/events/${item.event_id}`, { method: "PATCH", body: JSON.stringify({ name: $("#settings-name").value, description: $("#settings-description").value, duration_minutes: duration }) }); renderEventHeader(); await loadEvents(); toast("Perubahan tersimpan. Hitung ulang rekomendasi waktu."); } catch(error) { toast(error.message, true); } };
  $("#delete-event").onclick = async () => { if (!confirm(`Hapus acara “${item.name}” beserta seluruh respons?`)) return; try { await api(`/api/events/${item.event_id}`, {method:"DELETE"}); await loadEvents(); showView("events"); toast("Acara dihapus"); } catch(error) { toast(error.message,true); } };
}

const notif = { timer: null, unread: null };
function stopNotifications() {
  clearInterval(notif.timer); notif.timer = null; notif.unread = null;
  $("#notif-panel")?.classList.add("hidden"); $("#notif-badge")?.classList.add("hidden");
}
function startNotifications() {
  stopNotifications(); loadNotifications();
  notif.timer = setInterval(() => { if (!document.hidden) loadNotifications(); }, 15000);
}
function renderNotifications(data) {
  const badge = $("#notif-badge");
  badge.textContent = data.unread > 9 ? "9+" : data.unread;
  badge.classList.toggle("hidden", !data.unread);
  $("#notif-button").setAttribute("aria-label", data.unread ? `Notifikasi, ${data.unread} belum dibaca` : "Notifikasi");
  const icons = { invite: "✉️", cancelled: "🚫", chat: "💬" };
  $("#notif-list").innerHTML = data.items.length
    ? data.items.map(item => `<button type="button" class="notif-item ${item.read ? "" : "unread"}" data-notif="${item.notification_id}" data-event="${item.event_id}" data-kind="${item.kind}"><span aria-hidden="true">${icons[item.kind] || "🔔"}</span><span><strong>${escapeHtml(item.text)}</strong><small>${formatDate(item.created_at)}</small></span></button>`).join("")
    : '<p class="muted notif-empty">Belum ada notifikasi.</p>';
}
async function loadNotifications() {
  if (!state.token) return;
  try {
    const data = await api("/api/notifications");
    if (notif.unread !== null && data.unread > notif.unread && data.items[0]) toast(data.items[0].text);
    notif.unread = data.unread;
    renderNotifications(data);
  } catch { /* notifikasi tidak boleh mengganggu aplikasi */ }
}
async function openNotification(item) {
  $("#notif-panel").classList.add("hidden");
  api("/api/notifications/read", { method: "POST", body: JSON.stringify({ ids: [Number(item.dataset.notif)] }) }).catch(() => {});
  await openEvent(item.dataset.event);
  if (item.dataset.kind === "chat" && state.currentEvent) { state.tab = "chat"; await renderTab(); }
  loadNotifications();
}
$("#notif-button").addEventListener("click", event => {
  event.stopPropagation();
  const panel = $("#notif-panel"); panel.classList.toggle("hidden");
  $("#notif-button").setAttribute("aria-expanded", String(!panel.classList.contains("hidden")));
});
$("#notif-read-all").addEventListener("click", async () => {
  try { await api("/api/notifications/read", { method: "POST", body: JSON.stringify({}) }); await loadNotifications(); } catch (error) { toast(error.message, true); }
});
$("#notif-list").addEventListener("click", event => { const item = event.target.closest("[data-notif]"); if (item) openNotification(item); });
document.addEventListener("click", event => { if (!event.target.closest(".notif-wrap")) $("#notif-panel").classList.add("hidden"); });
document.addEventListener("keydown", event => { if (event.key === "Escape") $("#notif-panel").classList.add("hidden"); });

$("#hooray-ok").addEventListener("click", () => $("#hooray").classList.add("hidden"));
$("#cancel-dialog-no").addEventListener("click", () => $("#cancel-dialog").close());
$("#cancel-form").addEventListener("submit", event => { event.preventDefault(); $("#cancel-dialog").close(); submitCancel(true); });

wireEvents();
if (state.token) startApp();
