import { api, getSn, toast, openConfirm, showMediaModal, escapeHtml } from "./api.js";

const MAINT_PROMPTS = {
  reboot: ["Cihaz Yeniden Başlatılsın mı?", "SC500D yaklaşık 15 saniye boyunca kapalı kalacak ve otomatik tekrar bağlanacaktır."],
  cleanlogphoto: ["Geçiş Fotoğrafları Temizlensin mi?", "Cihaz flash belleğindeki geçmiş geçiş fotoğrafları silinecektir."],
  cleanlog: ["Cihaz Logları Silinsin mi?", "SC500D içindeki geçiş kayıtları silinir (Yerel Sunucu SQLite kayıtları korunur)."],
  cleanadmin: ["Yöneticiler Temizlensin mi?", "Cihazdaki tüm yönetici yetkileri normal kullanıcıya çevrilir."],
  cleanuser: ["TÜM Kullanıcılar Silinsin mi?", "SC500D flash belleğindeki tüm kullanıcı, kart ve yüzler silinir!"],
  initsys: ["FABRİKA SIFIRLAMA (initsys)", "DİKKAT: Cihazdaki tüm kullanıcı ve loglar kalıcı olarak silinir (ağ ayarları korunur)."],
};

export async function runMaint(action, refreshFn) {
  const res = await api("/api/device/maintenance", "POST", { sn: getSn(), action });
  toast(res.ok ? `Bakım komutu (${action}) uygulandı` : "Hata: " + res.error, res.ok ? "ok" : "err");
  if (refreshFn) refreshFn();
}

export function initLogsAndMaint(refreshFn) {
  document.getElementById("btnReconcileNew").addEventListener("click", async () => {
    const res = await api("/api/reconcile_new_logs", "POST", { sn: getSn() });
    toast(res.ok ? `Yeni loglar çekildi: ${res.seen} okundu, ${res.inserted} yeni eklendi` : "Hata: " + res.error, res.ok ? "ok" : "err");
    refreshFn();
  });

  document.getElementById("btnReconcileRange").addEventListener("click", async () => {
    const from_date = document.getElementById("logFrom").value || null;
    const to_date = document.getElementById("logTo").value || null;
    const res = await api("/api/reconcile_logs", "POST", { sn: getSn(), from_date, to_date, days_back: 7 });
    toast(res.ok ? `${res.seen} kayıt tarandı, ${res.inserted} yeni kayıt eklendi` : "Hata: " + res.error, res.ok ? "ok" : "err");
    refreshFn();
  });

  document.getElementById("btnCleanInactive").addEventListener("click", () => {
    openConfirm(
      "Etkin Olmayan Kullanıcılar Temizlensin mi?",
      "Pasif durumdaki veya geçerlilik süresi dolmuş tüm kullanıcılar yerel veritabanından ve bağlı SC500D cihazlarından kaldırılacaktır.",
      async () => {
        const res = await api("/api/users/clean_inactive", "POST", {});
        toast(
          res.ok ? `${res.removed_count} pasif/süresi dolmuş kullanıcı temizlendi` : "Hata: " + res.error,
          res.ok ? "ok" : "err"
        );
        refreshFn();
      }
    );
  });

  document.getElementById("logsTable").addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-photo]");
    if (!btn) return;
    showMediaModal("Geçiş Fotoğrafı", btn.dataset.photo, btn.dataset.caption);
  });

  document.querySelectorAll("[data-maint]").forEach((btn) => {
    btn.addEventListener("click", () => runMaint(btn.dataset.maint, refreshFn));
  });

  document.querySelectorAll("[data-maint-confirm]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const action = btn.dataset.maintConfirm;
      const [title, body] = MAINT_PROMPTS[action] || ["Onay", "Bu işlem uygulansın mı?"];
      openConfirm(title, body, () => runMaint(action, refreshFn));
    });
  });

  document.querySelectorAll("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("rawJson").value = btn.dataset.preset;
    });
  });

  document.getElementById("btnSendRaw").addEventListener("click", async () => {
    try {
      const payload = JSON.parse(document.getElementById("rawJson").value);
      const res = await api("/api/command", "POST", { sn: getSn(), payload });
      document.getElementById("rawReply").textContent = JSON.stringify(res, null, 2);
    } catch (e) {
      toast("Geçersiz JSON: " + e.message, "err");
    }
  });
}

export function renderLogsAndConsole(state) {
  if (!state) return;
  const q = (document.getElementById("logSearch").value || "").toLowerCase();
  const uidFilter = (document.getElementById("logUidFilter")?.value || "").trim();
  const kind = document.getElementById("logKindFilter").value;
  const rows = state.events.filter((e) => {
    if (kind && e.kind !== kind) return false;
    if (uidFilter && String(e.enrollid) !== uidFilter) return false;
    if (q && !(e.detail || "").toLowerCase().includes(q) && !(e.sn || "").toLowerCase().includes(q)) return false;
    return true;
  });
  document.getElementById("logsTable").innerHTML =
    rows
      .map((e) => {
        const cls = e.access === 1 ? "ok" : e.access === 0 ? "deny" : "info";
        const syncB =
          e.synced === 1 || e.synced === true
            ? '<span class="badge ok">Senkron</span>'
            : e.synced === -1
              ? '<span class="badge info">Yerel</span>'
              : e.synced === -2
                ? '<span class="badge deny">Hata</span>'
                : '<span class="badge warn">Kuyrukta</span>';
        const photo = e.photo_path
          ? `<button class="btn btn-ghost btn-sm" data-photo="/photos/${encodeURIComponent(e.photo_path)}" data-caption="${escapeHtml(e.event_time)}">Görüntüle</button>`
          : '<span style="color:var(--muted)">—</span>';
        return `<tr>
          <td class="mono">${escapeHtml(e.event_time)}</td>
          <td>${escapeHtml(e.sn)}</td>
          <td><span class="badge ${cls}">${escapeHtml(e.kind)}</span></td>
          <td>${escapeHtml(e.detail)}</td>
          <td>${photo}</td>
          <td>${syncB}</td>
        </tr>`;
      })
      .join("") || '<tr><td colspan="6" style="text-align:center;color:var(--muted);padding:24px;">Eşleşen kayıt yok.</td></tr>';

  if (!document.getElementById("pauseConsole").checked) {
    document.getElementById("liveConsole").innerHTML = state.console
      .map((c) => {
        const cls = c.dir.startsWith("TX") ? "dir-tx" : c.dir.startsWith("RX") ? "dir-rx" : c.dir === "ERR" ? "dir-err" : "dir-sys";
        return `<div class="log-line"><span class="log-ts">${escapeHtml(c.ts.slice(11))}</span><span class="log-dir ${cls}">${escapeHtml(c.dir)}</span><span class="log-msg">[${escapeHtml(c.sn)}] ${escapeHtml(c.msg)}</span></div>`;
      })
      .join("");
  }
}
