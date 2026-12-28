#!/usr/bin/env node
// Resmi updatePlatformConfig servisi üzerinden app.* sürüm ve mağaza bağlantısı ayarlarını günceller.
// Kullanım:
//   node scripts/set_app_release_config.mjs --latest-version 1.0.10 --android-url https://api.gudeteknoloji.com.tr/site_yonetim.apk [--min-version 1.0.0] [--ios-url https://...]
import 'dotenv/config';
import { pool } from '../src/db.js';
import { updatePlatformConfig } from '../src/modules/platform_config_service.js';

function parseArgs(argv) {
  const opts = {};
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--latest-version') opts.latest_version = argv[++i];
    else if (arg === '--min-version') opts.min_supported_version = argv[++i];
    else if (arg === '--android-url') opts.update_url_android = argv[++i];
    else if (arg === '--ios-url') opts.update_url_ios = argv[++i];
    else throw new Error(`Bilinmeyen arguman: ${arg}`);
  }
  return opts;
}

const app = parseArgs(process.argv.slice(2));
if (Object.keys(app).length === 0) {
  console.error('Kullanim: node scripts/set_app_release_config.mjs --latest-version <x.y.z> [--android-url <https://...>] [--min-version <x.y.z>] [--ios-url <https://...>]');
  process.exit(1);
}

try {
  const { config, changed } = await updatePlatformConfig({
    body: { app },
    actor: { id: 0, full_name: 'release-cli', role: 'super_user' },
  });
  console.log(JSON.stringify({ ok: true, changed, app: config.app }, null, 2));
} catch (error) {
  console.error(JSON.stringify({ ok: false, code: error?.code || 'ERROR', message: error?.message, extra: error?.extra }));
  process.exitCode = 1;
} finally {
  await pool.end();
}
