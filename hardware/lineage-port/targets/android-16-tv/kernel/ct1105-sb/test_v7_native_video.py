"""Exercise the same HWC color-transform setter edits used in the Android build."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

KERNEL = Path(__file__).parent
BUILDER = (KERNEL / "build_ct1105_v7_hals.sh").read_text()


class NativeVideoTest(unittest.TestCase):
    def test_identity_does_not_permanently_block_scanout(self):
        patch = BUILDER[BUILDER.index("identity_reset = "):BUILDER.index("# 7a. DrmAtomicRequest")]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Layer.cpp").write_text("""
                mColorTransform.emplace();
                std::copy_n(colorTransform.data(), 16, mColorTransform->data());
            """)
            (root / "Display.cpp").write_text("""
                auto& colorTransform = mColorTransform.emplace();
                std::copy_n(transformMatrix.data(), colorTransform.size(), colorTransform.begin());
            """)
            exec(patch, {"root": root})
            (root / "check.cpp").write_text(r"""
                #include <algorithm>
                #include <array>
                #include <cassert>
                #include <limits>
                #include <optional>
                using Matrix = std::array<float, 16>;
                struct ColorState {
                    std::optional<Matrix> mColorTransform;
                    void layer(const Matrix& colorTransform) {
                        #include "Layer.cpp"
                    }
                    void display(const Matrix& transformMatrix) {
                        #include "Display.cpp"
                    }
                };
                int main() {
                    constexpr Matrix id{1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1};
                    for (auto apply : {&ColorState::layer, &ColorState::display}) {
                        ColorState state;
                        for (size_t i = 0; i < id.size(); ++i) {
                            auto nonIdentity = id;
                            nonIdentity[i] += 0.0001f;
                            (state.*apply)(nonIdentity);
                            assert(state.mColorTransform == nonIdentity);
                            (state.*apply)(id);
                            assert(!state.mColorTransform);
                        }
                        auto invalid = id;
                        invalid[3] = std::numeric_limits<float>::quiet_NaN();
                        (state.*apply)(invalid);
                        assert(state.mColorTransform);
                    }
                }
            """)
            subprocess.run([shutil.which("c++") or "c++", "-std=c++17", "-Werror",
                            "check.cpp", "-o", "check"], cwd=root, check=True)
            subprocess.run([str(root / "check")], check=True)

    def test_v0_chroma_order_only_affects_video_import(self):
        start = BUILDER.index("static uint32_t vdpVideoFormat(")
        helper = BUILDER[start:BUILDER.index("\n}", start) + 2]
        program = r"""
            #include <cstdint>
            #include <cassert>
            constexpr uint32_t DRM_FORMAT_NV12 = 0x3231564e;
            constexpr uint32_t DRM_FORMAT_NV21 = 0x3132564e;
        """ + helper + r"""
            int main() {
                assert(vdpVideoFormat(DRM_FORMAT_NV12, false) == DRM_FORMAT_NV12);
                assert(vdpVideoFormat(DRM_FORMAT_NV21, false) == DRM_FORMAT_NV21);
                assert(vdpVideoFormat(DRM_FORMAT_NV12, true) == DRM_FORMAT_NV21);
                assert(vdpVideoFormat(DRM_FORMAT_NV21, true) == DRM_FORMAT_NV12);
                assert(vdpVideoFormat(0x34324241, true) == 0x34324241);
            }
        """
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["c++", "-std=c++17", "-Werror", "-x", "c++", "-", "-o", "check"],
                           text=True, input=program, cwd=tmp, check=True)
            subprocess.run([str(Path(tmp) / "check")], check=True)
        self.assertIn("it->format == crosHandle->format", BUILDER)
        self.assertIn("view.format = format", BUILDER)
        self.assertNotIn("retrying with primary plane fallback", BUILDER)
        self.assertIn("displayInfo.rejectedVideoLayerId = videoLayerId", BUILDER)

    def test_no_automatic_quality_rewrites(self):
        self.assertNotIn("video_player_data", (KERNEL / "voice_boot.sh").read_text())

    def test_special_buffers_do_not_use_v0(self):
        start = BUILDER.index("bool ClientFrameComposer::canOffloadVideoLayer(")
        func = BUILDER[start:BUILDER.index("// Verify CMA", start)]
        for guard in ("GRALLOC_USAGE_PROTECTED", "DRM_FORMAT_MOD_LINEAR", "hasLuts()",
                      "getColorTransform().has_value()", "crosHandle->tiling != 0"):
            self.assertIn(guard, func)
        self.assertIn('GetBoolProperty("persist.ct1105.vdp.overlay", false)', BUILDER)


if __name__ == "__main__":
    unittest.main()
