"""Randomized semantic and phonemic test blocks."""

from __future__ import annotations

import random

import pygame

from core.audio_capture import ContinuousAudioCapture
from core.stimuli import Stimulus
from core.trials import AudioCues, run_trial
from utils.event_handler import EventHandler


def run_test(
    screen: pygame.Surface,
    stimuli: list[Stimulus],
    *,
    block: str,
    block_order: int,
    first_trial_number: int,
    count: int,
    participant_id: str,
    session_id: str,
    recorder: ContinuousAudioCapture,
    event_handler: EventHandler,
    cues: AudioCues,
) -> pygame.Surface:
    shuffled = random.sample(stimuli, count)

    for position, stimulus in enumerate(shuffled, start=1):
        screen = run_trial(
            screen,
            stimulus,
            block=block,
            block_order=block_order,
            position_in_block=position,
            trial_number=first_trial_number + position - 1,
            participant_id=participant_id,
            session_id=session_id,
            recorder=recorder,
            event_handler=event_handler,
            cues=cues,
        )

    return screen
