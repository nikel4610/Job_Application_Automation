"""Windows Task Scheduler entry point. Launch with pythonw.exe."""
import os
import subprocess
from pathlib import Path


def launch(root):
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    with (root / "data/background.log").open("ab") as log:
        return subprocess.call(
            [str(shell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
             "-File", str(root / "start-daily.ps1")],
            cwd=root, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )


if __name__ == "__main__":
    raise SystemExit(launch(Path(__file__).resolve().parents[1]))
