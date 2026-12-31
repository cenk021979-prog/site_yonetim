import { api, getSn, toast, closeModal } from "./api.js";
import { openDoor, syncDevice, loadCapacity, renderOverview } from "./overview.js";
import { initUsersView, renderUsers } from "./users.js";
import { initQrView, renderQrTable } from "./qr.js";
import { initAccessView, loadLockSettings, hasLockCache, resetLockCache } from "./access.js";
import { initSettingsView, loadDevInfo, hasDevInfoCache, resetDevInfoCache } from "./settings.js";
import { initRemoteView, loadRemoteConfig, hasRemoteLoaded, renderRemoteStatus } from "./remote.js";
import { initLogsAndMaint, renderLogsAndConsole, runMaint } from "./logs.js";

const PAGE_META = {
  overview: ["Kontrol Merkezi", "Bağlı terminaller, kapasite göstergeleri ve anlık geçiş akışı"],
  users: ["Kullanıcılar & Biyometri", "Merkez kullanıcı aynası, kart/PIN/yüz yükleme ve cihaz flash yönetimi"],
  qr: ["QR Kod & Ziyaretçi", "İnternetsiz doğrulanan imzalı HMAC QR üretimi ve statik QR listesi"],
  access: ["Kapı, Röle & Zaman Dilimi", "Röle süresi, sensörler, Wiegand ve görsel günlük/haftalık program"],
  network: ["Ağ, Bulut & Cihaz Ayarları", "Ethernet, Wi-Fi, WebSocket sunucu, dahili web panel ve 169 parametre"],
  remote: ["Uzak Sunucu & Köprü", "api.gudeteknoloji.com.tr bağlantı ayarları, canlı WSS tüneli ve offline QR anahtarı"],
  logs: ["Geçiş Kayıtları & Raporlar", "Canlı ve geçmiş geçiş logları, fotoğraf önizleme ve Excel/CSV dışa aktarma"],
  maint: ["Bakım & Protokol Konsolu", "Cihaz bakım işlemleri, ham JSON komutu ve canlı WebSocket trafiği"],
};

let appState = null;

function navTo(view) {
  document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
  document.getElementById("view-" + view)?.classList.add("active");
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  document.getElementById("pageTitle").textContent = PAGE_META[view][0];
  document.getElementById("pageDesc").textContent = PAGE_META[view][1];
  document.getElementById("sidebar").classList.remove("open");

  if (view !== "network") document.getElementById("saveBar").classList.remove("show");
  if (view === "access" && !hasLockCache() && getSn()) loadLockSettings();
  if (view === "network" && !hasDevInfoCache() && getSn()) loadDevInfo();
  if (view === "remote" && !hasRemoteLoaded()) loadRemoteConfig();
}

async function refreshAll(manual = false) {
  try {
    appState = await api("/api/state");
  } catch {
    return;
  }

  const sel = document.getElementById("activeSn");
  const prev = sel.value;
  sel.innerHTML =
    appState.devices.map((d) => `<option value="${d.sn}">${d.sn} ${d.online ? "●" : "○"}</option>`).join("") ||
    '<option value="">Cihaz Yok</option>';
  if (prev && appState.devices.some((d) => d.sn === prev)) sel.value = prev;

  const onlineCnt = appState.devices.filter((d) => d.online).length;
  const activeDev = appState.devices.find((d) => d.sn === getSn());

  document.getElementById("topDevDot").className = "dot " + (activeDev?.online ? "green" : "red");
  document.getElementById("sideDevDot").className = "dot " + (onlineCnt > 0 ? "green" : "red");
  document.getElementById("sideDevText").textContent = onlineCnt > 0 ? `${onlineCnt} SC500D Çevrimiçi` : "Cihaz Bağlı Değil";

  const rem = appState.remote;
  document.getElementById("sideRemDot").className = "dot " + (!rem.enabled ? "amber" : rem.ws_connected ? "green" : "red");
  document.getElementById("sideRemText").textContent = !rem.enabled
    ? "Yerel Offline Mod"
    : rem.ws_connected
      ? "Uzak Sunucu Bağlı"
      : "Uzak Bağlantı Bekliyor";

  document.getElementById("kpiDevices").textContent = `${onlineCnt} / ${appState.devices.length}`;
  document.getElementById("kpiUsers").textContent = appState.users.length;
  document.getElementById("kpiUserVer").textContent = `Delta sürüm v${appState.user_version}`;
  document.getElementById("kpiUnsynced").textContent = appState.unsynced_count;
  document.getElementById("kpiRemoteState").textContent = !rem.enabled
    ? "Yerel mod (hazır)"
    : rem.ws_connected
      ? "Canlı tünel aktif"
      : "Offline kuyruk aktif";
  document.getElementById("kpiEvents").textContent = appState.events.length;

  const navBadge = document.getElementById("navUnsynced");
  navBadge.style.display = appState.unsynced_count > 0 ? "inline-block" : "none";
  navBadge.textContent = appState.unsynced_count;

  const warnEl = document.getElementById("securityWarningsBanner");
  if (warnEl) {
    const warns = Array.isArray(appState.security_warnings) ? appState.security_warnings : [];
    if (warns.length > 0) {
      warnEl.style.display = "block";
      warnEl.innerHTML = warns.map((w) => `<div>⚠ ${escapeHtml(w)}</div>`).join("");
    } else {
      warnEl.style.display = "none";
      warnEl.innerHTML = "";
    }
  }

  renderOverview(appState);
  renderUsers(appState);
  renderQrTable(appState);
  renderLogsAndConsole(appState);
  renderRemoteStatus(appState.remote, appState.unsynced_count);
  if (manual) toast("Veriler güncellendi", "ok");
}

function wireEvents() {
  document.querySelectorAll(".nav-item[data-view]").forEach((btn) => {
    btn.addEventListener("click", () => navTo(btn.dataset.view));
  });

  document.querySelectorAll("[data-subtabs]").forEach((bar) => {
    const group = bar.dataset.subtabs;
    bar.querySelectorAll(".subtab").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(`[id^="sub-${group}-"]`).forEach((p) => p.classList.remove("active"));
        document.getElementById(`sub-${group}-${btn.dataset.sub}`)?.classList.add("active");
        bar.querySelectorAll(".subtab").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
      });
    });
  });

  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => closeModal(btn.dataset.close));
  });
  document.getElementById("mediaModal").addEventListener("click", (ev) => {
    if (ev.target.id === "mediaModal") closeModal("mediaModal");
  });

  document.getElementById("btnMenuToggle").addEventListener("click", () => {
    document.getElementById("sidebar").classList.toggle("open");
  });
  document.getElementById("activeSn").addEventListener("change", () => {
    resetDevInfoCache();
    resetLockCache();
    loadCapacity();
    const warnEl = document.getElementById("securityWarningsBanner");
  if (warnEl) {
    const warns = Array.isArray(appState.security_warnings) ? appState.security_warnings : [];
    if (warns.length > 0) {
      warnEl.style.display = "block";
      warnEl.innerHTML = warns.map((w) => `<div>⚠ ${escapeHtml(w)}</div>`).join("");
    } else {
      warnEl.style.display = "none";
      warnEl.innerHTML = "";
    }
  }

  renderOverview(appState);
  });

  document.getElementById("btnTopOpenDoor").addEventListener("click", () => openDoor(getSn(), 1, refreshAll));
  document.getElementById("btnTopRefresh").addEventListener("click", () => refreshAll(true));
  document.getElementById("btnOvDelta").addEventListener("click", () => syncDevice(getSn(), false, refreshAll));
  document.getElementById("btnOvFull").addEventListener("click", () => syncDevice(getSn(), true, refreshAll));
  document.getElementById("btnOvTime").addEventListener("click", () => runMaint("settime", refreshAll));
  document.getElementById("btnLoadCap").addEventListener("click", loadCapacity);
  document.getElementById("btnSeeAllLogs").addEventListener("click", () => navTo("logs"));

  document.getElementById("btnUsrDelta").addEventListener("click", () => syncDevice(getSn(), false, refreshAll));
  document.getElementById("btnUsrFull").addEventListener("click", () => syncDevice(getSn(), true, refreshAll));
  document.getElementById("userSearch").addEventListener("input", () => renderUsers(appState));
  document.getElementById("logSearch").addEventListener("input", () => renderLogsAndConsole(appState));
  document.getElementById("logUidFilter").addEventListener("input", () => renderLogsAndConsole(appState));
  document.getElementById("logKindFilter").addEventListener("change", () => renderLogsAndConsole(appState));

  initUsersView(refreshAll);
  initQrView(refreshAll);
  initAccessView();
  initSettingsView();
  initRemoteView(refreshAll);
  initLogsAndMaint(refreshAll);
}

(async () => {
  const today = new Date().toISOString().slice(0, 10);
  document.getElementById("logFrom").value = today;
  document.getElementById("logTo").value = today;
  wireEvents();
  await refreshAll();
  if (getSn()) loadCapacity();
  setInterval(() => refreshAll(false), 3000);
})();
