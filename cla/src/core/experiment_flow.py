# ./src/ui/main_window.py
"""
Experiment flow runner.

This module orchestrates the full experimental session, including:
    - Initializing the pygame environment and display.
    - Collecting participant metadata (Participant ID, MAPPING).
    - Loading instruction pages and stimulus resources.
    - Sequentially presenting instruction screens.
    - Executing the complete experiment flow, inserting task blocks at the appropriate stages.
"""


from __future__ import annotations
from pathlib import Path
from typing import Sequence
import pygame
import datetime
import random

import utils.config as cfg
from utils.logger import get_logger
from utils.paths import load_instructions
from utils.event_handler import EventHandler
from ui.pygame_render import (
    init_display,
    toggle_full_screen,
    get_participant_id,
    run_admin_flow,
    place_image,
)
from core.clamp import run_clamp_task
from utils.saves import create_save

logger = get_logger("./src/core/experiment_flow")


def _flush_input() -> None:
    """
    Flush all pending pygame input events.

    :return: None
    """
    pygame.event.clear()
    pygame.time.delay(1)
    pygame.event.clear()


def _wait_for_next_page(
    screen: pygame.Surface,
    event_handler: EventHandler,
    img_path: Path | None = None,
) -> pygame.Surface:
    """
    Wait until SPACE is pressed (next_page), with min reading time constraint.
    Also handles quit / fullscreen toggle.

    :param screen: Current display surface
    :type screen: pygame.Surface

    :param event_handler: Centralized event handler
    :type event_handler: EventHandler

    :img_path: Image path of the current instruction page
    :type img_path: pathlib.Path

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
        if state.next_page and elapsed >= cfg.MIN_READING_TIME:
            return screen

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
    :type img_path: pathlib.Path

    :param event_handler: Centralized event handler
    :type event_handler: EventHandler

    :return: Possibly updated display surface
    :rtype: pygame.Surface
    """
    place_image(screen, img_path)
    pygame.display.flip()
    _flush_input()
    return _wait_for_next_page(screen, event_handler, img_path=img_path)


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
    """
    Deploy the full experiment flow (clamp task).

    Steps:
    1) get_participant_id (MAPPING computed from the PID suffix)
    2) admin flow: Group / Session / Dominant Hand / Hand Used
    3) instructions 1-6 (SPACE to advance)
    4) clamp task: cycle-based trials with the instruction pages inserted between the phases
       (feedback baseline -> 7, 9, 10 -> practice -> understanding check [wrong: 8, 9, 10 and
       practice again] -> 12, 13 -> clamp -> countdown pause (aftereffect instructions) -> aftereffect)
    5) instruction 15 (end page)
    6) end task

    Page numbers are the image numbers in resources/instructions (only the pages in
    cfg.INSTRUCTION_PAGES are loaded). The no-feedback baseline is disabled
    (cfg.CLAMP_CYCLES) and has no instruction pages. The template's practice / test blocks are not used.

    :return: None
    """
    # Open the audio mixer once, before the display, at the knock sound's rate (the clamp task only loads the sound)
    pygame.mixer.pre_init(frequency=cfg.KNOCK_SAMPLE_RATE, size=-16, channels=2, buffer=512)
    pygame.init()
    pygame.font.init()
    cfg.START_TIME = datetime.datetime.now().isoformat()
    cfg._start_time = cfg.START_TIME

    try:
        screen = init_display()

        # 1) PID + MAPPING (computed from PID suffix in admin flow)
        screen = get_participant_id(screen)
        cfg.TEXT_INPUT_ON = False
        pygame.key.stop_text_input()   # raw key events only from here on (IME would swallow L / R / letters)

        # 2) Admin flow: Group / Session / Dominant Hand / Hand Used
        screen = run_admin_flow(screen)
        logger.info(
            f"Participant ID = {cfg.PID} | Group = {cfg.GROUP} | Session = {cfg.SESSION} | Dominant Hand = {cfg.DH} | Hand Used = {cfg.UH}"
        )

        # Load assets
        event_handler = EventHandler()
        INSTRUCTIONS = load_instructions()      # {slide number: image path}

        # Create save
        create_save()

        def show_pages(screen: pygame.Surface, pages: Sequence[int]) -> pygame.Surface:
            """Show the given instruction pages (slide numbers) in order, SPACE to advance."""
            for n in pages:
                logger.info(f"INSTRUCTION_PAGE | {n}")
                screen = _show_instruction_page(screen, INSTRUCTIONS[n], event_handler)
            return screen

        # 3) instructions 1-6
        screen = show_pages(screen, (1, 2, 3, 4, 5, 6))

        # 4) clamp task (replaces the practice and test blocks); shows the other pages between its phases
        screen = run_clamp_task(screen, event_handler, show_pages=show_pages)

        # 5) instruction 15 (end page)
        screen = _show_end_page(screen, INSTRUCTIONS[15], event_handler)

        logger.info("Task completed successfully!")
    finally:
        if cfg.START_TIME is not None:
            try:
                start_dt = datetime.datetime.fromisoformat(cfg.START_TIME)
                elapsed_s = (datetime.datetime.now() - start_dt).total_seconds()
                logger.info(f"Total task duration: {elapsed_s / 60:.2f} minutes ({int(elapsed_s)} seconds)")
            except ValueError:
                pass

        pygame.quit()
