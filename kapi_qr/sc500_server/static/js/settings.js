import { api, getSn, toast, escapeHtml } from "./api.js";

const DI_CHECKBOXES = [
  "use_eth_dhcp",
  "use_wlan",
  "use_wlan_dhcp",
  "use_bs",
  "use_domain_name",
  "use_webserver",
  "disable_menu",
  "tts_voice",
  "use_logphoto",
  "stranger_photo",
  "disable_face",
  "live_detect",
  "show_avatar",
  "hide_privacy",
  "use_ntp",
  "use_dst",
  "line_notify",
  "notify_disable",
  "belloutput",
  "verifyfail_hint",
  "selfchecklog",
  "saturday_attend",
  "sunday_attend",
  "auto_sign",
  "card_reversal",
  "wg_reversal",
];

const DI_INPUTS = [
  "deviceid",
  "commpassword",
  "rs485_fun",
  "netipaddress_str",
  "netmask_str",
  "netgateway_str",
  "netportnum",
  "wlan_ssid",
  "wlan_pwd",
  "serverip_str",
  "serverport",
  "server_dns_name",
  "server_response_time",
  "webserver_pwd",
  "webserverport",
  "language",
  "date_format",
  "time_format",
  "ntp_timezone",
  "volume",
  "showresulttime",
  "screensavertime",
  "sleeptime",
  "label_style",
  "keyboard",
  "managers",
  "filllight",
  "filllight_period",
  "reboottime1",
  "verifymode",
  "use_qrcode",
  "qrcode_pwd",
  "fcmatch_level",
  "identify_distance",
  "reverifytime",
  "bellcount",
  "ring_style",
  "glog_warning",
  "slog_warning",
  "default_shift",
  "allow_latetime",
  "allow_earlytime",
];

let devInfo = {};

export function resetDevInfoCache() {
  devInfo = {};
  document.getElementById("saveBar").classList.remove("show");
}

export function hasDevInfoCache() {
  return Object.keys(devInfo).length > 0;
}

export function initSettingsView() {
  document.getElementById("btnLoadDevInfo").addEventListener("click", loadDevInfo);
  document.getElementById("btnDiscardDevInfo").addEventListener("click", loadDevInfo);
  document.getElementById("btnSaveDevInfo").addEventListener("click", saveDevInfo);
  document.getElementById("paramFilter").addEventListener("input", renderAllParams);

  document.getElementById("di_volume").addEventListener("input", (ev) => {
    document.getElementById("lblVol").textContent = `${ev.target.value} / 10`;
  });

  document.querySelectorAll("[data-di]").forEach((el) => {
    const evt = el.type === "checkbox" || el.tagName === "SELECT" ? "change" : "input";
    el.addEventListener(evt, () => document.getElementById("saveBar").classList.add("show"));
  });

  document.getElementById("allParamsTable").addEventListener("click", async (ev) => {
    const btn = ev.target.closest("[data-save-param]");
    if (!btn) return;
    const k = btn.dataset.saveParam;
    const val = document.getElementById("rawp_" + k)?.value;
    const res = await api("/api/device/info", "POST", { sn: getSn(), changes: { [k]: val } });
    if (res.ok) {
      devInfo = res.settings;
      toast(`${k} güncellendi`, "ok");
    } else {
      toast("Hata: " + res.error, "err");
    }
  });
}

export async function loadDevInfo() {
  const sn = getSn();
  if (!sn) return toast("Bağlı cihaz yok", "err");
  const res = await api(`/api/device/info?sn=${encodeURIComponent(sn)}`);
  if (!res.ok) return toast("Cihaz ayarları okunamadı: " + res.error, "err");

  devInfo = res.settings;
  DI_CHECKBOXES.forEach((f) => {
    const el = document.getElementById("di_" + f);
    if (el && devInfo[f] !== undefined) el.checked = !!Number(devInfo[f]);
  });
  DI_INPUTS.forEach((f) => {
    const el = document.getElementById("di_" + f);
    if (el && devInfo[f] !== undefined) el.value = devInfo[f];
  });
  document.getElementById("lblVol").textContent = `${devInfo.volume ?? 8} / 10`;
  document.getElementById("saveBar").classList.remove("show");
  renderAllParams();
  toast("169 cihaz parametresi okundu", "ok");
}

async function saveDevInfo() {
  const changes = {};
  DI_CHECKBOXES.forEach((f) => {
    const el = document.getElementById("di_" + f);
    if (!el) return;
    const v = el.checked ? 1 : 0;
    if (Number(devInfo[f]) !== v) changes[f] = v;
  });
  DI_INPUTS.forEach((f) => {
    const el = document.getElementById("di_" + f);
    if (!el) return;
    if (String(devInfo[f]) !== String(el.value)) changes[f] = el.value;
  });
  if (!Object.keys(changes).length) {
    document.getElementById("saveBar").classList.remove("show");
    return toast("Değişen bir alan yok");
  }
  const res = await api("/api/device/info", "POST", { sn: getSn(), changes });
  if (res.ok) {
    devInfo = res.settings;
    document.getElementById("saveBar").classList.remove("show");
    renderAllParams();
    toast("Ayarlar cihaza kaydedildi ve doğrulandı!", "ok");
  } else {
    toast("Kayıt hatası: " + res.error, "err");
  }
}

function renderAllParams() {
  const q = (document.getElementById("paramFilter").value || "").toLowerCase();
  const keys = Object.keys(devInfo)
    .filter((k) => !["ret", "sn", "result"].includes(k) && !k.endsWith("_str") && (!q || k.toLowerCase().includes(q)))
    .sort();
  document.getElementById("allParamsTable").innerHTML =
    keys
      .map(
        (k) => `<tr>
          <td class="mono">${escapeHtml(k)}</td>
          <td><input class="input mono" id="rawp_${escapeHtml(k)}" value="${escapeHtml(devInfo[k])}" style="max-width:260px;"></td>
          <td style="text-align:right;"><button class="btn btn-ghost btn-sm" data-save-param="${escapeHtml(k)}">Uygula</button></td>
        </tr>`
      )
      .join("") || '<tr><td colspan="3" style="text-align:center;color:var(--muted);padding:20px;">Parametreleri görmek için "Cihazdan Oku"ya tıklayın.</td></tr>';
}
