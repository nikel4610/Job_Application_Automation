import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(os.name == "nt", "Windows launcher")
class BackgroundTests(unittest.TestCase):
    def test_windowless_parent_and_children(self):
        root = Path(__file__).resolve().parents[1]
        script = (root / "start-daily.ps1").read_text(encoding="utf8")
        with tempfile.TemporaryDirectory(dir=root) as temp:
            folder = Path(temp)
            (folder / "data").mkdir()
            (folder / "probe.py").write_text(
                "import ctypes\nprint(ctypes.windll.kernel32.GetConsoleWindow())\n",
                encoding="ascii",
            )
            lines = [
                "$ErrorActionPreference='Stop'",
                "Add-Type -Name ConsoleProbe -Namespace Test -MemberDefinition "
                "'[System.Runtime.InteropServices.DllImport(\"kernel32.dll\")] public static extern System.IntPtr GetConsoleWindow();'",
                "[Test.ConsoleProbe]::GetConsoleWindow().ToInt64() | Set-Content parent.txt -Encoding ascii",
                "$python = $env:PROBE_EXE",
                "$node = $env:PROBE_EXE",
            ]
            for name in ("api", "server"):
                cmd = next(x.strip() for x in script.splitlines() if x.strip().startswith(f"${name} = Start-Process"))
                # Exercise the real Start-Process options without starting the production servers.
                lines.append(cmd.split("-ArgumentList")[0] + "-ArgumentList 'probe.py' -PassThru " +
                             cmd[cmd.index("-NoNewWindow"):].replace("-PassThru ", ""))
                lines.append(f"${name}.WaitForExit()")
            (folder / "start-daily.ps1").write_text("\n".join(lines), encoding="ascii")
            result = subprocess.run(
                [str(Path(sys.executable).with_name("pythonw.exe")), "-c",
                 "from src.start_background import launch; import sys; from pathlib import Path; "
                 "sys.exit(launch(Path(sys.argv[1])))", temp],
                cwd=root, env=dict(os.environ, PROBE_EXE=sys.executable), timeout=30,
            )
            self.assertEqual(result.returncode, 0, (folder / "data/background.log").read_bytes())
            for name in ("parent.txt", "data/api.log", "data/n8n.log"):
                self.assertEqual((folder / name).read_text(encoding="ascii").strip(), "0")
