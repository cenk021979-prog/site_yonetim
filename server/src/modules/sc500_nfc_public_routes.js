// SC500D F4c: Pasif NFC kapı etiketi için halka açık (kimliksiz) App Link / Universal Link
// ve tarayıcı yönlendirme uçları.
//   GET /.well-known/assetlinks.json
//   GET /.well-known/apple-app-site-association
//   GET /nfc/door?s=<site_code>&d=<door_id>&u=<local_uid>
//
// Bu uçlar sıfır sır taşır ve kapı AÇMAZ; yalnız işletim sistemi doğrulaması ve uygulama
// yüklü değilse bilgilendirme sayfası içindir.

import express from 'express';
import { createRateLimiter } from '../middlewares/rate_limiters.js';

export const sc500NfcPublicRouter = express.Router();

const nfcDoorLandingLimiter = createRateLimiter({
  windowMs: 60_000,
  maxRequests: 60,
  message: 'Çok fazla istek. Lütfen kısa süre sonra tekrar deneyin.',
});

const ANDROID_PACKAGE = 'tr.com.gudeteknoloji.siteyonetim';
const LOCAL_UID_RE = /^[0-9A-Z_-]{4,32}$/;
const POSITIVE_INT_RE = /^[1-9][0-9]{0,11}$/;

function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function parseFingerprints(raw) {
  return String(raw ?? '')
    .split(',')
    .map((item) => item.trim().toUpperCase())
    .filter((item) => /^[0-9A-F]{2}(:[0-9A-F]{2}){31}$/.test(item));
}

export function buildAssetLinksPayload(env = process.env) {
  const fingerprints = parseFingerprints(env.ANDROID_APP_LINK_SHA256);
  if (fingerprints.length === 0) {
    return [];
  }
  return [
    {
      relation: ['delegate_permission/common.handle_all_urls'],
      target: {
        namespace: 'android_app',
        package_name: ANDROID_PACKAGE,
        sha256_cert_fingerprints: fingerprints,
      },
    },
  ];
}

export function buildAppleAppSiteAssociationPayload(env = process.env) {
  const appId = String(env.IOS_APP_LINK_APP_ID ?? '').trim();
  const details = appId
    ? [
        {
          appIDs: [appId],
          components: [{ '/': '/nfc/door*' }],
        },
      ]
    : [];
  return {
    applinks: {
      apps: [],
      details,
    },
  };
}

sc500NfcPublicRouter.get('/.well-known/assetlinks.json', (_req, res) => {
  res.setHeader('Content-Type', 'application/json; charset=utf-8');
  res.setHeader('Cache-Control', 'public, max-age=3600');
  return res.status(200).json(buildAssetLinksPayload());
});

sc500NfcPublicRouter.get('/.well-known/apple-app-site-association', (_req, res) => {
  res.setHeader('Content-Type', 'application/json; charset=utf-8');
  res.setHeader('Cache-Control', 'public, max-age=3600');
  return res.status(200).json(buildAppleAppSiteAssociationPayload());
});

sc500NfcPublicRouter.get('/nfc/door', nfcDoorLandingLimiter, (req, res) => {
  const rawSite = String(req.query.s ?? '').trim();
  const rawDoor = String(req.query.d ?? '').trim();
  const rawUid = String(req.query.u ?? '').trim().toUpperCase();

  const siteOk = POSITIVE_INT_RE.test(rawSite);
  const doorOk = POSITIVE_INT_RE.test(rawDoor);
  const uidOk = rawUid.length === 0 || LOCAL_UID_RE.test(rawUid);
  const valid = siteOk && doorOk && uidOk;

  const deepLink = valid
    ? `sitekapi://open?siteCode=${encodeURIComponent(rawSite)}&doorId=${encodeURIComponent(rawDoor)}${rawUid ? `&uid=${encodeURIComponent(rawUid)}` : ''}`
    : '';
  const summaryHtml = valid
    ? `<p>Site Kodu: <strong>${escapeHtml(rawSite)}</strong> · Kapı #<strong>${escapeHtml(rawDoor)}</strong>${rawUid ? ` · Cihaz: <code>${escapeHtml(rawUid)}</code>` : ''}</p>
       <p><a class="btn" href="${escapeHtml(deepLink)}">Uygulamada Aç</a></p>`
    : '<p>Bu NFC kapı bağlantısı eksik veya geçersiz parametre içeriyor.</p>';

  res.setHeader('Content-Type', 'text/html; charset=utf-8');
  res.setHeader('Cache-Control', 'no-store');
  res.setHeader('X-Content-Type-Options', 'nosniff');
  res.setHeader('Referrer-Policy', 'no-referrer');
  res.setHeader(
    'Content-Security-Policy',
    "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
  );
  return res.status(200).send(`<!doctype html>
<html lang="tr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>Site Kapı NFC Girişi</title>
  <style>
    body{font-family:system-ui,-apple-system,sans-serif;background:#f4f6f9;color:#1b2430;margin:0;padding:24px;display:flex;justify-content:center}
    .card{max-width:420px;width:100%;background:#fff;border-radius:14px;padding:24px;box-shadow:0 6px 24px rgba(0,0,0,.08);text-align:center}
    h1{font-size:20px;margin:0 0 12px}
    p{font-size:14px;line-height:1.5;margin:10px 0}
    code{background:#eef2f7;padding:2px 6px;border-radius:6px;font-size:12px}
    .btn{display:inline-block;margin-top:8px;padding:12px 20px;border-radius:10px;background:#1d4ed8;color:#fff;text-decoration:none;font-weight:600}
    .btn.sec{background:#e2e8f0;color:#1e293b}
    .note{font-size:12px;color:#64748b;margin-top:18px}
  </style>
</head>
<body>
  <main class="card">
    <h1>Site Yönetim — NFC Kapı Girişi</h1>
    ${summaryHtml}
    <p><a class="btn sec" href="/download/app">Android Uygulamasını İndir</a></p>
    <p class="note">Bu etiket şifre veya yetki içermez. Kapıyı açmak için uygulamaya giriş yapmış ve ilgili kapıya yetkili olmanız gerekir.</p>
  </main>
</body>
</html>`);
});
