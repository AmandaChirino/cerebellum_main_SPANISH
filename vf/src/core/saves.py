"""Centralized utilities for persisting verbal-fluency trial outcomes."""

from __future__ import annotations

import csv
from pathlib import Path
import re
import datetime

import utils.config as cfg
from utils.logger import get_logger
from utils.paths import claim_run_dir, participant_dir


logger = get_logger("./src/core/saves")

TASK_NAME = "VF"
NA_STR = "NA"

COLUMNS = [
    "task",
    "participant_id",
    "language",
    "group",
    "session",
    "dominant_hand",
    "hand_used",
    "mode",
    "mapping",
    "trial",
    "block",
    "block_order",
    "position_in_block",
    "trial_type",
    "condition",
    "key_correct",
    "key_response",
    "joy_correct",
    "joy_response",
    "correct",
    "reaction_time",
    "item",
    "category_onset",
    "go_onset",
    "stop_onset",
    "audio_file",
    "audio_device",
    "global_start_time",
    "global_end_time",
]

def _today_yyyymmdd() -> str:
    """
    Get today's local date string in YYYY_MM_DD format.

    :return: Date string (YYYY_MM_DD)
    :rtype: str
    """
    return datetime.datetime.now().strftime("%Y_%m_%d")


def _results_csv_path() -> tuple[Path, str]:
    """
    Build the results path for the current participant and run.

    :return: (csv_path, date_str)
    :rtype: tuple[Path, str]
    """
    date_str = _today_yyyymmdd()

    base_pid = cfg.PID or "unknown"
    stem = f"{base_pid}_{TASK_NAME}_results_{date_str}{cfg.RUN_SUFFIX}.csv"
    csv_path = participant_dir(base_pid + cfg.RUN_SUFFIX) / stem
    return csv_path, date_str

def create_save() -> None:
    """
    Create this run's results folder and a new results CSV with the header row.

    A repeated PID gets a new folder, and the same suffix on the filename:
    - results/{PID}/{PID}_{TASK_NAME}_results_YYYY_MM_DD.csv
    - results/{PID}_v02/{PID}_{TASK_NAME}_results_YYYY_MM_DD_v02.csv, _v03, ...

    :return: None
    """
    global _current_results_path

    cfg.RUN_SUFFIX = claim_run_dir(cfg.PID or "unknown")
    csv_path, _ = _results_csv_path()

    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(COLUMNS)

    _current_results_path = csv_path
    logger.info(f"Results file created at {csv_path}")


def update_save(
    *,
    block_name: str,
    block_order: int,
    position_in_block: int,
    trial_number: int,
    trial_type: str,
    condition: str,
    item: str,
    category_onset: float,
    go_onset: float,
    stop_onset: float,
    audio_file: str,
    audio_device: str,
) -> None:
    """Append one verbal-fluency trial row to the CSV created by create_save()."""
    if _current_results_path is not None:
        csv_path = _current_results_path
    else:
        csv_path, _ = _results_csv_path()

    if not csv_path.exists():
        raise FileNotFoundError(
            f"Results file not found: {csv_path}. Call create_save() first."
        )

    # Count existing trials (exclude header)
    with csv_path.open("r", newline="", encoding="utf-8") as rf:
        reader = csv.reader(rf)
        rows = list(reader)
        has_header = bool(rows) and rows[0] == COLUMNS
        data_rows = rows[1:] if has_header else rows
        next_trial_index = len(data_rows) + 1

    # Route response fields based on detected input source.
    # Rule: per trial, record either key_* or joy_*, and leave the other pair empty.
    src = cfg._input_source

    if src == "key":
        joy_correct = ""
        joy_response = ""

    elif src == "joy":
        # Prefer explicitly provided joy_*; if empty but key_* is provided, fall back to key_*
        if (joy_correct == "" or joy_correct is None) and (key_correct != "" and key_correct is not None):
            joy_correct = key_correct
        if (joy_response == "" or joy_response is None) and (key_response != "" and key_response is not None):
            joy_response = key_response

        key_correct = ""
        key_response = ""


    # Prepare one record
    # Language: based on first character of PID
    pid_str = str(cfg.PID) if cfg.PID is not None else ""
    first_char = pid_str[:1]
    if first_char in ("U", "u"):
        language = "English"
    elif first_char in ("M", "m"):
        language = "Espanol"
    else:
        language = NA_STR


    record = {
        "task": TASK_NAME,
        "participant_id": cfg.PID,
        "language": language,
        "group": cfg.GROUP,
        "session": cfg.SESSION,
        "dominant_hand": cfg.DH,
        "hand_used": cfg.UH,
        "mode": cfg.MODE,
        "mapping": cfg.MAPPING,
        "trial": trial_number,
        "block": block_name,
        "block_order": block_order,
        "position_in_block": position_in_block,
        "trial_type": trial_type,
        "condition": condition,
        "key_correct": NA_STR,
        "key_response": NA_STR,
        "joy_correct": NA_STR,
        "joy_response": NA_STR,
        "correct": NA_STR,
        "reaction_time": NA_STR,
        "item": item,
        "category_onset": f"{category_onset:.6f}",
        "go_onset": f"{go_onset:.6f}",
        "stop_onset": f"{stop_onset:.6f}",
        "audio_file": audio_file,
        "audio_device": audio_device,
        "global_start_time": cfg.GLOBAL_START_TIME,
        "global_end_time": cfg.GLOBAL_END_TIME,
    }

    # Empty entries stay empty cells in the clamp task.
    normalized_record = {}
    for k in COLUMNS:
        v = record.get(k, "")
        normalized_record[k] = "" if v is None else v      # empty cell, not the string "NA"

    with _current_results_path.open("a", newline="", encoding="utf-8") as file:
        csv.DictWriter(file, fieldnames=COLUMNS).writerow(normalized_record)
    logger.info("Results file updated: %s", _current_results_path)

def finalize_save() -> None:
    if _current_results_path is not None:
        csv_path = _current_results_path
    else:
        csv_path, _ = _results_csv_path()

    if not csv_path.exists():
        return

    with csv_path.open("r", newline="", encoding="utf-8") as rf:
        rows = list(csv.DictReader(rf))

    for row in rows:
        row["global_start_time"] = cfg.GLOBAL_START_TIME or NA_STR
        row["global_end_time"] = cfg.GLOBAL_END_TIME or NA_STR

    with csv_path.open("w", newline="", encoding="utf-8") as wf:
        writer = csv.DictWriter(wf, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)