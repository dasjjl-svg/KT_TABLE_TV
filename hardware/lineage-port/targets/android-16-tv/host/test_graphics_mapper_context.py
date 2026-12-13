import unittest
from pathlib import Path

from homepanel_image_tree import merge_mapper_context


class MapperServiceContextTest(unittest.TestCase):
    fragment = (Path(__file__).resolve().parents[1] /
                'device/kaon/ct1105_sb_android16/sepolicy/service_contexts').read_bytes()

    def test_existing_services_and_comments_survive_the_first_and_later_builds(self):
        self.assertEqual(self.fragment.split(), [b'mapper/minigbm', b'u:object_r:hal_graphics_mapper_service:s0'])
        old = b'# mapper/minigbm\ntv_remote u:object_r:tv_remote_service:s0'
        updated = merge_mapper_context(old, self.fragment)
        self.assertEqual(updated, old + b'\n' + self.fragment.rstrip() + b'\n')
        self.assertEqual(merge_mapper_context(updated, self.fragment), updated)

    def test_keep_equivalent_label_and_reject_ambiguous_or_conflicting_assignments(self):
        existing = b'mapper/minigbm\tu:object_r:hal_graphics_mapper_service:s0 # board\n'
        self.assertEqual(merge_mapper_context(existing, self.fragment), existing)
        for old in (existing + existing, b'mapper/minigbm u:object_r:default_android_service:s0\n'):
            with self.assertRaises(ValueError):
                merge_mapper_context(old, self.fragment)
