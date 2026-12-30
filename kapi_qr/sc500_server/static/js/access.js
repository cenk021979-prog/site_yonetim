import { api, getSn, toast } from "./api.js";

const LK_INPUTS = [
  "opendelay",
  "doorsensor",
  "alarmdelay",
  "antpass",
  "mutiopen",
  "tryalarm",
  "wgformat",
  "wgoutput",
  "InputAlarm",
  "cardformat",
  "access_times",
  "punchtimes",
];
const DAYS_TR = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"];

let lockData = null;

export function resetLockCache() {
  lockData = null;
}

export function hasLockCache() {
  return lockData !== null;
}

export function initAccessView() {
  document.getElementById("lk_opendelay").addEventListener("input", (ev) => {
    document.getElementById("lblOpenDelay").textContent = `${ev.target.value} sn`;
  });
  document.getElementById("btnLoadLock").addEventListener("click", loadLockSettings);
  document.getElementById("btnSaveLock").addEventListener("click", saveLockSettings);
  document.getElementById("dzPicker").addEventListener("change", renderDayzoneEditor);
  document.getElementById("wzPicker").addEventListener("change", renderWeekzoneEditor);
}

export async function loadLockSettings() {
  const sn = getSn();
  if (!sn) return toast("Bağlı cihaz yok", "err");
  const res = await api(`/api/device/lock?sn=${encodeURIComponent(sn)}`);
  if (!res.ok) return toast("Kilit ayarları okunamadı: " + res.error, "err");

  lockData = res.lock;
  LK_INPUTS.forEach((f) => {
    const el = document.getElementById("lk_" + f);
    if (el && lockData[f] !== undefined) el.value = lockData[f];
  });
  document.getElementById("lblOpenDelay").textContent = `${lockData.opendelay ?? 5} sn`;
  document.getElementById("lk_interlock").checked = !!lockData.interlock;
  document.getElementById("lk_tamper").checked = !!lockData.tamper;

  document.getElementById("dzPicker").innerHTML = (lockData.dayzone || []).map((_, i) => `<option value="${i}">Grup ${i + 1}</option>`).join("");
  document.getElementById("wzPicker").innerHTML = (lockData.weekzone || []).map((_, i) => `<option value="${i}">Hafta ${i + 1}</option>`).join("");
  renderDayzoneEditor();
  renderWeekzoneEditor();
  renderLockGroupEditor();
  toast("Kapı, zaman dilimi ve grup kilidi ayarları cihazdan okundu", "ok");
}

function renderDayzoneEditor() {
  if (!lockData?.dayzone?.length) return;
  const gIdx = parseInt(document.getElementById("dzPicker").value, 10) || 0;
  const slots = lockData.dayzone[gIdx]?.day || [];
  const box = document.getElementById("dzSlots");
  box.innerHTML = slots
    .map((s, i) => {
      const [a, b] = (s.section || "00:00~00:00").split("~");
      return `<div class="slot-row">
        <span style="font-size:12px;color:var(--muted);">Aralık ${i + 1}</span>
        <input type="time" class="input mono" value="${a || "00:00"}" data-dz-g="${gIdx}" data-dz-s="${i}" data-dz-p="0">
        <span style="text-align:center;color:var(--muted);">→</span>
        <input type="time" class="input mono" value="${b || "00:00"}" data-dz-g="${gIdx}" data-dz-s="${i}" data-dz-p="1">
      </div>`;
    })
    .join("");

  box.querySelectorAll("input[type='time']").forEach((inp) => {
    inp.addEventListener("change", () => {
      const g = Number(inp.dataset.dzG);
      const s = Number(inp.dataset.dzS);
      const p = Number(inp.dataset.dzP);
      const cur = (lockData.dayzone[g].day[s].section || "00:00~00:00").split("~");
      cur[p] = inp.value || "00:00";
      lockData.dayzone[g].day[s].section = `${cur[0]}~${cur[1]}`;
    });
  });
}

function renderWeekzoneEditor() {
  if (!lockData?.weekzone?.length) return;
  const wIdx = parseInt(document.getElementById("wzPicker").value, 10) || 0;
  const week = lockData.weekzone[wIdx]?.week || [];
  const box = document.getElementById("wzDays");
  box.innerHTML = DAYS_TR.map((dayName, d) => {
    const val = week[d]?.day ?? 0;
    const opts = [0, 1, 2, 3, 4, 5, 6, 7, 8]
      .map((n) => `<option value="${n}" ${val == n ? "selected" : ""}>${n === 0 ? "Kapalı" : "Grup " + n}</option>`)
      .join("");
    return `<div class="day-box"><label>${dayName}</label><select class="input" data-wz-d="${d}">${opts}</select></div>`;
  }).join("");

  box.querySelectorAll("select[data-wz-d]").forEach((sel) => {
    sel.addEventListener("change", () => {
      lockData.weekzone[wIdx].week[Number(sel.dataset.wzD)].day = parseInt(sel.value, 10);
    });
  });
}

function renderLockGroupEditor() {
  const box = document.getElementById("lockGroupList");
  if (!box) return;
  const groups = lockData?.lockgroup || [{ group: 0 }, { group: 0 }, { group: 0 }, { group: 0 }, { group: 0 }];
  while (groups.length < 5) groups.push({ group: 0 });
  lockData.lockgroup = groups;
  box.innerHTML = groups
    .slice(0, 5)
    .map(
      (g, i) => `<div class="field">
        <label>Grup Kilidi #${i + 1}</label>
        <input class="input mono" type="number" min="0" max="99999" value="${g.group ?? 0}" data-lg-idx="${i}" placeholder="Örn: 123">
      </div>`
    )
    .join("");

  box.querySelectorAll("input[data-lg-idx]").forEach((inp) => {
    inp.addEventListener("change", () => {
      lockData.lockgroup[Number(inp.dataset.lgIdx)].group = parseInt(inp.value, 10) || 0;
    });
  });
}

async function saveLockSettings() {
  if (!lockData) return toast("Önce cihazdan ayarları okuyun", "err");
  const changes = {};
  LK_INPUTS.forEach((f) => {
    const el = document.getElementById("lk_" + f);
    if (el && el.value !== "") changes[f] = parseInt(el.value, 10);
  });
  changes.interlock = document.getElementById("lk_interlock").checked ? 1 : 0;
  changes.tamper = document.getElementById("lk_tamper").checked ? 1 : 0;
  changes.dayzone = lockData.dayzone;
  changes.weekzone = lockData.weekzone;
  changes.lockgroup = lockData.lockgroup;
  const res = await api("/api/device/lock", "POST", { sn: getSn(), changes });
  toast(res.ok ? "Kapı, zaman dilimi ve grup kilidi ayarları cihaza kaydedildi!" : "Hata: " + res.error, res.ok ? "ok" : "err");
}
