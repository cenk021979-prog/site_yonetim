import { api, toast } from "./api.js";

const NON_SECRET_FIELDS = [
  "remote_api_base",
  "remote_ws_url",
  "remote_logs_endpoint",
  "remote_users_endpoint",
  "remote_qrcodes_endpoint",
  "site_id",
  "bridge_id",
  "offline_qr_prefix",
  "log_sync_interval_sec",
  "user_pull_interval_sec",
];
const SECRET_FIELDS = ["api_token", "offline_qr_secret"];

let loaded = false;

export function hasRemoteLoaded() {
  return loaded;
}

export function initRemoteView(refreshFn) {
  document.getElementById("btnLoadRemoteCfg").addEventListener("click", loadRemoteConfig);
  document.getElementById("btnSaveRemoteCfg").addEventListener("click", () => saveRemoteConfig(refreshFn));
  document.getElementById("btnTestRemote").addEventListener("click", testRemoteConnection);
  document.getElementById("btnSyncRemoteNow").addEventListener("click", () => syncRemoteNow(refreshFn));

  document.getElementById("btnToggleToken").addEventListener("click", () => {
    const el = document.getElementById("rm_api_token");
    el.type = el.type === "password" ? "text" : "password";
  });

  document.getElementById("btnToggleSecret").addEventListener("click", () => {
    const el = document.getElementById("rm_offline_qr_secret");
    el.type = el.type === "password" ? "text" : "password";
  });

  document.getElementById("btnGenSecret").addEventListener("click", () => {
    const bytes = new Uint8Array(20);
    crypto.getRandomValues(bytes);
    const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("").toUpperCase();
    const el = document.getElementById("rm_offline_qr_secret");
    el.value = `GUDE-${hex.slice(0, 32)}`;
    el.type = "text";
    toast("Yeni güçlü HMAC gizli anahtarı üretildi — Kaydet'e basmayı unutmayın", "info");
  });
}

export async function loadRemoteConfig() {
  const res = await api("/api/bridge/config");
  if (!res.ok) return toast("Uzak sunucu ayarları okunamadı", "err");
  loaded = true;

  const c = res.config;
  document.getElementById("rm_remote_enabled").checked = !!c.remote_enabled;
  document.getElementById("rm_reconcile_on_connect").checked = !!c.reconcile_on_connect;
  NON_SECRET_FIELDS.forEach((f) => {
    const el = document.getElementById("rm_" + f);
    if (el && c[f] !== undefined) el.value = c[f];
  });
  const tokEl = document.getElementById("rm_api_token");
  if (tokEl) {
    tokEl.value = "";
    tokEl.placeholder = c.has_api_token ? `Kayıtlı (${c.api_token_masked || "****"}) — değiştirmek için yazın` : "Uzak sunucudan alınan API token";
  }
  const secEl = document.getElementById("rm_offline_qr_secret");
  if (secEl) {
    secEl.value = "";
    secEl.placeholder = c.has_offline_qr_secret ? "Kayıtlı — değiştirmek için yazın" : "İnternetsiz QR HMAC anahtarı";
  }
  renderRemoteStatus(res.status, res.unsynced_count);
}

export function renderRemoteStatus(status, unsyncedCount) {
  if (!status) return;
  const badge = document.getElementById("rmStatusBadge");
  if (!status.enabled) {
    badge.className = "badge warn";
    badge.textContent = "PASİF (Yerel Offline Mod)";
  } else if (status.ws_connected) {
    badge.className = "badge ok";
    badge.textContent = "BAĞLI (Canlı WSS Tüneli)";
  } else {
    badge.className = "badge deny";
    badge.textContent = "KOPUK (Kuyruk & Yeniden Deneme)";
  }
  document.getElementById("rmLastLogSync").textContent = status.last_log_sync || "—";
  document.getElementById("rmLastUserPull").textContent = status.last_user_pull || "—";
  document.getElementById("rmQueueCount").textContent = String(unsyncedCount ?? 0);
  const errEl = document.getElementById("rmLastError");
  errEl.textContent = status.last_error || "Hata yok";
  errEl.style.color = status.last_error ? "#f87171" : "#34d399";
}

async function saveRemoteConfig(refreshFn) {
  const body = {
    remote_enabled: document.getElementById("rm_remote_enabled").checked,
    reconcile_on_connect: document.getElementById("rm_reconcile_on_connect").checked,
  };
  NON_SECRET_FIELDS.forEach((f) => {
    const el = document.getElementById("rm_" + f);
    if (el) body[f] = el.value;
  });
  SECRET_FIELDS.forEach((f) => {
    const el = document.getElementById("rm_" + f);
    const v = el ? el.value.trim() : "";
    if (v) body[f] = v;
  });

  const res = await api("/api/bridge/config", "POST", body);
  if (res.ok) {
    toast("Uzak sunucu ayarları kaydedildi ve canlı olarak uygulandı!", "ok");
    renderRemoteStatus(res.status, null);
    if (refreshFn) refreshFn();
  } else {
    toast("Kayıt hatası: " + (res.error || "Bilinmeyen hata"), "err");
  }
}

async function testRemoteConnection() {
  const out = document.getElementById("rmTestResult");
  out.style.display = "block";
  out.textContent = "Test ediliyor (HTTP + WSS)...";
  const res = await api("/api/bridge/test", "POST", {});
  const h = res.http || {};
  const c = res.claim || {};
  const hLine = h.reachable
    ? `HTTP API : ERİŞİLEBİLİR (HTTP ${h.status}, ${h.ms} ms)`
    : `HTTP API : ULAŞILAMADI (${h.error || "hata"}, ${h.ms || 0} ms)`;
  const cLine = c.ok
    ? `Claim/Auth: DOĞRULANDI (${c.ms} ms)`
    : `Claim/Auth: BAŞARISIZ (${c.error || "token yok veya hatalı"}, ${c.ms || 0} ms)`;
  out.textContent = `${hLine}\n${cLine}`;
  toast(h.reachable && c.ok ? "Uzak sunucu bağlantısı ve kimlik doğrulandı!" : (h.reachable ? "Sunucuya erişildi ama claim başarısız" : "Uzak sunucuya ulaşılamadı"), h.reachable && c.ok ? "ok" : "err");
}

async function syncRemoteNow(refreshFn) {
  toast("Anlık senkronizasyon çalıştırılıyor...");
  const res = await api("/api/bridge/sync_now", "POST", {});
  if (res.ok) {
    toast(`Senkron tamamlandı: ${res.logs_sent} log gönderildi, ${res.users_updated} kullanıcı güncellendi`, "ok");
  } else {
    toast("Senkron hatası: " + ((res.errors && res.errors.join(" | ")) || res.error || "Başarısız"), "err");
  }
  if (refreshFn) refreshFn();
}
