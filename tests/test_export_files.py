from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from freecad.leatherworking.core.export_files import publish_export


class ExportFileTests(unittest.TestCase):
    def test_failed_or_missing_output_preserves_previous_export(self):
        def partial_writer(candidate):
            candidate.write_bytes(b"partial")
            raise OSError("writer failed")

        with TemporaryDirectory() as directory:
            target = Path(directory) / "pattern.pdf"
            target.write_bytes(b"old")
            for writer, error, message in (
                (partial_writer, OSError, "writer failed"),
                (lambda candidate: None, FileNotFoundError, "pattern.pdf"),
                (lambda candidate: candidate.touch(), OSError, "empty export"),
            ):
                with self.subTest(writer=writer), self.assertRaisesRegex(error, message):
                    publish_export(target, writer)
                self.assertEqual(target.read_bytes(), b"old")
                self.assertEqual(tuple(target.parent.iterdir()), (target,))

    def test_finished_export_replaces_previous_output(self):
        with TemporaryDirectory() as directory:
            target = Path(directory) / "pattern.pdf"
            target.write_bytes(b"old")

            def writer(candidate):
                self.assertEqual(candidate.suffix, ".pdf")
                candidate.write_bytes(b"new")
                self.assertEqual(target.read_bytes(), b"old")

            publish_export(target, writer)
            self.assertEqual(target.read_bytes(), b"new")
            self.assertEqual(tuple(target.parent.iterdir()), (target,))
