import { api, getSn, toast, escapeHtml } from "./api.js";

export async function openDoor(sn, doorNum = 1, onDone) {
  if (!sn) return toast("Bağlı cihaz bulunamadı", "err");
  const res = await api("/api/opendoor", "POST", { sn, door_num: doorNum, source: "local_panel" });
  toast(res.ok ? `${sn} — Kapı rölesi tetiklendi!` : `Hata: ${res.error || "Başarısız"}`, res.ok ? "ok" : "err");
  if (onDone) onDone();
}

export async function syncDevice(sn, forceFull = false, onDone) {
  if (!sn) return toast("Bağlı cihaz yok", "err");
  toast(forceFull ? "Tam senkronizasyon başlatıldı..." : "Delta senkronizasyon çalışıyor...");
  const res = await api("/api/sync_users", "POST", { sn, force_full: forceFull });
  toast(
    res.ok ? `Sync tamamlandı: ${res.synced || 0} kayıt (v${res.synced_version})` : `Hata: ${res.error}`,
    res.ok ? "ok" : "err"
  );
  if (onDone) onDone();
}

export async function loadCapacity() {
  const sn = getSn();
  if (!sn) return;
  const res = await api(`/api/device/capacity?sn=${encodeURIComponent(sn)}`);
  if (!res.ok) return;
  const c = res.capacity;
  const items = [
    ["Kullanıcı", c.useduser, c.usersize, "#0ea5e9"],
    ["Kart / NFC", c.usedcard, c.cardsize, "#10b981"],
    ["Şifre (PIN)", c.usedpwd, c.pwdsize, "#f59e0b"],
    ["Yüz", c.usedface, c.facesize, "#818cf8"],
    ["Yeni Log", c.usednewlog, c.logsize, "#06b6d4"],
    ["Canlı Log", c.usedrtlog ?? 0, c.logsize, "#a855f7"],
    ["Tüm Loglar", c.usedlog, c.logsize, "#ec4899"],
  ];
  const r = 28;
  const circ = 2 * Math.PI * r;
  document.getElementById("capGauges").innerHTML = items
    .map(([lbl, used, max, col]) => {
      const pct = max > 0 ? Math.min(100, (used / max) * 100) : 0;
      const off = circ - (pct / 100) * circ;
      return `
        <div class="gauge">
          <svg viewBox="0 0 70 70">
            <circle class="gauge-bg" cx="35" cy="35" r="${r}"/>
            <circle class="gauge-fg" cx="35" cy="35" r="${r}" style="stroke:${col};stroke-dasharray:${circ};stroke-dashoffset:${off};"/>
          </svg>
          <div class="gauge-val">${Number(used || 0).toLocaleString("tr-TR")}</div>
          <div class="gauge-lbl">${lbl}</div>
          <div class="gauge-max">/ ${Number(max || 0).toLocaleString("tr-TR")}</div>
        </div>`;
    })
    .join("");
}

export function renderOverview(state) {
  if (!state) return;
  const sn = getSn();
  const d = state.devices.find((x) => x.sn === sn) || state.devices[0];
  const box = document.getElementById("activeDeviceCard");
  if (!d) {
    box.innerHTML =
      '<div style="color:var(--muted);padding:16px;">Henüz bağlı SC500D yok. Cihaz ayarlarından Domain=No, IP=Yerel Sunucu IP, Port=7788 girin.</div>';
  } else {
    const di = d.devinfo || {};
    box.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;">
        <div>
          <div style="display:flex;align-items:center;gap:8px;">
            <span class="badge ${d.online ? "ok" : "deny"}">${d.online ? "ÇEVRİMİÇİ" : "ÇEVRİMDIŞI"}</span>
            <b style="font-size:16px;">${escapeHtml(d.sn)}</b>
          </div>
          <div style="font-size:12px;color:var(--muted);margin-top:4px;">
            Model: ${escapeHtml(d.model || "AiFace")} &middot; Firmware: <span class="mono">${escapeHtml(d.firmware || "-")}</span> &middot; Son görülme: ${escapeHtml(d.last_seen)}
          </div>
        </div>
        <span class="badge info">Kullanıcı Sync: v${d.synced_version} / v${state.user_version}</span>
      </div>
      <div class="tele-grid">
        <div class="tele"><div class="tele-k">Cihaz IP</div><div class="tele-v mono">${escapeHtml(di.curip || (d.last_ip || "").split(":")[0] || "-")}</div></div>
        <div class="tele"><div class="tele-k">MAC Adresi</div><div class="tele-v mono">${escapeHtml(di.mac || "-")}</div></div>
        <div class="tele"><div class="tele-k">CPU Sıcaklığı</div><div class="tele-v">${di.cpu_temp ? di.cpu_temp + " °C" : "—"}</div></div>
        <div class="tele"><div class="tele-k">Depolama</div><div class="tele-v">${di.useddisk ? di.useddisk + " / " + di.disksize + " MB" : "—"}</div></div>
      </div>`;
  }

  document.getElementById("overviewEvents").innerHTML =
    state.events
      .slice(0, 8)
      .map((e) => {
        const cls = e.access === 1 ? "ok" : e.access === 0 ? "deny" : "info";
        const syncB =
          e.synced === 1 || e.synced === true
            ? '<span class="badge ok">OK</span>'
            : e.synced === -1
              ? '<span class="badge info">Yerel</span>'
              : e.synced === -2
                ? '<span class="badge deny">Hata</span>'
                : '<span class="badge warn">Kuyruk</span>';
        return `<tr>
          <td class="mono">${escapeHtml(e.event_time)}</td>
          <td>${escapeHtml(e.sn)}</td>
          <td><span class="badge ${cls}">${escapeHtml(e.kind)}</span></td>
          <td>${escapeHtml(e.detail)}</td>
          <td>${syncB}</td>
        </tr>`;
      })
      .join("") || '<tr><td colspan="5" style="text-align:center;color:var(--muted);padding:20px;">Henüz olay kaydı yok.</td></tr>';
}
