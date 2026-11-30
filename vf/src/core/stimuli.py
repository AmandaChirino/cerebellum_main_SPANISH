"""Load verbal-fluency items from the stimulus manifest."""

from __future__ import annotations

import csv
from dataclasses import dataclass

from utils.paths import STIMULI_CSV


@dataclass(frozen=True)
class Stimulus:
    item: str
    trial_type: str


@dataclass(frozen=True)
class StimulusSet:
    practice: Stimulus
    semantic: list[Stimulus]
    phonemic: list[Stimulus]


def load_stimuli() -> StimulusSet:
    semantic: list[Stimulus] = []
    phonemic: list[Stimulus] = []
    practice: list[Stimulus] = []

    with STIMULI_CSV.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        required_columns = {"item", "type", "practice"}
        if not required_columns.issubset(reader.fieldnames or []):
            raise ValueError(
                f"{STIMULI_CSV} must contain columns: "
                f"{', '.join(sorted(required_columns))}."
            )

        for line_number, row in enumerate(reader, start=2):
            if any(row.get(column) is None for column in required_columns):
                raise ValueError(f"Incomplete stimulus entry on line {line_number} of {STIMULI_CSV}.")

            item = row["item"].strip().upper()
            trial_type = row["type"].strip().lower()
            practice_value = row["practice"].strip().lower()
            if practice_value not in {"true", "false"}:
                raise ValueError(f"Invalid practice flag on line {line_number} of {STIMULI_CSV}.")
            is_practice = practice_value == "true"

            if not item or trial_type not in {"semantic", "phonemic"}:
                raise ValueError(f"Invalid stimulus entry on line {line_number} of {STIMULI_CSV}.")

            stimulus = Stimulus(item, trial_type.title())
            if is_practice:
                if trial_type != "semantic":
                    raise ValueError("The practice stimulus must be semantic.")
                practice.append(stimulus)
            elif trial_type == "semantic":
                semantic.append(stimulus)
            else:
                phonemic.append(stimulus)

    if len(practice) != 1 or len(semantic) != 4 or len(phonemic) != 4:
        raise ValueError(
            "The stimulus manifest must define one semantic practice item, "
            "four semantic test items, and four phonemic test items."
        )

    for group_name, group in (("semantic", semantic), ("phonemic", phonemic)):
        if len({item.item for item in group}) != len(group):
            raise ValueError(f"Duplicate {group_name} items in {STIMULI_CSV}.")

    if practice[0].item in {item.item for item in semantic}:
        raise ValueError("The semantic practice item must not be used in the test block.")

    return StimulusSet(practice[0], semantic, phonemic)
