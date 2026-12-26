#!/usr/bin/env bash
set -euo pipefail

PROJECT="${PROJECT_ROOT:?Set PROJECT_ROOT to your workspace root}"
OUT_HOST="$PROJECT/runtime/lineage-23.2/boot-ct1105-sb-bringup/v6-hal-20261130/mesa_vendor_lib"
WORK_SHARE="$PROJECT/runtime/lineage-23.2/host/abi-linux-run02/work/ct1105-v6-hal-20261130"

GALLIUM_ONLY=0
GALLIUM_OUT=""
if [[ $# -ne 0 ]]; then
  if [[ $# -ne 2 || "$1" != "--gallium-only" || -z "$2" ]]; then
    echo "Usage: $0 [--gallium-only OUTPUT_LIBGALLIUM_SO]" >&2
    exit 2
  fi
  GALLIUM_ONLY=1
  GALLIUM_OUT="$2"
  mkdir -p "$(dirname "$GALLIUM_OUT")" "$WORK_SHARE/mesa_out"
else
  mkdir -p "$OUT_HOST/egl" "$OUT_HOST/dri" "$WORK_SHARE/mesa_out"
fi

echo "[1/3] Building ARM32 Android 16 Mesa3D 25.3 Panfrost (Mali-T720 Midgard) in Lima 'abi'..."
LIMA_HOME="$PROJECT/runtime/abi-linux/l" "$PROJECT/hardware/tooling/lima/bin/limactl" shell abi -- bash -s <<'GUEST_EOF'
set -euo pipefail
unset LANG LANGUAGE LC_CTYPE LC_NUMERIC LC_TIME LC_COLLATE LC_MONETARY LC_MESSAGES LC_PAPER LC_NAME LC_ADDRESS LC_TELEPHONE LC_MEASUREMENT LC_IDENTIFICATION || true
export LANG=C LC_ALL=C

MNT="/tmp/ct1105-kbuild-mnt"
KIMG="/work/ct1105-kernel-bt-usb2hs-20261130/kbuild.ext4"
if [ -f "$KIMG" ]; then
  sudo mkdir -p "$MNT"
  if ! mountpoint -q "$MNT"; then
    sudo mount -o loop "$KIMG" "$MNT"
    sudo chown "$(id -u):$(id -g)" "$MNT"
  fi
fi
K="$MNT/ack"
BTW="/work/ct1105-bt-hal-20261130"
W="/work/ct1105-v6-hal-20261130"
SYS_EXT="/work/windows-systemimage-build-run04/system-extract/system"
GCC_TC="/source/prebuilts/gcc/linux-x86/host/x86_64-linux-glibc2.17-4.8"
CLANG_DIR="/source/prebuilts/clang/host/linux-x86/clang-r563880c"

export LD_LIBRARY_PATH="$GCC_TC/sysroot/usr/lib:$GCC_TC/sysroot/lib64:$GCC_TC/x86_64-linux/lib64:$CLANG_DIR/lib"
export PYTHONPATH="/source/external/python/mako:/source/external/python/markupsafe/src:/source/external/python/pyyaml/lib"
export PATH="$K/bin:/source/prebuilts/build-tools/linux-x86/bin:/usr/bin:/bin"
export M4="/source/prebuilts/build-tools/linux-x86/bin/m4"
export BISON_PKGDATADIR="/source/prebuilts/build-tools/common/bison"

MSRC="$MNT/mesa3d-ct1105"
MBLD="$MNT/mesa3d-build"
MDST="$MNT/mesa3d-install"
MENV="$MNT/mesa3d-env"

rm -rf "$MBLD" "$MDST" "$MENV"
mkdir -p "$MENV/lib" "$MENV/pkgconfig" "$MENV/bin"

if [ ! -d "$MSRC/.patched_ct1105_yv12_v1" ]; then
  echo "[guest] Copying /source/external/mesa3d to fast local ext4 ($MSRC)..."
  rm -rf "$MSRC"
  cp -r --no-preserve=mode /source/external/mesa3d "$MSRC"
  rm -rf "$MSRC/.git"

  python3 - "$MSRC" <<'PY'
from pathlib import Path
import sys

msrc = Path(sys.argv[1])

# 1. Direct in-memory cros_gralloc_handle (magic 0xABCDDCBA from m.so / libminigbm_gralloc.so)
#    fastpath in u_gralloc_cros_api.c so sphal /vendor/lib/egl/libEGL_mesa.so needs zero
#    gralloc0 hw_get_module or system-only libui.so dependencies!
cros_c = msrc / "src/util/u_gralloc/u_gralloc_cros_api.c"
cros_c.write_text(r'''/*
 * Mesa 3-D graphics library - Direct minigbm cros_gralloc_handle fastpath for Android 16
 * SPDX-License-Identifier: MIT
 */
#include <errno.h>
#include <stdint.h>
#include <string.h>
#include <cutils/native_handle.h>
#include "drm-uapi/drm_fourcc.h"
#include "util/log.h"
#include "util/u_memory.h"
#include "u_gralloc_internal.h"

#define CROS_GRALLOC_MAGIC 0xABCDDCBAU
#define DRM_FORMAT_YVU420_ANDROID fourcc_code('9', '9', '9', '7')
#define DRV_MAX_PLANES 4
#define DRV_MAX_FDS (DRV_MAX_PLANES + 1)

struct cros_gralloc_handle_wire {
   native_handle_t base;
   int32_t fds[DRV_MAX_FDS];
   uint32_t strides[DRV_MAX_PLANES];
   uint32_t offsets[DRV_MAX_PLANES];
   uint32_t sizes[DRV_MAX_PLANES];
   uint32_t id;
   uint32_t width;
   uint32_t height;
   uint32_t format;
   uint32_t tiling;
   uint64_t format_modifier;
   uint64_t use_flags;
   uint32_t magic;
   uint32_t pixel_stride;
   int32_t droid_format;
   int64_t usage;
   uint32_t num_planes;
   uint64_t reserved_region_size;
   uint64_t total_size;
} __attribute__((packed));

static int
cros_get_buffer_info(struct u_gralloc *gralloc,
                     struct u_gralloc_buffer_handle *hnd,
                     struct u_gralloc_buffer_basic_info *out)
{
   (void)gralloc;
   if (!hnd || !hnd->handle)
      return -EINVAL;

   const struct cros_gralloc_handle_wire *ch =
      (const struct cros_gralloc_handle_wire *)hnd->handle;

   if (hnd->handle->numFds < 1 || hnd->handle->numFds > DRV_MAX_FDS ||
       hnd->handle->numInts < 0 ||
       hnd->handle->numInts != (int)((sizeof(*ch) - sizeof(ch->base)) / sizeof(int)) -
                                  hnd->handle->numFds)
      return -EINVAL;

   if (ch->magic == CROS_GRALLOC_MAGIC && ch->num_planes >= 1 &&
       ch->num_planes <= DRV_MAX_PLANES && ch->num_planes <= (uint32_t)ch->base.numFds) {
      /* Minigbm uses a private format to request Android's aligned chroma
       * strides. The DMA-BUF planes themselves are DRM Y, V, U, in that order. */
      if (ch->format == DRM_FORMAT_YVU420_ANDROID && ch->num_planes != 3)
         return -EINVAL;
      out->drm_fourcc = ch->format == DRM_FORMAT_YVU420_ANDROID
                           ? DRM_FORMAT_YVU420 : ch->format;
      out->modifier = ch->format_modifier;
      out->num_planes = (int)ch->num_planes;
      for (int i = 0; i < out->num_planes; i++) {
         out->fds[i] = ch->fds[i];
         out->offsets[i] = (int)ch->offsets[i];
         out->strides[i] = (int)ch->strides[i];
      }
      return 0;
   }

   return -EINVAL;
}

static int
cros_get_front_rendering_usage(struct u_gralloc *gralloc, uint64_t *out_usage)
{
   (void)gralloc;
   (void)out_usage;
   return -ENOTSUP;
}

static int
destroy(struct u_gralloc *gralloc)
{
   FREE(gralloc);
   return 0;
}

struct u_gralloc *
u_gralloc_cros_api_create(void)
{
   struct u_gralloc *gr = CALLOC_STRUCT(u_gralloc);
   if (!gr)
      return NULL;

   gr->ops.get_buffer_basic_info = cros_get_buffer_info;
   gr->ops.get_front_rendering_usage = cros_get_front_rendering_usage;
   gr->ops.destroy = destroy;

   mesa_logi("Using direct minigbm cros_gralloc_handle API for Panfrost");
   return gr;
}
''')

# 2. Midgard (Mali-T720 PAN_ARCH=4 & v5) standalone build without Bifrost/Valhall OpenCL mesa_clc
pan_meson = msrc / "src/panfrost/meson.build"
ps = pan_meson.read_text()
assert "subdir('clc')" in ps
pan_meson.write_text(ps.replace("   subdir('clc')\n", ""))

libpan_meson = msrc / "src/panfrost/libpan/meson.build"
libpan_meson.write_text('''# Midgard (PAN_ARCH 4 & 5) has 0 precompiled OpenCL shaders (pan_compile.c target_arch < 6)
idep_libpan_per_arch = {}

gen_midgard_libpan = files('gen_midgard_libpan.py')

foreach ver : ['4', '5']
  libpan_gen = custom_target(
    'libpan_midgard_v' + ver,
    output : [
      'libpan_shaders_v' + ver + '.h',
      'libpan_shaders_v' + ver + '.c',
      'libpan_v' + ver + '.h',
    ],
    command : [prog_python, gen_midgard_libpan, ver, '@OUTPUT0@', '@OUTPUT1@', '@OUTPUT2@'],
  )
  idep_libpan_per_arch += {
    ver: declare_dependency(
      sources : [libpan_gen],
      include_directories : include_directories('.'),
    )
  }
endforeach
''')

(msrc / "src/panfrost/libpan/gen_midgard_libpan.py").write_text('''import sys
ver, out_sh_h, out_sh_c, out_lp_h = sys.argv[1:5]
open(out_sh_h, "w").write(f"""#pragma once
#include <stdint.h>
enum libpan_shaders_program {{
    LIBPAN_SHADERS_NUM_PROGRAMS = 0,
}};
extern const uint32_t *libpan_shaders_default_v{ver}[1];
""")
open(out_sh_c, "w").write(f"""#include "libpan_shaders_v{ver}.h"
const uint32_t *libpan_shaders_default_v{ver}[1] = {{ 0 }};
""")
open(out_lp_h, "w").write("#pragma once\\n")
''')

gal_meson = msrc / "src/gallium/drivers/panfrost/meson.build"
gs = gal_meson.read_text()
assert "panfrost_versions = ['4', '5', '6', '7', '9', '10', '12', '13']" in gs
gal_meson.write_text(
    gs.replace(
        "panfrost_versions = ['4', '5', '6', '7', '9', '10', '12', '13']",
        "panfrost_versions = ['4', '5']",
    )
)

pan_scr = msrc / "src/gallium/drivers/panfrost/pan_screen.c"
ss = pan_scr.read_text()
old_sw = """   case 6:
      panfrost_cmdstream_screen_init_v6(screen);
      break;
   case 7:
      panfrost_cmdstream_screen_init_v7(screen);
      break;
   case 9:
      panfrost_cmdstream_screen_init_v9(screen);
      break;
   case 10:
      panfrost_cmdstream_screen_init_v10(screen);
      break;
   case 12:
      panfrost_cmdstream_screen_init_v12(screen);
      break;
   case 13:
      panfrost_cmdstream_screen_init_v13(screen);
      break;"""
assert old_sw in ss
pan_scr.write_text(ss.replace(old_sw, "   /* Midgard (PAN_ARCH 4/5) build for Hi3798CV200 Mali-T720 MP2 */"))

(msrc / ".patched_ct1105_yv12_v1").mkdir()
print("[guest] Applied CT1105-SB cros_gralloc_handle + Midgard standalone patches to Mesa 25.3!")
PY
fi

if [ ! -d "$MSRC/.patched_ct1105_v2" ]; then
  python3 - "$MSRC" <<'PY'
from pathlib import Path
import sys
msrc = Path(sys.argv[1])
top_meson = msrc / "meson.build"
ts = top_meson.read_text()
if "with_gallium_panfrost, with_panfrost_vk," in ts:
    top_meson.write_text(ts.replace("with_gallium_panfrost, with_panfrost_vk,", "with_panfrost_vk,"))
(msrc / ".patched_ct1105_v2").mkdir()
print("[guest] Disabled Bifrost/Valhall CLC requirement for Midgard gallium panfrost in top-level meson.build!")
PY
fi

if [ ! -d "$MSRC/.patched_ct1105_gles3_v1" ]; then
  python3 - "$MSRC" <<'PY'
from pathlib import Path
import sys

msrc = Path(sys.argv[1])
vc = msrc / "src/mesa/main/version.c"
s = vc.read_text()

inc_hook = '#include "version.h"\n'
assert inc_hook in s
s = s.replace(
    inc_hook,
    inc_hook + """\
#ifdef __ANDROID__
#include <string.h>
#include <sys/system_properties.h>
#include <unistd.h>
#endif

static bool
ct1105_allow_single_rt_es3(void)
{
#ifdef __ANDROID__
   char prop[PROP_VALUE_MAX] = {0};
   if (__system_property_get("persist.ct1105.panfrost.gles3", prop) > 0) {
      if (strcmp(prop, "false") == 0 || strcmp(prop, "0") == 0)
         return false;
      if (strcmp(prop, "true") == 0 || strcmp(prop, "1") == 0)
         return true;
   }
   /* Expose OpenGL ES 3.0 on single-RT Mali-T720 (GL_MAX_DRAW_BUFFERS=1) to
    * app UIDs (>= 10000) so Android 16 Chromium 156 System WebView (which
    * requires ES 3.0 and disabled ES 2.0 fallback) runs hardware-accelerated
    * instead of 100% CPU software tile rasterization, while keeping system
    * compositors (SurfaceFlinger / HWC3, uid 1000) on standard ES 2.0. */
   return getuid() >= 10000;
#else
   return false;
#endif
}
""",
    1,
)

old_es2 = """                         extensions->EXT_texture_type_2_10_10_10_REV &&
                         consts->MaxColorAttachments >= 4);"""
new_es2 = """                         extensions->EXT_texture_type_2_10_10_10_REV &&
                         consts->MaxColorAttachments >= (ct1105_allow_single_rt_es3() ? 1u : 4u));"""
assert old_es2 in s, "compute_version_es2 MaxColorAttachments block mismatch"
s = s.replace(old_es2, new_es2, 1)

old_es31 = "   const bool ver_3_1 = (ver_3_0 &&\n"
new_es31 = "   const bool ver_3_1 = (ver_3_0 &&\n                         consts->MaxColorAttachments >= 4 &&\n"
assert old_es31 in s, "compute_version_es2 ver_3_1 block mismatch"
s = s.replace(old_es31, new_es31, 1)

vc.write_text(s)
(msrc / ".patched_ct1105_gles3_v1").mkdir()
print("[guest] Enabled property-gated Mali-T720 single-RT OpenGL ES 3.0 support for Android 16 WebView/apps!")
PY
fi

# Apply to previously cached CT1105 sources as well as fresh copies.
python3 - "$MSRC" <<'PAN_BLOCK_ALIGNMENT'
from pathlib import Path
import sys

header = Path(sys.argv[1]) / "src/panfrost/shared/pan_tiling.h"
source = header.read_text()
old = """    else if (pixel_size == 16)
        return __builtin_assume_aligned(ptr, 16);"""
new = """    else if (pixel_size == 16)
        /* A 16-byte block may start at an unaligned client address.
         * Let memcpy select safe ARMv7 loads and stores in both directions. */
        return ptr;"""
if source.count(old) == 1 and new not in source:
    header.write_text(source.replace(old, new))
elif source.count(new) != 1 or old in source:
    raise SystemExit("Unexpected Panfrost block alignment code in " + str(header))
PAN_BLOCK_ALIGNMENT

# Stage ARM32 NDK CRT + vendor libraries for cross-linking
cp "$BTW/sysroot/usr/lib/arm-linux-androideabi/31/"*.so "$MENV/lib/"
cp "$BTW/sysroot/usr/lib/arm-linux-androideabi/31/"*.o "$MENV/lib/"
for vlib in libdrm.so libz.so libexpat.so libc++.so libcutils.so libhardware.so; do
  cp "$SYS_EXT/vendor/lib/$vlib" "$MENV/lib/"
done
for slib in liblog.so libsync.so libnativewindow.so; do
  [ -f "$SYS_EXT/lib/$slib" ] && cp "$SYS_EXT/lib/$slib" "$MENV/lib/"
done

# Create compiler wrappers so meson probes cleanly even with -Werror=unused-command-line-argument
cat > "$MENV/bin/arm-android-clang" <<EOF
#!/usr/bin/env bash
exec "$CLANG_DIR/bin/clang" --target=armv7a-linux-androideabi34 --sysroot="$BTW/sysroot" -B"$MENV/lib" -march=armv7-a -mthumb -mfpu=neon "\$@" -Wno-unused-command-line-argument
EOF
cat > "$MENV/bin/arm-android-clang++" <<EOF
#!/usr/bin/env bash
exec "$CLANG_DIR/bin/clang++" --target=armv7a-linux-androideabi34 --sysroot="$BTW/sysroot" -B"$MENV/lib" -march=armv7-a -mthumb -mfpu=neon -nostdinc++ -isystem "$CLANG_DIR/android_libc++/platform/arm/include" -isystem "$CLANG_DIR/include/c++/v1" "\$@" -Wno-unused-command-line-argument
EOF
cat > "$MENV/bin/host-clang-mesa" <<EOF
#!/usr/bin/env bash
exec "$K/bin/host-clang" "\$@" -Wno-unused-command-line-argument
EOF
cat > "$MENV/bin/host-clang++-mesa" <<EOF
#!/usr/bin/env bash
exec "$K/bin/host-clang++" "\$@" -Wno-unused-command-line-argument
EOF
chmod +x "$MENV/bin/arm-android-clang" "$MENV/bin/arm-android-clang++" "$MENV/bin/host-clang-mesa" "$MENV/bin/host-clang++-mesa"

# Create pkg-config files for libdrm, zlib, expat
cat > "$MENV/pkgconfig/libdrm.pc" <<EOF
prefix=/vendor
libdir=$MENV/lib
includedir=/source/external/libdrm

Name: libdrm
Description: Userspace interface to kernel DRM services
Version: 2.4.123
Libs: -L\${libdir} -ldrm
Cflags: -I\${includedir} -I\${includedir}/include/drm -I\${includedir}/android
EOF

cat > "$MENV/pkgconfig/zlib.pc" <<EOF
prefix=/vendor
libdir=$MENV/lib
includedir=$BTW/sysroot/usr/include

Name: zlib
Description: zlib compression library
Version: 1.3.1
Libs: -L\${libdir} -lz
Cflags: -I\${includedir}
EOF

cat > "$MENV/pkgconfig/expat.pc" <<EOF
prefix=/vendor
libdir=$MENV/lib
includedir=/source/external/expat/lib

Name: expat
Description: expat XML parser
Version: 2.6.2
Libs: -L\${libdir} -lexpat
Cflags: -I\${includedir}
EOF

cat > "$MENV/pkgconfig/pkgconf-shim" <<'EOF'
#!/usr/bin/env python3
import os, sys

pc_dir = os.environ["PKG_CONFIG_LIBDIR"]
args = sys.argv[1:]

if "--version" in args:
    print("1.8.1")
    sys.exit(0)

pkgs = [a for a in args if not a.startswith("-")]
if not pkgs:
    sys.exit(0)

def parse_pc(name):
    # strip version constraints like >= 2.4.100
    p = os.path.join(pc_dir, f"{name}.pc")
    if not os.path.exists(p):
        return None
    vars_map = {}
    fields = {}
    for line in open(p):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line and (":" not in line or line.index("=") < line.index(":")):
            k, v = line.split("=", 1)
            for vk, vv in vars_map.items():
                v = v.replace("${" + vk + "}", vv)
            vars_map[k.strip()] = v.strip()
        elif ":" in line:
            k, v = line.split(":", 1)
            for vk, vv in vars_map.items():
                v = v.replace("${" + vk + "}", vv)
            fields[k.strip()] = v.strip()
    return fields

# Filter out >= X.Y tokens from pkgs
clean_pkgs = []
skip = False
for a in args:
    if skip:
        skip = False
        continue
    if a in (">=", "<=", "=", ">", "<"):
        skip = True
        continue
    if a.startswith("--atleast-version="):
        continue
    if not a.startswith("-"):
        clean_pkgs.append(a)

for name in clean_pkgs:
    if any(op in name for op in (">=", "<=", "=")):
        name = name.split(">=")[0].split("<=")[0].split("=")[0].strip()
    info = parse_pc(name)
    if info is None:
        sys.exit(1)
    if "--modversion" in args:
        print(info["Version"])
    elif "--cflags" in args:
        print(info.get("Cflags", ""))
    elif "--libs" in args:
        print(info.get("Libs", ""))
sys.exit(0)
EOF
chmod +x "$MENV/pkgconfig/pkgconf-shim"
export PKG_CONFIG_LIBDIR="$MENV/pkgconfig"

ln -sf "$CLANG_DIR/bin/llvm-nm" "$MENV/bin/nm"
export PATH="$MENV/bin:$PATH"

cat > "$MENV/android-arm32.cross" <<EOF
[binaries]
c = '$MENV/bin/arm-android-clang'
cpp = '$MENV/bin/arm-android-clang++'
ar = '$CLANG_DIR/bin/llvm-ar'
nm = '$CLANG_DIR/bin/llvm-nm'
objcopy = '$CLANG_DIR/bin/llvm-objcopy'
readelf = '$CLANG_DIR/bin/llvm-readelf'
strip = '$CLANG_DIR/bin/llvm-strip'
pkg-config = '$MENV/pkgconfig/pkgconf-shim'

[built-in options]
c_args = ['-DANDROID', '-Wno-error']
cpp_args = ['-DANDROID', '-Wno-error']
cpp_link_args = ['-L$MENV/lib', '-fuse-ld=lld', '-Wl,--build-id=sha1', '-lc++']
c_link_args = ['-L$MENV/lib', '-fuse-ld=lld', '-Wl,--build-id=sha1']

[host_machine]
system = 'android'
cpu_family = 'arm'
cpu = 'armv7'
endian = 'little'
EOF

cat > "$MENV/linux-host.native" <<EOF
[binaries]
c = '$MENV/bin/host-clang-mesa'
cpp = '$MENV/bin/host-clang++-mesa'
ar = '$CLANG_DIR/bin/llvm-ar'
nm = '$CLANG_DIR/bin/llvm-nm'
objcopy = '$CLANG_DIR/bin/llvm-objcopy'
readelf = '$CLANG_DIR/bin/llvm-readelf'
strip = '$CLANG_DIR/bin/llvm-strip'
pkg-config = '$MENV/pkgconfig/pkgconf-shim'
EOF

echo "[guest] Ensuring Meson >= 1.4 in $MNT/meson-py..."
if [ ! -x "$MNT/meson-py/meson.py" ]; then
  rm -rf "$MNT/meson-py" && mkdir -p "$MNT/meson-py"
  python3 - "$MNT/meson-py" <<'PY'
import json, urllib.request, zipfile, io, sys, os
dst = sys.argv[1]
meta = json.loads(urllib.request.urlopen("https://pypi.org/pypi/meson/1.6.1/json", timeout=20).read())
whl_url = [u["url"] for u in meta["urls"] if u["filename"].endswith(".whl")][0]
whl_bytes = urllib.request.urlopen(whl_url, timeout=30).read()
with zipfile.ZipFile(io.BytesIO(whl_bytes)) as z:
    z.extractall(dst)
wrapper = os.path.join(dst, "meson.py")
with open(wrapper, "w") as f:
    f.write("#!/usr/bin/env python3\nimport sys\nsys.path.insert(0, %r)\nfrom mesonbuild.mesonmain import main\nsys.exit(main())\n" % dst)
os.chmod(wrapper, 0o755)
PY
fi

echo "[guest] Running meson setup for ARM32 Android Panfrost..."
"$MNT/meson-py/meson.py" setup "$MBLD" "$MSRC" \
  --cross-file="$MENV/android-arm32.cross" \
  --native-file="$MENV/linux-host.native" \
  -Dprefix=/vendor \
  -Dlibdir=lib \
  -Ddri-drivers-path=/vendor/lib/dri \
  -Dplatforms=android \
  -Dplatform-sdk-version=34 \
  -Dandroid-stub=true \
  -Dandroid-libbacktrace=disabled \
  -Dandroid-strict=false \
  -Dgallium-drivers=panfrost \
  -Dvulkan-drivers=[] \
  -Degl=enabled \
  -Dgles1=enabled \
  -Dgles2=enabled \
  -Dopengl=false \
  -Dglx=disabled \
  -Dgbm=disabled \
  -Dllvm=disabled \
  -Dxmlconfig=disabled \
  -Dshader-cache=enabled \
  -Degl-lib-suffix=_mesa \
  -Dgles-lib-suffix=_mesa \
  -Dtools=[] \
  -Dbuild-tests=false \
  -Dbuildtype=release \
  -Db_ndebug=true

echo "[guest] Compiling Mesa3D Panfrost with ninja -j$(nproc)..."
DESTDIR="$MDST" ninja -C "$MBLD" -j"$(nproc)" install

echo "[guest] Stripping and inspecting installed Mesa libraries..."
find "$MDST" -type f -name "*.so*" -exec "$CLANG_DIR/bin/llvm-strip" --strip-unneeded {} +

ls -lh "$MDST/vendor/lib/"

rm -rf "$W/mesa_out"
mkdir -p "$W/mesa_out/egl"
cp -a "$MDST/vendor/lib/libEGL_mesa.so"* "$W/mesa_out/egl/"
cp -a "$MDST/vendor/lib/libGLESv1_CM_mesa.so"* "$W/mesa_out/egl/"
cp -a "$MDST/vendor/lib/libGLESv2_mesa.so"* "$W/mesa_out/egl/"
if [ -d "$MDST/vendor/lib/dri" ]; then
  mkdir -p "$W/mesa_out/dri"
  cp -a "$MDST/vendor/lib/dri/"* "$W/mesa_out/dri/"
fi
for extra in "$MDST/vendor/lib/libgallium"* "$MDST/vendor/lib/libglapi"*; do
  [ -e "$extra" ] && cp -a "$extra" "$W/mesa_out/"
done

for f in "$W/mesa_out/egl/"*.so "$W/mesa_out/"*.so*; do
  [ -f "$f" ] && [ ! -L "$f" ] || continue
  echo "=== $(basename "$f") ==="
  "$CLANG_DIR/bin/llvm-readelf" -h -d "$f" | grep -E "Class:|Machine:|SONAME|NEEDED"
done
GUEST_EOF

if [[ "$GALLIUM_ONLY" == 1 ]]; then
  cp -f "$WORK_SHARE/mesa_out/libgallium_dri.so" "$GALLIUM_OUT"
  ls -lh "$GALLIUM_OUT"
  echo "[DONE] ARM32 Mesa3D 25.3 Panfrost libgallium_dri.so ready at $GALLIUM_OUT!"
  exit 0
fi

echo "[2/3] Copying Mesa Panfrost vendor overlay to $OUT_HOST..."
SAVED_EGL=""
if [ -f "$OUT_HOST/egl/libEGL_mesa.so" ]; then
  SAVED_EGL="$(mktemp "${OUT_HOST%/*}/.libEGL_mesa.XXXXXX")"
  cp -p "$OUT_HOST/egl/libEGL_mesa.so" "$SAVED_EGL"
fi
rm -rf "$OUT_HOST"
mkdir -p "$OUT_HOST"
cp -a "$WORK_SHARE/mesa_out/"* "$OUT_HOST/"
if [ -n "$SAVED_EGL" ] && [ -f "$SAVED_EGL" ]; then
  cp -p "$SAVED_EGL" "$OUT_HOST/egl/libEGL_mesa.so"
  rm -f "$SAVED_EGL"
fi
ls -lh "$OUT_HOST" "$OUT_HOST/egl"
echo "[DONE] ARM32 Mesa3D 25.3 Panfrost EGL/GLES ready in $OUT_HOST!"
