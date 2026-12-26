"""Run with python3 test_detile.py on a host with a C++ compiler."""
import ctypes as ct
import os
from pathlib import Path
import random
import subprocess
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
KERNEL = HERE.parents[1] / "kernel/ct1105-sb/drivers/hisi_ct1105_vdec.c"


def compile_test_library(path):
    # Use the checked-in kernel converter itself as the reference.
    text = KERNEL.read_text()
    mapping = text[text.index("static inline u32 ct1105_row_map_y"):
                  text.index("struct ct1105_vdec_dev {")]
    start = text.index("static int ct1105_vdec_detile_nv21_to_nv12(")
    converter = text[start:text.index("\n}", start) + 2]
    source = r"""
#include <errno.h>
#include <string.h>
#include "detile.h"
typedef uint8_t u8;
typedef uint32_t u32;
typedef uint64_t u64;
#define ALIGN(x,a) (((x)+(a)-1)&~((a)-1))
#define IS_ALIGNED(x,a) (((x)&((a)-1))==0)
#define min(a,b) ((a)<(b)?(a):(b))
""" + mapping + converter + r"""
extern "C" int compare(const uint8_t *src, uint8_t *dest, uint8_t *ref,
                       unsigned w, unsigned h) {
    unsigned stride = ALIGN(w, 256u);
    detile_nv12(src, dest, w, h);
    return ct1105_vdec_detile_nv21_to_nv12(src, src + stride * ALIGN(h, 64u),
                                           stride, ref, ref + w * h, w, w, h);
}
"""
    subprocess.run([os.environ.get("CXX", "c++"), "-std=c++17", "-O3", "-shared",
                    "-fPIC", "-Wall", "-Wextra", "-Werror", "-I", str(HERE),
                    "-x", "c++", "-", "-o", str(path)], input=source, text=True, check=True)
    lib = ct.CDLL(str(path))
    lib.compare.argtypes = [ct.c_void_p] * 3 + [ct.c_uint] * 2
    lib.compare.restype = ct.c_int
    return lib


class DetileTest(unittest.TestCase):
    def test_kernel_equivalence(self):
        rng = random.Random(1105)
        with tempfile.TemporaryDirectory() as tmp:
            lib = compile_test_library(Path(tmp) / "detile.so")
            cases = [(w, h) for w in (64, 128, 192, 256, 320, 512)
                     for h in range(2, 68, 2)]
            cases += [(1280, 720), (1920, 1080), (1920, 1088), (3840, 2160)]
            for w, h in cases:
                with self.subTest(width=w, height=h):
                    pitch, height = (w + 255) & ~255, (h + 63) & ~63
                    src = rng.randbytes(pitch * height * 3 // 2)
                    size = w * h * 3 // 2
                    ref = ct.create_string_buffer(size)
                    pad = 65  # Exercise unaligned NEON stores and check both canaries.
                    dst = ct.create_string_buffer(size + 2 * pad)
                    ct.memset(dst, 0xa5, len(dst))
                    self.assertEqual(lib.compare(src, ct.byref(dst, pad), ref, w, h), 0)
                    guard = bytes([0xa5]) * pad
                    self.assertTrue(dst.raw == guard + ref.raw + guard)


if __name__ == "__main__":
    unittest.main()
