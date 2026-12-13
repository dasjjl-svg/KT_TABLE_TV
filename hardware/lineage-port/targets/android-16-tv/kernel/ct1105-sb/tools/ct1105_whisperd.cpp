// SPDX-License-Identifier: Apache-2.0
/*
 * ct1105_whisperd.cpp - Lightweight on-demand loopback speech-to-text daemon
 * for Kaonmedia CT1105-SB (Hi3798CV200 4x Cortex-A53 ARM64 Linux 6.12.96).
 *
 * Design invariants:
 *   1. Binds strictly to 127.0.0.1:18765 (never exposed on LAN/WAN interfaces).
 *   2. The quantized multilingual Whisper model (~57 MiB) and its KV/compute
 *      buffers are loaded on demand: by POST /v1/prewarm (answered at once
 *      with 204, loaded in a background thread; the voice service sends it
 *      when a voice session starts, i.e. when the remote's voice key is
 *      pressed) or by the first /v1/transcribe. An idle reaper frees them via
 *      whisper_free() after 5 minutes without a /v1/transcribe or
 *      /v1/prewarm request. "--preload" restores the old load at startup.
 *   3. Zero temporary audio files written to flash/USB storage; 16 kHz mono
 *      PCM16 WAV validation and float32 conversion happen purely in RAM.
 *   4. Requests are served one at a time. A /v1/transcribe request carrying
 *      "X-CT1105-Priority: low" (speculative wake-word standby checks) runs
 *      whisper_full() at nice 19; every other request keeps the daemon's
 *      inherited priority.
 */

#include "whisper.h"

#include <arpa/inet.h>
#include <atomic>
#include <cctype>
#include <cerrno>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <netinet/in.h>
#include <signal.h>
#include <string>
#include <strings.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <system_error>
#include <thread>
#include <unistd.h>
#include <vector>

namespace {

constexpr uint16_t kDefaultPort = 18765;
constexpr const char* kDefaultModelPath = "/data/local/tmp/whisper/ggml-base-q5_1.bin";
constexpr const char* kKoreanInitialPrompt =
    "지니야 유튜브 넷플릭스 라프텔 쿠팡플레이 뮤직 거실 안방 에어컨 공기청정기 외출 취침 대기화면 홈설정.";

constexpr int kLowPriorityNice = 19;            // speculative wake-standby transcriptions
constexpr int64_t kIdleUnloadMs = 5LL * 60LL * 1000LL;  // free the model after 5 min without requests
constexpr unsigned kIdleCheckSeconds = 30;

std::mutex g_whisper_mu;
struct whisper_context* g_whisper_ctx = nullptr;  // guarded by g_whisper_mu
std::atomic<int64_t> g_last_activity_ms{0};       // monotonic time of the last model-related request
std::atomic<bool> g_prewarm_running{false};       // a background prewarm loader is queued or loading

int64_t monotonic_ms() {
  using namespace std::chrono;
  return static_cast<int64_t>(duration_cast<milliseconds>(steady_clock::now().time_since_epoch()).count());
}

void note_activity() { g_last_activity_ms.store(monotonic_ms()); }

struct whisper_context* ensure_whisper_ctx_locked(const char* model_path) {
  if (g_whisper_ctx != nullptr) return g_whisper_ctx;
  struct whisper_context_params cparams = whisper_context_default_params();
  cparams.use_gpu = false;
  cparams.flash_attn = false;
  g_whisper_ctx = whisper_init_from_file_with_params(model_path, cparams);
  if (g_whisper_ctx != nullptr) note_activity();  // a fresh load gets a full idle window
  return g_whisper_ctx;
}

// Frees the model and its buffers after kIdleUnloadMs without a model-related request.
// ensure_whisper_ctx_locked() reloads it on the next transcription or prewarm.
void idle_reaper_loop() {
  for (;;) {
    sleep(kIdleCheckSeconds);
    if (monotonic_ms() - g_last_activity_ms.load() < kIdleUnloadMs) continue;
    std::lock_guard<std::mutex> lock(g_whisper_mu);
    if (g_whisper_ctx != nullptr && monotonic_ms() - g_last_activity_ms.load() >= kIdleUnloadMs) {
      whisper_free(g_whisper_ctx);
      g_whisper_ctx = nullptr;
    }
  }
}

// Answers POST /v1/prewarm without blocking the accept loop: if the reaper freed the model, a
// detached thread reloads it under g_whisper_mu, so a transcription that arrives meanwhile waits
// no longer than an on-demand load would. At most one loader thread exists at a time.
void request_prewarm(const char* model_path) {
  note_activity();
  if (g_whisper_mu.try_lock()) {
    bool resident = (g_whisper_ctx != nullptr);
    g_whisper_mu.unlock();
    if (resident) return;
  }
  bool expected = false;
  if (!g_prewarm_running.compare_exchange_strong(expected, true)) return;
  try {
    std::thread([model_path]() {
      if (access(model_path, R_OK) == 0) {
        std::lock_guard<std::mutex> lock(g_whisper_mu);
        ensure_whisper_ctx_locked(model_path);
      }
      g_prewarm_running.store(false);
    }).detach();
  } catch (const std::system_error&) {
    g_prewarm_running.store(false);  // the next transcription loads the model on demand
  }
}

// Lowers the calling thread to nice 19 for the guard's lifetime, then restores the previous
// value. Linux nice values are per thread, and ggml's CPU backend (GGML_OPENMP=OFF, no
// persistent threadpool set by whisper.cpp) creates its compute workers with pthread_create
// on every graph compute, so the workers inherit this thread's nice as well.
class ScopedLowThreadPriority {
 public:
  explicit ScopedLowThreadPriority(bool enable) {
    if (!enable) return;
    tid_ = static_cast<id_t>(syscall(SYS_gettid));
    errno = 0;
    int cur = getpriority(PRIO_PROCESS, tid_);
    if (cur == -1 && errno != 0) return;
    if (cur >= kLowPriorityNice) return;
    if (setpriority(PRIO_PROCESS, tid_, kLowPriorityNice) != 0) return;
    saved_nice_ = cur;
    active_ = true;
  }
  ~ScopedLowThreadPriority() {
    if (active_ && setpriority(PRIO_PROCESS, tid_, saved_nice_) != 0) {
      std::fprintf(stderr, "ct1105_whisperd: failed to restore thread nice %d: %s\n",
                   saved_nice_, std::strerror(errno));
    }
  }
  ScopedLowThreadPriority(const ScopedLowThreadPriority&) = delete;
  ScopedLowThreadPriority& operator=(const ScopedLowThreadPriority&) = delete;

 private:
  id_t tid_ = 0;
  int saved_nice_ = 0;
  bool active_ = false;
};

constexpr size_t kMinPcmBytes = 3200;        // 100 ms @ 16 kHz mono PCM16
constexpr size_t kMaxPcmBytes = 320000;      // 10.0 s @ 16 kHz mono PCM16
constexpr size_t kWavHeaderBytes = 44;
constexpr size_t kMaxBodyBytes = kWavHeaderBytes + kMaxPcmBytes;
constexpr size_t kMaxHeaderBytes = 8192;

uint32_t read_le32(const uint8_t* p) {
  return static_cast<uint32_t>(p[0]) |
         (static_cast<uint32_t>(p[1]) << 8) |
         (static_cast<uint32_t>(p[2]) << 16) |
         (static_cast<uint32_t>(p[3]) << 24);
}

uint16_t read_le16(const uint8_t* p) {
  return static_cast<uint16_t>(p[0]) |
         static_cast<uint16_t>(static_cast<uint16_t>(p[1]) << 8);
}

std::string json_escape(const std::string& in) {
  std::string out;
  out.reserve(in.size() + 8);
  for (unsigned char c : in) {
    switch (c) {
      case '"': out += "\\\""; break;
      case '\\': out += "\\\\"; break;
      case '\b': out += "\\b"; break;
      case '\f': out += "\\f"; break;
      case '\n': out += "\\n"; break;
      case '\r': out += "\\r"; break;
      case '\t': out += "\\t"; break;
      default:
        if (c < 0x20U) {
          char buf[8];
          std::snprintf(buf, sizeof(buf), "\\u%04x", c);
          out += buf;
        } else {
          out.push_back(static_cast<char>(c));
        }
        break;
    }
  }
  return out;
}

std::string trim_copy(const std::string& s) {
  size_t b = 0;
  while (b < s.size() && std::isspace(static_cast<unsigned char>(s[b]))) b++;
  size_t e = s.size();
  while (e > b && std::isspace(static_cast<unsigned char>(s[e - 1]))) e--;
  return s.substr(b, e - b);
}

std::string sanitize_transcript_utf8(const std::string& raw) {
  // 1. Copy only complete, well-formed UTF-8 codepoints (drops any partial multibyte tail at max_tokens)
  std::string valid;
  valid.reserve(raw.size());
  size_t i = 0;
  while (i < raw.size()) {
    unsigned char c = static_cast<unsigned char>(raw[i]);
    size_t len = 0;
    if (c < 0x80U) {
      len = 1;
    } else if ((c & 0xE0U) == 0xC0U) {
      len = 2;
    } else if ((c & 0xF0U) == 0xE0U) {
      len = 3;
    } else if ((c & 0xF8U) == 0xF0U) {
      len = 4;
    } else {
      i++;
      continue;
    }
    if (i + len > raw.size()) {
      break;  // Incomplete trailing UTF-8 sequence
    }
    bool ok = true;
    for (size_t k = 1; k < len; ++k) {
      if ((static_cast<unsigned char>(raw[i + k]) & 0xC0U) != 0x80U) {
        ok = false;
        break;
      }
    }
    if (ok) {
      valid.append(raw, i, len);
      i += len;
    } else {
      i++;
    }
  }

  std::string out = trim_copy(valid);
  // 2. If Whisper's decoder starts repeating a second sentence with the wake word or same prefix, keep sentence 1
  for (size_t p = 0; p + 2 < out.size(); ++p) {
    if ((out[p] == '.' || out[p] == '!' || out[p] == '?') && out[p + 1] == ' ') {
      std::string first = trim_copy(out.substr(0, p + 1));
      std::string rest = trim_copy(out.substr(p + 2));
      if (first.size() >= 6 && !rest.empty()) {
        std::string head = first.substr(0, std::min<size_t>(6, first.size()));
        if (rest.find("지니") == 0 || rest.find("진이") == 0 || rest.find(head) == 0) {
          return first;
        }
      }
    }
  }
  return out;
}

void send_json(int fd, int status, const char* reason, const std::string& body) {
  char hdr[256];
  int n = std::snprintf(
      hdr, sizeof(hdr),
      "HTTP/1.1 %d %s\r\n"
      "Content-Type: application/json; charset=utf-8\r\n"
      "Content-Length: %zu\r\n"
      "Connection: close\r\n\r\n",
      status, reason, body.size());
  if (n > 0) {
    (void)send(fd, hdr, static_cast<size_t>(n), 0);
    if (!body.empty()) {
      (void)send(fd, body.data(), body.size(), 0);
    }
  }
}

void send_no_content(int fd) {
  static const char kResp[] = "HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n";
  (void)send(fd, kResp, sizeof(kResp) - 1, 0);
}

bool read_exact(int fd, uint8_t* dst, size_t len) {
  size_t off = 0;
  while (off < len) {
    ssize_t r = recv(fd, dst + off, len - off, 0);
    if (r <= 0) return false;
    off += static_cast<size_t>(r);
  }
  return true;
}

void quiet_log_cb(enum ggml_log_level, const char*, void*) {}

bool validate_wav_and_extract_f32(const std::vector<uint8_t>& wav,
                                  std::vector<float>* pcmf32,
                                  int* duration_ms,
                                  bool* all_silent) {
  if (wav.size() < kWavHeaderBytes + kMinPcmBytes || wav.size() > kMaxBodyBytes) {
    return false;
  }
  const uint8_t* h = wav.data();
  if (std::memcmp(h, "RIFF", 4) != 0 ||
      std::memcmp(h + 8, "WAVE", 4) != 0 ||
      std::memcmp(h + 12, "fmt ", 4) != 0 ||
      std::memcmp(h + 36, "data", 4) != 0) {
    return false;
  }
  uint32_t riff_sz = read_le32(h + 4);
  uint32_t fmt_sz = read_le32(h + 16);
  uint16_t audio_fmt = read_le16(h + 20);
  uint16_t channels = read_le16(h + 22);
  uint32_t rate = read_le32(h + 24);
  uint32_t byte_rate = read_le32(h + 28);
  uint16_t align = read_le16(h + 32);
  uint16_t bits = read_le16(h + 34);
  uint32_t data_sz = read_le32(h + 40);

  if (fmt_sz != 16 || audio_fmt != 1 || channels != 1 || rate != 16000 ||
      byte_rate != 32000 || align != 2 || bits != 16 ||
      riff_sz != wav.size() - 8 || data_sz != wav.size() - kWavHeaderBytes ||
      (data_sz % 2) != 0) {
    return false;
  }

  size_t frames = data_sz / 2;
  *duration_ms = static_cast<int>((frames * 1000ULL) / 16000ULL);
  pcmf32->resize(frames);
  int max_abs = 0;
  const uint8_t* p = h + kWavHeaderBytes;
  for (size_t i = 0; i < frames; ++i) {
    int16_t s = static_cast<int16_t>(
        static_cast<uint16_t>(p[2 * i]) |
        static_cast<uint16_t>(static_cast<uint16_t>(p[2 * i + 1]) << 8));
    int a = s < 0 ? -static_cast<int>(s) : static_cast<int>(s);
    if (a > max_abs) max_abs = a;
    (*pcmf32)[i] = static_cast<float>(s) / 32768.0f;
  }
  *all_silent = (max_abs < 16);
  return true;
}

void handle_client(int cfd, const char* model_path, int n_threads) {
  struct timeval tv {};
  tv.tv_sec = 15;
  setsockopt(cfd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
  setsockopt(cfd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));

  std::string raw_req;
  raw_req.reserve(1024);
  char buf[2048];
  size_t header_end = std::string::npos;
  while (raw_req.size() < kMaxHeaderBytes) {
    ssize_t r = recv(cfd, buf, sizeof(buf), 0);
    if (r <= 0) return;
    raw_req.append(buf, static_cast<size_t>(r));
    header_end = raw_req.find("\r\n\r\n");
    if (header_end != std::string::npos) break;
  }
  if (header_end == std::string::npos) {
    send_json(cfd, 400, "Bad Request", "{\"error\":\"invalid_headers\"}");
    return;
  }

  std::string hdr_block = raw_req.substr(0, header_end);
  size_t line_end = hdr_block.find("\r\n");
  std::string req_line = line_end == std::string::npos ? hdr_block : hdr_block.substr(0, line_end);

  if (req_line.rfind("GET /healthz ", 0) == 0) {
    bool model_ok = (access(model_path, R_OK) == 0);
    send_json(cfd, model_ok ? 200 : 503, model_ok ? "OK" : "Service Unavailable",
              std::string("{\"ok\":") + (model_ok ? "true" : "false") +
                  ",\"engine\":\"whisper.cpp-arm64-neon\",\"model\":\"base\"}");
    return;
  }

  if (req_line.rfind("POST /v1/prewarm ", 0) == 0) {
    request_prewarm(model_path);
    send_no_content(cfd);
    return;
  }

  if (req_line.rfind("POST /v1/transcribe ", 0) != 0) {
    send_json(cfd, 404, "Not Found", "{\"error\":\"not_found\"}");
    return;
  }
  note_activity();

  size_t content_len = 0;
  bool has_len = false;
  bool low_priority = false;
  std::string lang = "ko";
  size_t pos = (line_end == std::string::npos) ? hdr_block.size() : line_end + 2;
  while (pos < hdr_block.size()) {
    size_t next = hdr_block.find("\r\n", pos);
    std::string hline = (next == std::string::npos) ? hdr_block.substr(pos) : hdr_block.substr(pos, next - pos);
    pos = (next == std::string::npos) ? hdr_block.size() : next + 2;
    size_t colon = hline.find(':');
    if (colon == std::string::npos) continue;
    std::string key = trim_copy(hline.substr(0, colon));
    std::string val = trim_copy(hline.substr(colon + 1));
    if (strcasecmp(key.c_str(), "Content-Length") == 0) {
      char* endp = nullptr;
      unsigned long parsed = std::strtoul(val.c_str(), &endp, 10);
      if (endp == val.c_str() || *endp != '\0' || parsed > kMaxBodyBytes) {
        send_json(cfd, 413, "Payload Too Large", "{\"error\":\"invalid_length\"}");
        return;
      }
      content_len = static_cast<size_t>(parsed);
      has_len = true;
    } else if (strcasecmp(key.c_str(), "X-Language") == 0) {
      if (strncasecmp(val.c_str(), "en", 2) == 0) {
        lang = "en";
      } else if (strncasecmp(val.c_str(), "ko", 2) == 0) {
        lang = "ko";
      } else if (strcasecmp(val.c_str(), "auto") == 0) {
        lang = "auto";
      } else {
        send_json(cfd, 400, "Bad Request", "{\"error\":\"unsupported_language\"}");
        return;
      }
    } else if (strcasecmp(key.c_str(), "X-CT1105-Priority") == 0) {
      // Only an exact "low" lowers priority; anything else keeps the normal priority.
      low_priority = (strcasecmp(val.c_str(), "low") == 0);
    }
  }

  if (!has_len || content_len < kWavHeaderBytes + kMinPcmBytes || content_len > kMaxBodyBytes) {
    send_json(cfd, 400, "Bad Request", "{\"error\":\"invalid_wav_size\"}");
    return;
  }

  std::vector<uint8_t> body(content_len);
  size_t already = raw_req.size() - (header_end + 4);
  if (already > content_len) already = content_len;
  if (already > 0) {
    std::memcpy(body.data(), raw_req.data() + header_end + 4, already);
  }
  if (already < content_len && !read_exact(cfd, body.data() + already, content_len - already)) {
    send_json(cfd, 400, "Bad Request", "{\"error\":\"truncated_body\"}");
    return;
  }

  std::vector<float> pcmf32;
  int duration_ms = 0;
  bool silent = false;
  if (!validate_wav_and_extract_f32(body, &pcmf32, &duration_ms, &silent)) {
    send_json(cfd, 400, "Bad Request", "{\"error\":\"invalid_wav_header\"}");
    return;
  }
  std::fill(body.begin(), body.end(), 0);
  body.clear();

  std::string out_lang = (lang == "auto") ? "ko" : lang;
  if (silent) {
    char resp[160];
    std::snprintf(resp, sizeof(resp),
                  "{\"text\":\"\",\"language\":\"%s\",\"duration_ms\":%d,\"model\":\"base\"}",
                  out_lang.c_str(), duration_ms);
    send_json(cfd, 200, "OK", resp);
    return;
  }

  std::lock_guard<std::mutex> lock(g_whisper_mu);
  struct whisper_context* ctx = ensure_whisper_ctx_locked(model_path);
  if (!ctx) {
    send_json(cfd, 503, "Service Unavailable", "{\"error\":\"model_unavailable\"}");
    return;
  }

  struct whisper_full_params wparams = whisper_full_default_params(WHISPER_SAMPLING_GREEDY);
  wparams.n_threads = n_threads;
  wparams.translate = false;
  wparams.no_context = true;
  wparams.single_segment = true;
  wparams.print_special = false;
  wparams.print_progress = false;
  wparams.print_realtime = false;
  wparams.print_timestamps = false;
  wparams.greedy.best_of = 1;
  wparams.max_tokens = 24;          // TV voice queries are short; eliminates decoder repetition loops
  wparams.suppress_blank = true;
  wparams.temperature_inc = 0.0f;   // single fast greedy pass on embedded CPU
  wparams.language = (lang == "auto") ? nullptr : lang.c_str();
  wparams.detect_language = false;
  if (out_lang == "ko") {
    wparams.initial_prompt = kKoreanInitialPrompt;
  }

  // Dynamic encoder window for <=10s voice queries (avoids unnecessary 30s/1500-frame padding)
  int needed_ctx = ((duration_ms + 999) / 1000) * 50 + 48;
  if (needed_ctx < 128) needed_ctx = 128;
  if (needed_ctx > 768) needed_ctx = 0;  // 0 = full 1500 default
  wparams.audio_ctx = needed_ctx;

  struct timeval send_tv {};
  send_tv.tv_sec = 90;
  setsockopt(cfd, SOL_SOCKET, SO_SNDTIMEO, &send_tv, sizeof(send_tv));

  int rc;
  {
    // Speculative wake-standby checks yield the CPU to the UI; manual requests are unchanged.
    ScopedLowThreadPriority low_prio(low_priority);
    rc = whisper_full(ctx, wparams, pcmf32.data(), static_cast<int>(pcmf32.size()));
  }
  std::fill(pcmf32.begin(), pcmf32.end(), 0.0f);

  if (rc != 0) {
    send_json(cfd, 500, "Internal Server Error", "{\"error\":\"inference_failed\"}");
    return;
  }

  std::string text;
  int n_segments = whisper_full_n_segments(ctx);
  for (int i = 0; i < n_segments; ++i) {
    const char* seg = whisper_full_get_segment_text(ctx, i);
    if (seg) text += seg;
  }

  text = sanitize_transcript_utf8(text);
  if (text.size() > 4096) text.resize(4096);

  std::string json = "{\"text\":\"" + json_escape(text) +
                     "\",\"language\":\"" + out_lang +
                     "\",\"duration_ms\":" + std::to_string(duration_ms) +
                     ",\"model\":\"base\"}";
  send_json(cfd, 200, "OK", json);
}

}  // namespace

int main(int argc, char** argv) {
  signal(SIGPIPE, SIG_IGN);
  whisper_log_set(quiet_log_cb, nullptr);

  const char* model_path = kDefaultModelPath;
  uint16_t port = kDefaultPort;
  int n_threads = 4;
  bool preload = false;

  for (int i = 1; i < argc; ++i) {
    if (std::strcmp(argv[i], "--model") == 0 && i + 1 < argc) {
      model_path = argv[++i];
    } else if (std::strcmp(argv[i], "--port") == 0 && i + 1 < argc) {
      port = static_cast<uint16_t>(std::atoi(argv[++i]));
    } else if (std::strcmp(argv[i], "--preload") == 0) {
      preload = true;
    } else if (std::strcmp(argv[i], "--threads") == 0 && i + 1 < argc) {
      n_threads = std::atoi(argv[++i]);
      if (n_threads < 1 || n_threads > 8) n_threads = 4;
    }
  }

  int sfd = socket(AF_INET, SOCK_STREAM, 0);
  if (sfd < 0) {
    std::perror("ct1105_whisperd socket");
    return 1;
  }
  int yes = 1;
  setsockopt(sfd, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof(yes));

  struct sockaddr_in addr {};
  addr.sin_family = AF_INET;
  addr.sin_port = htons(port);
  addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);  // 127.0.0.1 ONLY

  if (bind(sfd, reinterpret_cast<struct sockaddr*>(&addr), sizeof(addr)) < 0) {
    std::perror("ct1105_whisperd bind");
    close(sfd);
    return 1;
  }
  if (listen(sfd, 4) < 0) {
    std::perror("ct1105_whisperd listen");
    close(sfd);
    return 1;
  }

  std::fprintf(stderr, "ct1105_whisperd listening on 127.0.0.1:%u (model=%s, threads=%d)\n",
               port, model_path, n_threads);

  note_activity();

  // Optional load at startup (--preload). By default the model stays off the heap until a voice
  // session asks for it, so an idle box does not keep ~85 MB of unkillable memory.
  if (preload) {
    std::thread([model_path]() {
      if (access(model_path, R_OK) == 0) {
        std::lock_guard<std::mutex> lock(g_whisper_mu);
        ensure_whisper_ctx_locked(model_path);
      }
    }).detach();
  }

  // Idle unload; if the thread cannot start, the model simply stays resident as before.
  try {
    std::thread(idle_reaper_loop).detach();
  } catch (const std::system_error&) {
    std::fprintf(stderr, "ct1105_whisperd: idle reaper not started\n");
  }

  for (;;) {
    int cfd = accept(sfd, nullptr, nullptr);
    if (cfd < 0) {
      if (errno == EINTR) continue;
      usleep(50000);
      continue;
    }
    handle_client(cfd, model_path, n_threads);
    close(cfd);
  }
}
