#!/usr/bin/env bash
# macOS (ve Linux) üzerinden Web + Android APK (mağazasız) atomik canlı yayın betiği.
# Mac üzerinde Windows .exe derlenemediği için canlıdaki site_yonetim_windows.zip ve
# windows_version.json dosyalarını SİLMEZ, yeni staging dizinine koruyarak taşır.
#
# Kullanım (depo kökünden):
#   bash deploy/macos_release.sh
#   VPS_HOST=salihceylan@178.210.161.55 VPS_PORT=22 bash deploy/macos_release.sh
set -euo pipefail

VPS_HOST="${VPS_HOST:-salihceylan@178.210.161.55}"
VPS_PORT="${VPS_PORT:-22}"
SSH_OPTS=(-o BatchMode=yes -o PreferredAuthentications=publickey -o IdentitiesOnly=yes -p "$VPS_PORT")
SCP_OPTS=(-o BatchMode=yes -o PreferredAuthentications=publickey -o IdentitiesOnly=yes -P "$VPS_PORT")
API_BASE="${API_BASE:-https://api.gudeteknoloji.com.tr}"
WEB_ROOT="/var/www/site_kapi_kontrol/build/web"
SRV_ROOT="/var/www/site_kapi_kontrol/server"

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

VERSION_RAW="$(awk -F': *' '/^version:/{print $2; exit}' pubspec.yaml | tr -d '[:space:]')"
VERSION="${VERSION_RAW%%+*}"
BUILD_NUM="${VERSION_RAW#*+}"
if [[ -z "$VERSION" || -z "$BUILD_NUM" || "$VERSION" == "$BUILD_NUM" ]]; then
  echo "HATA: pubspec.yaml version satiri okunamadi: $VERSION_RAW" >&2
  exit 1
fi
TAG="${VERSION//./_}_${BUILD_NUM}"
echo "=== Yayin basliyor: ${VERSION}+${BUILD_NUM} ==="

echo "=== 1. Web release derleniyor ==="
flutter build web --release --no-tree-shake-icons

echo "=== 2. Android APK release derleniyor ==="
flutter build apk --release

APK_SRC="$ROOT_DIR/build/app/outputs/flutter-apk/app-release.apk"
APK_DST="$ROOT_DIR/build/web/site_yonetim.apk"

echo "=== 3. APK imzasi dogrulaniyor (apksigner) ==="
SDK_DIR="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Library/Android/sdk}}"
APKSIGNER="$(find "$SDK_DIR/build-tools" -name apksigner 2>/dev/null | sort -V | tail -n 1 || true)"
if [[ -z "$APKSIGNER" ]]; then
  echo "HATA: apksigner bulunamadi ($SDK_DIR/build-tools)." >&2
  exit 1
fi
"$APKSIGNER" verify --verbose "$APK_SRC" | head -n 12

cp -f "$APK_SRC" "$APK_DST"
APK_SHA256="$(shasum -a 256 "$APK_DST" | awk '{print $1}')"
APK_SIZE="$(wc -c < "$APK_DST" | tr -d ' ')"
RELEASE_DATE="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"

echo "=== 4. BOM'suz android_version.json yaziliyor ==="
python3 - <<PY
import json
from pathlib import Path
meta = {
    "version": "${VERSION}",
    "build_number": int("${BUILD_NUM}"),
    "download_url": "/site_yonetim.apk",
    "mandatory": False,
    "release_date": "${RELEASE_DATE}",
    "sha256": "${APK_SHA256}",
    "size_bytes": int("${APK_SIZE}"),
    "notes": "macOS uzerinden yayinlanan Web + Android ${VERSION}+${BUILD_NUM} surumu",
}
Path("build/web/android_version.json").write_text(
    json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)
PY

echo "=== 5. AppleDouble olmadan arsivlenip VPS'e yukleniyor ==="
TAR_TMP="$(mktemp -t "site_web_${TAG}.XXXXXX.tgz")"
trap 'rm -f "$TAR_TMP"' EXIT
# macOS BSD tar AppleDouble (._*) dosyalari uretmesin; --force-local kullanilmaz.
COPYFILE_DISABLE=1 tar -czf "$TAR_TMP" -C "$ROOT_DIR/build/web" .
scp "${SCP_OPTS[@]}" "$TAR_TMP" "${VPS_HOST}:/home/salihceylan/site_web_${TAG}.tgz"

echo "=== 6. VPS'te Windows paketlerini koruyarak atomik degisim ve dogrulama ==="
ssh "${SSH_OPTS[@]}" "$VPS_HOST" bash -s -- "$TAG" "$VERSION" "$BUILD_NUM" "$APK_SHA256" "$APK_SIZE" "$API_BASE" "$WEB_ROOT" "$SRV_ROOT" <<'REMOTE'
set -euo pipefail
TAG="$1"; VERSION="$2"; BUILD_NUM="$3"; APK_SHA256="$4"; APK_SIZE="$5"; API_BASE="$6"; WEB_ROOT="$7"; SRV_ROOT="$8"
STAGE="/var/www/site_kapi_kontrol/build/web_stage_${TAG}"
PREV="/var/www/site_kapi_kontrol/build/web_prev_${TAG}"
ARCHIVE="/home/salihceylan/site_web_${TAG}.tgz"

rm -rf "$STAGE"
mkdir -p "$STAGE"
tar xzf "$ARCHIVE" -C "$STAGE"
rm -f "$ARCHIVE"

# Mac'te Windows derlenmedigi icin mevcut canli Windows indirmelerini koru.
for f in site_yonetim_windows.zip windows_version.json; do
  if [[ -f "$WEB_ROOT/$f" && ! -f "$STAGE/$f" ]]; then
    cp -p "$WEB_ROOT/$f" "$STAGE/$f"
    echo "KORUNDU: $f"
  fi
done

rm -rf "$PREV"
mv "$WEB_ROOT" "$PREV"
mv "$STAGE" "$WEB_ROOT"

cd "$SRV_ROOT"
node scripts/set_app_release_config.mjs \
  --latest-version "$VERSION" \
  --android-url "${API_BASE}/site_yonetim.apk" \
  --ios-url "${API_BASE}/"

echo "HEALTH=$(curl -fsS "${API_BASE}/health")"
echo "APP_CONFIG=$(curl -fsS "${API_BASE}/public/app-config")"
echo "WEB_CODE=$(curl -s -o /dev/null -w '%{http_code}' "${API_BASE}/")"
echo "ANDROID_VER=$(curl -fsS "${API_BASE}/api/android/version")"
curl -sI "${API_BASE}/site_yonetim.apk" | grep -iE 'HTTP/|content-length|accept-ranges'
echo "APK_RANGE=$(curl -s -r 0-1023 -o /dev/null -w '%{http_code}:%{size_download}' "${API_BASE}/site_yonetim.apk")"
REMOTE_SHA="$(sha256sum "$WEB_ROOT/site_yonetim.apk" | awk '{print $1}')"
echo "APK_SHA256_LOCAL=$APK_SHA256"
echo "APK_SHA256_REMOTE=$REMOTE_SHA"
[[ "$REMOTE_SHA" == "$APK_SHA256" ]]
echo "MACOS_RELEASE_OK (${VERSION}+${BUILD_NUM}, size=${APK_SIZE})"
REMOTE
