#!/usr/bin/env bash
set -euo pipefail

PROJECT="${PROJECT_ROOT}"
WORK_HOST="$PROJECT/runtime/lineage-23.2/host/abi-linux-run02/work/ct1105-bt-hal-20261130"
OUT_HOST="$PROJECT/runtime/lineage-23.2/boot-ct1105-sb-bringup/bt-hal-20261130"
NDK_SYSROOT="${LINEAGE_SOURCE_ROOT}/ack-workspace/prebuilts/ndk-r26/toolchains/llvm/prebuilt/linux-x86_64/sysroot"
BIND_RO_SRC="$PROJECT/hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/bind_ro_allns.c"
TEST_BIND_RO="$PROJECT/hardware/lineage-port/targets/android-16-tv/host/test_bind_ro_linux.sh"

mkdir -p "$WORK_HOST/src" "$OUT_HOST"
if [ ! -d "$WORK_HOST/sysroot/usr/include" ]; then
  echo "[1/4] Staging NDK r26 sysroot headers + ARM32 API 31 CRT..."
  mkdir -p "$WORK_HOST/sysroot/usr/lib/arm-linux-androideabi"
  rsync -a "$NDK_SYSROOT/usr/include" "$WORK_HOST/sysroot/usr/"
  rsync -a "$NDK_SYSROOT/usr/lib/arm-linux-androideabi/31" "$WORK_HOST/sysroot/usr/lib/arm-linux-androideabi/"
  cp "$NDK_SYSROOT/usr/lib/arm-linux-androideabi/"*.a "$WORK_HOST/sysroot/usr/lib/arm-linux-androideabi/"
fi

cp "$BIND_RO_SRC" "$WORK_HOST/src/bind_ro_allns.c"
cp "$TEST_BIND_RO" "$WORK_HOST/src/test_bind_ro_linux.sh"

cat > "$WORK_HOST/src/ct1105_bt_hci_service.cpp" <<'CPP_EOF'
#define LOG_TAG "ct1105.bt_hci_hal"

#include <aidl/android/hardware/bluetooth/BnBluetoothHci.h>
#include <aidl/android/hardware/bluetooth/IBluetoothHciCallbacks.h>
#include <aidl/android/hardware/bluetooth/Status.h>
#include <android/binder_ibinder.h>
#include <android/binder_manager.h>
#include <android/binder_process.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <log/log.h>
#include <poll.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#include <chrono>
#include <memory>
#include <mutex>
#include <string>
#include <vector>

#include "async_fd_watcher.h"
#include "h4_protocol.h"

#define BTPROTO_HCI 1
#define HCI_CHANNEL_USER 1
#define HCI_CHANNEL_CONTROL 3
#define HCI_DEV_NONE 0xffff
#define HCIDEVDOWN _IOW('H', 202, int)

#define MGMT_OP_READ_INDEX_LIST 0x0003
#define MGMT_EV_CMD_COMPLETE 0x0001
#define MGMT_EV_INDEX_ADDED 0x0004
#define MGMT_PKT_SIZE_MAX 1024
#define MGMT_INDEX_NONE 0xFFFF

#define RFKILL_TYPE_BLUETOOTH 2
#define RFKILL_OP_ADD 0
#define RFKILL_OP_CHANGE 2

namespace {

struct sockaddr_hci {
  sa_family_t hci_family;
  unsigned short hci_dev;
  unsigned short hci_channel;
};

struct mgmt_pkt {
  uint16_t opcode;
  uint16_t index;
  uint16_t len;
  uint8_t data[MGMT_PKT_SIZE_MAX];
} __attribute__((packed));

struct mgmt_ev_read_index_list {
  uint16_t opcode;
  uint8_t status;
  uint16_t num_controllers;
  uint16_t index[];
} __attribute__((packed));

struct rfkill_event {
  uint32_t idx;
  uint8_t type;
  uint8_t op;
  uint8_t soft;
  uint8_t hard;
} __attribute__((packed));

void kmsg_log(const char* fmt, ...) {
  int fd = open("/dev/kmsg", O_WRONLY | O_CLOEXEC);
  if (fd < 0) return;
  char body[384];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(body, sizeof(body), fmt, ap);
  va_end(ap);
  char line[448];
  int n = snprintf(line, sizeof(line), "<6>[ct1105-bt-hal] %s\n", body);
  if (n > 0) {
    ssize_t unused = write(fd, line, static_cast<size_t>(n));
    (void)unused;
  }
  close(fd);
}

int64_t monotonic_ms() {
  struct timespec ts {};
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return static_cast<int64_t>(ts.tv_sec) * 1000 + ts.tv_nsec / 1000000;
}

void set_rfkill_bluetooth(uint8_t soft_block) {
  int fd = open("/dev/rfkill", O_RDWR | O_NONBLOCK | O_CLOEXEC);
  if (fd < 0) return;
  for (;;) {
    struct rfkill_event ev {};
    ssize_t n = read(fd, &ev, sizeof(ev));
    if (n < static_cast<ssize_t>(sizeof(ev))) break;
    if (ev.type == RFKILL_TYPE_BLUETOOTH &&
        (ev.op == RFKILL_OP_ADD || ev.op == RFKILL_OP_CHANGE)) {
      struct rfkill_event cmd = {
          .idx = ev.idx,
          .type = RFKILL_TYPE_BLUETOOTH,
          .op = RFKILL_OP_CHANGE,
          .soft = soft_block,
          .hard = 0,
      };
      ssize_t w = write(fd, &cmd, sizeof(cmd));
      (void)w;
    }
  }
  close(fd);
}

int find_sysfs_hci(int preferred) {
  char path[64];
  snprintf(path, sizeof(path), "/sys/class/bluetooth/hci%d", preferred);
  if (access(path, F_OK) == 0) return preferred;
  for (int i = 0; i < 4; ++i) {
    snprintf(path, sizeof(path), "/sys/class/bluetooth/hci%d", i);
    if (access(path, F_OK) == 0) return i;
  }
  return -1;
}

int wait_for_hci_dev(int preferred, int timeout_ms) {
  int sys_idx = find_sysfs_hci(preferred);
  if (sys_idx >= 0) return sys_idx;

  int fd = socket(PF_BLUETOOTH, SOCK_RAW | SOCK_CLOEXEC, BTPROTO_HCI);
  if (fd < 0) {
    ALOGE("socket(BTPROTO_HCI) failed: %s", strerror(errno));
    return -1;
  }

  struct sockaddr_hci addr = {
      .hci_family = AF_BLUETOOTH,
      .hci_dev = HCI_DEV_NONE,
      .hci_channel = HCI_CHANNEL_CONTROL,
  };
  if (bind(fd, reinterpret_cast<struct sockaddr*>(&addr), sizeof(addr)) < 0) {
    ALOGE("bind(HCI_CHANNEL_CONTROL) failed: %s", strerror(errno));
    close(fd);
    return find_sysfs_hci(preferred);
  }

  struct mgmt_pkt cmd = {
      .opcode = MGMT_OP_READ_INDEX_LIST,
      .index = MGMT_INDEX_NONE,
      .len = 0,
  };
  if (write(fd, &cmd, 6) != 6) {
    ALOGE("write(MGMT_OP_READ_INDEX_LIST) failed: %s", strerror(errno));
    close(fd);
    return find_sysfs_hci(preferred);
  }

  int64_t deadline = monotonic_ms() + timeout_ms;
  int found = -1;
  while (monotonic_ms() < deadline) {
    int sys_now = find_sysfs_hci(preferred);
    if (sys_now >= 0) {
      found = sys_now;
      break;
    }
    int remain = static_cast<int>(deadline - monotonic_ms());
    if (remain <= 0) break;
    int step = remain < 250 ? remain : 250;
    struct pollfd pfd = {.fd = fd, .events = POLLIN, .revents = 0};
    int pr = poll(&pfd, 1, step);
    if (pr < 0) {
      if (errno == EINTR || errno == EAGAIN) continue;
      break;
    }
    if (pr == 0 || (pfd.revents & POLLIN) == 0) continue;

    struct mgmt_pkt ev {};
    ssize_t nr = read(fd, &ev, sizeof(ev));
    if (nr < 6) continue;
    if (ev.opcode == MGMT_EV_CMD_COMPLETE && nr >= 9) {
      auto* list = reinterpret_cast<struct mgmt_ev_read_index_list*>(ev.data);
      for (uint16_t i = 0; i < list->num_controllers; ++i) {
        if (list->index[i] == preferred) {
          found = list->index[i];
          break;
        }
      }
      if (found < 0 && list->num_controllers > 0) {
        found = list->index[0];
      }
      if (found >= 0) break;
    } else if (ev.opcode == MGMT_EV_INDEX_ADDED) {
      found = ev.index;
      break;
    }
  }

  close(fd);
  return found;
}

void force_hci_down(int hci) {
  int raw = socket(AF_BLUETOOTH, SOCK_RAW | SOCK_CLOEXEC, BTPROTO_HCI);
  if (raw < 0) return;
  (void)ioctl(raw, HCIDEVDOWN, hci);
  close(raw);
}

int open_linux_hci_user_channel(int preferred) {
  set_rfkill_bluetooth(0);
  // Keep wait well below Android 16 libbluetooth_jni's ~3000 ms stack start-up watchdog so a
  // missing controller is reported as Status::UNABLE_TO_OPEN_INTERFACE before the watchdog fires.
  // This does NOT avoid the SIGABRT: the stack asserts status == SUCCESS in
  // initializationComplete (hci_backend_aidl.cc), so every start without a controller still
  // aborts com.android.bluetooth. voice_boot.sh keeps Bluetooth off and disallowed
  // (no_bluetooth user restriction) while /sys/class/bluetooth has no hci* controller.
  int hci = wait_for_hci_dev(preferred, 900);
  if (hci < 0) {
    ALOGE("No Linux Bluetooth controller (hci0) found within 900 ms");
    kmsg_log("ERROR: no hci controller found within 900ms");
    return -1;
  }

  force_hci_down(hci);

  struct sockaddr_hci addr = {
      .hci_family = AF_BLUETOOTH,
      .hci_dev = static_cast<unsigned short>(hci),
      .hci_channel = HCI_CHANNEL_USER,
  };

  for (int attempt = 0; attempt < 50; ++attempt) {
    int fd = socket(AF_BLUETOOTH, SOCK_RAW | SOCK_CLOEXEC, BTPROTO_HCI);
    if (fd < 0) {
      ALOGE("socket(HCI_CHANNEL_USER) failed: %s", strerror(errno));
      return -1;
    }
    if (bind(fd, reinterpret_cast<struct sockaddr*>(&addr), sizeof(addr)) == 0) {
      ALOGI("Bound hci%d via HCI_CHANNEL_USER (fd=%d, attempt=%d)", hci, fd, attempt);
      kmsg_log("bound hci%d via HCI_CHANNEL_USER (fd=%d attempt=%d)", hci, fd, attempt);
      return fd;
    }
    int err = errno;
    close(fd);
    if (err != EBUSY && err != EAGAIN) {
      ALOGE("bind(hci%d, HCI_CHANNEL_USER) failed: %s (%d)", hci, strerror(err), err);
      kmsg_log("ERROR: bind(hci%d, HCI_CHANNEL_USER) failed errno=%d (%s)", hci, err, strerror(err));
      return -1;
    }
    force_hci_down(hci);
    usleep(100000);
  }

  ALOGE("Timed out waiting for hci%d HCI_CHANNEL_USER to clear EBUSY", hci);
  kmsg_log("ERROR: timed out waiting for hci%d EBUSY to clear", hci);
  return -1;
}

}  // namespace

namespace aidl::android::hardware::bluetooth {

using ::android::hardware::bluetooth::async::AsyncFdWatcher;
using ::android::hardware::bluetooth::hci::H4Protocol;
using ::android::hardware::bluetooth::hci::PacketType;

class Ct1105BluetoothHci : public BnBluetoothHci {
 public:
  Ct1105BluetoothHci()
      : death_recipient_(
            AIBinder_DeathRecipient_new(&Ct1105BluetoothHci::OnBinderDied)) {}

  ::ndk::ScopedAStatus initialize(
      const std::shared_ptr<IBluetoothHciCallbacks>& cb) override {
    if (cb == nullptr) {
      ALOGE("initialize called with null callback");
      return ::ndk::ScopedAStatus::fromServiceSpecificError(-EINVAL);
    }

    {
      std::lock_guard<std::mutex> lock(mutex_);
      if (state_ != HalState::READY) {
        ALOGW("initialize called in state %d; closing stale session first",
              static_cast<int>(state_));
      }
    }
    if (state_ != HalState::READY) {
      closeInternal();
    }

    {
      std::lock_guard<std::mutex> lock(mutex_);
      state_ = HalState::INITIALIZING;
    }

    int fd = open_linux_hci_user_channel(0);
    if (fd < 0) {
      {
        std::lock_guard<std::mutex> lock(mutex_);
        state_ = HalState::READY;
      }
      cb->initializationComplete(Status::UNABLE_TO_OPEN_INTERFACE);
      return ::ndk::ScopedAStatus::ok();
    }

    {
      std::lock_guard<std::mutex> lock(mutex_);
      fd_ = fd;
      cb_ = cb;
      AIBinder_linkToDeath(cb_->asBinder().get(), death_recipient_.get(), this);

      h4_ = std::make_shared<H4Protocol>(
          fd_,
          [](const std::vector<uint8_t>&) {
            ALOGE("Unexpected HCI command packet from controller");
          },
          [cb](const std::vector<uint8_t>& acl) { cb->aclDataReceived(acl); },
          [cb](const std::vector<uint8_t>& sco) { cb->scoDataReceived(sco); },
          [cb](const std::vector<uint8_t>& evt) { cb->hciEventReceived(evt); },
          [cb](const std::vector<uint8_t>& iso) { cb->isoDataReceived(iso); },
          [this]() {
            ALOGW("HCI user channel disconnected");
            kmsg_log("HCI user channel disconnected");
            watcher_.StopWatchingFileDescriptors();
          });

      watcher_.WatchFdForNonBlockingReads(fd_, [h4 = h4_](int) {
        if (h4) h4->OnDataReady();
      });
      state_ = HalState::ONE_CLIENT;
    }

    ALOGI("IBluetoothHci initialization complete (Status::SUCCESS)");
    kmsg_log("initializationComplete(Status::SUCCESS)");
    cb->initializationComplete(Status::SUCCESS);
    return ::ndk::ScopedAStatus::ok();
  }

  ::ndk::ScopedAStatus sendHciCommand(
      const std::vector<uint8_t>& command) override {
    return sendPacket(PacketType::COMMAND, command);
  }

  ::ndk::ScopedAStatus sendAclData(const std::vector<uint8_t>& data) override {
    return sendPacket(PacketType::ACL_DATA, data);
  }

  ::ndk::ScopedAStatus sendScoData(const std::vector<uint8_t>& data) override {
    return sendPacket(PacketType::SCO_DATA, data);
  }

  ::ndk::ScopedAStatus sendIsoData(const std::vector<uint8_t>& data) override {
    return sendPacket(PacketType::ISO_DATA, data);
  }

  ::ndk::ScopedAStatus close() override {
    closeInternal();
    return ::ndk::ScopedAStatus::ok();
  }

 private:
  enum class HalState { READY, INITIALIZING, ONE_CLIENT, CLOSING };

  static void OnBinderDied(void* cookie) {
    ALOGW("Bluetooth stack binder client died; resetting HCI HAL");
    kmsg_log("binder client died; closing HCI session");
    auto* self = static_cast<Ct1105BluetoothHci*>(cookie);
    if (self) self->closeInternal();
  }

  ::ndk::ScopedAStatus sendPacket(PacketType type,
                                  const std::vector<uint8_t>& data) {
    if (data.empty()) return ::ndk::ScopedAStatus::ok();
    std::shared_ptr<H4Protocol> h4;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      h4 = h4_;
    }
    if (!h4) {
      ALOGW("Dropping packet type %d while HAL not active",
            static_cast<int>(type));
      return ::ndk::ScopedAStatus::fromServiceSpecificError(-ENODEV);
    }
    h4->Send(type, data);
    return ::ndk::ScopedAStatus::ok();
  }

  void closeInternal() {
    std::shared_ptr<IBluetoothHciCallbacks> old_cb;
    int old_fd = -1;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      if (state_ != HalState::ONE_CLIENT) {
        state_ = HalState::READY;
        return;
      }
      state_ = HalState::CLOSING;
      old_cb = std::move(cb_);
      old_fd = fd_;
      fd_ = -1;
      h4_.reset();
    }

    watcher_.StopWatchingFileDescriptors();
    if (old_cb) {
      AIBinder_unlinkToDeath(old_cb->asBinder().get(), death_recipient_.get(),
                             this);
    }
    if (old_fd >= 0) {
      ::close(old_fd);
    }

    {
      std::lock_guard<std::mutex> lock(mutex_);
      state_ = HalState::READY;
    }
    ALOGI("IBluetoothHci closed cleanly");
  }

  std::mutex mutex_;
  HalState state_{HalState::READY};
  int fd_{-1};
  std::shared_ptr<IBluetoothHciCallbacks> cb_;
  std::shared_ptr<H4Protocol> h4_;
  AsyncFdWatcher watcher_;
  ::ndk::ScopedAIBinder_DeathRecipient death_recipient_;
};

}  // namespace aidl::android::hardware::bluetooth

int main() {
  kmsg_log("starting android.hardware.bluetooth.IBluetoothHci/default service");
  ABinderProcess_setThreadPoolMaxThreadCount(2);
  ABinderProcess_startThreadPool();

  auto service =
      ::ndk::SharedRefBase::make<aidl::android::hardware::bluetooth::Ct1105BluetoothHci>();
  const std::string instance =
      std::string(aidl::android::hardware::bluetooth::Ct1105BluetoothHci::descriptor) +
      "/default";
  binder_status_t status =
      AServiceManager_addService(service->asBinder().get(), instance.c_str());
  if (status != STATUS_OK) {
    ALOGE("AServiceManager_addService(%s) failed: %d", instance.c_str(), status);
    kmsg_log("ERROR: AServiceManager_addService(%s) failed status=%d",
             instance.c_str(), status);
    return 1;
  }

  ALOGI("Registered %s with servicemanager", instance.c_str());
  kmsg_log("registered %s with servicemanager", instance.c_str());
  ABinderProcess_joinThreadPool();
  return 0;
}
CPP_EOF

echo "[2/4] Compiling ARM32 bt_hci and AArch64 bind_ro inside Lima 'abi' VM..."
LIMA_HOME="$PROJECT/runtime/abi-linux/l" "$PROJECT/hardware/tooling/lima/bin/limactl" shell abi -- bash -s <<'GUEST_EOF'
set -euo pipefail
unset LANG LANGUAGE LC_CTYPE LC_NUMERIC LC_TIME LC_COLLATE LC_MONETARY LC_MESSAGES LC_PAPER LC_NAME LC_ADDRESS LC_TELEPHONE LC_MEASUREMENT LC_IDENTIFICATION || true
export LANG=C LC_ALL=C

W="/work/ct1105-bt-hal-20261130"
GCC_TC="/source/prebuilts/gcc/linux-x86/host/x86_64-linux-glibc2.17-4.8"
CLANG_DIR="/source/prebuilts/clang/host/linux-x86/clang-r563880c"
AIDL_BIN="/source/prebuilts/sdk/tools/linux/bin/aidl"
AIDL_LIB="/source/prebuilts/sdk/tools/linux/lib64"
SYS_EXT="/work/windows-systemimage-build-run04/system-extract/system"

export LD_LIBRARY_PATH="$GCC_TC/sysroot/usr/lib:$GCC_TC/x86_64-linux/lib64:$AIDL_LIB:$CLANG_DIR/lib"

rm -rf "$W/gen" "$W/out"
mkdir -p "$W/gen/src" "$W/gen/include" "$W/out" "$W/syslib"

cp "$W/sysroot/usr/lib/arm-linux-androideabi/31/"*.so "$W/syslib/"
cp "$W/sysroot/usr/lib/arm-linux-androideabi/31/"*.o "$W/syslib/"
# Copy real Android 16 LLNDK shared libs AFTER NDK stubs so platform/vendor symbols resolve!
for lib in libbinder_ndk.so liblog.so libc++.so; do
  cp "$SYS_EXT/lib/$lib" "$W/syslib/"
done

AIDL_ROOT="/source/hardware/interfaces/bluetooth/aidl/aidl_api/android.hardware.bluetooth/1"
for f in \
  "$AIDL_ROOT/android/hardware/bluetooth/Status.aidl" \
  "$AIDL_ROOT/android/hardware/bluetooth/IBluetoothHciCallbacks.aidl" \
  "$AIDL_ROOT/android/hardware/bluetooth/IBluetoothHci.aidl"; do
  "$AIDL_BIN" --lang=ndk --structured --stability=vintf -v 1 \
    --hash=f0eb2eb6d3b970cef8fb1b6e22c4ec39a4da5119 \
    -I "$AIDL_ROOT" -o "$W/gen/src" -h "$W/gen/include" "$f"
done

# Copy & harden async_fd_watcher.cc so detach() happens if stopThread() runs on watcher thread
python3 - "$W/src/async_fd_watcher.cc" <<'PY'
from pathlib import Path
import sys
src = Path("/source/hardware/interfaces/bluetooth/async/async_fd_watcher.cc").read_text()
assert "if (std::this_thread::get_id() != thread_.get_id()) {\n    thread_.join();\n  }" in src
src = src.replace(
    "if (std::this_thread::get_id() != thread_.get_id()) {\n    thread_.join();\n  }",
    "if (std::this_thread::get_id() != thread_.get_id()) {\n    thread_.join();\n  } else if (thread_.joinable()) {\n    thread_.detach();\n  }"
)
Path(sys.argv[1]).write_text(src)
PY

CXX_INC="$CLANG_DIR/android_libc++/platform/arm/include"
CXX_LIB="$CLANG_DIR/android_libc++/platform/arm/lib"

"$CLANG_DIR/bin/clang++" \
  --target=armv7a-linux-androideabi31 \
  --sysroot="$W/sysroot" \
  -march=armv7-a -mthumb -mfpu=neon \
  -std=c++20 -Oz -fPIE -pie \
  -nostdinc++ \
  -isystem "$CXX_INC" \
  -isystem "$CLANG_DIR/include/c++/v1" \
  -D__ANDROID_VENDOR__ \
  -I"$W/gen/include" \
  -I"/source/frameworks/native/libs/binder/ndk/include_cpp" \
  -I"/source/frameworks/native/libs/binder/ndk/include_ndk" \
  -I"/source/frameworks/native/libs/binder/ndk/include_platform" \
  -I"/source/system/logging/liblog/include" \
  -I"/source/hardware/interfaces/bluetooth/hci" \
  -I"/source/hardware/interfaces/bluetooth/async" \
  "$W/src/ct1105_bt_hci_service.cpp" \
  "$W/gen/src/android/hardware/bluetooth/IBluetoothHci.cpp" \
  "$W/gen/src/android/hardware/bluetooth/IBluetoothHciCallbacks.cpp" \
  "/source/hardware/interfaces/bluetooth/hci/h4_protocol.cc" \
  "/source/hardware/interfaces/bluetooth/hci/hci_packetizer.cc" \
  "$W/src/async_fd_watcher.cc" \
  -nostdlib++ \
  -L"$W/syslib" \
  -Wl,--gc-sections,-s,--build-id=sha1 \
  "$CXX_LIB/libc++_static.a" "$CXX_LIB/libc++abi.a" \
  -lbinder_ndk -llog -lc -lm -ldl \
  -o "$W/out/bt_hci"

echo "=== bt_hci ELF header & NEEDED libs ==="
"$CLANG_DIR/bin/llvm-readelf" -h -d "$W/out/bt_hci" | grep -E "Class:|Machine:|Type:|NEEDED|SONAME"

# Compile freestanding AArch64 bind_ro_allns -> bind_ro
"$CLANG_DIR/bin/clang" \
  --target=aarch64-linux-gnu \
  -Oz -ffreestanding -fno-stack-protector -fno-asynchronous-unwind-tables \
  -nostdlib -static -Wl,--build-id=none,-s,-z,max-page-size=4096 \
  "$W/src/bind_ro_allns.c" \
  -o "$W/out/bind_ro"

echo "=== bind_ro ELF header ==="
"$CLANG_DIR/bin/llvm-readelf" -h -l "$W/out/bind_ro"
GUEST_EOF

echo "[3/4] Copying bt_hci and bind_ro to $OUT_HOST..."
cp "$WORK_HOST/out/bt_hci" "$OUT_HOST/bt_hci"
cp "$WORK_HOST/out/bind_ro" "$OUT_HOST/bind_ro"
chmod 0755 "$OUT_HOST/bt_hci" "$OUT_HOST/bind_ro"
ls -lh "$OUT_HOST/"
shasum -a 256 "$OUT_HOST/bt_hci" "$OUT_HOST/bind_ro"
echo "[DONE] Built bt_hci and bind_ro cleanly!"
