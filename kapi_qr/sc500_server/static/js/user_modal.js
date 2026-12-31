import { api, toast, openModal, closeModal, showMediaModal, escapeHtml } from "./api.js";

let editingId = null;
let pendingPhotoB64 = "";
let clearPhotoFlag = false;
let totpTimer = null;
let totpRemaining = 30;
let totpPeriod = 30;
let currentTotpCode = "";

function stopTotpLoop() {
  if (totpTimer) {
    clearInterval(totpTimer);
    totpTimer = null;
  }
}

function switchModalTab(tabName) {
  document.querySelectorAll("#userModalTabs .subtab").forEach((b) => {
    b.classList.toggle("active", b.dataset.umtab === tabName);
  });
  ["profile", "totp", "history"].forEach((t) => {
    document.getElementById(`um-panel-${t}`)?.classList.toggle("active", t === tabName);
  });
  document.getElementById("btnSubmitUser").style.display = tabName === "profile" ? "inline-flex" : "none";
  if (tabName === "totp" && editingId) {
    startTotpLoop(editingId);
  } else {
    stopTotpLoop();
  }
}

async function fetchAndRenderTotp(enrollid) {
  const res = await api(`/api/users/totp_qr?enrollid=${enrollid}`);
  if (!res.ok) return;
  currentTotpCode = res.qr;
  totpRemaining = res.remaining_sec;
  totpPeriod = res.period || 30;
  document.getElementById("totpQrImg").src = `/api/qr/svg?text=${encodeURIComponent(res.qr)}&_=${Date.now()}`;
  document.getElementById("totpQrCode").textContent = res.qr;
  updateTotpBar();
}

function updateTotpBar() {
  const pct = Math.max(0, Math.min(100, (totpRemaining / totpPeriod) * 100));
  document.getElementById("totpBarFill").style.width = `${pct}%`;
  document.getElementById("totpCountdown").textContent = `${totpRemaining} sn sonra otomatik yenilenecek`;
}

function startTotpLoop(enrollid) {
  stopTotpLoop();
  fetchAndRenderTotp(enrollid);
  totpTimer = setInterval(() => {
    totpRemaining -= 1;
    if (totpRemaining <= 0) {
      fetchAndRenderTotp(enrollid);
    } else {
      updateTotpBar();
    }
  }, 1000);
}

function setBannerPhoto(imgUrl, initials, hasPhoto) {
  const img = document.getElementById("mPhotoPreview");
  const ph = document.getElementById("mPhotoPlaceholder");
  const clr = document.getElementById("btnClearPhoto");
  if (hasPhoto && imgUrl) {
    img.src = imgUrl;
    img.style.display = "inline-block";
    ph.style.display = "none";
    clr.style.display = "inline-flex";
  } else {
    img.style.display = "none";
    ph.textContent = initials || "+";
    ph.style.display = "inline-flex";
    clr.style.display = "none";
  }
}

export function initUserModal(refreshFn) {
  document.querySelectorAll("#userModalTabs .subtab").forEach((btn) => {
    btn.addEventListener("click", () => switchModalTab(btn.dataset.umtab));
  });

  document.querySelectorAll('[data-close="userModal"]').forEach((btn) => {
    btn.addEventListener("click", () => {
      stopTotpLoop();
      closeModal("userModal");
    });
  });

  document.getElementById("userModal").addEventListener("click", (ev) => {
    if (ev.target.id === "userModal") {
      stopTotpLoop();
      closeModal("userModal");
    }
  });

  document.getElementById("btnTogglePin").addEventListener("click", () => {
    const inp = document.getElementById("mPin");
    inp.type = inp.type === "password" ? "text" : "password";
  });

  document.getElementById("mPhoto").addEventListener("change", (ev) => {
    const file = ev.target.files?.[0];
    if (!file) return;
    const fr = new FileReader();
    fr.onload = () => {
      const dataUrl = String(fr.result);
      pendingPhotoB64 = dataUrl.split(",")[1] || "";
      clearPhotoFlag = false;
      setBannerPhoto(dataUrl, "", true);
    };
    fr.readAsDataURL(file);
  });

  document.getElementById("btnClearPhoto").addEventListener("click", () => {
    pendingPhotoB64 = "";
    clearPhotoFlag = true;
    document.getElementById("mPhoto").value = "";
    setBannerPhoto("", (document.getElementById("mName").value || "+").slice(0, 2).toUpperCase(), false);
  });

  document.getElementById("btnCopyTotp").addEventListener("click", () => {
    navigator.clipboard?.writeText(currentTotpCode);
    toast("30 sn dinamik QR kodu kopyalandı", "ok");
  });

  document.getElementById("btnForceTotp").addEventListener("click", () => {
    if (editingId) fetchAndRenderTotp(editingId);
  });

  document.getElementById("umHistoryTable").addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-hphoto]");
    if (!btn) return;
    showMediaModal("Geçiş Fotoğrafı", btn.dataset.hphoto, btn.dataset.hcap);
  });

  document.getElementById("btnSubmitUser").addEventListener("click", async () => {
    const enrollid = parseInt(document.getElementById("mId").value, 10);
    if (!enrollid) return toast("Geçerli bir sayısal ID girin", "err");
    const cardVal = document.getElementById("mCard").value.trim();
    const pinVal = document.getElementById("mPin").value.trim();
    const payload = {
      enrollid,
      name: document.getElementById("mName").value.trim(),
      role_label: document.getElementById("mRole").value,
      apartment: document.getElementById("mApartment").value.trim(),
      phone: document.getElementById("mPhone").value.trim(),
      plate_no: document.getElementById("mPlate").value.trim(),
      admin: parseInt(document.getElementById("mAdmin").value, 10) || 0,
      weekzone: parseInt(document.getElementById("mWeekzone").value, 10) || 1,
      valid_from: document.getElementById("mFrom").value.trim(),
      valid_to: document.getElementById("mTo").value.trim(),
      enabled: document.getElementById("mEnabled").checked,
      qr_enabled: document.getElementById("mQrEnabled").checked,
      notes: document.getElementById("mNotes").value.trim(),
      photo_b64: pendingPhotoB64,
      clear_photo: clearPhotoFlag,
    };
    if (cardVal && !cardVal.startsWith("****")) payload.card_no = cardVal;
    if (pinVal) payload.pin = pinVal;
    const res = await api("/api/users", "POST", payload);
    if (res.ok) {
      stopTotpLoop();
      closeModal("userModal");
      toast(`Kullanıcı #${enrollid} kaydedildi ve SC500D'ye senkronlandı`, "ok");
      refreshFn();
    } else {
      toast("Kayıt hatası: " + res.error, "err");
    }
  });
}

export function openNewUserModal() {
  editingId = null;
  pendingPhotoB64 = "";
  clearPhotoFlag = false;
  document.getElementById("userModalTitle").textContent = "Yeni Kişi / Kart / Yüz Kaydı";
  document.getElementById("mBannerName").textContent = "Yeni Kullanıcı";
  document.getElementById("mBannerStatus").className = "badge ok";
  document.getElementById("mBannerStatus").textContent = "Yeni Kayıt";
  document.getElementById("mBannerMeta").textContent = "Kaydedildikten sonra bağlı SC500D cihazlarına otomatik gönderilir";
  document.getElementById("mId").value = "";
  document.getElementById("mId").disabled = false;
  document.getElementById("mName").value = "";
  document.getElementById("mRole").value = "Ev Sahibi";
  document.getElementById("mApartment").value = "";
  document.getElementById("mPhone").value = "";
  document.getElementById("mPlate").value = "";
  document.getElementById("mCard").value = "";
  document.getElementById("mPin").value = "";
  document.getElementById("mPin").type = "password";
  document.getElementById("mAdmin").value = "0";
  document.getElementById("mWeekzone").value = "1";
  document.getElementById("mFrom").value = "2020-01-01 00:00:00";
  document.getElementById("mTo").value = "2099-12-31 23:59:59";
  document.getElementById("mEnabled").checked = true;
  document.getElementById("mQrEnabled").checked = true;
  document.getElementById("mNotes").value = "";
  document.getElementById("mPhoto").value = "";
  document.getElementById("umTabTotp").style.display = "none";
  document.getElementById("umTabHistory").style.display = "none";
  setBannerPhoto("", "+", false);
  switchModalTab("profile");
  openModal("userModal");
}

export async function openEditUserModal(enrollid, initialTab = "profile") {
  const res = await api(`/api/users/detail?enrollid=${enrollid}`);
  if (!res.ok) return toast("Kullanıcı bilgisi alınamadı: " + res.error, "err");

  const u = res.user;
  const st = res.stats || { count: 0, last_at: "" };
  editingId = u.enrollid;
  pendingPhotoB64 = "";
  clearPhotoFlag = false;

  document.getElementById("userModalTitle").textContent = `Kullanıcı Profili — #${u.enrollid}`;
  document.getElementById("mBannerName").textContent = u.name || `Üye #${u.enrollid}`;
  const statusEl = document.getElementById("mBannerStatus");
  statusEl.className = "badge " + (u.enabled ? "ok" : "deny");
  statusEl.textContent = u.enabled ? "Aktif" : "Pasif";

  const metaParts = [
    u.role_label || "Sakin",
    u.apartment ? u.apartment : null,
    u.plate_no ? `Plaka: ${u.plate_no}` : null,
    `Toplam Geçiş: ${st.count || 0}`,
    st.last_at ? `Son: ${st.last_at}` : "Henüz geçiş yok",
  ].filter(Boolean);
  document.getElementById("mBannerMeta").textContent = metaParts.join(" · ");

  const initials = (u.name || String(u.enrollid)).slice(0, 2).toUpperCase();
  setBannerPhoto(u.has_photo ? `/api/users/photo?enrollid=${u.enrollid}&_=${Date.now()}` : "", initials, u.has_photo);

  document.getElementById("mId").value = u.enrollid;
  document.getElementById("mId").disabled = true;
  document.getElementById("mName").value = u.name || "";
  document.getElementById("mRole").value = u.role_label || "Sakin";
  document.getElementById("mApartment").value = u.apartment || "";
  document.getElementById("mPhone").value = u.phone || "";
  document.getElementById("mPlate").value = u.plate_no || "";
  const cardEl = document.getElementById("mCard");
  cardEl.value = "";
  cardEl.placeholder = u.has_card ? `Kayıtlı (${u.card_no}) — değiştirmek için yazın` : "Kart numarası";
  const pinEl = document.getElementById("mPin");
  pinEl.value = "";
  pinEl.placeholder = u.has_pin ? "Kayıtlı — değiştirmek için yazın" : "PIN şifresi";
  pinEl.type = "password";
  document.getElementById("mAdmin").value = String(u.admin || 0);
  document.getElementById("mWeekzone").value = String(u.weekzone || 1);
  document.getElementById("mFrom").value = u.valid_from || "2020-01-01 00:00:00";
  document.getElementById("mTo").value = u.valid_to || "2099-12-31 23:59:59";
  document.getElementById("mEnabled").checked = !!u.enabled;
  document.getElementById("mQrEnabled").checked = u.qr_enabled !== 0;
  document.getElementById("mNotes").value = u.notes || "";
  document.getElementById("mPhoto").value = "";

  document.getElementById("umTabTotp").style.display = "inline-block";
  document.getElementById("umTabHistory").style.display = "inline-block";
  document.getElementById("totpUserTitle").textContent = `${u.name || "Üye #" + u.enrollid} — 30 sn Dinamik QR`;

  document.getElementById("umHistoryTable").innerHTML =
    (res.events || [])
      .map((e) => {
        const cls = e.access === 1 ? "ok" : e.access === 0 ? "deny" : "info";
        const photo = e.photo_path
          ? `<button class="btn btn-ghost btn-sm" data-hphoto="/photos/${encodeURIComponent(e.photo_path)}" data-hcap="${escapeHtml(e.event_time)}">Gör</button>`
          : "—";
        return `<tr>
          <td class="mono">${escapeHtml(e.event_time)}</td>
          <td>${escapeHtml(e.sn)}</td>
          <td><span class="badge ${cls}">${escapeHtml(e.kind)}</span></td>
          <td>${escapeHtml(e.detail)}</td>
          <td>${photo}</td>
        </tr>`;
      })
      .join("") || '<tr><td colspan="5" style="text-align:center;color:var(--muted);padding:20px;">Bu kullanıcıya ait kayıtlı geçiş yok.</td></tr>';

  switchModalTab(initialTab);
  openModal("userModal");
}
