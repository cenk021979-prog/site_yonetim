// Parolası YÖNETİMCE (yeniden) verilen hesabın eski parolayla edinilmiş JWT DIŞI erişiminin kapatılması.
//
// Neden ortak: apartment_service.resetApartmentPin (daire PIN'i) ve people_service (kişi hesabı / geçici parola) AYNI kuralı uygular. Parola özeti
// değişince açık oturumlar (JWT `pv`) ve güvenilir cihaz belirteçleri zaten geçersizleşir; ama misafir geçişleri, kapı karekod belirteçleri ve telefon
// bildirimi kayıtları parolaya bağlı değildir ve eski parolayı bilen biri tarafından edinilmiş olabilir. Bu işlev bunları AYNI işlemde kapatır.
//
// Çağıran: açık transaction'daki `client`. Giriş kilitlerinin açılması (clearAccountLocks) COMMIT'ten SONRA çağıranın işidir (bellek içi).
// Kilit sırası: users -> misafir geçişi / karekod / bildirim (resetApartmentPin ile aynı).

import { deletePushDataForUser } from './push_devices.js';

/**
 * @param {{ query: Function }} client açık transaction'daki bağlantı
 * @param {number|string} userCode hesabın user_code değeri
 * @returns {Promise<{ guest_passes: number, qr_tokens: number, push_devices: number, push_outbox: number }>} kapanan erişim SAYILARI
 */
export async function revokeCredentialAccess(client, userCode) {
  const guestPasses = await client.query(
    `UPDATE guest_passes SET is_active = FALSE WHERE created_by_user_code = $1 AND is_active = TRUE`,
    [userCode],
  );
  const qrTokens = await client.query(
    `UPDATE qr_access_tokens SET is_active = FALSE, revoked_at = NOW() WHERE user_code = $1 AND is_active = TRUE AND revoked_at IS NULL`,
    [userCode],
  );
  const push = await deletePushDataForUser(client, userCode);
  let sc500Revoked = 0;
  const sc500Sp = 'sc500_cred_rev';
  let sc500SpActive = false;
  try {
    const { isModuleActiveOnPlatform } = await import('./platform_modules_schema.js');
    if (await isModuleActiveOnPlatform('sc500_access')) {
      const { pool } = await import('../db.js');
      if (client !== pool) {
        await client.query(`SAVEPOINT ${sc500Sp}`);
        sc500SpActive = true;
      }
      const { revokeSc500AccessForUser } = await import('./sc500_access_service.js');
      const res = await revokeSc500AccessForUser(client, { userCode, anonymize: false });
      sc500Revoked = res.revokedEnrollments;
      if (sc500SpActive) {
        await client.query(`RELEASE SAVEPOINT ${sc500Sp}`);
        sc500SpActive = false;
      }
    }
  } catch (error) {
    if (sc500SpActive) {
      await client.query(`ROLLBACK TO SAVEPOINT ${sc500Sp}`).catch(() => {});
      await client.query(`RELEASE SAVEPOINT ${sc500Sp}`).catch(() => {});
    }
    console.error('[credential_revocation] SC500D iptali basarisiz:', error?.code || error?.name || 'error');
  }
  return {
    guest_passes: Number(guestPasses?.rowCount ?? 0),
    qr_tokens: Number(qrTokens?.rowCount ?? 0),
    push_devices: Number(push?.devices ?? 0),
    push_outbox: Number(push?.outbox ?? 0),
    ...(sc500Revoked > 0 ? { sc500_enrollments: sc500Revoked } : {}),
  };
}
