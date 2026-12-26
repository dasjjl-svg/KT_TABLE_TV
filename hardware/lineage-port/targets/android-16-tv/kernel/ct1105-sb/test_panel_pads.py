"""Verify only the three panel pads are released from the common pinmux."""
import os
from pathlib import Path
import re
import unittest

from build_bringup_dtb import cells, parse_fdt

HERE = Path(__file__).resolve().parent
SPEAKER = 'hi3798cv200-ct1105-sb-v7-usb2hs-speaker'
GPIO2 = '/soc@f0000000/gpio@8b22000'
MUX = '/soc@f0000000/pinconf@8a21000'
TRIAL = SPEAKER + '-panel'


class PanelPads(unittest.TestCase):
    def test_board_scope(self):
        source = (HERE / (TRIAL + '.dts')).read_text()
        body = re.sub(r'//[^\n]*|/\*.*?\*/', '', source, flags=re.S)
        self.assertEqual(' '.join(body.split()),
                         f'#include "{SPEAKER}.dts" &gpio2 {{ gpio-ranges = <&pmx0 0 16 5>; }};')

    @unittest.skipUnless(os.environ.get('CT_PANEL_DTB_DIR'), 'provide both compiled variants')
    def test_compiled_difference(self):
        folder = Path(os.environ['CT_PANEL_DTB_DIR'])
        a, ra = parse_fdt((folder / (SPEAKER+'.dtb')).read_bytes())
        b, rb = parse_fdt((folder / (TRIAL+'.dtb')).read_bytes())
        self.assertEqual(ra, rb)
        self.assertEqual(a.keys(), b.keys())
        diff = {(p, k) for p in a for k in a[p].keys() | b[p].keys()
                if a[p].get(k) != b[p].get(k)}
        self.assertEqual(diff, {(GPIO2, 'gpio-ranges')})
        ph, = cells(a[MUX]['phandle'])
        self.assertEqual(cells(a[GPIO2]['gpio-ranges']), [ph, 0, 16, 5, ph, 5, 21, 3])
        self.assertEqual(cells(b[GPIO2]['gpio-ranges']), [ph, 0, 16, 5])
        self.assertEqual(cells(a[GPIO2]['reg'])[0], 0x8b22000)
        self.assertEqual(cells(a[MUX]['reg']), [0x8a21000, 0x180])


if __name__ == '__main__':
    unittest.main()
