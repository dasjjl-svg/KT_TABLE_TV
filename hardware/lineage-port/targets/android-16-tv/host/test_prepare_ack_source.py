import importlib.util
import io
import pathlib
import tarfile
import unittest
from unittest import mock


SPEC = importlib.util.spec_from_file_location("ack", pathlib.Path(__file__).with_name("prepare_ack_source.py"))
ACK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ACK)


class ArchiveSafetyTests(unittest.TestCase):
    def archive(self, rows):
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode="w") as handle:
            for name, kind, target in rows:
                info = tarfile.TarInfo(name)
                info.type = kind
                if kind in (tarfile.SYMTYPE, tarfile.LNKTYPE):
                    info.linkname = target
                handle.addfile(info, io.BytesIO())
        output.seek(0)
        return tarfile.open(fileobj=output, mode="r:")

    def rejected(self, rows):
        with self.archive(rows) as archive, self.assertRaises(ValueError):
            ACK.check_members(archive, 0)

    def test_relative_paths_and_internal_links(self):
        rows = [("include/header.h", tarfile.REGTYPE, ""), ("tools/header.h", tarfile.SYMTYPE, "../include/header.h")]
        with self.archive(rows) as archive:
            names, size = ACK.check_members(archive, 0)
        self.assertEqual(set(names), {"include/header.h", "tools/header.h"})
        self.assertEqual(size, 0)

    def test_parent_traversal(self):
        self.rejected([("../outside", tarfile.REGTYPE, "")])

    def test_absolute_path(self):
        self.rejected([("/outside", tarfile.REGTYPE, "")])

    def test_link_leaving_source(self):
        self.rejected([("tools/link", tarfile.SYMTYPE, "../../outside")])

    def test_member_under_link(self):
        self.rejected([("tools", tarfile.SYMTYPE, "include"), ("tools/file", tarfile.REGTYPE, "")])

    def test_duplicate_member(self):
        self.rejected([("Makefile", tarfile.REGTYPE, ""), ("Makefile", tarfile.REGTYPE, "")])

    def test_device_node(self):
        self.rejected([("device", tarfile.CHRTYPE, "")])

    def test_archive_budget(self):
        with mock.patch.object(ACK, "BUDGET", 1), self.archive([("Makefile", tarfile.REGTYPE, "")]) as archive:
            with self.assertRaises(ValueError):
                ACK.check_members(archive, 2)


if __name__ == "__main__":
    unittest.main()
