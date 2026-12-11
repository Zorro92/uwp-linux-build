"""The guard against running a whole build inside its own stage launcher's queue.

Run: python3 -m unittest discover -s tests
"""
import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import build  # noqa: E402

EXAMPLE = REPO / "examples/hello-native"
OUTSIDE = "/user.slice/app.slice/session.scope"
INSIDE = "/user.slice/my-queue.slice/job.scope"
LAUNCHER = "UWPLB_STAGE_LAUNCHER='my-queue --mem {mem} --'\n"
SLICE = "UWPLB_STAGE_LAUNCHER_SLICE=my-queue.slice\n"


class LauncherGuard(unittest.TestCase):
    def start_build(self, config: str, cgroup: str):
        """Run main() with this config.env up to the first stage: (exit code, stderr, stages started?)."""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "config.env").write_text(config)
            environment = {"PATH": os.environ["PATH"], "HOME": temporary, "UWPLB_HOME": str(root / "home"),
                           "UWPLB_CONFIG": str(root / "config.env")}
            arguments = ["build.py", "--profile", str(EXAMPLE / "profile"), str(EXAMPLE), "1.0.0.0",
                         str(root / "out")]
            errors = io.StringIO()
            with (mock.patch.dict(os.environ, environment, clear=True),
                  mock.patch.object(sys, "argv", arguments),
                  mock.patch.object(build, "current_cgroup", return_value=cgroup),
                  mock.patch.object(build, "check_tools"),
                  mock.patch.object(build.Signals, "install"),
                  mock.patch.object(build, "locked_build") as stages,
                  contextlib.redirect_stderr(errors)):
                code = build.main()
            return code, errors.getvalue(), stages.called

    def test_launcher_set_inside_fails_before_any_stage(self):
        code, errors, started = self.start_build(LAUNCHER + SLICE, INSIDE)
        self.assertEqual(code, 1)
        self.assertIn("without the outer launcher", errors)
        self.assertFalse(started)

    def test_allowed(self):
        for name, config, cgroup in (
            ("launcher set, outside", LAUNCHER + SLICE, OUTSIDE),
            ("launcher unset, inside", SLICE, INSIDE),
            ("launcher set, inside, slice not configured", LAUNCHER, INSIDE),
            ("launcher set, similarly named slice", LAUNCHER + SLICE, "/user.slice/not-my-queue.slice/job.scope"),
            ("launcher set, cgroup unreadable", LAUNCHER + SLICE, ""),
        ):
            with self.subTest(name):
                self.assertEqual(self.start_build(config, cgroup), (0, "", True))

    def test_stage_process_inside_is_not_checked(self):
        stage = mock.Mock()
        with (mock.patch.dict(os.environ, {"UWPLB_STAGE_LAUNCHER": "my-queue --",
                                           "UWPLB_STAGE_LAUNCHER_SLICE": "my-queue.slice"}),
              mock.patch.object(sys, "argv", ["build.py", "--_stage", "aot"]),
              mock.patch.object(build, "current_cgroup", return_value=INSIDE),
              mock.patch.object(build, "Work"),
              mock.patch.object(build, "build_stages", return_value={"aot": stage}),
              mock.patch.object(build, "record_memory_peak")):
            self.assertEqual(build.main(), 0)
        stage.action.assert_called_once()


if __name__ == "__main__":
    unittest.main()
