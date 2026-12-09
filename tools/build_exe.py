"""Package HAL-1000 as a standalone executable with PyInstaller.

    .venv/Scripts/python.exe tools/build_exe.py               # onedir, windowed (fast start)
    .venv/Scripts/python.exe tools/build_exe.py --onefile     # single file, slower start
    .venv/Scripts/python.exe tools/build_exe.py --console     # console build, for tracebacks

`prompts/` and `tools/` ship inside the bundle; on first run the exe copies them beside itself, so the
specs stay editable and the gate scripts stay pinnable from a normal folder.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Qt modules HAL never touches; dropping them keeps the bundle from carrying a browser and a 3D engine.
EXCLUDES = (
    "tkinter",
    "unittest",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtMultimedia",
    "PySide6.Qt3DCore",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtPdf",
    "PySide6.QtSql",
)


def build_command(
    onefile: bool = False,
    windowed: bool = True,
    name: str = "HAL-1000",
    clean: bool = True,
    root: Path = ROOT,
) -> list[str]:
    """The exact PyInstaller invocation, kept pure so a test can check it without building."""
    root = Path(root)
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--name",
        name,
        "--distpath",
        str(root / "dist"),
        "--workpath",
        str(root / "build"),
        "--specpath",
        str(root / "build"),
        "--onefile" if onefile else "--onedir",
        "--windowed" if windowed else "--console",
        "--add-data",
        f"{root / 'presets' / 'generic'}{os.pathsep}presets/generic",
        "--add-data",
        f"{root / 'tools' / 'godot_csharp_gate.py'}{os.pathsep}tools",
        "--add-data",
        f"{root / 'tools' / 'cargo_gate.py'}{os.pathsep}tools",
        "--add-data",
        f"{root / 'tools' / 'crlf_guard.py'}{os.pathsep}tools",
        "--add-data",
        f"{root / 'stacks'}{os.pathsep}stacks",
    ]
    if clean:
        command.append("--clean")
    for module in EXCLUDES:
        command += ["--exclude-module", module]
    command.append(str(root / "hal_app.py"))
    return command


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the HAL-1000 executable.")
    parser.add_argument("--onefile", action="store_true", help="one file instead of a folder")
    parser.add_argument("--console", action="store_true", help="keep a console window (debugging)")
    parser.add_argument("--name", default="HAL-1000", help="output executable name")
    parser.add_argument("--no-clean", action="store_true", help="reuse PyInstaller's cache")
    args = parser.parse_args(argv)

    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("PyInstaller is not installed. Run:")
        print(f"  {sys.executable} -m pip install pyinstaller")
        return 2

    command = build_command(
        onefile=args.onefile,
        windowed=not args.console,
        name=args.name,
        clean=not args.no_clean,
    )
    print(" ".join(command), flush=True)
    result = subprocess.run(command, cwd=str(ROOT), check=False)
    if result.returncode == 0:
        print(f"\nBuilt into {ROOT / 'dist' / args.name}", flush=True)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
