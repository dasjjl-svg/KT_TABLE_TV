#!/usr/bin/env bash
set -euo pipefail

PROJECT="${PROJECT_ROOT:?Set PROJECT_ROOT to your workspace root}"
WORK_HOST="$PROJECT/runtime/lineage-23.2/host/abi-linux-run02/work/ct1105-wifi-hal-20261130"
BT_WORK_HOST="$PROJECT/runtime/lineage-23.2/host/abi-linux-run02/work/ct1105-bt-hal-20261130"
OUT_HOST="$PROJECT/runtime/lineage-23.2/boot-ct1105-sb-bringup/wifi-hal-20261130"
SB_K="$PROJECT/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb"
AMP_DIR="$PROJECT/hardware/lineage-port/targets/android-16-tv/kernel/experimental-aiao-amp"
AIAO_DIR="$PROJECT/hardware/lineage-port/targets/android-16-tv/kernel/experimental-aiao"

mkdir -p "$WORK_HOST/src/amp/experimental-aiao-amp" "$WORK_HOST/src/amp/experimental-aiao" \
         "$WORK_HOST/src/amp/ct1105-sb/tools" "$OUT_HOST"

cp "$AMP_DIR/amp_core.c" "$AMP_DIR/amp_core.h" "$WORK_HOST/src/amp/experimental-aiao-amp/"
cp "$AIAO_DIR/dma_ring.h" "$WORK_HOST/src/amp/experimental-aiao/"
cp "$SB_K/tools/ct1105_amp_ctl.c" "$SB_K/tools/ct1105_wifi_vendor_hal.cpp" "$WORK_HOST/src/amp/ct1105-sb/tools/"
cp "$SB_K/drm_prime_crtc_auto.c" "$WORK_HOST/src/drm_prime_crtc_auto.c"

echo "[1/3] Building android.hardware.wifi-service (V3), wpa_supplicant (V4), wpa_cli, and ct1105_amp_ctl in Lima 'abi'..."
LIMA_HOME="$PROJECT/runtime/abi-linux/l" "$PROJECT/hardware/tooling/lima/bin/limactl" shell abi -- bash -s <<'GUEST_EOF'
set -euo pipefail
unset LANG LANGUAGE LC_CTYPE LC_NUMERIC LC_TIME LC_COLLATE LC_MONETARY LC_MESSAGES LC_PAPER LC_NAME LC_ADDRESS LC_TELEPHONE LC_MEASUREMENT LC_IDENTIFICATION || true
export LANG=C LC_ALL=C

W="/work/ct1105-wifi-hal-20261130"
BTW="/work/ct1105-bt-hal-20261130"
GCC_TC="/source/prebuilts/gcc/linux-x86/host/x86_64-linux-glibc2.17-4.8"
CLANG_DIR="/source/prebuilts/clang/host/linux-x86/clang-r563880c"
AIDL_BIN="/source/prebuilts/sdk/tools/linux/bin/aidl"
AIDL_LIB="/source/prebuilts/sdk/tools/linux/lib64"
SYS_EXT="/work/windows-systemimage-build-run04/system-extract/system"

export LD_LIBRARY_PATH="$GCC_TC/sysroot/usr/lib:$GCC_TC/x86_64-linux/lib64:$AIDL_LIB:$CLANG_DIR/lib"

rm -rf "$W/gen" "$W/obj" "$W/out" "$W/syslib" "$W/patched"
mkdir -p "$W/gen/src" "$W/gen/include" "$W/obj/wifi" "$W/obj/wpa" "$W/obj/cli" "$W/out" "$W/syslib" "$W/patched"

# 1. Stage ARM32 NDK CRT + real Android 16 system shared libraries
cp "$BTW/sysroot/usr/lib/arm-linux-androideabi/31/"*.so "$W/syslib/"
cp "$BTW/sysroot/usr/lib/arm-linux-androideabi/31/"*.o "$W/syslib/"
for lib in \
  libbinder_ndk.so liblog.so libc++.so \
  libbase.so libcutils.so libutils.so libnl.so libxml2.so \
  libwifi-system-iface.so libcrypto.so libssl.so \
  android.system.keystore2-V5-ndk.so android.hardware.security.keymint-V4-ndk.so; do
  cp "$SYS_EXT/lib/$lib" "$W/syslib/"
done

# 2. Generate NDK AIDL C++ sources & headers matching exact frozen Android 16 (202504) hashes!
gen_aidl_pkg() {
  local root="$1" ver="$2" hash="$3" hdr_only="$4"
  shift 4
  for f in "$root"/**/*.aidl "$root"/*/*/*.aidl "$root"/*/*/*/*.aidl "$root"/*/*/*/*/*.aidl; do
    [ -f "$f" ] || continue
    if [ "$hdr_only" = "1" ]; then
      "$AIDL_BIN" --lang=ndk --structured --stability=vintf -v "$ver" --hash="$hash" \
        "$@" -I "$root" -o "$W/gen/unused" -h "$W/gen/include" "$f"
    else
      "$AIDL_BIN" --lang=ndk --structured --stability=vintf -v "$ver" --hash="$hash" \
        "$@" -I "$root" -o "$W/gen/src" -h "$W/gen/include" "$f"
    fi
  done
}
shopt -s nullglob
mkdir -p "$W/gen/unused"

COMMON_V2="/source/hardware/interfaces/wifi/common/aidl/aidl_api/android.hardware.wifi.common/2"
WIFI_V3="/source/hardware/interfaces/wifi/aidl/aidl_api/android.hardware.wifi/3"
SUPP_V4="/source/hardware/interfaces/wifi/supplicant/aidl/aidl_api/android.hardware.wifi.supplicant/4"
SCLK_V1="/source/hardware/interfaces/security/secureclock/aidl/aidl_api/android.hardware.security.secureclock/1"
KM_V4="/source/hardware/interfaces/security/keymint/aidl/aidl_api/android.hardware.security.keymint/4"
KS2_V5="/source/system/hardware/interfaces/keystore2/aidl/aidl_api/android.system.keystore2/5"

PB_AIDL="/source/frameworks/native/aidl/binder"
gen_aidl_pkg "$COMMON_V2" 2 "$(cat "$COMMON_V2/.hash")" 0 -I "$PB_AIDL"
gen_aidl_pkg "$WIFI_V3"   3 "$(cat "$WIFI_V3/.hash")"   0 -I "$COMMON_V2" -I "$PB_AIDL"
gen_aidl_pkg "$SUPP_V4"   4 "$(cat "$SUPP_V4/.hash")"   0 -I "$COMMON_V2" -I "$PB_AIDL"
gen_aidl_pkg "$SCLK_V1"   1 "$(cat "$SCLK_V1/.hash")"   1
gen_aidl_pkg "$KM_V4"     4 "$(cat "$KM_V4/.hash")"     1 -I "$SCLK_V1"
gen_aidl_pkg "$KS2_V5"    5 "$(cat "$KS2_V5/.hash")"    1 -I "$KM_V4" -I "$SCLK_V1"

echo "[guest] Generated $(find "$W/gen/src" -name '*.cpp' | wc -l) AIDL C++ files."

# 3. Adapt the 2 trunk-only lines in wifi/aidl/default and wpa_supplicant/aidl/vendor to frozen V3/V4
cp -a /source/hardware/interfaces/wifi/aidl/default "$W/patched/wifi_hal"
python3 - "$W/patched/wifi_hal/aidl_struct_util.cpp" <<'PY'
from pathlib import Path
import sys
p = Path(sys.argv[1])
s = p.read_text()
assert "case NanBootstrappingMethod::BOOTSTRAPPING_NONE_MASK:" in s
s = s.replace(
    "        case NanBootstrappingMethod::BOOTSTRAPPING_NONE_MASK:\n"
    "            return NAN_PAIRING_BOOTSTRAPPING_NONE_MASK;\n",
    ""
)
assert "convertAidlBootstrappingMethodToLegacy(aidl_request.responseBootstrappingMethod);" in s
s = s.replace(
    "convertAidlBootstrappingMethodToLegacy(aidl_request.responseBootstrappingMethod);",
    "NAN_PAIRING_BOOTSTRAPPING_NONE_MASK;"
)
p.write_text(s)
PY

cp -a /source/external/wpa_supplicant_8/wpa_supplicant/aidl "$W/patched/wpa_aidl"
python3 - "$W/patched/wpa_aidl/vendor/supplicant.h" <<'PY'
from pathlib import Path
import sys
p = Path(sys.argv[1])
s = p.read_text()
assert "setCurrentUserIdentity(int32_t in_userId) override;" in s
p.write_text(s.replace("setCurrentUserIdentity(int32_t in_userId) override;", "setCurrentUserIdentity(int32_t in_userId);"))
PY

CXX_INC="$CLANG_DIR/android_libc++/platform/arm/include"
COMMON_CXX_FLAGS=(
  --target=armv7a-linux-androideabi36
  --sysroot="$BTW/sysroot"
  -B"$W/syslib"
  -march=armv7-a -mthumb -mfpu=neon
  -Oz -fPIE
  -nostdinc++
  -isystem "$CXX_INC"
  -isystem "$CLANG_DIR/include/c++/v1"
  -DANDROID -D__ANDROID_VENDOR__
  -I"$W/gen/include"
  -I"/source/frameworks/native/libs/binder/ndk/include_cpp"
  -I"/source/frameworks/native/libs/binder/ndk/include_ndk"
  -I"/source/frameworks/native/libs/binder/ndk/include_platform"
  -I"/source/system/logging/liblog/include"
  -I"/source/system/libbase/include"
  -I"/source/system/core/libcutils/include"
  -I"/source/system/core/libutils/include"
  -I"/source/system/core/libsystem/include"
)

# 4. Build android.hardware.wifi-service (V3)
echo "[guest] Compiling android.hardware.wifi-service (V3)..."
WIFI_HAL_SRCS=(
  "$W/patched/wifi_hal/"*.cpp
  /source/frameworks/opt/net/wifi/libwifi_hal/wifi_hal_common.cpp
  "$W/src/amp/ct1105-sb/tools/ct1105_wifi_vendor_hal.cpp"
  /source/frameworks/opt/net/wifi/libwifi_hal/driver_tool.cpp
  /source/frameworks/opt/net/wifi/libwifi_hal/hal_tool.cpp
  "$W/gen/src/android/hardware/wifi/common/"*.cpp
  "$W/gen/src/android/hardware/wifi/"*.cpp
)

idx=0
pids=()
for src in "${WIFI_HAL_SRCS[@]}"; do
  [ -f "$src" ] || continue
  obj="$W/obj/wifi/${idx}_$(basename "$src").o"
  idx=$((idx + 1))
  "$CLANG_DIR/bin/clang++" "${COMMON_CXX_FLAGS[@]}" -std=c++20 \
    -Wno-unused-parameter -Wno-implicit-fallthrough -Wno-deprecated-declarations \
    -DWIFI_DRIVER_FW_PATH_PARAM="\"/sys/module/wlan/parameters/fwpath\"" \
    -I"$W/patched/wifi_hal" \
    -I"/source/frameworks/opt/net/wifi/libwifi_hal/include" \
    -I"/source/frameworks/opt/net/wifi/libwifi_system_iface/include" \
    -I"/source/hardware/interfaces/wifi/legacy_headers/include" \
    -I"/source/hardware/libhardware_legacy/include" \
    -I"/source/external/libnl/include" \
    -I"/source/external/libxml2/include" \
    -c "$src" -o "$obj" &
  pids+=($!)
  if [ "${#pids[@]}" -ge 8 ]; then
    for p in "${pids[@]}"; do wait "$p"; done
    pids=()
  fi
done
for p in "${pids[@]}"; do wait "$p"; done

"$CLANG_DIR/bin/clang++" \
  --target=armv7a-linux-androideabi36 --sysroot="$BTW/sysroot" -B"$W/syslib" \
  -march=armv7-a -mthumb -mfpu=neon -pie -nostdlib++ \
  -L"$W/syslib" -Wl,--gc-sections,-s,--build-id=sha1,--export-dynamic-symbol=init_wifi_vendor_hal_func_table,--allow-shlib-undefined \
  "$W/obj/wifi/"*.o \
  -lc++ -lbase -lbinder_ndk -lcutils -llog -lnl -lutils -lwifi-system-iface -lxml2 -lc -lm -ldl \
  -o "$W/out/android.hardware.wifi-service"

echo "=== android.hardware.wifi-service NEEDED & exported vendor HAL entry ==="
"$CLANG_DIR/bin/llvm-readelf" -h -d "$W/out/android.hardware.wifi-service" | grep -E "Class:|Machine:|NEEDED"
"$CLANG_DIR/bin/llvm-nm" -D "$W/out/android.hardware.wifi-service" | grep -E " T init_wifi_vendor_hal_func_table$"

# 5. Build wpa_supplicant (V4) + wpa_cli
echo "[guest] Compiling wpa_supplicant (V4) + wpa_cli..."
WPA_ROOT="/source/external/wpa_supplicant_8"
WPA_DIR="$WPA_ROOT/wpa_supplicant"

WPA_CFLAGS=(
  --target=armv7a-linux-androideabi36
  --sysroot="$BTW/sysroot"
  -B"$W/syslib"
  -march=armv7-a -mthumb -mfpu=neon -mabi=aapcs-linux
  -Oz -fPIE
  -DANDROID -DANDROID_LOG_NAME="\"wpa_supplicant\"" -DANDROID_P2P -DANDROID_LIB_STUB
  -DCONFIG_ACS -DCONFIG_AIDL -DCONFIG_ANDROID_LOG -DCONFIG_AP -DCONFIG_BACKEND_FILE
  -DCONFIG_CTRL_IFACE -DCONFIG_CTRL_IFACE_AIDL
  -DCONFIG_CTRL_IFACE_CLIENT_DIR="\"/data/vendor/wifi/wpa/sockets\""
  -DCONFIG_CTRL_IFACE_DIR="\"/data/vendor/wifi/wpa/sockets\""
  -DCONFIG_CTRL_IFACE_UNIX -DCONFIG_DPP -DCONFIG_DPP2
  -DCONFIG_DRIVER_NL80211 -DCONFIG_DRIVER_NL80211_QCA
  -DCONFIG_ECC -DCONFIG_ERP -DCONFIG_FILS -DCONFIG_GAS -DCONFIG_GAS_SERVER
  -DCONFIG_HMAC_SHA256_KDF -DCONFIG_HMAC_SHA384_KDF -DCONFIG_HMAC_SHA512_KDF
  -DCONFIG_HS20 -DCONFIG_IEEE80211AC -DCONFIG_IEEE80211R -DCONFIG_INTERWORKING
  -DCONFIG_IPV6 -DCONFIG_JSON -DCONFIG_MBO -DCONFIG_NAN_USD
  -DCONFIG_NO_ACCOUNTING -DCONFIG_NO_RADIUS -DCONFIG_NO_RANDOM_POOL -DCONFIG_NO_ROAMING -DCONFIG_NO_VLAN
  -DCONFIG_OFFCHANNEL -DCONFIG_OWE -DCONFIG_P2P -DCONFIG_PASN -DCONFIG_PTKSA_CACHE
  -DCONFIG_SAE -DCONFIG_SAE_PK -DCONFIG_SHA256 -DCONFIG_SHA384 -DCONFIG_SHA512
  -DCONFIG_SMARTCARD -DCONFIG_SME -DCONFIG_SUITEB -DCONFIG_SUITEB192 -DCONFIG_TDLS
  -DCONFIG_WEP -DCONFIG_WIFI_DISPLAY -DCONFIG_WNM
  -DCONFIG_WPA_CLI_HISTORY_DIR="\"/data/vendor/wifi/wpa\""
  -DCONFIG_WPS -DCONFIG_WPS_ER -DCONFIG_WPS_NFC -DCONFIG_WPS_OOB -DCONFIG_WPS_UPNP
  -DCRYPTO_RSA_OAEP_SHA256
  -DEAP_AKA -DEAP_AKA_PRIME -DEAP_GTC -DEAP_LEAP -DEAP_MD5 -DEAP_MSCHAPv2
  -DEAP_OTP -DEAP_PEAP -DEAP_PWD -DEAP_SERVER -DEAP_SERVER_IDENTITY -DEAP_SERVER_WSC
  -DEAP_SIM -DEAP_TLS -DEAP_TLSV1_3 -DEAP_TLS_OPENSSL -DEAP_TTLS -DEAP_WSC
  -DIEEE8021X_EAPOL -DNEED_AP_MLME -DPKCS12_FUNCS
  -DTLS_DEFAULT_CIPHERS="\"DEFAULT:!EXP:!LOW\"" -DWPA_IGNORE_CONFIG_ERRORS
  -Wno-unused-parameter -Wno-unused-variable -Wno-unused-function -Wno-sign-compare
  -Wno-parentheses-equality -Wno-macro-redefined -Wno-incompatible-pointer-types
  -Wno-incompatible-pointer-types-discards-qualifiers -Wno-sometimes-uninitialized
  -Wno-deprecated-declarations
  -I"$WPA_DIR" -I"$WPA_ROOT/src" -I"$WPA_ROOT/src/common" -I"$WPA_ROOT/src/drivers"
  -I"$WPA_ROOT/src/eap_common" -I"$WPA_ROOT/src/eap_peer" -I"$WPA_ROOT/src/eap_server"
  -I"$WPA_ROOT/src/eapol_supp" -I"$WPA_ROOT/src/l2_packet" -I"$WPA_ROOT/src/pasn"
  -I"$WPA_ROOT/src/radius" -I"$WPA_ROOT/src/rsn_supp" -I"$WPA_ROOT/src/tls"
  -I"$WPA_ROOT/src/utils" -I"$WPA_ROOT/src/wps" -I"$W/patched/wpa_aidl"
  -I"/source/external/libnl/include"
  -I"/source/external/boringssl/src/include"
  -I"/source/system/security/keystore/include"
  -I"/source/system/logging/liblog/include"
  -I"/source/system/core/libcutils/include"
)

WPA_C_REL=(
  ap.c bss.c bssid_ignore.c config.c config_file.c ctrl_iface.c ctrl_iface_unix.c
  dpp_supplicant.c eap_register.c events.c gas_query.c hs20_supplicant.c interworking.c
  main.c mbo.c nan_usd.c notify.c offchannel.c op_classes.c p2p_supplicant.c p2p_supplicant_sd.c
  pasn_supplicant.c robust_av.c rrm.c scan.c sme.c twt.c wifi_display.c wmm_ac.c wnm_sta.c
  wpa_supplicant.c wpas_glue.c wps_supplicant.c
  ../src/ap/acs.c ../src/ap/ap_config.c ../src/ap/ap_drv_ops.c ../src/ap/ap_list.c
  ../src/ap/ap_mlme.c ../src/ap/authsrv.c ../src/ap/beacon.c ../src/ap/bss_load.c
  ../src/ap/comeback_token.c ../src/ap/ctrl_iface_ap.c ../src/ap/dfs.c ../src/ap/dpp_hostapd.c
  ../src/ap/drv_callbacks.c ../src/ap/eap_user_db.c ../src/ap/fils_hlp.c ../src/ap/gas_query_ap.c
  ../src/ap/gas_serv.c ../src/ap/hostapd.c ../src/ap/hs20.c ../src/ap/hw_features.c
  ../src/ap/ieee802_11.c ../src/ap/ieee802_11_auth.c ../src/ap/ieee802_11_ht.c
  ../src/ap/ieee802_11_shared.c ../src/ap/ieee802_11_vht.c ../src/ap/ieee802_1x.c
  ../src/ap/mbo_ap.c ../src/ap/nan_usd_ap.c ../src/ap/neighbor_db.c ../src/ap/p2p_hostapd.c
  ../src/ap/pmksa_cache_auth.c ../src/ap/rrm.c ../src/ap/sta_info.c
  ../src/ap/tkip_countermeasures.c ../src/ap/utils.c ../src/ap/wmm.c ../src/ap/wpa_auth.c
  ../src/ap/wpa_auth_glue.c ../src/ap/wpa_auth_ie.c ../src/ap/wps_hostapd.c
  ../src/common/ctrl_iface_common.c ../src/common/dpp.c ../src/common/dpp_auth.c
  ../src/common/dpp_backup.c ../src/common/dpp_crypto.c ../src/common/dpp_pkex.c
  ../src/common/dpp_reconfig.c ../src/common/dpp_tcp.c ../src/common/dragonfly.c
  ../src/common/gas.c ../src/common/gas_server.c ../src/common/hw_features_common.c
  ../src/common/ieee802_11_common.c ../src/common/nan_de.c ../src/common/ptksa_cache.c
  ../src/common/sae.c ../src/common/sae_pk.c ../src/common/wpa_common.c
  ../src/crypto/aes-ctr.c ../src/crypto/aes-siv.c ../src/crypto/crypto_openssl.c
  ../src/crypto/dh_groups.c ../src/crypto/fips_prf_openssl.c ../src/crypto/ms_funcs.c
  ../src/crypto/sha1-prf.c ../src/crypto/sha1-tlsprf.c ../src/crypto/sha256-kdf.c
  ../src/crypto/sha256-prf.c ../src/crypto/sha256-tlsprf.c ../src/crypto/sha384-kdf.c
  ../src/crypto/sha384-prf.c ../src/crypto/sha512-kdf.c ../src/crypto/sha512-prf.c
  ../src/crypto/tls_openssl.c ../src/crypto/tls_openssl_ocsp.c
  ../src/drivers/driver_common.c ../src/drivers/driver_nl80211.c
  ../src/drivers/driver_nl80211_android.c ../src/drivers/driver_nl80211_capa.c
  ../src/drivers/driver_nl80211_event.c ../src/drivers/driver_nl80211_monitor.c
  ../src/drivers/driver_nl80211_scan.c ../src/drivers/drivers.c ../src/drivers/linux_ioctl.c
  ../src/drivers/netlink.c ../src/drivers/rfkill.c
  ../src/eap_common/chap.c ../src/eap_common/eap_common.c ../src/eap_common/eap_peap_common.c
  ../src/eap_common/eap_pwd_common.c ../src/eap_common/eap_sim_common.c ../src/eap_common/eap_wsc_common.c
  ../src/eap_peer/eap.c ../src/eap_peer/eap_aka.c ../src/eap_peer/eap_gtc.c ../src/eap_peer/eap_leap.c
  ../src/eap_peer/eap_md5.c ../src/eap_peer/eap_methods.c ../src/eap_peer/eap_mschapv2.c
  ../src/eap_peer/eap_otp.c ../src/eap_peer/eap_peap.c ../src/eap_peer/eap_pwd.c
  ../src/eap_peer/eap_sim.c ../src/eap_peer/eap_tls.c ../src/eap_peer/eap_tls_common.c
  ../src/eap_peer/eap_ttls.c ../src/eap_peer/eap_wsc.c ../src/eap_peer/mschapv2.c
  ../src/eap_server/eap_server.c ../src/eap_server/eap_server_identity.c
  ../src/eap_server/eap_server_methods.c ../src/eap_server/eap_server_wsc.c
  ../src/eapol_auth/eapol_auth_sm.c ../src/eapol_supp/eapol_supp_sm.c
  ../src/l2_packet/l2_packet_linux.c
  ../src/p2p/p2p.c ../src/p2p/p2p_build.c ../src/p2p/p2p_dev_disc.c ../src/p2p/p2p_go_neg.c
  ../src/p2p/p2p_group.c ../src/p2p/p2p_invitation.c ../src/p2p/p2p_parse.c ../src/p2p/p2p_pd.c
  ../src/p2p/p2p_sd.c ../src/p2p/p2p_utils.c
  ../src/pasn/pasn_common.c ../src/pasn/pasn_initiator.c ../src/pasn/pasn_responder.c
  ../src/rsn_supp/pmksa_cache.c ../src/rsn_supp/preauth.c ../src/rsn_supp/tdls.c
  ../src/rsn_supp/wpa.c ../src/rsn_supp/wpa_ft.c ../src/rsn_supp/wpa_ie.c
  ../src/tls/asn1.c
  ../src/utils/base64.c ../src/utils/bitfield.c ../src/utils/common.c ../src/utils/config.c
  ../src/utils/crc32.c ../src/utils/eloop.c ../src/utils/ip_addr.c ../src/utils/json.c
  ../src/utils/os_unix.c ../src/utils/radiotap.c ../src/utils/uuid.c ../src/utils/wpa_debug.c
  ../src/utils/wpabuf.c
  ../src/wps/http_client.c ../src/wps/http_server.c ../src/wps/httpread.c ../src/wps/ndef.c
  ../src/wps/upnp_xml.c ../src/wps/wps.c ../src/wps/wps_attr_build.c ../src/wps/wps_attr_parse.c
  ../src/wps/wps_attr_process.c ../src/wps/wps_common.c ../src/wps/wps_dev_attr.c
  ../src/wps/wps_enrollee.c ../src/wps/wps_er.c ../src/wps/wps_er_ssdp.c
  ../src/wps/wps_registrar.c ../src/wps/wps_upnp.c ../src/wps/wps_upnp_ap.c
  ../src/wps/wps_upnp_event.c ../src/wps/wps_upnp_ssdp.c ../src/wps/wps_upnp_web.c
)

idx=0
for rel in "${WPA_C_REL[@]}"; do
  src="$WPA_DIR/$rel"
  obj="$W/obj/wpa/c_${idx}_$(basename "$rel").o"
  idx=$((idx + 1))
  "$CLANG_DIR/bin/clang" "${WPA_CFLAGS[@]}" -c "$src" -o "$obj" &
  if [ $((idx % 12)) -eq 0 ]; then wait; fi
done
wait

WPA_CXX_SRCS=(
  "$W/patched/wpa_aidl/vendor/"*.cpp
  /source/system/security/keystore-engine/android_engine.cpp
  /source/system/security/keystore-engine/keystore2_engine.cpp
  "$W/gen/src/android/hardware/wifi/common/"*.cpp
  "$W/gen/src/android/hardware/wifi/supplicant/"*.cpp
)

idx=0
for src in "${WPA_CXX_SRCS[@]}"; do
  [ -f "$src" ] || continue
  obj="$W/obj/wpa/cxx_${idx}_$(basename "$src").o"
  idx=$((idx + 1))
  "$CLANG_DIR/bin/clang++" "${COMMON_CXX_FLAGS[@]}" "${WPA_CFLAGS[@]}" -std=c++20 \
    -Wno-unused-private-field -Wno-inconsistent-missing-override \
    -I"/source/system/security/keystore-engine" \
    -c "$src" -o "$obj" &
  if [ $((idx % 8)) -eq 0 ]; then wait; fi
done
wait

"$CLANG_DIR/bin/clang++" \
  --target=armv7a-linux-androideabi36 --sysroot="$BTW/sysroot" -B"$W/syslib" \
  -march=armv7-a -mthumb -mfpu=neon -pie -nostdlib++ \
  -L"$W/syslib" -Wl,--gc-sections,-s,--build-id=sha1,--allow-shlib-undefined \
  "$W/obj/wpa/"*.o \
  -lc++ -lbase -lbinder_ndk -lcutils -llog -lnl -lutils -lcrypto -lssl \
  -l:android.system.keystore2-V5-ndk.so -l:android.hardware.security.keymint-V4-ndk.so \
  -lc -lm -ldl \
  -o "$W/out/wpa_supplicant"

echo "=== wpa_supplicant NEEDED ==="
"$CLANG_DIR/bin/llvm-readelf" -h -d "$W/out/wpa_supplicant" | grep -E "Class:|Machine:|NEEDED"

# wpa_cli
CLI_REL=(
  wpa_cli.c ../src/common/cli.c ../src/common/wpa_ctrl.c
  ../src/utils/common.c ../src/utils/edit.c ../src/utils/eloop.c
  ../src/utils/os_unix.c ../src/utils/wpa_debug.c
)
idx=0
for rel in "${CLI_REL[@]}"; do
  "$CLANG_DIR/bin/clang" "${WPA_CFLAGS[@]}" -c "$WPA_DIR/$rel" -o "$W/obj/cli/${idx}.o"
  idx=$((idx + 1))
done
"$CLANG_DIR/bin/clang" \
  --target=armv7a-linux-androideabi36 --sysroot="$BTW/sysroot" -B"$W/syslib" \
  -march=armv7-a -mthumb -mfpu=neon -pie \
  -L"$W/syslib" -Wl,--gc-sections,-s,--build-id=sha1,--allow-shlib-undefined \
  "$W/obj/cli/"*.o -lcutils -llog -lc -lm -ldl -o "$W/out/wpa_cli"

# 6. Build static AArch64 ct1105_amp_ctl (using native Ubuntu aarch64 gcc/clang static libc or ARM32 bionic)
# Build ARM32 Bionic PIE ct1105_amp_ctl so it uses zero extra space and runs natively on Android!
"$CLANG_DIR/bin/clang" \
  --target=armv7a-linux-androideabi36 --sysroot="$BTW/sysroot" -B"$W/syslib" \
  -march=armv7-a -mthumb -mfpu=neon -Oz -fPIE -pie \
  -Wall -Wextra -Werror \
  -L"$W/syslib" -Wl,--gc-sections,-s,--build-id=sha1 \
  "$W/src/amp/ct1105-sb/tools/ct1105_amp_ctl.c" \
  "$W/src/amp/experimental-aiao-amp/amp_core.c" \
  -lc -o "$W/out/ct1105_amp_ctl"

# 7. Build freestanding AArch64 drm_prime_crtc_auto
"$CLANG_DIR/bin/clang" \
  --target=aarch64-linux-gnu \
  -Oz -ffreestanding -fno-stack-protector -fno-asynchronous-unwind-tables \
  -nostdlib -static -Wl,--build-id=none,-s,-z,max-page-size=4096 \
  -I"$BTW/sysroot/usr/include" -I"/tmp/ct1105-kbuild-mnt/ack/common/include/uapi" \
  "$W/src/drm_prime_crtc_auto.c" \
  -o "$W/out/drm_prime_crtc_auto"

echo "=== Built outputs ==="
ls -lh "$W/out/"
GUEST_EOF

echo "[2/3] Copying built Wi-Fi HAL, wpa_supplicant, wpa_cli, and ct1105_amp_ctl to $OUT_HOST..."
cp "$WORK_HOST/out/"* "$OUT_HOST/"
chmod 0755 "$OUT_HOST/android.hardware.wifi-service" "$OUT_HOST/wpa_supplicant" "$OUT_HOST/wpa_cli" "$OUT_HOST/ct1105_amp_ctl"
ls -lh "$OUT_HOST/"
shasum -a 256 "$OUT_HOST/android.hardware.wifi-service" "$OUT_HOST/wpa_supplicant" "$OUT_HOST/wpa_cli" "$OUT_HOST/ct1105_amp_ctl"
echo "[DONE] Built Android 16 Wi-Fi HAL + wpa_supplicant + wpa_cli + ct1105_amp_ctl cleanly!"
