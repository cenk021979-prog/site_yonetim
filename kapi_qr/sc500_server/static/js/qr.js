import { api, toast, showMediaModal, escapeHtml } from "./api.js";

let lastSignedQr = "";

export function initQrView(refreshFn) {
  document.getElementById("allowAllQr").addEventListener("change", async (ev) => {
    const res = await api("/api/settings", "POST", { allow_all_qr: ev.target.checked });
    if (!res.ok) {
      ev.target.checked = !ev.target.checked;
      return toast("Hata: " + (res.error || "İşlem engellendi"), "err");
    }
    toast("QR Test Modu güncellendi", "ok");
  });

  document.querySelectorAll("[data-ttl]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("sigTtl").value = btn.dataset.ttl;
    });
  });

  document.getElementById("btnGenSignedQr").addEventListener("click", async () => {
    const res = await api("/api/qr/sign", "POST", {
      enrollid: parseInt(document.getElementById("sigUid").value, 10) || 1,
      ttl_seconds: parseInt(document.getElementById("sigTtl").value, 10) || 300,
      one_time: document.getElementById("sigOneTime").checked,
    });
    if (!res.ok) return toast("QR üretilemedi", "err");
    lastSignedQr = res.qr;
    document.getElementById("qrPreviewImg").src = `/api/qr/svg?text=${encodeURIComponent(res.qr)}`;
    document.getElementById("qrPreviewText").textContent = res.qr;
    document.getElementById("qrPreviewWrap").style.display = "block";
    toast("İmzalı offline QR üretildi — kameraya okutabilirsiniz!", "ok");
  });

  document.getElementById("btnCopyQr").addEventListener("click", () => {
    navigator.clipboard?.writeText(lastSignedQr);
    toast("QR metni kopyalandı", "ok");
  });

  document.getElementById("btnPrintQr").addEventListener("click", () => {
    const w = window.open("", "_blank", "width=360,height=440");
    w.document.write(
      `<div style="text-align:center;font-family:sans-serif;padding:20px;"><h3>Gude Access QR</h3>` +
        `<img src="/api/qr/svg?text=${encodeURIComponent(lastSignedQr)}" style="width:240px;">` +
        `<p style="font-family:monospace;font-size:11px;word-break:break-all;">${escapeHtml(lastSignedQr)}</p></div>`
    );
    w.print();
  });

  document.getElementById("btnAddQr").addEventListener("click", async () => {
    const code = document.getElementById("qrCode").value.trim();
    if (!code) return toast("QR metni girin", "err");
    const res = await api("/api/qrcodes", "POST", {
      code,
      username: document.getElementById("qrUser").value.trim() || "Misafir",
      message: document.getElementById("qrMsg").value.trim() || "Hosgeldiniz",
      max_uses: parseInt(document.getElementById("qrMax").value, 10) || 0,
      enrollid: 1,
    });
    if (!res.ok) return toast("Hata: " + (res.error || "Kaydedilemedi"), "err");
    document.getElementById("qrCode").value = "";
    toast("Statik QR kaydedildi", "ok");
    refreshFn();
  });

  document.getElementById("qrTable").addEventListener("click", async (ev) => {
    const showBtn = ev.target.closest("[data-show-qr]");
    if (showBtn) {
      const code = showBtn.dataset.showQr;
      const user = showBtn.dataset.qrUser || "QR";
      showMediaModal(`QR Kod — ${user}`, `/api/qr/svg?text=${encodeURIComponent(code)}`, code);
      return;
    }
    const delBtn = ev.target.closest("[data-del-qr]");
    if (delBtn) {
      const res = await api(`/api/qrcodes?code=${encodeURIComponent(delBtn.dataset.delQr)}`, "DELETE");
      if (!res.ok) return toast("Hata: " + (res.error || "Silinemedi"), "err");
      toast("QR silindi", "ok");
      refreshFn();
    }
  });
}

export function renderQrTable(state) {
  if (!state) return;
  document.getElementById("allowAllQr").checked = state.allow_all_qr;
  document.getElementById("qrTable").innerHTML =
    state.qrcodes
      .map(
        (q) => `<tr>
          <td class="mono">${escapeHtml(q.code)}</td>
          <td>${escapeHtml(q.username)}</td>
          <td>${q.used_count}${q.max_uses ? " / " + q.max_uses : " / ∞"}</td>
          <td style="text-align:right;">
            <button class="btn btn-ghost btn-sm" data-show-qr="${escapeHtml(q.code)}" data-qr-user="${escapeHtml(q.username)}">QR Göster</button>
            <button class="btn btn-red btn-sm" data-del-qr="${escapeHtml(q.code)}">Sil</button>
          </td>
        </tr>`
      )
      .join("") || '<tr><td colspan="4" style="text-align:center;color:var(--muted);padding:20px;">Statik QR eklenmemiş.</td></tr>';
}
