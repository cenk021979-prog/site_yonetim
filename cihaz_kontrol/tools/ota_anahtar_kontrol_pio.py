# -*- coding: utf-8 -*-
"""PlatformIO ON-DERLEME betigi (platformio.ini: extra_scripts = pre:tools/ota_anahtar_kontrol_pio.py).

include/ota_public_key.h hala YER TUTUCU ise derleme cikisina belirgin bir UYARI basar. Yer tutuculu bir firmware OTA ile kurulamaz
ve KURULDUGU cihaz da bir daha OTA ile guncellenemez (yer tutucuyu cihaz calisma zamaninda tanir, hicbir paketi kurmaz) - bu yuzden
yayin derlemesinde ortam degiskeni ile derleme DURDURULABILIR:

    SKP_OTA_ANAHTAR_ZORUNLU=1  pio run -e lolin_c3_mini       (yer tutucu varsa derleme HATA ile biter)

Betik yalniz okur ve yazdirir; baska hicbir sey yapmaz. Hata olursa derlemeyi ENGELLEMEZ (yalnizca bilgi basar), ancak zorunlu
modda (SKP_OTA_ANAHTAR_ZORUNLU=1) denetim yapilamazsa da derleme durur: sessizce gecmek yayin guvenligini zayiflatirdi.
Ayrinti: docs/OTA_IMZA_CIHAZ.md  |  Yayin sonrasi ikili denetimi: node cihaz_kontrol/tools/ota_anahtar.mjs kontrol <firmware.bin> <genel_anahtar>
"""
import os
import re
import sys

try:
    Import("env")  # noqa: F821  (PlatformIO/SCons tarafindan saglanir)
except Exception:  # betik PlatformIO disinda (ornegin test) calistirilirsa
    env = None

YER_TUTUCU = b"OTA-PUBLIC-KEY-NOT-SET-REPLACE!!"


def derlemeyi_durdur():
    if env is not None:
        env.Exit(1)  # SCons: derleme hata koduyla biter
    sys.exit(1)


def baslik_yolu():
    """cihaz_kontrol/platformio.ini ($PROJECT_DIR/include) ve depo kokundeki platformio.ini (include_dir = cihaz_kontrol/include) icin."""
    if env is None:
        return os.path.join(os.getcwd(), "include", "ota_public_key.h")
    include_dizini = env.subst("$PROJECT_INCLUDE_DIR")
    if include_dizini and os.path.isfile(os.path.join(include_dizini, "ota_public_key.h")):
        return os.path.join(include_dizini, "ota_public_key.h")
    return os.path.join(env.subst("$PROJECT_DIR"), "include", "ota_public_key.h")


def anahtar_baytlari(metin):
    """Basliktaki 0xNN sabitlerinden 32 bayt okur (yorum satirlari dahil sayilmaz)."""
    govde = "\n".join(s.split("//")[0] for s in metin.splitlines())
    dizi = re.search(r"OTA_IMZA_GENEL_ANAHTAR\s*\[\s*32\s*\]\s*=\s*\{(.*?)\}", govde, re.S)
    if not dizi:
        return None
    baytlar = re.findall(r"0x([0-9a-fA-F]{2})", dizi.group(1))
    if len(baytlar) != 32:
        return None
    return bytes(int(b, 16) for b in baytlar)


def kontrol():
    zorunlu = os.environ.get("SKP_OTA_ANAHTAR_ZORUNLU") == "1"
    yol = baslik_yolu()
    try:
        with open(yol, "r", encoding="utf-8") as f:
            metin = f.read()
    except OSError as exc:
        print(f"[OTA-IMZA UYARI] {yol} okunamadi: {exc}")
        if zorunlu:
            derlemeyi_durdur()
        return

    baytlar = anahtar_baytlari(metin)
    if baytlar is None:
        print(f"[OTA-IMZA UYARI] {yol} icinde gecerli OTA_IMZA_GENEL_ANAHTAR[32] bulunamadi.")
        if zorunlu:
            derlemeyi_durdur()
        return

    if baytlar == YER_TUTUCU:
        print("=" * 72)
        print("[OTA-IMZA UYARI] include/ota_public_key.h HALA YER TUTUCU!")
        print("Bu derleme OTA ile kurulamaz (fail-closed). Yayin oncesi:")
        print("  node cihaz_kontrol/tools/ota_anahtar.mjs yaz <genel_anahtar>")
        print("=" * 72)
        if zorunlu:
            print("[OTA-IMZA HATA] SKP_OTA_ANAHTAR_ZORUNLU=1 -> derleme durduruldu.")
            derlemeyi_durdur()


def post_bin_kontrol(target, source, env):  # noqa: ARG001
    zorunlu = os.environ.get("SKP_OTA_ANAHTAR_ZORUNLU") == "1"
    if not target:
        return
    bin_yolu = str(target[0])
    if not os.path.isfile(bin_yolu):
        return
    try:
        with open(bin_yolu, "rb") as f:
            veri = f.read()
    except OSError as exc:
        print(f"[OTA-IMZA UYARI] Ikili okunamadi ({bin_yolu}): {exc}")
        if zorunlu:
            derlemeyi_durdur()
        return
    if YER_TUTUCU in veri:
        print(f"[OTA-IMZA UYARI] {bin_yolu} icinde YER TUTUCU anahtar bulundu!")
        if zorunlu:
            print("[OTA-IMZA HATA] SKP_OTA_ANAHTAR_ZORUNLU=1 -> yayin ikilisi reddedildi.")
            derlemeyi_durdur()


kontrol()
if env is not None:
    env.AddPostAction("$BUILD_DIR/${PROGNAME}.bin", post_bin_kontrol)
