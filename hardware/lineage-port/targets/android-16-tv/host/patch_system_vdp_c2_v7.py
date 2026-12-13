#!/usr/bin/env python3
"""Patch pinned inline init/fstab/vintf extents in system.raw.img for v7 (Native VDP KMS + Vendor Codec2 V1 + GPU + Audio + Lights + Wi-Fi + BT)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import subprocess

ROOT = Path(__file__).resolve().parents[5]
DEFAULT_IMAGE = ROOT / "runtime/lineage-23.2/boot-ct1105-sb-bringup/system.raw.img"
FSCK = ROOT / "hardware/tooling/erofs-utils-1.8.3-macos/fsck.erofs"

ORIGINAL_SHA256 = "0e9daa94d58ce7eca50c67a502902e1e018a7e2eae05d3e5fbdba49cd3b73486"
IMAGE_BYTES = 721108992
INODE_BYTES = 80

OMX_RC_OFFSET = 580165360
OMX_RC_BYTES = 207
OMX_RC_SHA256 = "f8dd06372d75926597d33938106df9e0133de77cad74c5d8ba53befacfc14c17"
OMX_RC_INODE_SHA256 = "cd3b524f60554e5e8a387aac0464683abd1e34eaf8982069046b080b71903ef8"

CAS_RC_OFFSET = 581377776
CAS_RC_BYTES = 210
CAS_RC_SHA256 = "317df75c18f6232a7094d538395a9a8184ee85ba2905d29be7e1db3763a0d9d8"
CAS_RC_INODE_SHA256 = "dc86662c8e00bdc9a92db24e4848e578ae3e2794a41cf82cff6ae9076a95b682"

SECURECLOCK_VINTF_OFFSET = 581402288
SECURECLOCK_VINTF_BYTES = 319
SECURECLOCK_VINTF_SHA256 = "f46ca5fbae32a642f89d4dfaa4b6623781a3df42d3608d29308c301f18c2c70b"
SECURECLOCK_VINTF_INODE_SHA256 = "3f32089b60f27db2e7810fb6ea6226257caec98ddca6dc29e9d3b0b312910b94"

SUPP_VINTF_OFFSET = 581500592
SUPP_VINTF_BYTES = 332
SUPP_VINTF_SHA256 = "caf23fceed52948fa0b76895e181c0245f7d3e4ec62c81cc1236dd24f66b46c2"
SUPP_VINTF_INODE_SHA256 = "2a72366ea762e6a22f1626a275a4f4c77e601eca4e5caa118affd66068d63203"

HEALTH_VINTF_OFFSET = 581615280
HEALTH_VINTF_BYTES = 313
HEALTH_VINTF_SHA256 = "6b9d7cc55c693c8ddd00fc1d972c1a878801765b4d13f18eb23e953db4c19f5e"
HEALTH_VINTF_INODE_SHA256 = "df592dd86c6b46ced86608445ed60bf5ec4b0513f1175a934543aca585f2ac42"

CFG_RC_OFFSET = 582541008
CFG_RC_BYTES = 302
CFG_RC_SHA256 = "b659d349489e7f56a4a6f4d7f3995944ee4eab869a665cf98977968d761a52e7"
CFG_RC_INODE_SHA256 = "17fbba8d68fdbd34894698418a6ac76a9916c87011838dfc5e141aa32877d7d4"

MANIFEST_OFFSET = 587628176
MANIFEST_BYTES = 364

CAS_VINTF_OFFSET = 624877200
CAS_VINTF_BYTES = 339
CAS_VINTF_SHA256 = "dbe312649d238c79c4f1c66a1c68999b6849550f3b0ce06323cc56b3f02817c0"
CAS_VINTF_INODE_SHA256 = "4e3546277ed05d15ccd5dc4bff1fbdafeead2d0cba8a065ef1b4638333d18847"

HEALTH_RC_OFFSET = 624954832
HEALTH_RC_BYTES = 545
HEALTH_RC_SHA256 = "c1a8a66c52719cdce5d0d6d88b39b3e453e7f1133405371162c7b86031cb63cc"
HEALTH_RC_INODE_SHA256 = "ee1fd3fcd68356e847110d3f68b1a4497c4b00a3a99c4a6590ec0f1acb60d034"

KEYMINT_VINTF_OFFSET = 624987632
KEYMINT_VINTF_BYTES = 524
KEYMINT_VINTF_SHA256 = "e32fd51f82182845253d9cac4539ad0078317c864ad1614f7edf19685138db9b"
KEYMINT_VINTF_INODE_SHA256 = "5571d976c65eeda99c5d10cedf9aacb068cb8bcadee38bc582e8346f90a9be9e"

# Uncompressed inline data for /system/vendor/build.prop, NID 19536674.
BUILD_PROP_OFFSET = 625173648
BUILD_PROP_BYTES = 2787
BUILD_PROP_SHA256 = "3679c1a32257c6e11f1e3c99a670460dae01b424b99ed3319a7699ec65d5e1ca"
BUILD_PROP_INODE_SHA256 = "5212aaf90af7b1df019f8d87e79883c3843bc72facd0fbb12c51d89a12cf53b1"
GLES_VALUE_OFFSET = 625175834
GLES_FROM = b"196609"
GLES_TO = b"131072"

FSTAB_OFFSET = 693227600
FSTAB_BYTES = 1041
FSTAB_SHA256 = "731dd340643c15358723e282b12ce5073ecf58b18ef66cd4e3fadb71485679e3"

RC_OFFSET = 693256272
RC_BYTES = 1185
RC_SHA256 = "461f6b78e225333aa1b9bff04bcce294b9a46432736409acd62cdf3245ba96cd"
RC_INODE_SHA256 = "d6a566610c13852a0f1cd041bb01ea2e99bd5977aae2508cdb1bd4924f391193"

INSERT = [
    " write /sys/module/firmware_class/parameters/path /data/local/tmp/firmware",
    " rm /dev/.ct1105-crtc-ready",
    " start ct1105-display",
    " wait /dev/.ct1105-crtc-ready 10",
]

SERVICES = """service ct1105-display /system/bin/sh /data/local/tmp/display_prepare.sh
 user root
 group root system graphics drmrpc
 seclabel u:r:init:s0
 disabled
 oneshot
service vendor.bluetooth-default /data/local/tmp/bt_hci
 class hal
 user bluetooth
 group bluetooth net_bt_admin net_admin system shell
 capabilities BLOCK_SUSPEND NET_ADMIN NET_RAW SYS_NICE
 seclabel u:r:su:s0
on property:sys.boot_completed=1
 start ct1105-voice
 start kt-wake
service ct1105-voice /system/bin/sh /data/local/tmp/voice_boot.sh
 user root
 group root inet
 seclabel u:r:su:s0
 disabled
"""

LIGHT_HAL_RC = """service vendor.light-default /data/local/tmp/light_hal
    interface aidl android.hardware.light.ILights/default
    class hal
    user system
    group system graphics
    seclabel u:r:su:s0
"""

# NOTE: vendor.audio-hal-aidl and vendor.wifi_hal_legacy (IWifi/default) are already defined by
# /apex/com.android.hardware.{audio,wifi}/etc/*.rc. ct1105-display bind-mounts our binaries onto
# those APEX entrypoints read-only in post-fs-data so Android init sees zero duplicate definitions.
# Repurpose the inline cas@1.2 .rc slot (210 B) for AOSP ClearKey DRM AIDL V2 (IDrmFactory/clearkey).
WIFI_HAL_RC = """service vendor.drm-clearkey /data/local/tmp/clearkey_hal
 interface aidl android.hardware.drm.IDrmFactory/clearkey
 class hal
 user media
 group mediadrm drmrpc
 seclabel u:r:su:s0
"""

WPA_SUPP_RC = """service wpa_supplicant /data/local/tmp/wpa_supp -O/data/vendor/wifi/wpa/sockets -g@android:wpa_wlan0
 interface aidl android.hardware.wifi.supplicant.ISupplicant/default
 class main
 socket wpa_wlan0 dgram 660 wifi wifi
 user root
 group wifi net_raw net_admin
 seclabel u:r:su:s0
 disabled
 oneshot
"""

HEALTH_AND_C2_RC = """service vendor.health-default /vendor/bin/hw/android.hardware.health-service.example
 class hal
 user system
 group system
 capabilities WAKE_ALARM BLOCK_SUSPEND
 file /dev/kmsg w
service vendor.media.c2-ct1105 /data/local/tmp/c2_hal
 interface aidl android.hardware.media.c2.IComponentStore/default
 class hal
 user mediacodec
 group camera mediadrm drmrpc system graphics
 ioprio rt 4
 task_profiles ProcessCapacityHigh
 seclabel u:r:su:s0
service kt-wake /system/bin/sh /data/local/tmp/voice_boot.sh -r
 seclabel u:r:su:s0
 disabled
 oneshot
"""

NEW_MANIFEST_BODY = (
    '<manifest version="9.0" type="device" target-level="202504">\n'
    '<hal format="aidl"><name>android.hardware.bluetooth</name><fqname>IBluetoothHci/default</fqname></hal>\n'
    '<hal format="aidl"><name>android.hardware.light</name><version>2</version><fqname>ILights/default</fqname></hal>\n'
    '<sepolicy><version>202504</version></sepolicy>\n'
    '</manifest>\n'
)

# NOTE: IWifi/default is already declared by /apex/com.android.hardware.wifi, and
# IBluetoothAudioProviderFactory/default + audio.effect + audio.core.{IConfig,IModule/{default,r_submix,bluetooth}}
# are already declared by /apex/com.android.hardware.audio. Declaring them again in /vendor/etc/vintf/manifest/
# causes libvintf Conflicting FqInstance (-2147483648). Keep only non-APEX instances here.
NEW_CAS_VINTF_BODY = (
    '<manifest version="9.0" type="device">\n'
    '<hal format="aidl"><name>android.hardware.drm</name><version>2</version><fqname>IDrmFactory/clearkey</fqname></hal>\n'
    '</manifest>\n'
)

NEW_HEALTH_VINTF_BODY = (
    '<manifest version="9.0" type="device">\n'
    '<hal format="aidl"><name>android.hardware.health</name><version>4</version><fqname>IHealth/default</fqname></hal>\n'
    '</manifest>\n'
)

NEW_SECURECLOCK_VINTF_BODY = (
    '<manifest version="9.0" type="device">\n'
    '<hal format="aidl"><name>android.hardware.security.secureclock</name><fqname>ISecureClock/default</fqname></hal>\n'
    '<hal format="aidl"><name>android.hardware.security.keymint</name><version>4</version><fqname>IKeyMintDevice/default</fqname></hal>\n'
    '</manifest>\n'
)

NEW_SUPP_VINTF_BODY = (
    '<manifest version="9.0" type="device">\n'
    '<hal format="aidl"><name>android.hardware.wifi.supplicant</name><version>4</version><fqname>ISupplicant/default</fqname></hal>\n'
    '<hal format="aidl"><name>android.hardware.media.c2</name><version>1</version><fqname>IComponentStore/default</fqname></hal>\n'
    '</manifest>\n'
)

NEW_KEYMINT_VINTF_BODY = (
    '<manifest version="9.0" type="device">\n'
    '<hal format="aidl"><name>android.hardware.security.keymint</name><version>3</version><fqname>IRemotelyProvisionedComponent/default</fqname></hal>\n'
    '<hal format="aidl"><name>android.hardware.audio.core</name><version>3</version><fqname>IModule/usb</fqname></hal>\n'
    '</manifest>\n'
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def compact_lines(raw: bytes) -> list[str]:
    return [line for line in raw.decode("utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def pad_xml(body_str: str, target_bytes: int) -> bytes:
    body = body_str.encode("utf-8")
    require(len(body) <= target_bytes, f"XML ({len(body)} B) exceeds {target_bytes}-byte extent")
    pad_len = target_bytes - len(body)
    if pad_len > 0:
        require(pad_len >= 8, f"Insufficient space ({pad_len} B) for XML comment padding")
        padded = body + b"<!--" + (b" " * (pad_len - 8)) + b"-->\n"
    else:
        padded = body
    require(len(padded) == target_bytes, "XML extent length mismatch")
    return padded


def pad_rc(body_str: str, target_bytes: int) -> bytes:
    body = body_str.encode("utf-8")
    require(len(body) <= target_bytes, f"RC ({len(body)} B) exceeds {target_bytes}-byte extent")
    pad = target_bytes - len(body)
    if pad == 0:
        return body
    if pad == 1:
        return body + b"\n"
    return body + b"#" + b" " * (pad - 2) + b"\n"


def verify_and_patch_slot(stream, offset: int, size: int, exp_inode_sha: str, exp_raw_sha: str, new_body: str, is_xml: bool) -> bytes:
    stream.seek(offset - INODE_BYTES)
    inode = stream.read(INODE_BYTES)
    require(digest(inode) == exp_inode_sha and struct.unpack_from("<H", inode)[0] == 5,
            f"Unexpected EROFS inline inode at {offset}")
    raw = stream.read(size)
    require(len(raw) == size and digest(raw) == exp_raw_sha,
            f"Unexpected original content at {offset}")
    return pad_xml(new_body, size) if is_xml else pad_rc(new_body, size)


def patched_manifest(stream) -> tuple[str, bytes]:
    stream.seek(MANIFEST_OFFSET - INODE_BYTES)
    inode = stream.read(INODE_BYTES)
    require(len(inode) == INODE_BYTES and struct.unpack_from("<H", inode)[0] == 5,
            "Expected extended plain-inline EROFS inode for manifest.xml")
    require(struct.unpack_from("<Q", inode, 8)[0] == MANIFEST_BYTES,
            "Unexpected manifest.xml size in inode")
    raw = stream.read(MANIFEST_BYTES)
    require(b"<name>android.hardware.audio.core</name>" in raw, "Unexpected original manifest.xml")
    return digest(raw), pad_xml(NEW_MANIFEST_BODY, MANIFEST_BYTES)


def verify_gles_property(stream):
    stream.seek(BUILD_PROP_OFFSET - INODE_BYTES)
    require(digest(stream.read(INODE_BYTES)) == BUILD_PROP_INODE_SHA256,
            "Original vendor/build.prop inode differs")
    raw = stream.read(BUILD_PROP_BYTES)
    require(digest(raw) == BUILD_PROP_SHA256, "Original vendor/build.prop differs")
    key = b"\nro.opengles.version="
    require(raw.count(key) == 1 and
            BUILD_PROP_OFFSET + raw.index(key) + len(key) == GLES_VALUE_OFFSET and
            key + GLES_FROM + b"\n" in raw, "Unexpected GLES property value or offset")


def patched_fstab(stream) -> bytes:
    stream.seek(FSTAB_OFFSET - INODE_BYTES)
    inode = stream.read(INODE_BYTES)
    require(struct.unpack_from("<H", inode)[0] == 5, "Original fstab inode layout differs")
    raw = stream.read(FSTAB_BYTES)
    require(len(raw) == FSTAB_BYTES and digest(raw) == FSTAB_SHA256,
            "Original fstab differs from pinned bytes")
    lines = compact_lines(raw)
    require([line.split()[0] for line in lines] ==
            ["/dev/block/sda2", "/dev/block/sda3", "/dev/block/sda4"], "Unexpected fstab devices")
    result = "\n".join(line.replace(f"/dev/block/sda{i + 2}", f"/dev/block/loop{i + 12}", 1)
                       for i, line in enumerate(lines)) + "\n"
    return pad_rc(result, FSTAB_BYTES)


def patched_rc(stream) -> bytes:
    stream.seek(RC_OFFSET - INODE_BYTES)
    inode = stream.read(INODE_BYTES)
    require(digest(inode) == RC_INODE_SHA256 and struct.unpack_from("<H", inode)[0] == 5,
            "Original init.bigfish.rc inode layout differs")
    raw = stream.read(RC_BYTES)
    require(len(raw) == RC_BYTES and digest(raw) == RC_SHA256,
            "Original init.bigfish.rc differs from pinned bytes")
    lines = [
        line for line in compact_lines(raw)
        if line.strip() not in ("stop vendor.configstore-hal", "stop vendor.cas-hal-1-2")
    ]
    end = lines.index("on boot")
    # Both Codec2 stores implement AIDL. The framework otherwise searches only HIDL.
    actions = ["on early-init", " setprop media.c2.hal.selection aidl"]
    result = "\n".join(actions + lines[:end] + INSERT + lines[end:]) + "\n" + SERVICES
    return pad_rc(result, RC_BYTES)


def allowed_extents():
    return sorted([
        (OMX_RC_OFFSET, OMX_RC_BYTES),
        (CAS_RC_OFFSET, CAS_RC_BYTES),
        (SECURECLOCK_VINTF_OFFSET, SECURECLOCK_VINTF_BYTES),
        (SUPP_VINTF_OFFSET, SUPP_VINTF_BYTES),
        (HEALTH_VINTF_OFFSET, HEALTH_VINTF_BYTES),
        (CFG_RC_OFFSET, CFG_RC_BYTES),
        (MANIFEST_OFFSET, MANIFEST_BYTES),
        (CAS_VINTF_OFFSET, CAS_VINTF_BYTES),
        (HEALTH_RC_OFFSET, HEALTH_RC_BYTES),
        (KEYMINT_VINTF_OFFSET, KEYMINT_VINTF_BYTES),
        (GLES_VALUE_OFFSET, len(GLES_TO)),
        (FSTAB_OFFSET, FSTAB_BYTES),
        (RC_OFFSET, RC_BYTES),
    ])


def check_only_extents_changed(source: Path, output: Path) -> str:
    old_hash, new_hash = hashlib.sha256(), hashlib.sha256()
    total = 0
    with source.open("rb") as old, output.open("rb") as new:
        while True:
            a, b = old.read(4 << 20), new.read(4 << 20)
            require(len(a) == len(b), "Output image length changed")
            if not a:
                break
            old_hash.update(a)
            new_hash.update(b)
            cursor = 0
            for offset, size in allowed_extents():
                left = max(0, min(len(a), offset - total))
                right = max(0, min(len(a), offset + size - total))
                if left < right:
                    require(a[cursor:left] == b[cursor:left],
                            "Image changed outside authorized inline extents")
                    cursor = right
            require(a[cursor:] == b[cursor:], "Image changed outside authorized inline extents")
            total += len(a)
    require(total == IMAGE_BYTES, "Unexpected image size")
    require(old_hash.hexdigest() == ORIGINAL_SHA256, "Original image changed during patching")
    return new_hash.hexdigest()


def build(source: Path, out: Path) -> dict:
    source, out = source.absolute(), out.absolute()
    require(not source.is_symlink() and source.is_file(), "Input must be a regular file")
    require(not out.exists() and not out.is_symlink(), f"Output directory already exists: {out}")
    require(not str(out.resolve()).startswith("/dev/"), "Output cannot be a device path")
    require(FSCK.is_file(), "Missing read-only EROFS checker")

    with source.open("rb") as original:
        require(stat.S_ISREG(os.fstat(original.fileno()).st_mode), "Input is not a regular file")
        require(os.fstat(original.fileno()).st_size == IMAGE_BYTES, "Input image size differs")

        new_omx_rc = verify_and_patch_slot(
            original, OMX_RC_OFFSET, OMX_RC_BYTES, OMX_RC_INODE_SHA256, OMX_RC_SHA256, LIGHT_HAL_RC, False
        )
        new_cas_rc = verify_and_patch_slot(
            original, CAS_RC_OFFSET, CAS_RC_BYTES, CAS_RC_INODE_SHA256, CAS_RC_SHA256, WIFI_HAL_RC, False
        )
        new_sclk_vintf = verify_and_patch_slot(
            original, SECURECLOCK_VINTF_OFFSET, SECURECLOCK_VINTF_BYTES,
            SECURECLOCK_VINTF_INODE_SHA256, SECURECLOCK_VINTF_SHA256, NEW_SECURECLOCK_VINTF_BODY, True
        )
        new_supp_vintf = verify_and_patch_slot(
            original, SUPP_VINTF_OFFSET, SUPP_VINTF_BYTES,
            SUPP_VINTF_INODE_SHA256, SUPP_VINTF_SHA256, NEW_SUPP_VINTF_BODY, True
        )
        new_health_vintf = verify_and_patch_slot(
            original, HEALTH_VINTF_OFFSET, HEALTH_VINTF_BYTES,
            HEALTH_VINTF_INODE_SHA256, HEALTH_VINTF_SHA256, NEW_HEALTH_VINTF_BODY, True
        )
        new_cfg_rc = verify_and_patch_slot(
            original, CFG_RC_OFFSET, CFG_RC_BYTES, CFG_RC_INODE_SHA256, CFG_RC_SHA256, WPA_SUPP_RC, False
        )
        old_manifest_sha, new_manifest = patched_manifest(original)
        new_cas_vintf = verify_and_patch_slot(
            original, CAS_VINTF_OFFSET, CAS_VINTF_BYTES,
            CAS_VINTF_INODE_SHA256, CAS_VINTF_SHA256, NEW_CAS_VINTF_BODY, True
        )
        new_health_rc = verify_and_patch_slot(
            original, HEALTH_RC_OFFSET, HEALTH_RC_BYTES,
            HEALTH_RC_INODE_SHA256, HEALTH_RC_SHA256, HEALTH_AND_C2_RC, False
        )
        new_km_vintf = verify_and_patch_slot(
            original, KEYMINT_VINTF_OFFSET, KEYMINT_VINTF_BYTES,
            KEYMINT_VINTF_INODE_SHA256, KEYMINT_VINTF_SHA256, NEW_KEYMINT_VINTF_BODY, True
        )
        verify_gles_property(original)
        new_fstab = patched_fstab(original)
        new_rc = patched_rc(original)

        out.mkdir(parents=True, exist_ok=False)
        partial = out / ".system.raw.img.partial"
        original.seek(0)
        copied_hash = hashlib.sha256()
        with partial.open("xb") as target:
            for block in iter(lambda: original.read(4 << 20), b""):
                copied_hash.update(block)
                target.write(block)
        require(copied_hash.hexdigest() == ORIGINAL_SHA256, "Input image SHA-256 differs")

    writes = [
        (OMX_RC_OFFSET, new_omx_rc, "system/vendor/etc/init/android.hardware.media.omx@1.0-service.rc", OMX_RC_SHA256),
        (CAS_RC_OFFSET, new_cas_rc, "system/vendor/etc/init/android.hardware.cas@1.2-service.rc", CAS_RC_SHA256),
        (SECURECLOCK_VINTF_OFFSET, new_sclk_vintf, "system/vendor/etc/vintf/manifest/android.hardware.security.secureclock-service.xml", SECURECLOCK_VINTF_SHA256),
        (SUPP_VINTF_OFFSET, new_supp_vintf, "system/vendor/etc/vintf/manifest/android.hardware.wifi.supplicant.xml", SUPP_VINTF_SHA256),
        (HEALTH_VINTF_OFFSET, new_health_vintf, "system/vendor/etc/vintf/manifest/android.hardware.health-service.example.xml", HEALTH_VINTF_SHA256),
        (CFG_RC_OFFSET, new_cfg_rc, "system/vendor/etc/init/android.hardware.configstore@1.1-service.rc", CFG_RC_SHA256),
        (MANIFEST_OFFSET, new_manifest, "system/vendor/etc/vintf/manifest.xml", old_manifest_sha),
        (CAS_VINTF_OFFSET, new_cas_vintf, "system/vendor/etc/vintf/manifest/android.hardware.cas@1.2-service.xml", CAS_VINTF_SHA256),
        (HEALTH_RC_OFFSET, new_health_rc, "system/vendor/etc/init/android.hardware.health-service.example.rc", HEALTH_RC_SHA256),
        (KEYMINT_VINTF_OFFSET, new_km_vintf, "system/vendor/etc/vintf/manifest/android.hardware.security.keymint-service.xml", KEYMINT_VINTF_SHA256),
        (GLES_VALUE_OFFSET, GLES_TO, "system/vendor/build.prop", digest(GLES_FROM)),
        (FSTAB_OFFSET, new_fstab, "system/vendor/etc/fstab.bigfish_liveusb", FSTAB_SHA256),
        (RC_OFFSET, new_rc, "system/vendor/etc/init/hw/init.bigfish.rc", RC_SHA256),
    ]

    with partial.open("r+b") as target:
        for off, payload, _, _ in writes:
            target.seek(off)
            target.write(payload)

    final_hash = check_only_extents_changed(source, partial)
    checked = subprocess.run([str(FSCK), "--extract", str(partial)], capture_output=True, text=True)
    require(checked.returncode == 0, "EROFS validation failed: " + checked.stdout + checked.stderr)

    image = out / "system.raw.img"
    partial.rename(image)

    report = {
        "schema": 7,
        "status": "offline_verified_device_test_pending",
        "original_sha256": ORIGINAL_SHA256,
        "patcher_sha256": digest(Path(__file__).read_bytes()),
        "image": {"path": image.name, "bytes": IMAGE_BYTES, "sha256": final_hash},
        "patches": [
            {
                "path": rel,
                "offset": off,
                "bytes": len(payload),
                "old_sha256": old_sha,
                "new_sha256": digest(payload),
            }
            for off, payload, rel, old_sha in writes
        ],
        "checks": {
            "outside_patch_byte_identical": True,
            "same_image_size": True,
            "all_25_capex_extents_unchanged": True,
            "erofs_fsck": {
                "mode": "--extract (no output directory; read-only)",
                "returncode": checked.returncode,
                "output": checked.stdout + checked.stderr,
            },
        },
        "display_mode": "native_hisi_vdp_atomic_kms_g0_v0_underlay_dynamic_panfrost_or_angle",
        "media_c2_hal": "android.hardware.media.c2.IComponentStore/default (V1, c2.ct1105.{avc,hevc,vp9,av1}.decoder)",
        "bluetooth_hal": "android.hardware.bluetooth.IBluetoothHci/default",
        "bluetooth_audio_hal": "android.hardware.bluetooth.audio.IBluetoothAudioProviderFactory/default (V5)",
        "audio_core_hal": "android.hardware.audio.core.{IConfig,IModule/{default,usb,bluetooth,r_submix}} (V3)",
        "audio_effect_hal": "android.hardware.audio.effect.IFactory/default (V3)",
        "light_hal": "android.hardware.light.ILights/default (V2)",
        "drm_clearkey_hal": "android.hardware.drm.IDrmFactory/clearkey (V2)",
        "voice_recognition_service": "org.ct1105.voice.tv/.VoiceRecognitionService (on-device Whisper base-q5_1 127.0.0.1:18765)",
        "wifi_hal": "android.hardware.wifi.IWifi/default (V3)",
        "supplicant_hal": "android.hardware.wifi.supplicant.ISupplicant/default (V4)",
        "storage_mode": "verified_mbr_loop12_13_14",
    }
    (out / "SYSTEM_PATCH_MANIFEST.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input-image", type=Path, default=DEFAULT_IMAGE)
    ap.add_argument("--out-dir", type=Path, required=True)
    args = ap.parse_args()
    print(json.dumps(build(args.input_image, args.out_dir), indent=2))


if __name__ == "__main__":
    main()
