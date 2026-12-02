from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugin" / "spot6_cage_detection"))

from core import env


def test_external_worker_returns_exit_code_and_streams_progress(tmp_path):
    script = tmp_path / "worker.py"
    script.write_text(
        "print('PROGRESS 50', flush=True)\nprint('worker complete', flush=True)\nraise SystemExit(7)\n",
        encoding="utf-8",
    )

    class Feedback:
        def __init__(self):
            self.progress = []
            self.messages = []

        def isCanceled(self):
            return False

        def setProgress(self, value):
            self.progress.append(value)

        def pushInfo(self, message):
            self.messages.append(message)

    feedback = Feedback()
    result = env.run_external(
        sys.executable, script, [], feedback=feedback, timeout_seconds=5
    )

    assert result == 7
    assert feedback.progress == [50.0]
    assert feedback.messages == ["worker complete"]


def test_external_worker_is_terminated_after_timeout(tmp_path):
    script = tmp_path / "slow_worker.py"
    script.write_text("import time\ntime.sleep(3)\n", encoding="utf-8")
    started = time.monotonic()

    result = env.run_external(
        sys.executable, script, [], timeout_seconds=0.2
    )

    assert result == -2
    assert time.monotonic() - started < 2.0
