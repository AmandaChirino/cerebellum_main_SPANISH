# ./src/utils/paths.py
"""
Path management module.

This module defines and centralizes all filesystem paths used throughout the application.
"""


from pathlib import Path
import re

import utils.config as cfg


# ---------- Directories ----------

# project root
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# resources
RESOURCES_DIR = PROJECT_ROOT / "resources"

# results
RESULTS_DIR = PROJECT_ROOT / "results"

# logs
LOGS_DIR = PROJECT_ROOT / "logs"

STIMULI_DIR = RESOURCES_DIR / "stimuli"
STIMULI_CSV = STIMULI_DIR / "stimuli.csv"
OPEN_SANS_FONT = RESOURCES_DIR / "OpenSans.ttf"
BREAK_STOP = RESOURCES_DIR / "instructions" / "Break_Stop.png"
BREAK_CONTINUE = RESOURCES_DIR / "instructions" / "Break_Continue.png"


def filename_component(value: str) -> str:
    component = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip()).strip("._")
    if not component:
        raise ValueError("Filename components must contain at least one valid character.")
    return component


# ---------- Per-participant results ----------
#
# results/{PID}/          first run of a PID
# results/{PID}_v02/      second run (then _v03, ...); its files carry the same suffix
#     {PID}_VF_results_YYYY_MM_DD.csv
#     audio/            recorded .wav files
#     transcriptions/   WhisperX .txt transcripts

def set_results_root(path) -> None:
    """
    Point participant_dir() / audio_dir() / transcriptions_dir() at another results root.

    Used when transcribing recordings copied from another computer, so the transcripts
    are written next to those .wav files instead of under this project's results/.
    """
    global RESULTS_DIR
    RESULTS_DIR = Path(path).expanduser().resolve()


def participant_dir(pid: str) -> Path:
    return RESULTS_DIR / filename_component(pid)


def claim_run_dir(pid: str) -> str:
    """
    Create a new results folder for this run, never reusing an existing one.

    :return: Run suffix: "" for results/{PID}/, otherwise "_v02", "_v03", ...
    """
    version = 1
    while True:
        suffix = "" if version == 1 else f"_v{version:02d}"
        try:
            participant_dir(pid + suffix).mkdir(parents=True, exist_ok=False)
            return suffix
        except FileExistsError:
            version += 1


def audio_dir(pid: str) -> Path:
    return participant_dir(pid) / "audio"


def transcriptions_dir(pid: str) -> Path:
    return participant_dir(pid) / "transcriptions"


# ---------- Load Instructions ----------

# Load general instruction pages
def load_instructions(mapping: int = None) -> dict[int, Path]:
    """Load instruction pages as {slide number: image path}, e.g. {1: .../1.png, ..., 10: .../10.png}."""
    if mapping is None:
        mapping = cfg.MAPPING

    instructions_dir = RESOURCES_DIR / "instructions"

    return {n: instructions_dir / f"{n}.png" for n in range(1, cfg.INSTRUCTIONS_COUNT + 1)}

BLOCK1_PG = 1 
BLOCK2_PG = 7
LAST_PG = 10

# ---------- Load Feedback ----------

FB_CORRECT = RESOURCES_DIR / "feedback" / "correct.png"
FB_INCORRECT = RESOURCES_DIR / "feedback" / "incorrect.png"

# ---------- Load Admin (dynamic) ----------

# Read and bind all .png files under ADMINH_DIR; variable names
# match filenames (without extension). Example: Admin.png -> Admin
# This supports runtime composition rules (e.g., adding _Next, _1-6, _L/R).

ADMIN_DIR = RESOURCES_DIR / "admin"

def _bind_adminh_images():
    images = {}
    if ADMIN_DIR.exists():
        for path in ADMIN_DIR.glob('*.png'):
            var_name = path.stem  # filename without extension
            globals()[var_name] = path
            images[var_name] = path
    return images

ADMIN_IMAGES = _bind_adminh_images()