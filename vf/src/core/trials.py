"""Screen timing and audio saving for individual verbal-fluency trials."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable
import wave

import numpy as np
import pygame
import pygame.sndarray

import utils.config as cfg
from core.audio_capture import (
    CHANNELS,
    SAMPLE_RATE,
    ContinuousAudioCapture,
)
from core.saves import update_save
from core.stimuli import Stimulus
from utils.event_handler import EventHandler
from utils.logger import get_logger
from utils.paths import BREAK_CONTINUE, BREAK_STOP, audio_dir, filename_component
from ui.pygame_render import place_image, place_stimulus, toggle_full_screen


logger = get_logger("./src/core/trials")
FIXATION_SECONDS = 0.5
CATEGORY_SECONDS = 1.0
GO_TEXT_SECONDS = 0.5


@dataclass(frozen=True)
class AudioCues:
    go: pygame.mixer.Sound
    stop: pygame.mixer.Sound


def _tone_samples(frequency: int, duration_ms: int, sample_rate: int) -> np.ndarray:
    frame_count = sample_rate * duration_ms // 1000
    sample_times = np.arange(frame_count, dtype=np.float64) / sample_rate
    return (np.sin(2 * np.pi * frequency * sample_times) * 8191).astype(np.int16)


def _make_mixer_sound(samples: np.ndarray, mixer_channels: int) -> pygame.mixer.Sound:
    if mixer_channels == 1:
        mixer_samples = samples
    else:
        mixer_samples = np.repeat(samples[:, np.newaxis], mixer_channels, axis=1)
    return pygame.sndarray.make_sound(mixer_samples)


def initialize_audio_cues() -> AudioCues:
    if pygame.mixer.get_init() is not None:
        pygame.mixer.quit()
    pygame.mixer.init(frequency=SAMPLE_RATE, size=-16, channels=1, buffer=256)
    mixer_settings = pygame.mixer.get_init()
    if mixer_settings is None:
        raise pygame.error("Pygame mixer did not initialize.")
    mixer_sample_rate, _, mixer_channels = mixer_settings

    silence = np.zeros(mixer_sample_rate // 10, dtype=np.int16)
    stop_samples = np.concatenate(
        (
            _tone_samples(500, 150, mixer_sample_rate),
            silence,
            _tone_samples(500, 150, mixer_sample_rate),
        )
    )
    return AudioCues(
        go=_make_mixer_sound(_tone_samples(1000, 200, mixer_sample_rate), mixer_channels),
        stop=_make_mixer_sound(stop_samples, mixer_channels),
    )


def _handle_timed_events(
    screen: pygame.Surface,
    event_handler: EventHandler,
) -> tuple[pygame.Surface, bool]:
    state = event_handler.poll()
    if state.quit:
        raise SystemExit
    if state.toggle_full_screen:
        return toggle_full_screen(screen), True
    return screen, False


def _wait_for_space(
    screen: pygame.Surface,
    event_handler: EventHandler,
    draw_screen: Callable[[pygame.Surface], None],
) -> pygame.Surface:
    draw_screen(screen)
    pygame.display.flip()
    pygame.event.clear()

    while True:
        state = event_handler.poll()
        if state.quit:
            raise SystemExit
        if state.toggle_full_screen:
            screen = toggle_full_screen(screen)
            draw_screen(screen)
            pygame.display.flip()
        if state.next_page:
            return screen
        pygame.time.delay(5)


def _run_locked_screen(
    screen: pygame.Surface,
    until: float,
    recorder: ContinuousAudioCapture,
) -> None:
    """Keep the current screen up until the recorder clock reaches `until`, ignoring all input."""
    clock = pygame.time.Clock()
    while recorder.time < until:
        recorder.check_healthy()
        pygame.event.clear()  # discard every key, joystick and window event
        clock.tick(120)
    pygame.event.clear()


def _run_timed_screen(
    screen: pygame.Surface,
    duration_seconds: float,
    recorder: ContinuousAudioCapture,
    event_handler: EventHandler,
    draw_screen: Callable[[pygame.Surface], None],
) -> tuple[pygame.Surface, float]:
    draw_screen(screen)
    pygame.display.flip()
    onset = recorder.time
    deadline = onset + duration_seconds
    clock = pygame.time.Clock()

    while recorder.time < deadline:
        recorder.check_healthy()
        screen, toggled = _handle_timed_events(screen, event_handler)
        if toggled:
            draw_screen(screen)
            pygame.display.flip()
        clock.tick(120)

    return screen, onset


def _wait_for_recording_end(
    screen: pygame.Surface,
    stimulus: Stimulus,
    go_onset: float,
    recorder: ContinuousAudioCapture,
    event_handler: EventHandler,
) -> pygame.Surface:
    deadline = go_onset + cfg.RECORDING_SECONDS
    shown_stage = "go"
    clock = pygame.time.Clock()

    while recorder.time < deadline:
        recorder.check_healthy()
        screen, toggled = _handle_timed_events(screen, event_handler)
        stage = "go" if recorder.time < go_onset + GO_TEXT_SECONDS else "category"
        if toggled or stage != shown_stage:
            place_stimulus(screen, stimulus.item, stage)
            pygame.display.flip()
            shown_stage = stage
        clock.tick(120)
    return screen


def run_trial(
    screen: pygame.Surface,
    stimulus: Stimulus,
    *,
    block: str,
    block_order: int,
    position_in_block: int,
    trial_number: int,
    participant_id: str,
    session_id: str,
    recorder: ContinuousAudioCapture,
    event_handler: EventHandler,
    cues: AudioCues,
) -> pygame.Surface:
    def draw_fixation(target: pygame.Surface) -> None:
        target.fill(cfg.BLACK_RGB)
        fixation_font = pygame.font.SysFont(None, 96)
        fixation = fixation_font.render("+", True, cfg.COCO_RGB)
        target.blit(fixation, fixation.get_rect(center=target.get_rect().center))

    screen, _ = _run_timed_screen(
        screen,
        FIXATION_SECONDS,
        recorder,
        event_handler,
        draw_fixation,
    )

    screen, category_onset_time = _run_timed_screen(
        screen,
        CATEGORY_SECONDS,
        recorder,
        event_handler,
        lambda target: place_stimulus(
            target,
            stimulus.item,
            "category",
        ),
    )

    # GO: Start recording
    place_stimulus(screen, stimulus.item, "go")
    pygame.display.flip()
    go_onset_time = recorder.time
    cues.go.play()

    screen = _wait_for_recording_end(
        screen,
        stimulus,
        go_onset_time,
        recorder,
        event_handler,
    )

    # STOP: the recording window (GO onset + RECORDING_SECONDS) has already ended above,
    # so the STOP tone is never in the saved audio. Only now show STOP (red, in the
    # Break_Stop image) and play the STOP tone.
    place_image(screen, BREAK_STOP)
    pygame.display.flip()
    stop_onset_time = recorder.time
    cues.stop.play()

    # Save audio to file
    audio = recorder.read_window(go_onset_time)
    participant = filename_component(participant_id)
    session = filename_component(session_id)
    item = filename_component(stimulus.item)
    audio_name = f"{participant}_{session}_{block}_{position_in_block}_{item}{cfg.RUN_SUFFIX}.wav"
    audio_path = audio_dir(participant_id + cfg.RUN_SUFFIX) / audio_name
    audio_path.parent.mkdir(parents=True, exist_ok=True)

    with wave.open(str(audio_path), "wb") as audio_file:
        audio_file.setnchannels(CHANNELS)
        audio_file.setsampwidth(2)
        audio_file.setframerate(SAMPLE_RATE)
        audio_file.writeframes(audio.astype("<i2", copy=False).tobytes())

    update_save(
        block_name=block,
        block_order=block_order,
        position_in_block=position_in_block,
        trial_number=trial_number,
        trial_type=stimulus.trial_type,
        condition="practice" if block == "practice" else "experimental",
        item=stimulus.item,
        category_onset=recorder.elapsed_seconds(category_onset_time),
        go_onset=recorder.elapsed_seconds(go_onset_time),
        stop_onset=recorder.elapsed_seconds(stop_onset_time),
        audio_file=audio_name,
        audio_device=recorder.device_name,
    )
    logger.info("Saved trial %d audio to %s", trial_number, audio_path)

    # Break: Break_Stop stays up for cfg.BREAK_DURATION ms (from STOP onset) with no input accepted,
    # then Break_Continue waits for SPACE to start the next trial / instruction page.
    _run_locked_screen(screen, stop_onset_time + cfg.BREAK_DURATION / 1000, recorder)
    return _wait_for_space(
        screen,
        event_handler,
        lambda target: place_image(target, BREAK_CONTINUE),
    )
