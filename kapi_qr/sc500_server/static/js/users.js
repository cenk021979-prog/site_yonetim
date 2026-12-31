import { api, getSn, toast, openConfirm, escapeHtml } from "./api.js";
import { initUserModal, openNewUserModal, openEditUserModal } from "./user_modal.js";

let activeFilter = "all";
let lastStateRef = null;

export function initUsersView(refreshFn) {
  initUserModal(refreshFn);

  document.getElementById("btnOpenUserModal").addEventListener("click", openNewUserModal);
  document.getElementById("btnReadDevUsers").addEventListener("click", () => loadDeviceUsers(false, refreshFn));
  document.getElementById("btnImportDevUsers").addEventListener("click", () => loadDeviceUsers(true, refreshFn));

  document.querySelectorAll("#userFilterPills .fpill").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeFilter = btn.dataset.ufilter;
      document.querySelectorAll("#userFilterPills .fpill").forEach((b) => b.classList.toggle("active", b === btn));
      renderUsers(lastStateRef);
    });
  });

  document.getElementById("userTable").addEventListener("click", (ev) => {
    const qrBtn = ev.target.closest("[data-open-qr]");
    if (qrBtn) {
      ev.stopPropagation();
      openEditUserModal(Number(qrBtn.dataset.openQr), "totp");
      return;
    }
    const editBtn = ev.target.closest("[data-edit-user]");
    if (editBtn) {
      ev.stopPropagation();
      openEditUserModal(Number(editBtn.dataset.editUser), "profile");
      return;
    }
    const delBtn = ev.target.closest("[data-del-user]");
    if (delBtn) {
      ev.stopPropagation();
      const eid = Number(delBtn.dataset.delUser);
      openConfirm(`Kullanıcı #${eid} Silinsin mi?`, "Kayıt yerel veritabanından ve bağlı SC500D cihazlarından kaldırılacaktır.", async () => {
        const res = await api(`/api/users?enrollid=${eid}`, "DELETE");
        if (!res.ok) return toast("Hata: " + (res.error || "Silinemedi"), "err");
        toast(`Kullanıcı #${eid} silindi`, "ok");
        refreshFn();
      });
      return;
    }
    const row = ev.target.closest("tr[data-row-uid]");
    if (row) {
      openEditUserModal(Number(row.dataset.rowUid), "profile");
    }
  });

  document.getElementById("devUserTable").addEventListener("click", async (ev) => {
    const toggleBtn = ev.target.closest("[data-dev-toggle]");
    if (toggleBtn) {
      const eid = Number(toggleBtn.dataset.eid);
      const enabled = toggleBtn.dataset.devToggle === "1";
      const res = await api("/api/device/user/enable", "POST", { sn: getSn(), enrollid: eid, enabled });
      toast(res.ok ? `Cihaz kullanıcı #${eid} ${enabled ? "aktif" : "pasif"} yapıldı` : "Hata: " + res.error, res.ok ? "ok" : "err");
      return;
    }
    const delBtn = ev.target.closest("[data-dev-del]");
    if (delBtn) {
      const eid = Number(delBtn.dataset.devDel);
      openConfirm(`Cihazdan #${eid} Silinsin mi?`, "Bu işlem kullanıcıyı doğrudan SC500D hafızasından siler.", async () => {
        const res = await api(`/api/device/user?sn=${encodeURIComponent(getSn())}&enrollid=${eid}&backupnum=13`, "DELETE");
        toast(res.ok ? `Kullanıcı #${eid} cihazdan silindi` : "Hata: " + res.error, res.ok ? "ok" : "err");
        if (res.ok) loadDeviceUsers(false, refreshFn);
      });
    }
  });
}

export function renderUsers(state) {
  if (!state) return;
  lastStateRef = state;
  const addBtn = document.getElementById("btnOpenUserModal");
  if (addBtn) {
    const ro = Boolean(state.remote_managed);
    addBtn.disabled = ro;
    addBtn.title = ro ? "Kullanıcılar uzak sunucudan yönetilir (salt-okunur mod)." : "";
  }
  const q = (document.getElementById("userSearch").value || "").toLowerCase();

  const rows = state.users.filter((u) => {
    if (activeFilter === "has_card" && !u.has_card) return false;
    if (activeFilter === "no_card" && u.has_card) return false;
    if (activeFilter === "has_photo" && !u.has_photo) return false;
    if (activeFilter === "disabled" && u.enabled) return false;
    if (!q) return true;
    const hay = `${u.enrollid} ${u.name || ""} ${u.card_no || ""} ${u.apartment || ""} ${u.plate_no || ""} ${u.phone || ""} ${u.role_label || ""}`.toLowerCase();
    return hay.includes(q);
  });

  document.getElementById("userTable").innerHTML =
    rows
      .map((u) => {
        const initials = (u.name || String(u.enrollid)).slice(0, 2).toUpperCase();
        const av = u.has_photo
          ? `<img class="avatar" src="/api/users/photo?enrollid=${u.enrollid}" alt="">`
          : `<div class="avatar">${escapeHtml(initials)}</div>`;
        const statusDot = u.enabled
          ? '<span class="badge ok" style="font-size:10px;padding:1px 6px;">Aktif</span>'
          : '<span class="badge deny" style="font-size:10px;padding:1px 6px;">Pasif</span>';
        const cardBadge = u.has_card
          ? `<span class="cbadge on" title="Kart UID: ${escapeHtml(u.card_no)}">Kart ✓</span>`
          : `<span class="cbadge off">Kart Yok</span>`;
        const faceBadge = u.has_photo ? `<span class="cbadge on">Yüz ✓</span>` : `<span class="cbadge off">Yüz Yok</span>`;
        const pinBadge = u.has_pin ? `<span class="cbadge on">PIN ✓</span>` : `<span class="cbadge off">PIN Yok</span>`;
        const qrBadge = u.qr_enabled !== 0 ? `<span class="cbadge qr">30s QR ✓</span>` : `<span class="cbadge off">QR Kapalı</span>`;

        const aptLine = u.apartment ? `<div><b>${escapeHtml(u.apartment)}</b></div>` : `<div style="color:var(--muted);">Daire yok</div>`;
        const plateLine = u.plate_no ? `<span class="cbadge plate">${escapeHtml(u.plate_no)}</span>` : "";

        const lastAcc = u.last_access_at
          ? `<div class="mono" style="font-size:11px;">${escapeHtml(u.last_access_at)}</div><div style="font-size:10.5px;color:var(--muted);">${u.access_count} geçiş</div>`
          : `<span style="color:var(--muted);font-size:11.5px;">Henüz geçiş yok</span>`;

        return `<tr class="clickable-row" data-row-uid="${u.enrollid}">
          <td>
            <div class="user-cell">
              ${av}
              <div>
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <b>${escapeHtml(u.name || "Üye #" + u.enrollid)}</b>
                  <span class="mono" style="color:var(--muted);font-size:11px;">#${u.enrollid}</span>
                  ${statusDot}
                </div>
                <div style="font-size:11px;color:var(--muted);margin-top:2px;">
                  ${escapeHtml(u.role_label || "Sakin")}${u.phone ? " &middot; " + escapeHtml(u.phone) : ""}
                </div>
              </div>
            </div>
          </td>
          <td>${aptLine}${plateLine}</td>
          <td>
            <div class="cred-badges">${cardBadge}${faceBadge}${pinBadge}${qrBadge}</div>
            ${u.has_card ? `<div class="mono" style="font-size:10.5px;color:var(--muted);margin-top:4px;">UID: ${escapeHtml(u.card_no)}</div>` : ""}
          </td>
          <td>${lastAcc}</td>
          <td><span class="badge info">v${u.version}</span></td>
          <td style="text-align:right;white-space:nowrap;">
            <button class="btn btn-ghost btn-sm" data-open-qr="${u.enrollid}" title="30 sn Dinamik QR Göster">Canlı QR</button>
            <button class="btn btn-sm" data-edit-user="${u.enrollid}">Düzenle</button>
            <button class="btn btn-red btn-sm" data-del-user="${u.enrollid}">Sil</button>
          </td>
        </tr>`;
      })
      .join("") ||
    '<tr><td colspan="6" style="text-align:center;color:var(--muted);padding:26px;">Filtreyle eşleşen kullanıcı yok.</td></tr>';
}

export async function loadDeviceUsers(importToLocal, refreshFn) {
  const sn = getSn();
  if (!sn) return toast("Bağlı cihaz yok", "err");
  toast("Cihaz hafızası okunuyor...");
  const res = await api(`/api/device/users?sn=${encodeURIComponent(sn)}&details=1&import=${importToLocal ? 1 : 0}`);
  if (!res.ok) return toast("Okuma hatası: " + res.error, "err");
  document.getElementById("devUserTable").innerHTML =
    res.users
      .map(
        (u) => `<tr>
          <td class="mono">#${u.enrollid}</td>
          <td><b>${escapeHtml(u.name || "—")}</b></td>
          <td class="mono">${escapeHtml(u.card_no || "—")}</td>
          <td class="mono">${escapeHtml(u.pin || "—")}</td>
          <td>${u.has_photo ? '<span class="badge ok">Yüz Var</span>' : '<span style="color:var(--muted)">—</span>'}</td>
          <td style="text-align:right;">
            <button class="btn btn-ghost btn-sm" data-dev-toggle="1" data-eid="${u.enrollid}">Aktif</button>
            <button class="btn btn-amber btn-sm" data-dev-toggle="0" data-eid="${u.enrollid}">Pasif</button>
            <button class="btn btn-red btn-sm" data-dev-del="${u.enrollid}">Sil</button>
          </td>
        </tr>`
      )
      .join("") ||
    '<tr><td colspan="6" style="text-align:center;color:var(--muted);padding:24px;">Cihaz hafızasında kullanıcı yok.</td></tr>';
  toast(importToLocal ? `${res.count} kullanıcı yerel DB'ye aktarıldı!` : `${res.count} kayıt cihazdan okundu.`, "ok");
  if (importToLocal && refreshFn) refreshFn();
}
