/* Host regression driver for the CT1105 build's private libvpx. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "vpx/vp8dx.h"
#include "vpx/internal/vpx_codec_internal.h"
#include "vp9/vp9_dx_iface.h"
#include "md5_utils.h"

static void require(int ok, const char *message) {
  if (!ok) {
    fprintf(stderr, "%s\n", message);
    exit(1);
  }
}

static uint64_t read_le(const uint8_t *p, int bytes) {
  uint64_t value = 0;
  while (bytes > 0) value = (value << 8) | p[--bytes];
  return value;
}

static void verify_segment(vpx_codec_ctx_t *decoder, const char *path,
                           int expect_row, int *allocated, uint64_t *serial) {
  uint8_t header[32], packet[12];
  FILE *file = fopen(path, "rb");
  require(file != NULL, "Cannot open IVF input");
  require(fread(header, 1, 32, file) == 32 && !memcmp(header, "DKIF", 4) &&
          !memcmp(header + 8, "VP90", 4), "Expected VP9 IVF");
  const int width = read_le(header + 12, 2), height = read_le(header + 14, 2);
  unsigned count = 0;
  size_t length;
  while ((length = fread(packet, 1, 12, file)) != 0) {
    const size_t size = read_le(packet, 4);
    require(length == 12 && size > 0 && size <= 4 * 1024 * 1024, "Bad packet");
    uint8_t *data = malloc(size);
    require(data && fread(data, 1, size, file) == size, "Truncated packet");
    const uintptr_t pts_tag = (uintptr_t)(++*serial);
    require(vpx_codec_decode(decoder, data, size, (void *)pts_tag, 0) == VPX_CODEC_OK,
            vpx_codec_error(decoder));
    free(data);

    VP9Decoder *state = ((vpx_codec_alg_priv_t *)decoder->priv)->pbi;
    require(state && state->frame_row_mt == expect_row, "Wrong worker selection");
    if (expect_row) *allocated = 1;
    require((state->row_mt_worker_data != NULL) == *allocated, "Unexpected row workspace state");
    if (*allocated)
      require(state->row_mt_worker_data->num_sbs <= 30 * 17, "Row workspace exceeded 1080p");

    vpx_codec_iter_t it = NULL;
    vpx_image_t *image = vpx_codec_get_frame(decoder, &it);
    require(image && (uintptr_t)image->user_priv == pts_tag &&
            image->d_w == (unsigned)width && image->d_h == (unsigned)height,
            "Unexpected image or presentation order");
    MD5Context hash;
    uint8_t digest[16];
    MD5Init(&hash);
    int sample_bytes = (image->fmt & VPX_IMG_FMT_HIGHBITDEPTH) ? 2 : 1;
    for (int plane = 0; plane < 3; ++plane) {
      unsigned cols = plane ? (width + 1) / 2 : width;
      unsigned rows = plane ? (height + 1) / 2 : height;
      for (unsigned y = 0; y < rows; ++y)
        MD5Update(&hash, image->planes[plane] + (size_t)y * image->stride[plane],
                  cols * sample_bytes);
    }
    MD5Final(digest, &hash);
    printf("%llu ", (unsigned long long)read_le(packet + 4, 8));
    for (unsigned i = 0; i < sizeof(digest); ++i) printf("%02x", digest[i]);
    putchar('\n');
    require(!vpx_codec_get_frame(decoder, &it), "Unexpected extra frame");
    ++count;
  }
  require(!ferror(file) && count == read_le(header + 24, 4), "Wrong frame count");
  fclose(file);
}

int main(int argc, char **argv) {
  require(argc >= 5 && (argc - 3) % 2 == 0, "test threads requested [input expect_row]...");
  vpx_codec_ctx_t decoder = {0};
  vpx_codec_dec_cfg_t config = {0};
  config.threads = atoi(argv[1]);
  int requested = atoi(argv[2]), allocated = 0;
  uint64_t serial = 0;
  require(vpx_codec_dec_init(&decoder, vpx_codec_vp9_dx(), &config, 0) == VPX_CODEC_OK, "decoder init");
  require(vpx_codec_control(&decoder, VP9D_SET_ROW_MT, requested) == VPX_CODEC_OK, "row mode");
  for (int i = 3; i < argc; i += 2)
    verify_segment(&decoder, argv[i], requested && config.threads > 1 && atoi(argv[i + 1]),
                   &allocated, &serial);
  require(vpx_codec_destroy(&decoder) == VPX_CODEC_OK, "decoder cleanup");
  return 0;
}
