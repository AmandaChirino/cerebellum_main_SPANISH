"""Spoken semantic and phonemic fluency task."""

from __future__ import annotations

import datetime
import textwrap
from pathlib import Path
from typing import Sequence

import pygame
import sounddevice as sd

import utils.config as cfg
from utils.logger import get_logger
from utils.paths import load_instructions
from core.audio_capture import ContinuousAudioCapture
from core.practice import run_practice
from ui.pygame_render import (
    init_display,
    toggle_full_screen,
    get_participant_id,
    run_admin_flow,
    place_image,
    _compute_mode_from_pid
)
from utils.event_handler import EventHandler
from core.stimuli import load_stimuli
from core.test import run_test
from core.trials import initialize_audio_cues
from core.saves import create_save, finalize_save


logger = get_logger("./src/core/experiment_flow")


def _flush_input() -> None:
    """
    Flush all pending pygame input events.

    :return: None
    """
    pygame.event.clear()
    pygame.time.delay(1)
    pygame.event.clear()


def _wait_for_next_page(screen: pygame.Surface, event_handler: EventHandler) -> pygame.Surface:
    """
    Wait until SPACE is pressed (next_page), with min reading time constraint.
    Also handles quit / fullscreen toggle.

    :param screen: Current display surface
    :type screen: pygame.Surface

    :param event_handler: Centralized event handler
    :type event_handler: EventHandler

    :return: Possibly updated display surface
    :rtype: pygame.Surface
    """
    start_ms = pygame.time.get_ticks()

    while True:
        state = event_handler.poll()

        if state.quit:
            pygame.quit()
            raise SystemExit

        if state.toggle_full_screen:
            pygame.event.clear()
            screen = toggle_full_screen(screen)
            pygame.event.clear()

        elapsed = pygame.time.get_ticks() - start_ms
        if state.next_page and elapsed >= cfg.MIN_READING_TIME:
            return screen

        pygame.time.delay(10)
    
def _wait_for_next_page_or_timeout(
    screen: pygame.Surface, 
    event_handler: EventHandler,
    timeout_ms: int = 10000
) -> pygame.Surface:
    """
    Wait until SPACE is pressed (next_page) OR timeout expires.
    Also handles quit / fullscreen toggle.

    :param screen: Current display surface
    :param event_handler: Centralized event handler
    :param timeout_ms: Timeout in milliseconds (default 10000 = 10 seconds)
    :return: Possibly updated display surface
    """
    start_ms = pygame.time.get_ticks()

    while True:
        state = event_handler.poll()

        if state.quit:
            pygame.quit()
            raise SystemExit

        if state.toggle_full_screen:
            pygame.event.clear()
            screen = toggle_full_screen(screen)
            pygame.event.clear()

        elapsed = pygame.time.get_ticks() - start_ms
        
        # Exit if timeout reached
        if elapsed >= timeout_ms:
            logger.info(f"Timeout, end task")
            return screen
        
        # Exit if next_page pressed (and min reading time met)
        if state.next_page and elapsed >= cfg.MIN_READING_TIME:
            logger.info(f"Timeout, end task")
            return screen

        pygame.time.delay(10)

def _show_instruction_page(
    screen: pygame.Surface,
    img_path: Path,
    event_handler: EventHandler,
) -> pygame.Surface:
    """
    Show a single instruction page and advance on SPACE.

    :param screen: Current display surface
    :type screen: pygame.Surface

    :param img_path: Instruction image path
    :type img_path: Path

    :param event_handler: Centralized event handler
    :type event_handler: EventHandler

    :return: Possibly updated display surface
    :rtype: pygame.Surface
    """
    place_image(screen, img_path)
    pygame.display.flip()
    _flush_input()
    return _wait_for_next_page(screen, event_handler)


def _show_startup_error(screen: pygame.Surface, message: str) -> None:
    logger.error(message)
    screen.fill(cfg.BLACK_RGB)
    font = pygame.font.SysFont(None, 42)
    lines = textwrap.wrap(message, width=65)
    line_height = font.get_linesize()
    start_y = screen.get_height() // 2 - len(lines) * line_height // 2
    for index, line in enumerate(lines):
        rendered = font.render(line, True, cfg.RED_RGB)
        screen.blit(
            rendered,
            rendered.get_rect(center=(screen.get_width() // 2, start_y + index * line_height)),
        )
    pygame.display.flip()

    while True:
        for event in pygame.event.get():
            if event.type in (pygame.QUIT, pygame.KEYDOWN):
                return
        pygame.time.delay(10)

def _wait_for_end_page(
    screen: pygame.Surface,
    event_handler: EventHandler,
    img_path: Path | None = None,
    max_duration_ms: int = 10_000,
) -> pygame.Surface:
    """
    End screen behavior:
    - Press SPACE to exit immediately, OR
    - Auto-exit after max_duration_ms.

    Also handles quit / fullscreen toggle.

    :param screen: Current display surface
    :type screen: pygame.Surface

    :param event_handler: Centralized event handler
    :type event_handler: EventHandler

    :param img_path: Image path of the end page (redraw after fullscreen toggle)
    :type img_path: pathlib.Path | None

    :param max_duration_ms: Auto-exit timeout in milliseconds
    :type max_duration_ms: int

    :return: Possibly updated display surface
    :rtype: pygame.Surface
    """
    start_ms = pygame.time.get_ticks()

    while True:
        state = event_handler.poll()

        if state.quit:
            pygame.quit()
            raise SystemExit

        if state.toggle_full_screen:
            pygame.event.clear()
            screen = toggle_full_screen(screen)
            pygame.event.clear()

            if img_path is not None:
                place_image(screen, img_path)
                pygame.display.flip()
                _flush_input()

        elapsed = pygame.time.get_ticks() - start_ms
        if state.next_page:
            return screen

        if elapsed >= max_duration_ms:
            return screen

        pygame.time.delay(10)

def _show_end_page(
    screen: pygame.Surface,
    img_path: Path,
    event_handler: EventHandler,
    max_duration_ms: int = 10_000,
) -> pygame.Surface:
    """
    Show the final end screen and exit on SPACE or timeout.

    :param screen: Current display surface
    :type screen: pygame.Surface

    :param img_path: End screen image path
    :type img_path: pathlib.Path

    :param event_handler: Centralized event handler
    :type event_handler: EventHandler

    :param max_duration_ms: Auto-exit timeout in milliseconds
    :type max_duration_ms: int

    :return: Possibly updated display surface
    :rtype: pygame.Surface
    """
    place_image(screen, img_path)
    pygame.display.flip()
    _flush_input()
    return _wait_for_end_page(
        screen,
        event_handler,
        img_path=img_path,
        max_duration_ms=max_duration_ms,
    )

def run() -> None:
    pygame.init()
    pygame.font.init()
    pygame.joystick.init()
    cfg.GLOBAL_START_TIME = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    screen = init_display()

    try:
        cues = initialize_audio_cues()
        stimuli = load_stimuli()
    except (pygame.error, FileNotFoundError, ValueError) as error:
        _show_startup_error(screen, f"Task setup failed: {error}")
        pygame.mixer.quit()
        pygame.quit()
        return

    try:
        recorder = ContinuousAudioCapture()
    except (sd.PortAudioError, RuntimeError, ValueError) as error:
        _show_startup_error(
            screen,
            f"Microphone unavailable. Connect or select an input device, then restart. Details: {error}",
        )
        pygame.mixer.quit()
        pygame.quit()
        return

    run_started = False       # True once this run has its own results folder
    participant_id = None

    try:
        with recorder:

             # 1) PID, MAPPING, MODE
            screen = get_participant_id(screen)
            participant_id = cfg.PID
            if not participant_id:
                raise RuntimeError("Participant ID is required.")
            cfg.MODE = _compute_mode_from_pid(participant_id)
            cfg.initialize_mode_settings()

            # 2) HANDS, STIMULUS
            screen = run_admin_flow(screen)
            if cfg.SESSION is None:
                raise RuntimeError("Session number is required.")
            session_id = f"S{cfg.SESSION}"

            logger.info(
                "Participant ID = %s | Dominant Hand = %s | Hand Used = %s | "
                "Version = %s | Mode = %s",
                participant_id,
                cfg.DH,
                cfg.UH,
                cfg.MAPPING,
                cfg.MODE,
            )

            # Load assets
            event_handler = EventHandler()
            INSTRUCTIONS = load_instructions()      # {slide number: image path}

            # Create save
            create_save()
            run_started = True

            def show_pages(screen: pygame.Surface, pages: Sequence[int]) -> pygame.Surface:
                """Show the given instruction pages (slide numbers) in order, SPACE to advance."""
                for n in pages:
                    logger.info(f"INSTRUCTION_PAGE | {n}")
                    screen = _show_instruction_page(screen, INSTRUCTIONS[n], event_handler)
                return screen

            # Trial counts come from cfg.initialize_mode_settings()
            practice_count = cfg.STIMULI_COUNT_PRAC
            per_block = cfg.STIMULI_COUNT_EXPERIMENTAL // 2
            if practice_count not in (0, 1):
                raise ValueError("STIMULI_COUNT_PRAC must be 0 or 1.")
            if (
                cfg.STIMULI_COUNT_EXPERIMENTAL % 2
                or not 0 < per_block <= min(len(stimuli.semantic), len(stimuli.phonemic))
            ):
                raise ValueError(
                    "STIMULI_COUNT_EXPERIMENTAL must be an even number from 2 to "
                    f"{2 * min(len(stimuli.semantic), len(stimuli.phonemic))}."
                )
            
            # 3) Instructions 1 - 4
            screen = show_pages(screen, (1, 2, 3, 4))

            # 4) Practice trials (if any)
            if practice_count:
                screen = run_practice(
                    screen,
                    stimuli.practice,
                    participant_id=participant_id,
                    session_id=session_id,
                    recorder=recorder,
                    event_handler=event_handler,
                    cues=cues,
                )

            # 5) Instructions 5 - 6
            screen = show_pages(screen, (5, 6))

            # 6) Semantic test block
            screen = run_test(
                screen,
                stimuli.semantic,
                block="semantic",
                block_order=1,
                first_trial_number=practice_count + 1,
                count=per_block,
                participant_id=participant_id,
                session_id=session_id,
                recorder=recorder,
                event_handler=event_handler,
                cues=cues,
            )

            # 7) Instructions 7 - 9
            screen = show_pages(screen, (7, 8, 9))

            # 8) Phonemic test block
            screen = run_test(
                screen,
                stimuli.phonemic,
                block="phonemic",
                block_order=2,
                first_trial_number=practice_count + per_block + 1,
                count=per_block,
                participant_id=participant_id,
                session_id=session_id,
                recorder=recorder,
                event_handler=event_handler,
                cues=cues,
            )

            # 9) End of Task
            screen = _show_end_page(screen, INSTRUCTIONS[10], event_handler, max_duration_ms=10000)
            logger.info("Task completed successfully!")

    finally:
        cfg.GLOBAL_END_TIME = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        finalize_save()

        if cfg.GLOBAL_START_TIME is not None:
            try:
                start_dt = datetime.datetime.fromisoformat(cfg.GLOBAL_START_TIME)
                elapsed_s = (datetime.datetime.now() - start_dt).total_seconds()
                logger.info(f"Total task duration: {elapsed_s / 60:.2f} minutes ({int(elapsed_s)} seconds)")
            except ValueError:
                pass

        pygame.quit()

        # 10) Transcribe this run's recordings (window is already closed). Inside `finally`
        # so an interrupted task still gets transcripts for the trials it saved.
        if run_started and cfg.TRANSCRIBE_AFTER_TASK:
            _transcribe_recordings(participant_id + cfg.RUN_SUFFIX)


def _transcribe_recordings(participant_id: str) -> None:
    """
    Transcribe this run's .wav files, if this computer can.

    WhisperX is optional. It needs torch >= 2.5.1, which has no macOS Intel build, so
    on such a computer the recordings are simply left on disk and transcribed later on
    a computer that has WhisperX (see TRANSCRIBE_FROM_INTEL/). The task is already
    finished when this runs, so no transcription problem may ever interrupt it.
    """
    try:
        from core.transcription import transcribe_participant, whisperx_available
    except ImportError:
        logger.exception("Skipping transcription: core.transcription could not be imported.")
        return

    if not whisperx_available():
        logger.info(
            "WhisperX is not installed on this computer: skipping transcription. "
            "The recordings are saved under results/%s/audio/. Copy that folder to a "
            "computer that has WhisperX and transcribe it there (see README).",
            participant_id,
        )
        return

    logger.info("Transcribing recordings for %s (this can take a few minutes)...", participant_id)
    try:
        transcribe_participant(participant_id)
    except Exception:
        logger.exception(
            "Transcription failed. Retry with `python -m core.transcription %s` from src/.",
            participant_id,
        )