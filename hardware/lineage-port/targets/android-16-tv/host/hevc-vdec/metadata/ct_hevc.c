/* Compact native view of the FFmpeg decoder's current slice. */
#include <string.h>
#include "config.h"
#include "libavcodec/avcodec.h"
#include "libavcodec/hevc/hevcdec.h"
#include "ct_hevc.h"

typedef struct Parse {
    ct_hevc_callback callback;
    ct_hevc_rbsp_callback rbsp;
    void *opaque;
    unsigned index, au, header, end;
    int error, streaming;
    int32_t poc_origin;
    int skip_leading_rasl;
    ct_hevc_color color;
    int color_valid;
} Parse;

struct ct_hevc_stream {
    Parse state;
    AVCodecContext *codec;
    AVPacket *packet;
    AVFrame *frame;
    unsigned decoded;
    int failed;
};

/* Match messages.h, the five picture slots, and the three output slots.
 * Generic syntax checks in emit() apply to both this and the bench API. */
static int supported(const HEVCContext *s, const H2645NAL *nal)
{
    const HEVCPPS *p = s->pps;
    const HEVCSPS *v = p->sps;
    const SliceHeader *h = &s->sh;
    const PTLCommon *ptl = &v->ptl.general_ptl;
    const HEVCWindow *win = &v->output_window;
    int trc = v->vui.common.transfer_characteristics;
    if (ptl->profile_space || ptl->profile_idc != AV_PROFILE_HEVC_MAIN ||
        ptl->interlaced_source_flag || v->vui.field_seq_flag ||
        (s->cur_frame->f->flags & AV_FRAME_FLAG_INTERLACED) ||
        trc == AVCOL_TRC_SMPTE2084 || trc == AVCOL_TRC_ARIB_STD_B67 ||
        v->width != 1920 || v->height != 1080 || win->left_offset ||
        win->right_offset || win->top_offset || win->bottom_offset ||
        v->vps->nb_layers != 1 || v->max_sub_layers != 1 ||
        v->temporal_layer[0].max_dec_pic_buffering > CT_HEVC_MAX_REFS + 1 ||
        v->temporal_layer[0].num_reorder_pics > 2 ||
        v->log2_min_cb_size != 3 || v->log2_ctb_size != 6 ||
        v->log2_min_tb_size != 2 || v->log2_max_trafo_size != 5 ||
        v->extension_present || p->pps_extension_present_flag ||
        p->diff_cu_qp_delta_depth > 3 || !h->pic_output_flag ||
        h->num_entry_point_offsets != (p->entropy_coding_sync_enabled_flag ? 16 : 0) ||
        h->slice_qp < 0 || h->slice_qp > 51 ||
        s->rps[ST_CURR_BEF].nb_refs + s->rps[ST_CURR_AFT].nb_refs +
        s->rps[ST_FOLL].nb_refs > CT_HEVC_MAX_REFS)
        return AVERROR(ENOSYS);
    /* The hardware needs a non-empty byte-aligned CABAC payload, including
     * its stop bit. This is not a CABAC validator. */
    unsigned end = nal->size;
    while (end > h->data_offset && !nal->data[end-1]) --end;
    return end > h->data_offset ? 0 : AVERROR_INVALIDDATA;
}

static int refs(const RefPicList *list, unsigned count, int32_t *dst)
{
    if (count > CT_HEVC_MAX_REFS || list->nb_refs != (int)count) return AVERROR_INVALIDDATA;
    for (unsigned i = 0; i < count; i++) {
        if (!list->ref[i] || (list->ref[i]->flags & HEVC_FRAME_FLAG_UNAVAILABLE))
            return AVERROR_INVALIDDATA;
        dst[i] = list->ref[i]->poc;
    }
    return 0;
}

static int relative_pocs(int32_t *values, unsigned count, int32_t origin)
{
    for (unsigned i = 0; i < count; ++i) {
        int64_t value = (int64_t)values[i] - origin;
        if (value < 0 || value > INT32_MAX) return AVERROR_INVALIDDATA;
        values[i] = (int32_t)value;
    }
    return 0;
}

static int emit(Parse *ctx, const HEVCContext *s, const H2645NAL *nal)
{
    const HEVCPPS *p = s->pps;
    const HEVCSPS *v = p->sps;
    const SliceHeader *h = &s->sh;
    ct_hevc_frame r;
    memset(&r, 0, sizeof(r));
    if (v->bit_depth != 8 || v->bit_depth_chroma != 8 || v->chroma_format_idc != 1 ||
        v->width > UINT16_MAX || v->height > UINT16_MAX ||
        v->pcm_enabled || v->scaling_list_enabled || p->scaling_list_data_present_flag ||
        p->tiles_enabled_flag || nal->nuh_layer_id || !h->first_slice_in_pic_flag ||
        h->dependent_slice_segment_flag || h->slice_segment_addr || s->cur_frame->needs_fg ||
        s->rps[LT_CURR].nb_refs || s->rps[LT_FOLL].nb_refs ||
        h->num_entry_point_offsets > CT_HEVC_MAX_ENTRIES ||
        h->nb_refs[0] > CT_HEVC_MAX_REFS || h->nb_refs[1] > CT_HEVC_MAX_REFS)
        return AVERROR(ENOSYS);
    if (nal->raw_size != (int)(ctx->end - ctx->header) || nal->size <= 0 ||
        h->data_offset >= (unsigned)nal->size)
        return AVERROR_INVALIDDATA;
    if (ctx->streaming) {
        int status = supported(s, nal);
        if (status < 0) return status;
    }

    unsigned header_bytes = h->data_offset;
    for (unsigned i = 2; i < header_bytes; ++i) {
        const uint8_t *q = nal->raw_data + i;
        if (q[0] == 3 && !q[-2] && !q[-1] && ++header_bytes >= (unsigned)nal->raw_size)
            return AVERROR_INVALIDDATA;
    }
    r.index = ctx->index;
    r.au_offset = ctx->au;
    r.au_size = ctx->end - ctx->au;
    r.nal_offset = ctx->header;
    r.nal_size = nal->raw_size;
    r.cabac_offset = r.nal_offset + header_bytes;
    r.cabac_size = r.nal_size - header_bytes;
    r.poc = s->cur_frame->poc;
    r.nal_unit_type = nal->type;
    r.temporal_id = nal->temporal_id;
    r.slice_type = h->slice_type;
    r.num_entry_point_offsets = h->num_entry_point_offsets;
    unsigned remaining = r.cabac_size;
    for (int i = 0; i < h->num_entry_point_offsets; i++) {
        unsigned n = h->entry_point_offset[i];
        if (!n || n >= remaining) return AVERROR_INVALIDDATA;
        r.entry_point_offset[i] = n;
        remaining -= n;
    }
    r.num_l0 = h->nb_refs[0];
    r.num_l1 = h->nb_refs[1];
    r.num_st_curr_before = s->rps[ST_CURR_BEF].nb_refs;
    r.num_st_curr_after = s->rps[ST_CURR_AFT].nb_refs;
    r.num_st_foll = s->rps[ST_FOLL].nb_refs;
    const int initial_cra = ctx->streaming && !ctx->index && nal->type == 21;
    if (initial_cra) {
        if (h->slice_type != HEVC_SLICE_I || r.num_l0 || r.num_l1 ||
            r.num_st_curr_before || r.num_st_curr_after)
            return AVERROR_INVALIDDATA;
        /* A seek starts with no previous GOP. FFmpeg creates unavailable
         * placeholders for unused older pictures retained only for RASL. */
        for (unsigned i = 0; i < r.num_st_foll; ++i) {
            const HEVCFrame *old = s->rps[ST_FOLL].ref[i];
            if (!old || !(old->flags & HEVC_FRAME_FLAG_UNAVAILABLE) || old->poc >= r.poc)
                return AVERROR_INVALIDDATA;
        }
        r.num_st_foll = 0;
        ctx->poc_origin = r.poc;
        ctx->skip_leading_rasl = 1;
    } else if (nal->type == 19 || nal->type == 20) {
        ctx->poc_origin = 0;
    }
    if ((r.num_l0 && refs(&s->cur_frame->refPicList[0], r.num_l0, r.l0)) ||
        (r.num_l1 && refs(&s->cur_frame->refPicList[1], r.num_l1, r.l1)) ||
        refs(&s->rps[ST_CURR_BEF], r.num_st_curr_before, r.st_curr_before) ||
        refs(&s->rps[ST_CURR_AFT], r.num_st_curr_after, r.st_curr_after) ||
        (!initial_cra && refs(&s->rps[ST_FOLL], r.num_st_foll, r.st_foll)))
        return AVERROR_INVALIDDATA;
    /* Do not change FFmpeg's DPB or POC wrap state. Normalize only the copy
     * exposed to hardware. The initial raw POC may itself be negative. */
    if (ctx->streaming &&
        (relative_pocs(&r.poc, 1, ctx->poc_origin) ||
         relative_pocs(r.l0, r.num_l0, ctx->poc_origin) ||
         relative_pocs(r.l1, r.num_l1, ctx->poc_origin) ||
         relative_pocs(r.st_curr_before, r.num_st_curr_before, ctx->poc_origin) ||
         relative_pocs(r.st_curr_after, r.num_st_curr_after, ctx->poc_origin) ||
         relative_pocs(r.st_foll, r.num_st_foll, ctx->poc_origin)))
        return AVERROR_INVALIDDATA;

    r.sps.pic_width_in_luma_samples = v->width;
    r.sps.pic_height_in_luma_samples = v->height;
    r.sps.log2_min_luma_coding_block_size_minus3 = v->log2_min_cb_size - 3;
    r.sps.log2_diff_max_min_luma_coding_block_size = v->log2_diff_max_min_coding_block_size;
    r.sps.log2_min_luma_transform_block_size_minus2 = v->log2_min_tb_size - 2;
    r.sps.log2_diff_max_min_luma_transform_block_size = v->log2_diff_max_min_transform_block_size;
    r.sps.max_transform_hierarchy_depth_inter = v->max_transform_hierarchy_depth_inter;
    r.sps.max_transform_hierarchy_depth_intra = v->max_transform_hierarchy_depth_intra;
    r.sps.strong_intra_smoothing_enabled_flag = v->strong_intra_smoothing_enabled;
    r.sps.sample_adaptive_offset_enabled_flag = v->sao_enabled;
    r.sps.amp_enabled_flag = v->amp_enabled;
    r.sps.sps_temporal_mvp_enabled_flag = v->temporal_mvp_enabled;
    r.sps.log2_max_pic_order_cnt_lsb_minus4 = v->log2_max_poc_lsb - 4;
    r.sps.sps_max_dec_pic_buffering_minus1 = v->temporal_layer[v->max_sub_layers-1].max_dec_pic_buffering - 1;

    r.pps.log2_parallel_merge_level_minus2 = p->log2_parallel_merge_level - 2;
    r.pps.weighted_bipred_flag = p->weighted_bipred_flag;
    r.pps.weighted_pred_flag = p->weighted_pred_flag;
    r.pps.transform_skip_enabled_flag = p->transform_skip_enabled_flag;
    r.pps.sign_data_hiding_enabled_flag = p->sign_data_hiding_flag;
    r.pps.entropy_coding_sync_enabled_flag = p->entropy_coding_sync_enabled_flag;
    r.pps.diff_cu_qp_delta_depth = p->diff_cu_qp_delta_depth;
    r.pps.cu_qp_delta_enabled_flag = p->cu_qp_delta_enabled_flag;
    r.pps.transquant_bypass_enabled_flag = p->transquant_bypass_enable_flag;
    r.pps.constrained_intra_pred_flag = p->constrained_intra_pred_flag;
    r.pps.pps_cb_qp_offset = p->cb_qp_offset;
    r.pps.pps_cr_qp_offset = p->cr_qp_offset;
    r.pps.init_qp_minus26 = p->pic_init_qp_minus26;

    int inter = h->slice_type != HEVC_SLICE_I;
    int b = h->slice_type == HEVC_SLICE_B;
    int idr = nal->type == 19 || nal->type == 20;
    r.slice.slice_temporal_mvp_enabled_flag = !idr && h->slice_temporal_mvp_enabled_flag;
    r.slice.collocated_from_l0_flag = !(b && h->slice_temporal_mvp_enabled_flag && h->collocated_list);
    r.slice.collocated_ref_idx = inter && h->slice_temporal_mvp_enabled_flag ? h->collocated_ref_idx : 0;
    r.slice.five_minus_max_num_merge_cand = inter ? 5 - h->max_num_merge_cand : 0;
    r.slice.cabac_init_flag = inter && h->cabac_init_flag;
    r.slice.mvd_l1_zero_flag = b && h->mvd_l1_zero_flag;
    r.slice.slice_sao_luma_flag = h->slice_sample_adaptive_offset_flag[0];
    r.slice.slice_sao_chroma_flag = h->slice_sample_adaptive_offset_flag[1];
    r.slice.slice_deblocking_filter_disabled_flag = h->disable_deblocking_filter_flag;
    r.slice.slice_loop_filter_across_slices_enabled_flag = h->slice_loop_filter_across_slices_enabled_flag;
    r.slice.slice_qp_delta = h->slice_qp_delta;
    r.slice.slice_qp = h->slice_qp;
    r.slice.slice_cb_qp_offset = h->slice_cb_qp_offset;
    r.slice.slice_cr_qp_offset = h->slice_cr_qp_offset;
    r.slice.slice_tc_offset_div2 = h->tc_offset / 2;
    r.slice.slice_beta_offset_div2 = h->beta_offset / 2;

    if ((p->weighted_pred_flag && h->slice_type == HEVC_SLICE_P) ||
        (p->weighted_bipred_flag && b)) {
        r.slice.luma_log2_weight_denom = h->luma_log2_weight_denom;
        r.slice.chroma_log2_weight_denom = h->chroma_log2_weight_denom;
        for (int l = 0; l < 2; ++l) {
            for (unsigned i = 0; i < h->nb_refs[l]; ++i) {
                ct_hevc_weight *w = &r.weights[l][i];
                w->weight[0] = l ? h->luma_weight_l1[i] : h->luma_weight_l0[i];
                w->offset[0] = l ? h->luma_offset_l1[i] : h->luma_offset_l0[i];
                for (int c = 0; c < 2; ++c) {
                    w->weight[c+1] = l ? h->chroma_weight_l1[i][c] : h->chroma_weight_l0[i][c];
                    w->offset[c+1] = l ? h->chroma_offset_l1[i][c] : h->chroma_offset_l0[i][c];
                }
            }
        }
    }
    if (ctx->streaming) {
        const AVFrame *frame = s->cur_frame->f;
        ctx->color.primaries = frame->color_primaries;
        ctx->color.transfer = frame->color_trc;
        ctx->color.coeffs = frame->colorspace;
        ctx->color.fullRange = frame->color_range == AVCOL_RANGE_JPEG;
        ctx->color_valid = 1;
    }
    if (ctx->rbsp)
        return ctx->rbsp(ctx->opaque, &r, nal->data + h->data_offset, nal->size - h->data_offset);
    return ctx->callback(ctx->opaque, &r);
}

void ct_hevc_trace(const HEVCContext *s, const H2645NAL *nal)
{
    Parse *ctx = s->avctx->opaque;
    if (!ctx->error) ctx->error = emit(ctx, s, nal);
    ++ctx->index;
}

static int send_au(AVCodecContext *codec, Parse *ctx, AVPacket *packet, AVFrame *frame,
                   const uint8_t *data, unsigned *decoded)
{
    unsigned previous = ctx->index;
    int ret;
    if (data) {
        unsigned count = ctx->end - ctx->au;
        if (count > INT_MAX - AV_INPUT_BUFFER_PADDING_SIZE) return AVERROR(EINVAL);
        if ((ret = av_new_packet(packet, count)) < 0) return ret;
        memcpy(packet->data, data + ctx->au, count);
    }
    ret = avcodec_send_packet(codec, data ? packet : NULL);
    av_packet_unref(packet);
    if (ctx->error) return ctx->error < 0 ? ctx->error : AVERROR_EXIT;
    if (ret < 0) return ret;
    while ((ret = avcodec_receive_frame(codec, frame)) == 0) {
        if (frame->decode_error_flags || (frame->flags & AV_FRAME_FLAG_CORRUPT))
            return AVERROR_INVALIDDATA;
        ++*decoded;
        av_frame_unref(frame);
    }
    if (ret != (data ? AVERROR(EAGAIN) : AVERROR_EOF)) return ret;
    return ctx->index == previous + !!data ? 0 : AVERROR_INVALIDDATA;
}

static int parse(const uint8_t *data, size_t size, ct_hevc_callback cb,
                 ct_hevc_rbsp_callback rbsp, void *opaque)
{
    if (!data || !size || (!cb && !rbsp) || size > INT_MAX) return AVERROR(EINVAL);
    const AVCodec *decoder = avcodec_find_decoder(AV_CODEC_ID_HEVC);
    AVCodecContext *codec = avcodec_alloc_context3(decoder);
    AVPacket *packet = av_packet_alloc();
    AVFrame *frame = av_frame_alloc();
    Parse ctx = { .callback = cb, .rbsp = rbsp, .opaque = opaque };
    int ret = AVERROR(ENOMEM);
    unsigned decoded = 0;
    if (!codec || !packet || !frame) goto done;
    codec->opaque = &ctx;
    codec->thread_count = 1;
    codec->thread_type = 0;
    codec->err_recognition = AV_EF_EXPLODE;
    codec->export_side_data |= AV_CODEC_EXPORT_DATA_FILM_GRAIN;
    if ((ret = avcodec_open2(codec, decoder, NULL)) < 0) goto done;

    /* One VCL per AU, preceded by optional VPS/SPS/PPS and prefix SEI.
     * Detect the next Annex B start code without per-byte state allocation. */
    const uint8_t *end = data + size, *next = data, *one;
    while ((one = memchr(next, 1, end - next))) {
        next = one + 1;
        if (one-data < 2 || one[-2] || one[-1]) continue;
        unsigned start = one - data - (one-data >= 3 && one[-3] == 0 ? 3 : 2);
        if (ctx.header) {
            ctx.end = start;
            if ((ret = send_au(codec, &ctx, packet, frame, data, &decoded)) < 0) goto done;
            ctx.au = start;
            ctx.header = 0;
        }
        ret = AVERROR_INVALIDDATA;
        if (end-next < 3) goto done;
        unsigned type = (next[0] >> 1) & 63;
        if (type < 32) {
            if (!(next[2] & 128)) goto done;
            ctx.header = next - data;
        } else if (type != 32 && type != 33 && type != 34 && type != 39) {
            goto done;
        }
    }
    ret = AVERROR_INVALIDDATA;
    if (!ctx.header) goto done;
    ctx.end = size;
    if ((ret = send_au(codec, &ctx, packet, frame, data, &decoded)) < 0) goto done;
    if ((ret = send_au(codec, &ctx, packet, frame, NULL, &decoded)) < 0) goto done;
    ret = decoded == ctx.index ? (int)decoded : AVERROR_INVALIDDATA;
done:
    avcodec_free_context(&codec);
    av_frame_free(&frame);
    av_packet_free(&packet);
    return ret;
}

int ct_hevc_parse(const uint8_t *data, size_t size, ct_hevc_callback cb, void *opaque)
{
    return parse(data, size, cb, NULL, opaque);
}

int ct_hevc_parse_rbsp(const uint8_t *data, size_t size, ct_hevc_rbsp_callback cb, void *opaque)
{
    return parse(data, size, NULL, cb, opaque);
}

void ct_hevc_stream_free(ct_hevc_stream *stream)
{
    if (!stream) return;
    avcodec_free_context(&stream->codec);
    av_frame_free(&stream->frame);
    av_packet_free(&stream->packet);
    av_free(stream);
}

int ct_hevc_stream_color(const ct_hevc_stream *stream, ct_hevc_color *out)
{
    if (!stream || !out || !stream->state.color_valid) return AVERROR(EINVAL);
    *out = stream->state.color;
    return 0;
}

ct_hevc_stream *ct_hevc_stream_new(void)
{
    const AVCodec *decoder = avcodec_find_decoder(AV_CODEC_ID_HEVC);
    if (!decoder) return NULL;
    ct_hevc_stream *stream = av_mallocz(sizeof(*stream));
    if (!stream) return NULL;
    stream->state.streaming = 1;
    stream->frame = av_frame_alloc();
    stream->packet = av_packet_alloc();
    AVCodecContext *codec = stream->codec = avcodec_alloc_context3(decoder);
    if (!stream->frame || !stream->packet || !codec) goto fail;
    codec->opaque = &stream->state;
    codec->thread_count = 1;
    codec->thread_type = 0;
    codec->max_pixels = 1920 * 1088;
    codec->err_recognition = AV_EF_EXPLODE;
    codec->export_side_data |= AV_CODEC_EXPORT_DATA_FILM_GRAIN;
    if (avcodec_open2(codec, decoder, NULL) < 0) goto fail;
    return stream;
fail:
    ct_hevc_stream_free(stream);
    return NULL;
}

/* Reject multiple slices, multiple AUs and suffix NAL units before a callback
 * can submit the first slice to hardware. The frontend owns no input memory. */
static int inspect_au(Parse *ctx, const uint8_t *data, size_t size)
{
    const uint8_t *end = data + size, *next = data, *one, *previous = NULL;
    unsigned sets = 0, count = 0;
    ctx->header = 0;
    ctx->end = size;
    while ((one = memchr(next, 1, end - next))) {
        next = one + 1;
        if (one - data < 2 || one[-2] || one[-1]) continue;
        const uint8_t *start = one - (one - data >= 3 && !one[-3] ? 3 : 2);
        if ((previous ? start - previous < 3 : start != data) || end - next < 3 ||
            (next[0] & 0x80) || !(next[1] & 7))
            return AVERROR_INVALIDDATA;
        if (++count > CT_HEVC_STREAM_MAX_NALS || ctx->header || (next[0] & 1) || next[1] != 1)
            return AVERROR(ENOSYS);
        unsigned type = next[0] >> 1;
        if (type == 32 || type == 33 || type == 34) {
            sets |= 1u << (type - 32);
        } else if (type <= 9 || type == 19 || type == 20 || type == 21) {
            if (!(next[2] & 128)) return AVERROR(ENOSYS);
            if (!ctx->index && (sets != 7 || (type != 19 && type != 20 && type != 21)))
                return AVERROR(ENOSYS);
            if (ctx->skip_leading_rasl && (type == 8 || type == 9) && sets)
                return AVERROR(ENOSYS);
            ctx->header = next - data;
        } else if (type != 35 && type != 39) {
            return AVERROR(ENOSYS);
        }
        previous = next;
    }
    return ctx->header ? 0 : AVERROR_INVALIDDATA;
}

int ct_hevc_stream_push(ct_hevc_stream *stream, const uint8_t *au, size_t size,
                        ct_hevc_rbsp_callback cb, void *opaque)
{
    if (!stream || stream->failed) return AVERROR(EINVAL);
    stream->failed = 1;
    stream->state.color_valid = 0;
    if (!au || !cb || !size) return AVERROR(EINVAL);
    if (size > CT_HEVC_STREAM_MAX_AU) return AVERROR(ENOSYS);
    Parse *ctx = &stream->state;
    int ret = inspect_au(ctx, au, size);
    if (ret < 0) return ret;
    if (ctx->skip_leading_rasl) {
        unsigned type = au[ctx->header] >> 1;
        if (type == 8 || type == 9) {
            stream->failed = 0;
            return 0;
        }
        ctx->skip_leading_rasl = 0;
    }
    ctx->rbsp = cb;
    ctx->opaque = opaque;
    ret = send_au(stream->codec, ctx, stream->packet, stream->frame, au, &stream->decoded);
    ctx->rbsp = NULL;
    ctx->opaque = NULL;
    if (ret < 0) {
        ctx->color_valid = 0;
        return ret;
    }
    stream->failed = 0;
    return 1;
}
