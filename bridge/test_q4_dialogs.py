"""Opus #11 Q4 -- dialog dismissal allow-list (Linux-safe, pure).

The generic modal-dialog dismisser in BOTH drivers must only
OK-dismiss KNOWN informational dialogs, leave expected dialogs
("Open" / "Save?", owned by dedicated handlers) alone, and
FAIL with a dump on any unknown TORA-owned #32770 -- never
silently dismiss it. The allow-list is evidence-backed: the
only informational dialog ever observed at print time in all
gh-proof-run evidence is Network's "Optimum" (9 occurrences,
all MST).

These tests cover the pure classifier _dialog_action (shared:
tora_silent imports it from tora_driver -- single source of
truth). The win32 enumeration around it cannot run on Linux;
the v6 battery on the runner is the live proof that no
passing case hits the "fail" branch.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tora_driver import (  # noqa: E402
    KNOWN_INFORMATIONAL_DIALOG_TITLES,
    _dialog_action,
)
import tora_silent as ts  # noqa: E402


def test_allow_list_is_exactly_the_evidence_backed_set():
    assert KNOWN_INFORMATIONAL_DIALOG_TITLES == ("Optimum",)


def test_known_informational_is_dismissed():
    assert _dialog_action("Optimum") == "dismiss"


def test_expected_dialogs_are_ignored_not_dismissed():
    assert _dialog_action("Open") == "ignore"
    assert _dialog_action("Save?") == "ignore"


def test_save_as_warning_is_never_auto_confirmed():
    # "Open FileSave As Warning" has &Yes/&No buttons (no OK) and
    # must FAIL the solve with its texts, never be answered with
    # an automatic overwrite confirmation.
    assert _dialog_action("Open FileSave As Warning") == "fail"
    assert _dialog_action("FileSave As Warning") == "fail"
    assert _dialog_action("Save As") == "fail"
    assert _dialog_action("save as") == "fail"


def test_dialog_answer_recording_attributes_exist():
    # Q4 audit #9: the Save? -> No answer is recorded in the
    # result, not just a log line -- both drivers carry the
    # accumulator from construction.
    import tempfile

    from tora_driver import ToraDriver
    import tora_silent as ts_mod

    tmp = tempfile.mkdtemp()
    d = ToraDriver(tora_path="/nonexistent/tora.exe", workdir=tmp,
                   warm_ui_automation=False)
    assert d._dialogs_dismissed == []
    assert d._dialogs_answered == []
    s = ts_mod.SilentToraDriver(tora_path="/nonexistent/tora.exe",
                                workdir=tmp, strategy="e3")
    assert s._dialogs_dismissed == []
    assert s._dialogs_answered == []


def test_error_dialogs_fail_not_dismissed():
    assert _dialog_action("Run-time error '6'") == "fail"
    assert _dialog_action("vbTora98") == "fail"


def test_unknown_titles_fail():
    assert _dialog_action("Something new") == "fail"
    assert _dialog_action("") == "fail"
    assert _dialog_action("#32770") == "fail"


def test_silent_driver_shares_the_same_classifier():
    # Single source of truth: tora_silent must not drift its own
    # copy of the rule.
    assert ts._dialog_action is _dialog_action
    assert ts.KNOWN_INFORMATIONAL_DIALOG_TITLES is \
        KNOWN_INFORMATIONAL_DIALOG_TITLES
