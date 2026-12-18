"""Regression tests for transcript creation and discovery, without audio."""
import asyncio
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import server

loader = SourceFileLoader("scribe_cli", str(Path(__file__).resolve().parent.parent / "scribe"))
cli = module_from_spec(spec_from_loader(loader.name, loader))
loader.exec_module(cli)


class TranscriptTests(unittest.TestCase):
    def test_same_minute_restart_preserves_previous_transcript(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            with (
                patch.multiple(server, TRANSCRIPTS_DIR=root, MIC_DEVICE="mic",
                               SYS_DEVICE="meeting", worker=lambda *_: None),
                patch.object(server.time, "time", return_value=1_800_000_000),
                patch.object(cli, "TRANSCRIPTS", root),
            ):
                self.addCleanup(setattr, server, "transcript_file", None)
                self.addCleanup(server.events.queue.clear)
                self.addCleanup(server.lines.clear)
                try:
                    self.assertTrue(server.do_start()["running"])
                    first = server.transcript_file
                    server.commit_line("boss", "first session")
                    server.do_stop()
                    original = first.read_text(encoding="utf-8")

                    self.assertTrue(server.do_start()["running"])
                    second = server.transcript_file
                    server.commit_line("boss", "second session")
                    exported = asyncio.run(server.transcript()).body.decode()
                    server.do_stop()

                    self.assertEqual(first.read_text(encoding="utf-8"), original)
                    self.assertIn("Other person: first session", original)
                    self.assertEqual(second.name, f"{first.stem}-02.txt")
                    self.assertIn("Other person: second session", second.read_text(encoding="utf-8"))
                    self.assertEqual(exported, "[0:00] Other person: second session")
                    self.assertEqual(cli.who("boss"), "Other person")
                    self.assertEqual(cli.who("you"), "You")
                    self.assertEqual([p for _, p in cli.all_files()], [first, second])
                    self.assertEqual(cli.resolve_target(None), second)
                    self.assertEqual(cli.resolve_target(first.parent.name), second)
                    self.assertEqual(cli.resolve_target(first.name), first)
                    self.assertEqual(cli.resolve_target(second.name), second)
                finally:
                    server.do_stop()

    def test_latest_sorts_collision_suffixes_as_numbers(self):
        with TemporaryDirectory() as temp, patch.object(cli, "TRANSCRIPTS", Path(temp)):
            names = ["2026-11-18_12-00-100.txt", "2026-11-18_12-00-99.txt",
                     "2026-11-18_12-00.txt"]
            for name in names:
                (Path(temp) / name).touch()
            self.assertEqual([p.name for _, p in cli.all_files()], names[::-1])


if __name__ == "__main__":
    unittest.main()
