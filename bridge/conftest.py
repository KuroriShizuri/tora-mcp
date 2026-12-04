"""Test-session guard: unit tests never run the real printer setup.

Every ToraDriver / SilentToraDriver built on Windows (except the E3
launcher) starts a daemon warm-up thread that runs the real
PowerShell printer setup (Add-Printer + Set-Default on the machine's
spooler). In the unit suite that meant ~20 setups per run, 15+ still
running when pytest exited, the spooler jammed for minutes and the
default printer left on ToraTextOut -- so the first real solve after
a suite run timed out at the printer setup on the blind path.

The unit tests assert Linux behaviour for this step (no PowerShell ->
FileNotFoundError), so on Windows the setup script is refused the
same way. Tests that mock subprocess.Popen themselves still win
inside their own patch. Set TORA_TEST_REAL_PRINTER=1 to let the real
setup run (live Windows checks only).
"""
import os
import subprocess

_RealPopen = subprocess.Popen


class _NoPrinterSetupPopen(_RealPopen):
    def __init__(self, args, *a, **kw):
        if isinstance(args, (list, tuple)):
            text = " ".join(str(x) for x in args)
        else:
            text = str(args)
        if "Add-PrinterPort" in text:
            raise FileNotFoundError(
                "real printer setup disabled in unit tests "
                "(set TORA_TEST_REAL_PRINTER=1 to allow it)")
        super().__init__(args, *a, **kw)


if os.name == "nt" and os.environ.get("TORA_TEST_REAL_PRINTER") != "1":
    subprocess.Popen = _NoPrinterSetupPopen
