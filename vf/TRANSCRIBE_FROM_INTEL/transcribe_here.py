#!/usr/bin/env python3
"""
Transcribe the recordings that are in this folder.

Copy the participant folders made on a computer without WhisperX (the Intel Mac) into
the recordings/ folder next to this file, bring this folder to the computer that has
WhisperX, and run:

    python transcribe_here.py

This file does not transcribe anything by itself. It finds the task's src/ folder and
asks it to do the work (core/transcribe_all.py), so the transcripts come out of exactly
the same code that transcribes a session right after the task, with the same model and
the same settings.

Where the task's src/ folder is looked for, first match wins:

    1. --vf-src /path/to/src        given on the command line
    2. vf_src_path.txt              the file next to this one (the usual case)
    3. the VF_SRC environment variable
    4. a src/ folder above this one (if this kit still sits inside the task folder)
    5. likely places under the home folder
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


HERE = Path(__file__).resolve().parent
POINTER_FILE = HERE / "vf_src_path.txt"
RECORDINGS_DIR = HERE / "recordings"
HOME_SEARCH_GLOBS = ("Desktop/*/*/src", "Documents/*/*/src", "*/*/src")


def _is_task_src(path: Path) -> bool:
    """True if ``path`` looks like the task's src/ folder."""
    return (path / "core" / "transcription.py").is_file() and (path / "utils" / "paths.py").is_file()


def _pointer_paths() -> list[Path]:
    """Paths listed in vf_src_path.txt (comments and blank lines ignored)."""
    if not POINTER_FILE.is_file():
        return []
    lines = POINTER_FILE.read_text(encoding="utf-8").splitlines()
    return [
        Path(line.strip()).expanduser()
        for line in lines
        if line.strip() and not line.strip().startswith("#")
    ]


def _paths_above() -> list[Path]:
    """src/ folders above this file (covers a kit still inside the task folder)."""
    return [parent / "src" for parent in (HERE, *HERE.parents)]


def _paths_from_home() -> list[Path]:
    """src/ folders in likely places under the home folder."""
    home = Path.home()
    found: list[Path] = []
    for pattern in HOME_SEARCH_GLOBS:
        found.extend(sorted(home.glob(pattern)))
    return found


def find_task_src(explicit: str | None) -> Path:
    """
    Locate the task's src/ folder.

    :raise RuntimeError: if it is not found, or if the search finds several candidates
    """
    if explicit:
        path = Path(explicit).expanduser().resolve()
        if not _is_task_src(path):
            raise RuntimeError(
                f"--vf-src does not point at the task's src/ folder: {path}\n"
                "It must be the folder that holds core/ and utils/, for example\n"
                "  /Users/you/Desktop/cerebellum_main/vf/src"
            )
        return path

    for source, candidates in (
        (f"{POINTER_FILE.name}", _pointer_paths()),
        ("the VF_SRC environment variable", [Path(os.environ["VF_SRC"]).expanduser()] if os.environ.get("VF_SRC") else []),
        ("a folder above this one", _paths_above()),
    ):
        for candidate in candidates:
            if _is_task_src(candidate.resolve()):
                return candidate.resolve()
        if candidates and source == POINTER_FILE.name:
            raise RuntimeError(
                f"{POINTER_FILE} points at a folder that is not the task's src/:\n"
                + "\n".join(f"  {c}" for c in candidates)
                + "\n\nOpen that file and correct the path, or pass --vf-src /path/to/src."
            )

    matches = sorted({path.resolve() for path in _paths_from_home() if _is_task_src(path.resolve())})
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise RuntimeError(
            "Several copies of the task were found, so it is not clear which one to use:\n"
            + "\n".join(f"  {path}" for path in matches)
            + f"\n\nWrite the one you want in {POINTER_FILE}, or pass --vf-src /path/to/src."
        )
    raise RuntimeError(
        "The task's src/ folder could not be found on this computer.\n"
        f"Write its full path in {POINTER_FILE}, or pass --vf-src /path/to/src.\n"
        "It is the folder that holds core/ and utils/, for example\n"
        "  /Users/you/Desktop/cerebellum_main/vf/src"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Transcribe the participant folders in this folder's recordings/ folder."
    )
    parser.add_argument("--vf-src", help="Full path to the task's src/ folder")
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Transcribe again the recordings that already have a transcript",
    )
    args = parser.parse_args(argv)

    try:
        task_src = find_task_src(args.vf_src)
    except RuntimeError as error:
        print(f"\n{error}\n")
        return 1

    root = RECORDINGS_DIR if RECORDINGS_DIR.is_dir() else HERE
    print(f"Task code:  {task_src}")
    print(f"Recordings: {root}\n")

    sys.path.insert(0, str(task_src))
    try:
        from core.transcribe_all import transcribe_root
    except ImportError as error:
        print(f"\nThe task code could not be loaded from {task_src}: {error}\n")
        return 1

    return transcribe_root(root, overwrite=args.overwrite)


if __name__ == "__main__":
    raise SystemExit(main())
