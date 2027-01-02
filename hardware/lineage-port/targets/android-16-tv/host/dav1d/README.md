# CT1105-SB AV1 Decoder

**v1.1.8** ships the same decoder as v1.1.7 and uses software AV1 decoding. The [4K and picture-in-picture tests](../../../../../../docs/WORK_IN_PROGRESS_KO.md#영상-코덱과-화면-속-화면) used HEVC and AVC on a separate development kernel. The [TV player](../../apps/CT1105Player/README.md) and the decoder are built separately.

The vendor component `c2.ct1105.av1.decoder` is based on AOSP C2SoftDav1dDec. On the Android 16 TV build the Codec2 service uses ARMv7. For eligible streams it starts one static AArch64 process per decoder to use dav1d's optimized NEON code. One private socket and one bounded memfd carry compressed packets, metadata and decoded I420 planes. The service maps the output read-only and converts directly into the C2 graphic block. The process finishes with the decoder. The CPU time of the HAL alone excludes this worker.

The worker accepts 8-bit 4:2:0 SDR sequences with one operating point, even dimensions up to 1920×1088 and a compressed temporal unit no larger than 2 MiB, with at most one presented picture. The vendor XML advertises up to 1920×1080. The local ARMv7 dav1d implementation handles unsupported sequence headers and worker startup failure. A fatal worker error after the stream starts requires restarting at a random access point. Reference pictures are not transferred between decoders. An Android AV1 fallback remains available up to 720p.

## Build

The host requires the Android NDK r30, Ninja, Meson 1.7.2 and the [dav1d 1.6.0 source archive](https://downloads.videolan.org/pub/videolan/dav1d/1.6.0/). The tarball is checked against a pinned SHA-256 before unpacking. Set `DAV1D_TARBALL` to provide it outside the local runtime cache. The existing venv is used when available. A fresh environment can install Meson with `python3 -m pip install --require-hashes -r requirements.txt`.

From the project root on the development Mac run

```sh
bash hardware/lineage-port/targets/android-16-tv/kernel/ct1105-sb/build_ct1105_v7_hals_mac.sh --all /tmp/ct1105-media-out
```

Keep `c2_hal`, `ct1105-dav1d64`, and [media_codecs_v7.xml](../../kernel/ct1105-sb/tools/media_codecs_v7.xml) together. Both executables must be root-owned and mode 0755. The worker path is `/data/local/tmp/ct1105-dav1d64`. The app-facing decoder is a software component. Only HEVC Main on the supported paths uses the SoC VDEC.

## Alternate reference frames

If a temporal unit contains hidden references, dav1d can return EAGAIN from both send and receive after consuming the remaining OBUs of a previous packet. The component retries that same pending input once after such a receive. A second consecutive pair without a picture fails instead of spinning. A returned picture resets the retry limit. This covers both in-process and remote decoding.

See the [HEVC build inputs](../hevc-vdec/) for the shared HAL dependencies. Hardware HEVC support also requires a compatible board input.
