#ifndef CT_HEVC_H
#define CT_HEVC_H

#include <stdint.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* CT1105 test streams only: 8-bit 4:2:0, single layer, one independent slice,
 * no tiles, no PCM, no custom scaling matrices, no long-term references. */
enum { CT_HEVC_MAX_REFS = 4, CT_HEVC_MAX_ENTRIES = 32 };

typedef struct ct_hevc_sps {
    uint16_t pic_width_in_luma_samples, pic_height_in_luma_samples;
    uint8_t log2_min_luma_coding_block_size_minus3, log2_diff_max_min_luma_coding_block_size;
    uint8_t log2_min_luma_transform_block_size_minus2, log2_diff_max_min_luma_transform_block_size;
    uint8_t max_transform_hierarchy_depth_inter, max_transform_hierarchy_depth_intra;
    uint8_t strong_intra_smoothing_enabled_flag, sample_adaptive_offset_enabled_flag;
    uint8_t amp_enabled_flag, sps_temporal_mvp_enabled_flag;
    uint8_t log2_max_pic_order_cnt_lsb_minus4, sps_max_dec_pic_buffering_minus1;
} ct_hevc_sps;

typedef struct ct_hevc_pps {
    uint8_t log2_parallel_merge_level_minus2, weighted_bipred_flag, weighted_pred_flag;
    uint8_t transform_skip_enabled_flag, sign_data_hiding_enabled_flag;
    uint8_t entropy_coding_sync_enabled_flag, diff_cu_qp_delta_depth;
    uint8_t cu_qp_delta_enabled_flag, transquant_bypass_enabled_flag, constrained_intra_pred_flag;
    int8_t pps_cb_qp_offset, pps_cr_qp_offset, init_qp_minus26;
} ct_hevc_pps;

typedef struct ct_hevc_slice {
    uint8_t slice_temporal_mvp_enabled_flag, collocated_from_l0_flag, collocated_ref_idx;
    uint8_t five_minus_max_num_merge_cand, cabac_init_flag, mvd_l1_zero_flag;
    uint8_t slice_sao_luma_flag, slice_sao_chroma_flag, slice_deblocking_filter_disabled_flag;
    uint8_t slice_loop_filter_across_slices_enabled_flag;
    int8_t slice_qp_delta, slice_qp, slice_cb_qp_offset, slice_cr_qp_offset;
    int8_t slice_tc_offset_div2, slice_beta_offset_div2;
    uint8_t luma_log2_weight_denom, chroma_log2_weight_denom;
} ct_hevc_slice;

typedef struct ct_hevc_weight {
    /* Effective values, including inferred defaults. Component order Y, Cb, Cr. */
    int16_t weight[3], offset[3];
} ct_hevc_weight;

typedef struct ct_hevc_frame {
    /* All offsets are absolute byte offsets in the original Annex B input. */
    uint32_t index, au_offset, au_size, nal_offset, nal_size, cabac_offset, cabac_size;
    int32_t poc;
    uint8_t nal_unit_type, temporal_id, slice_type; /* B=0, P=1, I=2 */
    uint8_t num_l0, num_l1, num_st_curr_before, num_st_curr_after, num_st_foll;
    int32_t l0[CT_HEVC_MAX_REFS], l1[CT_HEVC_MAX_REFS];
    int32_t st_curr_before[CT_HEVC_MAX_REFS], st_curr_after[CT_HEVC_MAX_REFS];
    int32_t st_foll[CT_HEVC_MAX_REFS];
    ct_hevc_sps sps;
    ct_hevc_pps pps;
    ct_hevc_slice slice;
    uint8_t num_entry_point_offsets;
    uint32_t entry_point_offset[CT_HEVC_MAX_ENTRIES]; /* Individual EBSP lengths. */
    ct_hevc_weight weights[2][CT_HEVC_MAX_REFS]; /* [list][ref_idx] */
} ct_hevc_frame;

/* Synchronous. frame expires on callback return. Return 0 to continue.
 * ct_hevc_parse returns the number of AUs on success, negative on failure.
 * A negative callback return is propagated. No input padding is required. */
typedef int (*ct_hevc_callback)(void *opaque, const ct_hevc_frame *frame);
int ct_hevc_parse(const uint8_t *annexb, size_t size, ct_hevc_callback cb, void *opaque);

/* As above, supplying byte-aligned slice payload after EPB removal.
 * The read-only payload also expires on callback return. rbsp_size includes
 * RBSP trailing bits. It may be smaller than the original frame->cabac_size. */
typedef int (*ct_hevc_rbsp_callback)(void *opaque, const ct_hevc_frame *frame,
                                     const uint8_t *cabac_rbsp, size_t rbsp_size);
int ct_hevc_parse_rbsp(const uint8_t *annexb, size_t size, ct_hevc_rbsp_callback cb, void *opaque);

/* Codec2 frontend for a 1920x1080 Main stream. Create a new instance after
 * seek, flush, discontinuity or failure. One complete Annex B AU per push,
 * in decode order. Include VPS, SPS, PPS and an IDR or CRA in the initial AU.
 * Return 1 after a synchronous callback, 0 without a callback for leading
 * RASL pictures skipped only when starting at CRA, negative on error.
 * Offsets are relative to this AU. Index counts emitted pictures only. POC
 * and reference POCs are relative to the initial CRA or latest IDR.
 * A stream is single-threaded. Do not call push/free from its callback. */
typedef struct ct_hevc_stream ct_hevc_stream;
enum { CT_HEVC_STREAM_MAX_AU = 2 * 1024 * 1024, CT_HEVC_STREAM_MAX_NALS = 32 };
typedef struct ct_hevc_color {
    uint8_t primaries, transfer, coeffs, fullRange;
} ct_hevc_color;
ct_hevc_stream *ct_hevc_stream_new(void);
int ct_hevc_stream_push(ct_hevc_stream *stream, const uint8_t *au, size_t size,
                        ct_hevc_rbsp_callback cb, void *opaque);
/* Mirrors AVFrame color fields in the Codec2 frontend. Available inside
 * the callback or after a successful push. Returns zero on success. */
int ct_hevc_stream_color(const ct_hevc_stream *stream, ct_hevc_color *out);
void ct_hevc_stream_free(ct_hevc_stream *stream);

#ifdef __cplusplus
}
#endif
#endif
