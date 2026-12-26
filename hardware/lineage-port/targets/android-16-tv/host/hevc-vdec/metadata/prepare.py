"""Apply a version-checked local-only FFmpeg trace/dry patch, from clean sources."""
from pathlib import Path
import sys
import tarfile


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise RuntimeError(f"unexpected FFmpeg source near {old!r}")
    return text.replace(old, new)


def replace_range(text, start, end, new):
    i = text.index(start)
    return text[:i] + new + text[text.index(end, i + len(start)):]


def patch_decoder(s, dry):
    start = "    s->slice_initialized = 1;\n\n    if (s->avctx->hwaccel)"
    hook = """    {
        extern void ct_hevc_trace(const HEVCContext *, const H2645NAL *);
        ct_hevc_trace(s, nal);
    }
    s->slice_initialized = 1;
"""
    if dry:
        hook += "    return 0; /* Metadata only. Do not enter CABAC or reconstruction. */\n"
    s = replace_once(s, start, hook + "\n    if (s->avctx->hwaccel)")
    if not dry:
        return s

    # Reject descriptors beyond CT_HEVC_MAX_ENTRIES before allocating the
    # three per-slice WPP arrays. This private backend accepts at most 32.
    s = replace_once(s, "if (num_entry_point_offsets > get_bits_left(gb)) {",
                     "if (num_entry_point_offsets > 32 || num_entry_point_offsets > get_bits_left(gb)) {")
    # Only rpl_tab is used once CABAC, motion prediction, SAO and deblocking
    # are skipped. Its elements are RefPicListTab pointers, not actual tables.
    s = replace_range(s, "static int pic_arrays_init(", "static int pred_weight_table(", """
static int pic_arrays_init(HEVCLayerContext *l, const HEVCSPS *sps)
{
    size_t count = (size_t)sps->ctb_width * sps->ctb_height;
    l->rpl_tab_pool = ff_refstruct_pool_alloc(count * sizeof(RefPicListTab *), 0);
    return l->rpl_tab_pool ? 0 : AVERROR(ENOMEM);
}

""")
    s = replace_range(s, "    int pic_size_in_ctb  = ((sps->width", "    int new_sequence =", "")
    s = replace_range(s, "    memset(l->horizontal_bs,", "    if (IS_IDR(s))", "")
    return s


def patch_refs(s):
    # No software motion vectors. Keep DPB, RPLs, ref flags and output order.
    s = replace_range(s, "        frame->tab_mvf = ff_refstruct_pool_get(",
                      "        frame->rpl_tab = ff_refstruct_pool_get(", "")
    # Missing references are reported via HEVC_FRAME_FLAG_UNAVAILABLE. Do not
    # synthesize grey pixels on this path. The consumer rejects such references.
    s = replace_once(s, "    int i, y;\n\n    frame = alloc_frame(s, l);",
                     "\n    frame = alloc_frame(s, l);")
    return replace_range(s, "    if (!s->avctx->hwaccel) {\n        if (!l->sps->pixel_shift)",
                         "    frame->poc      = poc;", "")


def patch_buffers(s):
    # Retain valid, full-sized AVFrame objects and pooled storage for FFmpeg's
    # bookkeeping. The private dry frontend never reads or exports the planes.
    return replace_once(s, "CONFIG_MEMORY_POISONING ?\n                                                        NULL :\n                                                        av_buffer_allocz",
                        "av_buffer_alloc")


dry = sys.argv[2] != "full"
with tarfile.open(sys.argv[1], "r:xz") as archive:
    files = {"hevc/hevcdec.c": lambda s: patch_decoder(s, dry)}
    if dry:
        files.update({"hevc/refs.c": patch_refs, "get_buffer.c": patch_buffers})
    for name, apply in files.items():
        path = Path("libavcodec") / name
        original = archive.extractfile("ffmpeg-7.1.1/" + str(path)).read().decode()
        result = apply(original)
        if result != path.read_text():
            path.write_text(result)
