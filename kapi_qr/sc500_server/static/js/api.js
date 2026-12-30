export async function api(path, method = "GET", body = null) {
  const opts = { method, headers: { "Content-Type": "application/json" } };
  if (body !== null) opts.body = JSON.stringify(body);
  const res = await fetch(path, opts);
  return res.json();
}

export function getSn() {
  return document.getElementById("activeSn")?.value || "";
}

export function toast(msg, type = "info") {
  const stack = document.getElementById("toasts");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  stack.appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    el.style.transition = "opacity .3s";
    setTimeout(() => el.remove(), 300);
  }, 3400);
}

export function openModal(id) {
  document.getElementById(id)?.classList.add("open");
}

export function closeModal(id) {
  document.getElementById(id)?.classList.remove("open");
}

export function openConfirm(title, body, onConfirm) {
  document.getElementById("confirmTitle").textContent = title;
  document.getElementById("confirmBody").textContent = body;
  const okBtn = document.getElementById("confirmOkBtn");
  okBtn.onclick = async () => {
    closeModal("confirmModal");
    await onConfirm();
  };
  openModal("confirmModal");
}

export function showMediaModal(title, imgUrl, caption) {
  document.getElementById("mediaTitle").textContent = title;
  document.getElementById("mediaImg").src = imgUrl;
  document.getElementById("mediaCaption").textContent = caption || "";
  openModal("mediaModal");
}

export function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}
