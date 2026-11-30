"""Semantic practice trial."""

import pygame

from core.audio_capture import ContinuousAudioCapture
from core.stimuli import Stimulus
from core.trials import AudioCues, run_trial
from utils.event_handler import EventHandler


def run_practice(
    screen: pygame.Surface,
    stimulus: Stimulus,
    *,
    participant_id: str,
    session_id: str,
    recorder: ContinuousAudioCapture,
    event_handler: EventHandler,
    cues: AudioCues,
) -> pygame.Surface:
    return run_trial(
        screen,
        stimulus,
        block="practice",
        block_order=0,
        position_in_block=1,
        trial_number=1,
        participant_id=participant_id,
        session_id=session_id,
        recorder=recorder,
        event_handler=event_handler,
        cues=cues,
    )
