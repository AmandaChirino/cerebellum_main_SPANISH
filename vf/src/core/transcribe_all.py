"""
Batch transcription of verbal-fluency recordings.

Transcribes every participant folder under a results root that does not have its
transcripts yet, loading the Whisper model once for the whole batch instead of once
per participant. The transcripts are written by the same code the task runs at the
end of a session (core/transcription.py), with the same model and settings, so a
recording made on a computer without WhisperX ends up transcribed exactly as if it
had been transcribed right after the task.

A results root is a folder whose subfolders are participant folders:

    <root>/
      {PID}/
        audio/            one .wav per trial
        transcriptions/   written here
      {PID}_v02/          a repeated run of the same PID

Run from src/::

    python -m core.transcribe_all                       # this project's results/
    python -m core.transcribe_all --root /path/to/root   # recordings from elsewhere
    python -m core.transcribe_all --overwrite            # redo existing transcripts
"""

from __future__ import annotations

import argparse
from pathlib import Path

import utils.paths as paths
from utils.logger import get_logger
from core.transcription import (
    Transcriber,
    find_recordings,
    transcribe_participant,
    whisperx_available,
)


logger = get_logger("./src/core/transcribe_all")


def participant_folders(root: Path) -> list[Path]:
    """Subfolders of ``root`` that hold an audio/ folder, in name order."""
    return sorted(
        path for path in root.iterdir() if path.is_dir() and (path / "audio").is_dir()
    )


def _pending_count(folder_name: str, recordings: list, overwrite: bool) -> int:
    """How many recordings of this folder still need a transcript."""
    if overwrite:
        return len(recordings)
    out_dir = paths.transcriptions_dir(folder_name)
    return sum(1 for r in recordings if not (out_dir / f"{r.path.stem}.txt").exists())


def transcribe_root(
    root: Path,
    *,
    overwrite: bool = False,
    model: str | None = None,
    device: str | None = None,
) -> int:
    """
    Transcribe every participant folder under ``root``.

    :return: Process exit code (0 = nothing went wrong)
    """
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        logger.error("Results folder not found: %s", root)
        return 1

    if not whisperx_available():
        logger.error(
            "WhisperX is not installed in this Python environment, so nothing can be "
            "transcribed here. Activate the environment that has WhisperX (for example "
            "`conda activate raynor`) and run this again."
        )
        return 1

    paths.set_results_root(root)
    folders = participant_folders(root)
    if not folders:
        logger.error(
            "No participant folder with an audio/ subfolder was found in %s. Each "
            "participant folder must be copied whole, e.g. <root>/USPIL_05/audio/*.wav",
            root,
        )
        return 1

    # Work out what is left to do before loading the model: it takes up to a minute.
    plan: dict[str, int] = {}
    problems = 0
    for folder in folders:
        wav_count = len(list((folder / "audio").glob("*.wav")))
        recordings = find_recordings(folder.name)
        if wav_count and not recordings:
            logger.warning(
                "%s: 0 of the %d .wav files are recognized, so the folder is skipped. "
                "A recording is matched to its folder by name: check that the folder "
                "was not renamed (a folder named *_v02 needs .wav files ending in _v02).",
                folder.name, wav_count,
            )
            problems += 1
            continue
        if not recordings:
            logger.warning("%s: audio/ holds no .wav file; skipped", folder.name)
            problems += 1
            continue
        plan[folder.name] = _pending_count(folder.name, recordings, overwrite)

    if not plan:
        return 1
    if not any(plan.values()):
        logger.info(
            "Nothing to do: all %d participant folders in %s are already transcribed",
            len(plan), root,
        )
        return 1 if problems else 0

    logger.info(
        "Transcribing %d recordings from %d of %d participant folders in %s",
        sum(plan.values()), sum(1 for n in plan.values() if n), len(plan), root,
    )

    transcriber = Transcriber(model_name=model, device=device)
    written_total = 0
    failed_total = 0

    for name, pending in plan.items():
        if not pending:
            logger.info("%s: already transcribed", name)
            continue
        written = transcribe_participant(name, overwrite=overwrite, transcriber=transcriber)
        written_total += len(written)
        failed_total += pending - len(written)
        logger.info("%s: %d/%d transcripts written", name, len(written), pending)

    logger.info(
        "Done: %d transcripts written, %d recordings failed, %d folders skipped. "
        "The transcripts are in <participant folder>/transcriptions/.",
        written_total, failed_total, problems,
    )
    return 1 if (failed_total or problems) else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Transcribe every participant folder under a results root."
    )
    parser.add_argument(
        "--root",
        help="Results root to transcribe (default: this project's results/ folder)",
    )
    parser.add_argument("--overwrite", action="store_true", help="Redo existing transcripts")
    parser.add_argument("--model", help="Whisper model name (default from utils/config.py)")
    parser.add_argument("--device", choices=["cpu", "cuda"], help="Force CPU or GPU")
    args = parser.parse_args(argv)

    root = Path(args.root) if args.root else paths.RESULTS_DIR
    return transcribe_root(
        root, overwrite=args.overwrite, model=args.model, device=args.device
    )


if __name__ == "__main__":
    raise SystemExit(main())
