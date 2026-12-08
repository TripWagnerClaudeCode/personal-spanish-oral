"""Tests for the light-weight helpers in study.py (no audio, no models)."""
import contextlib
import io
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import study  # noqa: E402


class TestTurnRange(unittest.TestCase):
    def setUp(self):
        self.turns = study.load_script("las-vacaciones")["turns"]

    def test_bad_loop_is_usage_error(self):
        with self.assertRaises(SystemExit) as cm:
            study.turn_range(self.turns, Namespace(loop="abc", from_=None), "A")
        self.assertIn("--loop", str(cm.exception))

    def test_from_own_line_adds_partner_cue(self):
        got = study.turn_range(self.turns, Namespace(loop=None, from_=13), "A")
        self.assertEqual([t["n"] for t in got][:2], [12, 13])
        self.assertEqual(got[0]["speaker"], "B")

    def test_loop_own_line_adds_partner_cue(self):
        got = study.turn_range(self.turns, Namespace(loop="9-11", from_=None), "A")
        self.assertEqual([t["n"] for t in got], [8, 9, 10, 11])

    def test_from_partner_line_unchanged(self):
        got = study.turn_range(self.turns, Namespace(loop=None, from_=12), "A")
        self.assertEqual(got[0]["n"], 12)


class TestHelpers(unittest.TestCase):
    def test_parse_device(self):
        self.assertEqual(study.parse_device("4"), 4)
        self.assertEqual(study.parse_device("1,4"), (1, 4))
        self.assertEqual(study.parse_device("USB Headset"), "USB Headset")

    def test_weak_role_defaults_to_both(self):
        args = study.build_parser().parse_args(["weak"])
        self.assertIsNone(args.role)
        # play/drill keep their own default (a shared parent action would leak)
        args = study.build_parser().parse_args(["play", "vacaciones"])
        self.assertEqual(args.role, "A")
        args = study.build_parser().parse_args(["drill", "compras"])
        self.assertEqual(args.role, "A")

    def test_partner_named_for_your_role(self):
        self.assertEqual(study.partner_of("A"), "Owen")
        self.assertEqual(study.partner_of("B"), "Trip")     # you are Owen: Trip is the partner

    def test_posix_key_reader_only_on_posix(self):
        # Windows reads keys with msvcrt; termios / tty exist only on macOS / Linux
        src = Path(study.__file__).read_text(encoding="utf-8")
        top = src.split("\nclass ", 1)[0]
        self.assertNotIn("import termios", top)
        self.assertNotIn("import msvcrt", top)


class TestUserErrors(unittest.TestCase):
    def test_missing_voice_files_print_the_fix_and_exit_1(self):
        import audio
        tmp = Path(tempfile.mkdtemp())
        err = io.StringIO()
        real = audio.TTS
        with mock.patch.object(audio, "TTS", lambda: real(models_dir=tmp, cache_dir=tmp)), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as cm:
                study.main(["prepare", "vacaciones"])
        self.assertEqual(cm.exception.code, 1)
        self.assertIn("voice files are missing", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())

    def test_other_errors_still_raise(self):
        # build_parser() runs inside main(), so it picks up the patched command
        with mock.patch.object(study, "cmd_stats", side_effect=KeyError("bug")):
            with self.assertRaises(KeyError):
                study.main(["stats"])


if __name__ == "__main__":
    unittest.main()
