#pragma once
#include "metadata/ct_hevc.h"
#include "device.h"
#include <algorithm>

// HiVDHV400R003 single-slice HEVC Main 8-bit. All physical addresses are
// provided by ct1105_vdec_patch_msgs in the kernel, never by the parser.
namespace ct1105_vdh {
struct PicturePool {
    static constexpr unsigned slots = 5;
    struct Slot {
        int32_t poc = -1;
        bool pending = false;
        Buffer tile{2048 * 1088 * 3 / 2 + 65536};
        Buffer motion{2 * 1024 * 1024};
    } pool[slots];

    Slot &prepare(const ct_hevc_frame &f, ct1105_vdec_frame_req &req, uint32_t *sl) {
        if (f.nal_unit_type == 19 || f.nal_unit_type == 20)
            for (auto &slot : pool) slot.poc = -1;
        const auto &s = f.sps;
        const auto &p = f.pps;
        const auto &x = f.slice;
        demand(s.pic_width_in_luma_samples == 1920 && s.pic_height_in_luma_samples == 1080 &&
                   !s.log2_min_luma_coding_block_size_minus3 &&
                   s.log2_diff_max_min_luma_coding_block_size == 3 &&
                   !s.log2_min_luma_transform_block_size_minus2 &&
                   s.log2_diff_max_min_luma_transform_block_size == 3 &&
                   s.sps_max_dec_pic_buffering_minus1 < slots && p.diff_cu_qp_delta_depth <= 3 &&
                   f.slice_type <= 2 && f.num_l0 <= 4 && f.num_l1 <= 4,
               "unsupported Main profile parameters");
        const auto contains = [](int val, const int32_t *list, unsigned count) {
            return std::find(list, list + count, val) != list + count;
        };
        Slot *dest = nullptr;
        for (auto &slot : pool) {
            int poc = slot.poc;
            if (!contains(poc, f.st_curr_before, f.num_st_curr_before) &&
                !contains(poc, f.st_curr_after, f.num_st_curr_after) &&
                !contains(poc, f.st_foll, f.num_st_foll)) {
                slot.poc = -1;
                if (!dest && !slot.pending) dest = &slot;
            }
        }
        demand(dest && f.poc >= 0, "DPB overflow");
        req.video_standard = CT1105_VDEC_STD_HEVC;
        req.width = 1920;
        req.height = 1080;
        req.mb_or_ctb_minus1 = 509;
        req.max_slcgrp_num = 3;
        req.ff_apt_en = 2;
        req.num_slices = 1;
        req.dst_fd = dest->tile.fd;
        req.curr_pmv_fd = dest->motion.fd;
        req.col_pmv_fd = -1;
        for (int &fd : req.ref_fds) fd = -1;
        req.slice_msgs_ptr = (uintptr_t)sl;
        auto *pic = req.pic_msg_words;
        pic[0] = s.strong_intra_smoothing_enabled_flag << 25 |
                 s.sample_adaptive_offset_enabled_flag << 22 | s.amp_enabled_flag << 21 | 1 << 19 |
                 16 << 9 | 29;
        pic[1] = f.poc;
        pic[2] = p.log2_parallel_merge_level_minus2 << 29 | p.weighted_bipred_flag << 28 |
                 p.weighted_pred_flag << 27 | s.max_transform_hierarchy_depth_inter << 24 |
                 s.max_transform_hierarchy_depth_intra << 21 | 2 << 12 | 5 << 9 | 4 << 6 | 3 << 3 | 6;
        pic[3] = 0x88;
        pic[54] = 1080 << 16 | 1920;
        pic[60] = 1 << 24 | p.transform_skip_enabled_flag << 23 | p.sign_data_hiding_enabled_flag << 22 |
                  p.entropy_coding_sync_enabled_flag << 21 | (6 - p.diff_cu_qp_delta_depth) << 16 |
                  p.diff_cu_qp_delta_depth << 13 | p.cu_qp_delta_enabled_flag << 12 |
                  p.transquant_bypass_enabled_flag << 11 | p.constrained_intra_pred_flag << 10 |
                  (p.pps_cb_qp_offset & 31) << 5 | (p.pps_cr_qp_offset & 31);

        bool low_delay = true;
        unsigned refs = 0, col = 0;
        unsigned from_l0 =
            f.slice_type == 2 ? x.slice_temporal_mvp_enabled_flag : x.collocated_from_l0_flag;
        for (unsigned list = 0; list < 2; list++) {
            unsigned count = list ? f.num_l1 : f.num_l0;
            for (unsigned j = 0; j < count; j++) {
                int poc = (list ? f.l1 : f.l0)[j];
                auto it =
                    std::find_if(pool, pool + slots, [poc](const Slot &v) { return v.poc == poc; });
                demand(poc >= 0 && it != pool + slots && it != dest, "missing reference");
                unsigned idx = 0;
                while (idx < refs && req.ref_fds[idx] != it->tile.fd) idx++;
                if (idx == refs) {
                    req.ref_fds[refs] = it->tile.fd;
                    pic[26 + refs++] = poc;
                }
                low_delay = low_delay && poc <= f.poc;
                sl[15 + 2 * list] |= idx << (4 * j);
                if (list == unsigned(!from_l0) && x.collocated_ref_idx == j) {
                    col = idx;
                    if (x.slice_temporal_mvp_enabled_flag) req.col_pmv_fd = it->motion.fd;
                }
                if ((f.slice_type == 1 && p.weighted_pred_flag) ||
                    (f.slice_type == 0 && p.weighted_bipred_flag)) {
                    const auto &w = f.weights[list][j];
                    for (unsigned c = 0; c < 3; c++) {
                        unsigned shift = c ? x.chroma_log2_weight_denom : x.luma_log2_weight_denom;
                        unsigned val = (w.offset[c] & 255) << 9 | (w.weight[c] & 511);
                        sl[(c == 0   ? 64
                            : c == 1 ? 128
                                     : 160) +
                           16 * list + j] = c == 2 ? val : val << 3 | shift;
                    }
                }
            }
        }
        demand(x.slice_qp >= 0 && x.slice_qp <= 51 && x.five_minus_max_num_merge_cand <= 4,
               "invalid QP or merge");
        sl[6] = unsigned(low_delay) << 27 | x.slice_qp << 19 | x.cabac_init_flag << 18;
        sl[7] = col << 28 | from_l0 << 27 |
                (f.slice_type == 2 ? 0 : 5 - x.five_minus_max_num_merge_cand) << 24 |
                std::max(0, f.num_l1 - 1) << 20 | std::max(0, f.num_l0 - 1) << 16 |
                x.slice_temporal_mvp_enabled_flag << 15 | x.mvd_l1_zero_flag << 14 | f.num_l1 << 8 |
                f.num_l0 << 2 | (2 - f.slice_type);
        sl[11] = (x.slice_cb_qp_offset & 31) << 8 | (x.slice_cr_qp_offset & 31);
        sl[12] = (x.slice_tc_offset_div2 & 15) << 16 | (x.slice_beta_offset_div2 & 15) << 8 |
                 x.slice_sao_luma_flag << 3 | x.slice_sao_chroma_flag << 2 |
                 x.slice_deblocking_filter_disabled_flag << 1 |
                 x.slice_loop_filter_across_slices_enabled_flag;
        sl[24] = 0x400a;
        sl[43] = sl[44] = 509;
        dest->poc = f.poc;
        return *dest;
    }
};

}  // namespace ct1105_vdh
