# ./src/core/pygame_render.py
"""
Pygame setup utilities.

This module initializes the Pygame display, manages fullscreen toggling, renders basic text elements, and collects PID and MAPPING.
"""


from __future__ import annotations
from typing import Tuple, Optional
import pygame
from pathlib import Path
import re

import utils.config as cfg
import utils.paths as paths
from utils.logger import get_logger
from utils.event_handler import EventHandler


logger = get_logger("./src/ui/pygame_render")


def _apply_display_mode() -> pygame.Surface:
    """
    Create the window for the current cfg._is_fullscreen state.
    Fullscreen uses the native desktop size; windowed uses the fixed WINDOW_W x WINDOW_H.

    Fullscreen is requested with size (0, 0), which pygame turns into "desktop" fullscreen (as in ET).
    An explicit size gives exclusive fullscreen, which on macOS can intermittently leave the window
    behind the system's black shield window: the program keeps drawing but the screen stays black.
    """
    if cfg._is_fullscreen:
        screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        cfg.SCREEN_W, cfg.SCREEN_H = screen.get_size()
    else:
        cfg.SCREEN_W, cfg.SCREEN_H = cfg.WINDOW_W, cfg.WINDOW_H
        screen = pygame.display.set_mode((cfg.SCREEN_W, cfg.SCREEN_H), 0)
    if not cfg.TEXT_INPUT_ON:
        pygame.key.stop_text_input()    # keep the IME from swallowing letter keys (L / R / ...)
    return screen


def init_display() -> pygame.Surface:
    """
    Initialize the pygame display window.

    :return: Initialized pygame display surface
    :rtype: pygame.Surface
    """
    screen = _apply_display_mode()
    pygame.display.set_caption("TASK")
    logger.info(f"[init_display] {'fullscreen' if cfg._is_fullscreen else 'windowed'}: {cfg.SCREEN_W} x {cfg.SCREEN_H}")
    return screen


def toggle_full_screen(screen: pygame.Surface) -> pygame.Surface:
    """
    Toggle between full-screen and windowed display modes.

    :param screen: Current pygame display surface
    :type screen: pygame.Surface

    :return: New pygame display surface after toggling fullscreen state (window -> fullscreen; fullscreen -> window)
    :rtype: pygame.Surface
    """
    cfg._is_fullscreen = not cfg._is_fullscreen
    screen = _apply_display_mode()
    logger.info(f"[toggle_full_screen] {'Entered fullscreen' if cfg._is_fullscreen else 'Quitted fullscreen'}: {cfg.SCREEN_W} x {cfg.SCREEN_H}")
    return screen


def _render_centered_text(
    screen: pygame.Surface,
    font: pygame.font.Font,
    text: str, y: int,
    color: Tuple[int, int, int]
) -> None:
    """
    Render a single line of text horizontally centered on the screen.

    :param screen: Target pygame display surface
    :type screen: pygame.Surface

    :param font: Font used to render the text
    :type font: pygame.font.Font

    :param text: Text string to be rendered
    :type text: str

    :param y: Vertical pixel coordinate for the text center
    :type y: int

    :param color: RGB color tuple used to render the text
    :type color: Tuple[int, int, int]
    """

    surf = font.render(text, True, color)
    rect = surf.get_rect(center=(screen.get_rect().centerx, y))
    screen.blit(surf, rect.topleft)


def _play_admin_image(screen: pygame.Surface, img_path: Path) -> pygame.Surface:
    """
    Show one admin page and return a snapshot used as static background.
    """
    place_image(screen, img_path)
    pygame.display.flip()
    pygame.event.clear()
    return screen.copy()


def _wait_for_left_or_right(
    screen: pygame.Surface,
    event_handler: EventHandler,
    img_path: Path,
) -> tuple[pygame.Surface, str]:
    """
    Show admin page and wait until left or right key is selected.
    """
    admin_bg = _play_admin_image(screen, img_path)

    while True:
        screen.blit(admin_bg, (0, 0))
        pygame.display.flip()

        state = event_handler.poll()

        if state.quit:
            pygame.quit()
            raise SystemExit

        if state.toggle_full_screen:
            pygame.event.clear()
            screen = toggle_full_screen(screen)
            pygame.event.clear()
            admin_bg = _play_admin_image(screen, img_path)
            continue

        if state.is_left:
            return screen, "left"

        if state.is_right:
            return screen, "right"

        pygame.time.delay(10)


def _wait_for_key_raw_pygame(
    screen: pygame.Surface,
    img_path: Path,
    target_key: int,
) -> pygame.Surface:
    """
    Wait for one target key using raw pygame events.
    """
    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                raise SystemExit

            if event.type != pygame.KEYDOWN:
                continue

            if event.key == pygame.K_ESCAPE:
                pygame.event.clear()
                screen = toggle_full_screen(screen)
                pygame.event.clear()
                _play_admin_image(screen, img_path)
                continue

            if event.key == target_key:
                return screen

        pygame.time.delay(10)


def _compute_mapping_from_pid(pid: str) -> int:
    """
    Compute MAPPING from PID suffix.
    - Even digit: mapping 2
    - Odd digit or non-digit suffix: mapping 1
    """
    if not pid:
        return 1
    last_char = pid[-1]
    if not last_char.isdigit():
        return 1
    return 2 if int(last_char) % 2 == 0 else 1

def _compute_mode_from_pid(pid: str) -> str:
    """
    Determine MODE based on the contents of Participant ID:
    - If string contains "demo" -> DEMO
    - Otherwise (empty or "actual") -> ACTUAL
    """
    pattern = r'(demo)'
    match = re.search(pattern, pid, re.IGNORECASE)
    if match:
        print(match.group().lower())
        return "demo"
    else:
        return "full"


def _key_to_char(event: pygame.event.Event) -> str:
    """
    Turn a KEYDOWN event into the typed character.

    Text input is stopped (see _apply_display_mode), so SDL does not always apply Shift to
    event.unicode: Shift+'-' can arrive as '-' or '' instead of '_'.
    """
    if event.key == pygame.K_MINUS and event.mod & pygame.KMOD_SHIFT:
        return "_"
    uni = event.unicode or ""
    return uni if uni.isprintable() else ""


def get_participant_id(screen: pygame.Surface) -> pygame.Surface:
    """
    Show ADMIN_1 page and collect participant ID via keyboard input.
    """
    font = pygame.font.Font(None, cfg.FONT_SMALL)
    input_text = ""
    # Admin PID page updated: use Admin.png instead of Admin_1.png
    admin_bg = _play_admin_image(screen, getattr(paths, "Admin"))

    while True:
        screen.blit(admin_bg, (0, 0))
        _render_centered_text(screen, font, input_text, screen.get_rect().centery + 20, cfg.COCO_RGB)
        pygame.display.flip()

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                raise SystemExit

            if event.type != pygame.KEYDOWN:
                continue

            if event.key == pygame.K_ESCAPE:
                pygame.event.clear()
                screen = toggle_full_screen(screen)
                pygame.event.clear()
                admin_bg = _play_admin_image(screen, getattr(paths, "Admin"))
                continue

            if event.key == pygame.K_BACKSPACE:
                input_text = input_text[:-1]
                continue

            if event.key == pygame.K_RETURN:
                if input_text.strip():
                    cfg.PID = input_text.strip()
                    cfg.MAPPING = _compute_mapping_from_pid(cfg.PID)
                    # After PID saved and mapping computed, flip to Admin_Next
                    try:
                        next_img = getattr(paths, "Admin_Next")
                    except Exception:
                        next_img = paths.ADMIN_DIR / "Admin_Next.png"
                    _play_admin_image(screen, next_img)
                    return screen
                continue

            ch = _key_to_char(event)
            if ch:
                input_text += ch

        pygame.time.delay(10)


def _compute_mapping() -> None:
    """
    Backward-compatible wrapper for existing callers.
    """
    cfg.MAPPING = _compute_mapping_from_pid(cfg.PID or "")


def _resolve_admin_img(name: str) -> Path:
    """Resolve an Admin image by variable name, falling back to direct file path.
    Keeps exact case (e.g., Admin_Next)."""
    img = getattr(paths, name, None)
    if img is None:
        img = paths.ADMIN_DIR / f"{name}.png"
    return img


def run_admin_flow(screen: pygame.Surface) -> pygame.Surface:
    """
    Admin phase flow:
    1) Group selection (1-6) starting from Admin_Next; ENTER to confirm -> Admin_X_Next
    2) Session selection (1-6) from Admin_X_Next; ENTER to confirm -> Admin_X_Y_Next
    3) Dominant hand (L/R) from Admin_X_Y_Next; ENTER to confirm -> Admin_X_Y_L|R_Next
    4) Hand used (L/R); ENTER to confirm -> Admin_Please_L|R; SPACE to proceed
    """

    # ---------- Phase 1: GROUP ----------
    current_name = "Admin_Next"
    admin_bg = _play_admin_image(screen, _resolve_admin_img(current_name))

    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                raise SystemExit

            if event.type != pygame.KEYDOWN:
                continue

            if event.key == pygame.K_ESCAPE:
                pygame.event.clear()
                screen = toggle_full_screen(screen)
                pygame.event.clear()
                admin_bg = _play_admin_image(screen, _resolve_admin_img(current_name))
                continue

            if event.key in (pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4, pygame.K_5, pygame.K_6):
                cfg.GROUP = int(pygame.key.name(event.key))
                current_name = f"Admin_{cfg.GROUP}"
                admin_bg = _play_admin_image(screen, _resolve_admin_img(current_name))
                continue

            if event.key == pygame.K_RETURN:
                if cfg.GROUP is None:
                    logger.warning("[admin] GROUP not selected; press 1-6 before ENTER")
                    continue
                current_name = f"Admin_{cfg.GROUP}_Next"
                admin_bg = _play_admin_image(screen, _resolve_admin_img(current_name))
                break
        else:
            pygame.time.delay(10)
            continue
        break

    # ---------- Phase 2: SESSION ----------
    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                raise SystemExit

            if event.type != pygame.KEYDOWN:
                continue

            if event.key == pygame.K_ESCAPE:
                pygame.event.clear()
                screen = toggle_full_screen(screen)
                pygame.event.clear()
                admin_bg = _play_admin_image(screen, _resolve_admin_img(current_name))
                continue

            if event.key in (pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4, pygame.K_5, pygame.K_6):
                cfg.SESSION = int(pygame.key.name(event.key))
                current_name = f"Admin_{cfg.GROUP}_{cfg.SESSION}"
                admin_bg = _play_admin_image(screen, _resolve_admin_img(current_name))
                continue

            if event.key == pygame.K_RETURN:
                if cfg.SESSION is None:
                    logger.warning("[admin] SESSION not selected; press 1-6 before ENTER")
                    continue
                current_name = f"Admin_{cfg.GROUP}_{cfg.SESSION}_Next"
                admin_bg = _play_admin_image(screen, _resolve_admin_img(current_name))
                break
        else:
            pygame.time.delay(10)
            continue
        break

    # ---------- Phase 3: Dominant Hand (DH) ----------
    dh_code: str | None = None  # "L" / "R"
    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                raise SystemExit

            if event.type != pygame.KEYDOWN:
                continue

            if event.key == pygame.K_ESCAPE:
                pygame.event.clear()
                screen = toggle_full_screen(screen)
                pygame.event.clear()
                admin_bg = _play_admin_image(screen, _resolve_admin_img(current_name))
                continue

            if event.key == pygame.K_l:
                cfg.DH = "left"
                dh_code = "L"
                current_name = f"Admin_{cfg.GROUP}_{cfg.SESSION}_L"
                admin_bg = _play_admin_image(screen, _resolve_admin_img(current_name))
                continue

            if event.key == pygame.K_r:
                cfg.DH = "right"
                dh_code = "R"
                current_name = f"Admin_{cfg.GROUP}_{cfg.SESSION}_R"
                admin_bg = _play_admin_image(screen, _resolve_admin_img(current_name))
                continue

            if event.key == pygame.K_RETURN:
                if dh_code is None:
                    logger.warning("[admin] Dominant hand not selected; press L/R before ENTER")
                    continue
                current_name = f"Admin_{cfg.GROUP}_{cfg.SESSION}_{dh_code}_Next"
                admin_bg = _play_admin_image(screen, _resolve_admin_img(current_name))
                break
        else:
            pygame.time.delay(10)
            continue
        break

    # ---------- Phase 4: Hand Used (HU) ----------
    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                raise SystemExit

            if event.type != pygame.KEYDOWN:
                continue

            if event.key == pygame.K_ESCAPE:
                pygame.event.clear()
                screen = toggle_full_screen(screen)
                pygame.event.clear()
                admin_bg = _play_admin_image(screen, _resolve_admin_img(current_name))
                continue

            if event.key == pygame.K_l:
                cfg.UH = "left"
                current_name = f"Admin_{cfg.GROUP}_{cfg.SESSION}_{dh_code}_L"
                admin_bg = _play_admin_image(screen, _resolve_admin_img(current_name))
                continue

            if event.key == pygame.K_r:
                cfg.UH = "right"
                current_name = f"Admin_{cfg.GROUP}_{cfg.SESSION}_{dh_code}_R"
                admin_bg = _play_admin_image(screen, _resolve_admin_img(current_name))
                continue

            if event.key == pygame.K_RETURN:
                if cfg.UH is None:
                    logger.warning("[admin] Hand used not selected; press L/R before ENTER")
                    continue
                please_img = _resolve_admin_img("Admin_Please_L" if cfg.UH == "left" else "Admin_Please_R")
                _play_admin_image(screen, please_img)
                # Space to proceed into instructions
                screen = _wait_for_key_raw_pygame(screen, please_img, pygame.K_SPACE)
                return screen

        pygame.time.delay(10)


def place_image(
    screen: pygame.Surface,
    img_path: Path,
    center: Optional[Tuple[float, float]] = None,
    resize: Optional[Tuple[int, int]] = None,
    overlay: bool = False,
) -> Optional[pygame.Rect]:
    """
    Load an image from disk, resize it, and blit it onto the screen at a given center position.

    The function:
    - Loads an image with alpha channel support.
    - Resizes the image to the target size.
    - Clears the screen with cfg.BLACK_RGB to avoid black borders.
    - Places the image centered at the target location.

    Parameter rules:
    - center:
        - If None, defaults to the screen center.
        - Must be a 2-tuple (x, y) within screen bounds.
    - resize:
        - If None, the image keeps its aspect ratio and is scaled to fit within
          cfg.PAGE_MAX_FRAC of the screen width and height.
        - Must be a 2-tuple (width, height) with positive values.

    Visual settings (overlay:
    - If True, blits onto the existing screen content (overlay mode).
    - If False, fills the screen with cfg.BLACK_RGB before blitting (default behavior).

    :param screen: Active pygame display surface
    :type screen: pygame.Surface

    :param img_path: Path to the image file
    :type img_path: Path

    :param center: Center position (x, y) for placing the image
    :type center: Optional[Tuple[float, float]]

    :param resize: Target resize size (width, height)
    :type resize: Optional[Tuple[int, int]]

    :param overlay: Activate overlay mode (default = False)
    :type overlay: bool

    :return: Screen area covered by the image, or None if it could not be drawn
    :rtype: pygame.Rect | None
    """

    # Get screen geometry
    screen_w, screen_h = screen.get_size()

    # Default parameters
    if center is None:
        center = (screen_w / 2, screen_h / 2)
    fit_page = resize is None      # no explicit size: fit the image, keeping its aspect ratio
    if resize is None:
        resize = (screen_w, screen_h)

    # Validate parameter shape
    if len(center) != 2 or len(resize) != 2:
        logger.error("[place_image] Invalid input: 'center' and 'resize' must be 2-element tuples.")
        return

    target_cx, target_cy = center
    target_w, target_h = resize

    # Validate center range
    if not (0 <= target_cx <= screen_w and 0 <= target_cy <= screen_h):
        logger.error(
            f"[place_image] Invalid input: 'center' out of bounds: center={center}, screen=({screen_w}, {screen_h})"
        )
        return

    # Validate resize values
    try:
        target_w = int(target_w)
        target_h = int(target_h)
    except (TypeError, ValueError):
        logger.error(f"[place_image] Invalid input: 'resize' must be numeric: resize={resize}")
        return

    if target_w <= 0 or target_h <= 0:
        logger.error(f"[place_image] Invalid input: 'resize' must be positive: resize=({target_w}, {target_h})")
        return

    # Check image file existence
    if not img_path.exists():
        logger.error(f"[place_image] Image file not found -> {img_path}")
        return

    # Load image with alpha support
    try:
        img = pygame.image.load(str(img_path)).convert_alpha()
    except Exception as e:
        logger.error(f"[place_image] Failed to load image -> {img_path} | {e}")
        return

    if fit_page:
        img_w, img_h = img.get_size()
        scale = cfg.PAGE_MAX_FRAC * min(screen_w / img_w, screen_h / img_h)
        target_w, target_h = int(img_w * scale), int(img_h * scale)

    # Resize image
    img = pygame.transform.smoothscale(img, (target_w, target_h))

    # Activate overlay mode
    if not overlay:
        screen.fill(cfg.BLACK_RGB)

    # Blit image at target center
    img_rect = img.get_rect(center=(target_cx, target_cy))
    screen.blit(img, img_rect)
    return img_rect


_font_cache: dict[int, pygame.font.Font] = {}


def _open_sans(size: int) -> pygame.font.Font:
    """Return a cached Open Sans font at the given point size."""
    font = _font_cache.get(size)
    if font is None:
        font = pygame.font.Font(str(paths.OPEN_SANS_FONT), size)
        _font_cache[size] = font
    return font


def place_stimulus(
    screen: pygame.Surface,
    item: str,
    stage: str,
) -> None:
    """Draw item as text on a blank screen with its trial overlay."""
    screen.fill(cfg.BLACK_RGB)
    center_y = screen.get_height() // 2

    _render_centered_text(screen, _open_sans(72), item, center_y, cfg.COCO_RGB)

    go_offset = 110
    if len(item) == 1:      # phonemic cue (a single letter): add the rule underneath
        rule = f"Words that start with {item}"
        _render_centered_text(screen, _open_sans(32), rule, center_y + 75, cfg.COCO_RGB)
        go_offset = 170     # keep GO! clear of the rule line

    if stage == "go":
        _render_centered_text(screen, _open_sans(64), "GO!", center_y + go_offset, (0, 255, 0))
