# ./src/core/clamp.py
"""
Clamp task (task phase of the experiment).

Implements Clamp_Task_Procedure.pdf. On each trial the participant moves a (hidden) mouse
cursor from the central start circle through a blue target. In clamp trials the visible cursor
is not controlled by the hand: its angle is fixed relative to the target (target angle +
rotation) while its distance follows the hand. The main measure is the hand angle: the direction of the hand at the first frame
whose distance from the start exceeds D. The circular mean over the move-phase frames within [R_MIN, R_MAX] x D (see config)
is saved as the extra column hand_angle_mean.

Trial structure: the trials are generated at start-up (no trial files). A cycle is the three
target angles once each in random order. Blocks: no_feedback_baseline (no cursor; skipped while its cycle count is 0), feedback_baseline (cursor follows the hand),
clamp_demo (4 fixed demonstration reaches), clamp (clamped cursor, rotation = +/-ROTATION by
mapping) and after_effect (no cursor). Angles are counter-clockwise from +x; + = CCW, - = CW.

Flow (run_clamp_task; instruction pages are the numbers of the images in resources/instructions,
shown by the experiment flow through the `show_pages` callback; only the pages listed in
cfg.INSTRUCTION_PAGES exist):
    [1-6, shown before the task] -> feedback baseline -> 7, 9, 10 -> practice (the four clamp_demo
    reaches) -> understanding check (wrong: 8, 9, 10 and the practice again, repeated until
    answered correctly) -> 12, 13 -> clamp -> break (countdown screen with the aftereffect instructions) -> aftereffect -> [15, shown after the task].

All timing uses time.perf_counter(); the display loop is frame-based (vsync).
"""


from __future__ import annotations

import datetime
import math
import random
import statistics
import time
from dataclasses import dataclass
from typing import Callable, Sequence

import pygame

import utils.config as cfg
from utils.event_handler import ControlState, EventHandler
from utils.logger import get_logger
from utils.paths import KNOCK_SOUND, UNDERSTANDING_CHECK_IMAGE, COUNTDOWN_IMAGE
from utils.saves import update_save_clamp, save_trajectory
from ui.pygame_render import toggle_full_screen, place_image, refresh_display


logger = get_logger("./src/core/clamp")


# ---------- Instruction pages (slide numbers of the source deck; images in resources/instructions) ----------

PAGES_AFTER_BASELINE = (7, 9, 10)       # after the feedback baseline, before the practice (first time only)
PAGES_PRACTICE_REPLAY = (8, 9, 10)      # after a wrong understanding answer, before every repeated practice
PAGES_AFTER_PRACTICE = (12, 13)         # after the understanding check is passed, before the clamp


# ---------- Messages (Clamp_Task_Procedure.pdf, Table 4 and Section 6) ----------

AFTER_NO_FB_BASELINE_MESSAGE = [
    "The white dot will now be visible during your reach and will follow your hand.",
    "Continue moving quickly to the blue target.",
    "Press SPACE BAR when you are ready to proceed.",
]

UNDERSTANDING_CORRECT_KEY = "a"

MOVE_FASTER_TEXT = "Please move faster and further"
SEARCH_HINT_TEXT = "Move the white dot back to the center circle to start the next reach."


# ---------- Trials ----------

@dataclass(frozen=True)
class Trial:
    """One trial of the task."""
    num: int                    # trial number over the whole task (1..CLAMP_N_TRIALS)
    block: str                  # no_feedback_baseline / feedback_baseline / clamp_demo / clamp / after_effect
    cn: int | None              # cycle number within the block (None for clamp_demo)
    tn: int                     # trial number within the block
    phase: str | None           # early / late / None
    tgt_angle: float            # target angle (deg, counter-clockwise from +x)
    rotation: float             # clamp rotation (deg, + = CCW)
    cursor_fb: str              # veridical_fb / clamped_fb / no_fb
    clamp_direction: str | None # CCW / CW for clamp_demo and clamp, None otherwise
    feedback_ms: int            # endpoint feedback duration (ms)
    break_message: list[str] | None     # message shown after this trial
    pause_s: int = 0                    # countdown pause (s) shown after this trial, before the message
    after_pages: tuple[int, ...] = ()   # instruction pages (slide numbers) shown after this trial, after the pause / message


def build_trials(mapping: int | None) -> list[Trial]:
    """
    Generate the trial series for a participant.

    Mapping 1 gives a counter-clockwise clamp (+ROTATION), mapping 2 a clockwise one
    (-ROTATION); clamp_demo keeps its own fixed rotations. Within a cycle the three target
    angles come in random order.

    :param mapping: Task mapping (1 / 2)
    :type mapping: int | None

    :return: The trials in presentation order
    :rtype: list[Trial]
    """
    ccw = mapping != 2
    clamp_rotation = cfg.ROTATION if ccw else -cfg.ROTATION
    direction = "CCW" if ccw else "CW"
    n_targets = len(cfg.CLAMP_TARGET_ANGLES)

    trials: list[Trial] = []

    def add_cycles(block: str, cursor_fb: str, rotation: float, clamp_dir: str | None,
                   end_message: list[str] | None, pause_s: int = 0,
                   after_pages: tuple[int, ...] = ()) -> None:
        n_cycles = cfg.CLAMP_CYCLES[block]
        if n_cycles == 0:
            return      # block disabled
        n_block = n_cycles * n_targets
        window = cfg.CLAMP_PHASE_TRIALS[block]
        assert window % n_targets == 0, (
            f"CLAMP_PHASE_TRIALS['{block}'] = {window} is not a whole number of cycles: "
            f"it must be a multiple of {n_targets} (the number of targets)"
        )
        assert 2 * window <= n_block, f"early/late windows overlap in {block}"
        tn = 0
        for cn in range(1, n_cycles + 1):
            order = list(cfg.CLAMP_TARGET_ANGLES)
            random.shuffle(order)
            for tgt in order:
                tn += 1
                phase = "early" if tn <= window else ("late" if tn > n_block - window else None)
                trials.append(Trial(
                    num=len(trials) + 1, block=block, cn=cn, tn=tn, phase=phase,
                    tgt_angle=float(tgt), rotation=float(rotation), cursor_fb=cursor_fb,
                    clamp_direction=clamp_dir, feedback_ms=cfg.CLAMP_FEEDBACK_MS,
                    break_message=end_message if tn == n_block else None,
                    pause_s=pause_s if tn == n_block else 0,
                    after_pages=after_pages if tn == n_block else (),
                ))

    add_cycles("no_feedback_baseline", "no_fb", 0.0, None, AFTER_NO_FB_BASELINE_MESSAGE)
    add_cycles("feedback_baseline", "veridical_fb", 0.0, None, None, after_pages=PAGES_AFTER_BASELINE)

    for tn, (tgt, rot) in enumerate(cfg.CLAMP_DEMO_REACHES, start=1):
        trials.append(Trial(
            num=len(trials) + 1, block="clamp_demo", cn=None, tn=tn, phase=None,
            tgt_angle=float(tgt), rotation=float(rot), cursor_fb="clamped_fb",
            clamp_direction=direction, feedback_ms=cfg.CLAMP_FEEDBACK_MS,
            break_message=None,     # the understanding check follows the last reach (see ClampTask.run)
        ))

    add_cycles("clamp", "clamped_fb", clamp_rotation, direction, None, cfg.CLAMP_PAUSE_S)
    add_cycles("after_effect", "no_fb", 0.0, None, None)

    assert len(trials) == cfg.CLAMP_N_TRIALS
    return trials


def wrap_180(angle_deg: float) -> float:
    """Wrap an angle to [-180, 180)."""
    return (angle_deg + 180.0) % 360.0 - 180.0


# ---------- Geometry ----------

@dataclass(frozen=True)
class Geometry:
    """Screen layout in pixels; everything scales with the screen height H (Table 1)."""
    w: int
    h: int
    cx: float           # start position (screen center)
    cy: float
    d: float            # target distance D
    radius: float       # start circle / target / cursor radius
    onset_r: float      # movement-onset threshold: the hand beyond this distance starts RT / MT (t_leave)
    vis_radius: float   # the cursor becomes visible during search the first time the hand is within this distance
    search_tol: float   # hand distance at which the hold phase can begin
    font_px: int        # font size = line height


def build_geometry(w: int, h: int) -> Geometry:
    """
    Compute the layout for a screen of w x h pixels.

    :param w: Screen width (px)
    :param h: Screen height H (px)

    :return: Geometry
    :rtype: Geometry
    """
    d = cfg.CLAMP_TARGET_DIST_FRAC * h
    radius = d * cfg.CLAMP_RADIUS_RATIO     # start, target and cursor share this radius
    return Geometry(
        w=w,
        h=h,
        cx=w / 2,
        cy=h / 2,
        d=d,
        radius=radius,
        onset_r=cfg.CLAMP_MOVE_ONSET_FRAC * d,
        vis_radius=cfg.CLAMP_VIS_RADIUS_FRAC * d,
        search_tol=4 * radius + 4 * radius,     # 4 x start radius + 4 x cursor radius
        font_px=round(h / 30),
    )


def polar_to_xy(geo: Geometry, dist: float, angle_deg: float) -> tuple[float, float]:
    """
    Screen position at distance `dist` and angle `angle_deg` from the start position.

    Angles are counter-clockwise from +x; screen y increases downward.
    """
    a = math.radians(angle_deg)
    return geo.cx + dist * math.cos(a), geo.cy - dist * math.sin(a)


def _now_ms() -> float:
    """Monotonic time in milliseconds."""
    return time.perf_counter() * 1000.0


# ---------- Trial state ----------

@dataclass
class _TrialState:
    """Mutable state of the trial in progress."""
    phase: str                      # search / hold / target / reach / feedback
    hx: float                       # virtual hand position (px)
    hy: float
    t_trial_search: float           # start of the trial (for search_time_total and the trajectory time_ms)
    t_search_visit: float           # start of the last entry to the search phase (for search_time and the hint)
    hold_start: float | None = None
    target_onset: float | None = None   # set after the first frame with the target is shown
    t_leave: float | None = None        # movement onset: first frame after target onset with the hand beyond onset_r
    fb_start: float | None = None       # set after the first feedback frame is shown
    mt: float = 0.0
    hand_angle: float = 0.0         # final hand angle: angle at the crossing of D (= cross_angle)
    hand_angle_mean: float = 0.0    # circular mean over the distance window (computed after the trial)
    cross_angle: float = 0.0        # instantaneous hand angle at the crossing of D (also used for the veridical endpoint cursor)
    hand_x_end: float = 0.0         # hand position at the crossing, relative to the start (px, y positive = up)
    hand_y_end: float = 0.0
    error: float = 0.0
    too_slow: bool = False
    too_far: bool = False
    slow_msg: bool = False          # movement time above TOO_SLOW_MSG_TIME: show the message
    first_frame: bool = True        # fresh trial: discard the mouse movement accumulated before it
    cursor_show: bool = False       # set the first time the hand is within vis_radius; stays True for the rest of the trial
    relocated: bool = False         # the hand was already placed next to the start (or the relocation window has passed)
    hint_shown: bool = False        # the help text appeared in this trial


class ClampTask:
    """
    Runs the clamp task on an initialized pygame display.

    :param screen: Current display surface
    :param event_handler: Centralized event handler
    :param show_pages: Callback that shows instruction pages (slide numbers) in order and returns
        the (possibly updated) display surface
    """

    def __init__(
        self,
        screen: pygame.Surface,
        event_handler: EventHandler,
        show_pages: Callable[[pygame.Surface, Sequence[int]], pygame.Surface] | None = None,
    ) -> None:
        self.screen = screen
        self.eh = event_handler
        self.show_pages = show_pages
        self.clock = pygame.time.Clock()
        self.knock = self._make_knock()

        self.trials = build_trials(cfg.MAPPING)
        logger.info(f"Trials generated: {len(self.trials)} (PID = {cfg.PID}, mapping = {cfg.MAPPING})")

        self.und_attempts = 0
        self.und_correct = 0

        self._hand: tuple[float, float] | None = None   # virtual hand where the last trial ended; None = relocate next to the start

        self.capturing = False
        self.geo_version = 0    # incremented whenever the display (and geometry) is rebuilt
        self._rebuild()
        logger.info(f"Display at task start: {self.screen.get_size()} | driver = {pygame.display.get_driver()} | "
                    f"active = {pygame.display.get_active()} | mixer = {pygame.mixer.get_init()}")

    # ----- sound -----

    def _make_knock(self) -> pygame.mixer.Sound | None:
        """Load the 'knock' sound (resources/sounds/knock_short_quiet.wav); None if audio is unavailable."""
        try:
            if not pygame.mixer.get_init():     # normally opened at start-up (experiment_flow.run)
                pygame.mixer.init(frequency=cfg.KNOCK_SAMPLE_RATE, size=-16, channels=2, buffer=512)
            return pygame.mixer.Sound(str(KNOCK_SOUND))
        except Exception as e:      # no audio device, missing file etc.: run silently
            logger.warning(f"Knock sound unavailable: {e}")
            return None

    def _mean_hand_angle(self, frames: list, fallback: float) -> float:
        """
        Hand angle of a trial: circular mean of the per-frame hand direction over the move-phase
        frames (reach + feedback; search / hold / target are excluded) whose distance from the
        start lies within [HAND_ANGLE_R_MIN_FRAC, HAND_ANGLE_R_MAX_FRAC] x D.

        :param frames: Per-frame tuples (frame, time_ms, state, hand_x, hand_y, hand_angle, cursor)
        :param fallback: Angle used if no frame qualifies (angle at the crossing of D)

        :return: Hand angle (deg, 0-360, counter-clockwise from +x)
        :rtype: float
        """
        d = self.geo.d
        lo, hi = cfg.HAND_ANGLE_R_MIN_FRAC * d, cfg.HAND_ANGLE_R_MAX_FRAC * d
        sx = sy = 0.0
        n = 0
        for _, _, state, hx, hy, ang, _ in frames:
            if state not in ("reach", "feedback") or ang is None:
                continue
            if lo <= math.hypot(hx, hy) <= hi:
                a = math.radians(ang)
                sx += math.cos(a)
                sy += math.sin(a)
                n += 1
        if n == 0 or math.hypot(sx, sy) < 1e-9:
            logger.warning("No frame in the hand-angle distance window; using the angle at the crossing")
            return fallback
        return math.degrees(math.atan2(sy, sx)) % 360

    # ----- display helpers -----

    def _rebuild(self) -> None:
        """Recompute geometry and font for the current display surface."""
        w, h = self.screen.get_size()
        self.geo = build_geometry(w, h)
        self.font = pygame.font.Font(None, self.geo.font_px)
        self.geo_version += 1

    def _capture_mouse(self, on: bool) -> None:
        """Hide the system pointer and confine the mouse so relative movement is unbounded."""
        self.capturing = on
        try:
            pygame.mouse.set_visible(not on)
            pygame.event.set_grab(on)
        except pygame.error:
            pass    # display already closed (quit path)

    def _refresh_display(self) -> None:
        """
        Recreate the window before trials start (task start, after instruction pages and after the pause): on macOS the
        window intermittently shows black instead of what is drawn, and recreating it fixes this.
        Call with the mouse already captured; the capture is re-applied to the new window.
        """
        self.screen = refresh_display()
        if self.capturing:
            self._capture_mouse(True)
        self._rebuild()
        self._flush()

    def _toggle_fs(self) -> None:
        """Toggle fullscreen and rebuild everything that depends on the display."""
        pygame.event.clear()
        self.screen = toggle_full_screen(self.screen)
        pygame.event.clear()
        if self.capturing:
            self._capture_mouse(True)
        self._rebuild()

    def _poll(self, allow_toggle: bool = True) -> ControlState:
        """Poll input once; handle quit and, if allow_toggle, the fullscreen toggle (ESC). Quit is always handled."""
        state = self.eh.poll()
        if state.quit:
            raise SystemExit
        if state.toggle_full_screen and allow_toggle:
            self._toggle_fs()
        return state

    def _flush(self) -> None:
        pygame.event.clear()
        pygame.time.delay(1)
        pygame.event.clear()

    def _wrap(self, text: str, max_w: float) -> list[str]:
        """Greedy word wrap of one line of text to max_w pixels."""
        lines: list[str] = []
        cur = ""
        for word in text.split(" "):
            cand = word if not cur else f"{cur} {word}"
            if cur and self.font.size(cand)[0] > max_w:
                lines.append(cur)
                cur = word
            else:
                cur = cand
        lines.append(cur)
        return lines

    def _draw_lines(self, lines: list[str], color=cfg.PURE_WHITE_RGB) -> None:
        """
        Clear the screen and draw centered text lines. The first line is centered at
        H/2 minus one line height, each further line one line height lower.
        """
        geo = self.geo
        self.screen.fill(cfg.BLACK_RGB)
        wrapped: list[str] = []
        for line in lines:
            wrapped.extend(self._wrap(line, 0.9 * geo.w))
        y0 = geo.h / 2 - geo.font_px
        for i, line in enumerate(wrapped):
            surf = self.font.render(line, True, color)
            rect = surf.get_rect(center=(geo.cx, y0 + i * geo.font_px))
            self.screen.blit(surf, rect)

    def _draw_centered(self, text: str, y: float, color) -> None:
        surf = self.font.render(text, True, color)
        self.screen.blit(surf, surf.get_rect(center=(self.geo.cx, y)))

    def _render_trial_frame(
        self,
        trial: Trial,
        *,
        fill_start: bool,
        show_target: bool,
        cursor: tuple[float, float] | None,
        hint: bool = False,
        message: str | None = None,
    ) -> None:
        """Draw one frame of a trial (does not flip)."""
        geo = self.geo
        scr = self.screen
        scr.fill(cfg.BLACK_RGB)

        # Start circle: white outline, filled while the hand is held inside it
        if fill_start:
            pygame.draw.circle(scr, cfg.PURE_WHITE_RGB, (geo.cx, geo.cy), geo.radius)
        else:
            pygame.draw.circle(scr, cfg.PURE_WHITE_RGB, (geo.cx, geo.cy), geo.radius, cfg.CLAMP_START_STROKE)

        if show_target:
            tx, ty = polar_to_xy(geo, geo.d, trial.tgt_angle)
            pygame.draw.circle(scr, cfg.BLUE_RGB, (tx, ty), geo.radius)

        if cursor is not None:
            pygame.draw.circle(scr, cfg.PURE_WHITE_RGB, cursor, geo.radius)

        if hint:
            self._draw_centered(SEARCH_HINT_TEXT, 2 * geo.h / 3, cfg.PURE_WHITE_RGB)
        if message:
            self._draw_centered(message, 2 * geo.h / 3, cfg.RED_RGB)   # below the start circle

    # ----- screens that wait for the participant -----

    def show_message(self, lines: list[str]) -> None:
        """Show a message and wait for SPACE."""
        self._hand = None
        self._flush()
        t0 = _now_ms()
        while True:
            state = self._poll()
            self._draw_lines(lines)
            pygame.display.flip()
            if state.next_page and _now_ms() - t0 >= cfg.MIN_READING_TIME:
                return
            self.clock.tick(cfg.CLAMP_MAX_FPS)

    def show_instruction_pages(self, pages: Sequence[int]) -> None:
        """Show instruction pages (SPACE to advance) with the mouse released, then recapture it."""
        if self.show_pages is None or not pages:
            return
        self._capture_mouse(False)
        self._hand = None
        self.screen = self.show_pages(self.screen, pages)
        self._capture_mouse(True)
        self._refresh_display()

    def show_pause(self, seconds: int) -> None:
        """Mandatory pause with a countdown; continues automatically when it reaches zero."""
        logger.info(f"PAUSE | {seconds} s")
        self._hand = None
        self._flush()
        t0 = _now_ms()
        drawn: tuple[int, int] | None = None    # (shown seconds, geometry version) of the last drawn frame
        while True:
            self._poll(allow_toggle=False)
            remaining = seconds - (_now_ms() - t0) / 1000.0
            if remaining <= 0:
                return
            shown = (math.ceil(remaining), self.geo_version)
            if shown != drawn:      # redraw only when the number changes or the display was rebuilt
                page = place_image(self.screen, COUNTDOWN_IMAGE)       # break page (resources/instructions)
                if page is None:        # image unavailable: place the number relative to the screen
                    self.screen.fill(cfg.BLACK_RGB)
                    page = self.screen.get_rect()
                font = pygame.font.Font(None, round(cfg.COUNTDOWN_FONT_FRAC * page.h))
                surf = font.render(str(shown[0]), True, cfg.COCO_RGB)
                self.screen.blit(surf, surf.get_rect(center=(page.x + round(cfg.COUNTDOWN_CENTER_FRAC[0] * page.w),
                                                          page.y + round(cfg.COUNTDOWN_CENTER_FRAC[1] * page.h))))
                pygame.display.flip()
                drawn = shown
            self.clock.tick(cfg.CLAMP_MAX_FPS)

    def _understanding_question(self) -> bool:
        """Ask the understanding question once; return True if answered correctly."""
        self._hand = None
        self._flush()
        drawn_version = -1
        while True:
            state = self._poll()
            if drawn_version != self.geo_version:       # draw once; redraw after a fullscreen toggle
                place_image(self.screen, UNDERSTANDING_CHECK_IMAGE)    # image page (resources/instructions)
                pygame.display.flip()
                drawn_version = self.geo_version
            for key in state.keys:
                if key in ("a", "b"):
                    return key == UNDERSTANDING_CORRECT_KEY
            self.clock.tick(cfg.CLAMP_MAX_FPS)

    def _understanding_check(self) -> None:
        """
        Understanding check after the practice (the four clamp_demo reaches). On a wrong answer
        pages 8, 9, 10 and the four practice reaches are replayed, then the question is asked
        again, until it is answered correctly.
        """
        demo_trials = [t for t in self.trials if t.block == "clamp_demo"]
        replay = 0
        while True:
            self.und_attempts += 1
            if self._understanding_question():
                self.und_correct += 1
                logger.info(f"UNDERSTANDING_CHECK | attempt={self.und_attempts} | correct")
                return

            logger.info(f"UNDERSTANDING_CHECK | attempt={self.und_attempts} | wrong -> replay {replay + 1}")
            replay += 1

            # Replay pages (without 8), then the practice reaches
            self.show_instruction_pages(PAGES_PRACTICE_REPLAY)
            for trial in demo_trials:
                self._run_trial_and_post(trial, replay)

    # ----- trial -----

    def _near_start(self) -> tuple[float, float]:
        """Random point 1-2 start radii from the start position on each axis (Tsay's moveCursor)."""
        geo = self.geo
        r = geo.radius
        off_x = random.uniform(r, 2 * r) * random.choice((-1, 1))
        off_y = random.uniform(r, 2 * r) * random.choice((-1, 1))
        return geo.cx + off_x, geo.cy + off_y

    def _new_state(self, fresh: bool = False) -> _TrialState:
        """
        Initial state of a trial. Within a block the hand starts where the previous trial ended and is
        relocated next to the start CLAMP_RELOCATE_DELAY ms later; the first trial, the first trial after
        any intermediate screen and a restarted trial (fresh) start with the hand already next to the start.
        """
        carry = None if fresh else self._hand
        hx, hy = carry if carry is not None else self._near_start()
        now = _now_ms()
        return _TrialState(
            phase="search",
            hx=hx,
            hy=hy,
            t_trial_search=now,
            t_search_visit=now,
            first_frame=carry is None,
            relocated=carry is None,
        )

    def _run_trial(self, trial: Trial, replay_index: int) -> None:
        """
        Run one trial (Search -> Hold -> Target -> Reach -> Feedback) and save its data.
        The next trial starts immediately; pauses, messages and instruction pages are handled by _run_trial_and_post.
        """
        start_dt = datetime.datetime.now()
        s = self._new_state()
        geo_version = self.geo_version
        frames: list = []       # per-frame trajectory: (frame, time_ms, state, hand_x, hand_y, hand_angle, cursor)
        fb_total = trial.feedback_ms    # feedback period; becomes TOO_SLOW_FB_TIME for a too-slow reach

        while True:
            state = self._poll(allow_toggle=False)      # ESC ignored during the trial

            # Display rebuilt (fullscreen toggled): geometry changed, restart this trial
            if geo_version != self.geo_version:
                logger.warning(f"Display changed during trial {trial.num}; trial restarted")
                geo_version = self.geo_version
                s = self._new_state(fresh=True)
                frames.clear()

            geo = self.geo
            now = _now_ms()

            # Hand = accumulated relative mouse movement, clipped to the screen
            if s.first_frame:
                s.first_frame = False       # fresh trial: discard the movement accumulated before it
            else:
                s.hx = min(max(s.hx + state.mouse_dx, 0), geo.w - 1)
                s.hy = min(max(s.hy + state.mouse_dy, 0), geo.h - 1)

            # Tsay's setTimeout(moveCursor, CLAMP_RELOCATE_DELAY): relocate the hand next to the start, only if still searching
            if not s.relocated and now - s.t_trial_search >= cfg.CLAMP_RELOCATE_DELAY:
                s.relocated = True
                if s.phase == "search":
                    s.hx, s.hy = self._near_start()
            r = math.hypot(s.hx - geo.cx, s.hy - geo.cy)

            # Tsay's cursor_show: once the hand is within vis_radius the cursor stays visible for the rest of the trial
            if s.phase == "search" and r <= geo.vis_radius:
                s.cursor_show = True

            # ---- phase transitions ----
            if s.phase == "search" and s.cursor_show and r <= geo.search_tol:
                s.phase = "hold"
                s.hold_start = None

            if s.phase == "hold":
                if r > geo.search_tol:
                    s.phase = "search"
                    s.t_search_visit = now
                    s.hold_start = None
                elif r <= geo.radius:
                    if s.hold_start is None:
                        s.hold_start = now
                    elif now - s.hold_start >= cfg.HOLD_TIME:
                        s.phase = "target"      # target onset is timestamped after its first flip
                else:
                    s.hold_start = None         # left the start circle: restart the hold timer

            elif s.phase == "target":
                if s.target_onset is not None and r > geo.radius:
                    s.phase = "reach"           # phase changes on leaving the start circle; the RT / MT clock uses onset_r

            # Movement onset (t_leave) is set before the D-crossing check so it is never None for MT.
            # onset_r (CLAMP_MOVE_ONSET_FRAC x D) is above the start radius, so tremor inside it does not start RT / MT.
            if s.phase == "reach":
                if s.t_leave is None and r > geo.onset_r:
                    s.t_leave = now

            if s.phase == "reach" and r > geo.d:
                s.mt = now - s.t_leave
                s.cross_angle = math.degrees(math.atan2(geo.cy - s.hy, s.hx - geo.cx)) % 360
                s.hand_x_end = s.hx - geo.cx
                s.hand_y_end = geo.cy - s.hy
                s.too_slow = s.mt > cfg.TOO_SLOW_TIME              # flag (> 500 ms)
                s.slow_msg = s.mt > cfg.TOO_SLOW_MSG_TIME          # message only above 750 ms
                fb_total = cfg.TOO_SLOW_FB_TIME if s.slow_msg else trial.feedback_ms
                if not s.too_slow and self.knock is not None:
                    self.knock.play()       # fast enough: knock, on every trial regardless of accuracy
                s.phase = "feedback"

            # ---- what to draw ----
            fill_start = False
            show_target = False
            cursor: tuple[float, float] | None = None
            hint = False
            message: str | None = None
            clamp_angle = trial.tgt_angle + trial.rotation

            if s.phase == "search":
                hint = now - s.t_search_visit > cfg.SEARCH_HINT_DELAY
                if hint:
                    s.hint_shown = True
                if s.cursor_show:
                    cursor = (s.hx, s.hy)
            elif s.phase == "hold":
                if r <= geo.radius:
                    fill_start = True       # hand inside: cursor hidden, circle filled
                else:
                    cursor = (s.hx, s.hy)
            elif s.phase == "target":
                fill_start = True
                show_target = True
            elif s.phase == "reach":
                show_target = True
                if trial.cursor_fb == "clamped_fb":
                    cursor = polar_to_xy(geo, r, clamp_angle)   # angle clamped, distance follows the hand
                elif trial.cursor_fb == "veridical_fb":
                    cursor = (s.hx, s.hy)                       # cursor follows the hand
            elif s.phase == "feedback":
                show_target = not s.too_slow        # too slow (MT > TOO_SLOW_TIME): no target and no endpoint cursor
                if s.slow_msg:
                    message = MOVE_FASTER_TEXT      # message only above TOO_SLOW_MSG_TIME
                elapsed = 0.0 if s.fb_start is None else now - s.fb_start
                if elapsed < trial.feedback_ms and not s.too_slow:
                    if trial.cursor_fb == "clamped_fb":
                        cursor = polar_to_xy(geo, geo.d, clamp_angle)   # endpoint cursor on the ring
                    elif trial.cursor_fb == "veridical_fb":
                        cursor = polar_to_xy(geo, geo.d, s.cross_angle)  # endpoint cursor at the hand's angle

            hx_rel, hy_rel = s.hx - geo.cx, geo.cy - s.hy
            frames.append((
                len(frames) + 1, now - s.t_trial_search, s.phase, hx_rel, hy_rel,
                None if (hx_rel == 0 and hy_rel == 0) else math.degrees(math.atan2(hy_rel, hx_rel)) % 360,
                None if cursor is None else (cursor[0] - geo.cx, geo.cy - cursor[1]),
            ))

            self._render_trial_frame(
                trial,
                fill_start=fill_start,
                show_target=show_target,
                cursor=cursor,
                hint=hint,
                message=message,
            )
            pygame.display.flip()

            # ---- timestamps tied to the first frame of a phase being on screen ----
            after_flip = _now_ms()
            if s.phase == "target" and s.target_onset is None:
                s.target_onset = after_flip
            if s.phase == "feedback" and s.fb_start is None:
                s.fb_start = after_flip
            elif s.phase == "feedback" and after_flip - s.fb_start >= fb_total:
                break

            self.clock.tick(cfg.CLAMP_MAX_FPS)

        self._hand = (s.hx, s.hy)       # the next trial starts where the hand ended

        # ---- final hand angle (crossing of D), window mean, error and too_far ----
        s.hand_angle = s.cross_angle
        s.hand_angle_mean = self._mean_hand_angle(frames, s.cross_angle)
        s.error = wrap_180(s.hand_angle - trial.tgt_angle)      # + = CCW, - = CW, in [-180, 180)
        s.too_far = abs(s.error) >= cfg.TOO_FAR_ERROR           # recorded only, no feedback shown

        # ---- store the trial ----
        rt = s.t_leave - s.target_onset
        search_time = s.target_onset - s.t_search_visit             # last entry to search -> target onset (Tsay)
        search_time_total = s.target_onset - s.t_trial_search       # trial start -> target onset
        good_reach = int(not (s.too_slow or s.too_far))

        cfg._start_time = start_dt.isoformat(timespec="milliseconds")
        cfg._end_time = datetime.datetime.now().isoformat(timespec="milliseconds")
        update_save_clamp(
            block_name=trial.block,
            cycle_number=trial.cn,
            block_trial_number=trial.tn,
            phase=trial.phase,
            trial_number=trial.num,
            cursor_feedback=trial.cursor_fb,
            condition=f"tgt{trial.tgt_angle:g}_rot{trial.rotation:g}",
            reaction_time=rt,
            replay_index=replay_index if trial.block == "clamp_demo" else None,
            target_angle=trial.tgt_angle,
            clamp_offset=trial.rotation,
            clamp_direction=trial.clamp_direction,
            hand_angle=s.hand_angle,
            hand_angle_wrap=wrap_180(s.hand_angle),
            hand_angle_mean=s.hand_angle_mean,
            hand_x_end=s.hand_x_end,
            hand_y_end=s.hand_y_end,
            error=s.error,
            movement_time=s.mt,
            search_time=search_time,
            search_time_total=search_time_total,
            search_hint=int(s.hint_shown),
            good_reach=good_reach,
            too_slow=int(s.too_slow),
            too_far=int(s.too_far),
            window_width_px=geo.w,
            window_height_px=geo.h,
            target_dist_px=geo.d,
            fullscreen=int(cfg._is_fullscreen),
            frame_interval_ms=statistics.median(b[1] - a[1] for a, b in zip(frames, frames[1:])) if len(frames) > 1 else None,
        )
        save_trajectory(
            block_name=trial.block,
            trial_number=trial.num,
            replay_index=replay_index if trial.block == "clamp_demo" else None,
            frames=frames,
        )
        logger.info(
            "TRIAL_RESULT | trial=%d | replay=%d | block=%s | CN=%s | TN=%d | phase=%s | fb=%s | tgt=%g | rot=%g | "
            "hand_angle=%.1f | error=%.1f | rt=%.0f | mt=%.0f | search=%.0f | good=%d | slow=%d | far=%d",
            trial.num, replay_index, trial.block, trial.cn, trial.tn, trial.phase, trial.cursor_fb,
            trial.tgt_angle, trial.rotation, s.hand_angle, s.error, rt, s.mt, search_time, good_reach, int(s.too_slow), int(s.too_far),
        )

    def _run_trial_and_post(self, trial: Trial, replay_index: int) -> None:
        """Run a trial, then, if due, the pause, the break message and the instruction pages. The next trial starts immediately."""
        self._run_trial(trial, replay_index)

        if trial.pause_s:
            self.show_pause(trial.pause_s)
        if trial.break_message:
            self.show_message(trial.break_message)
        if trial.after_pages:
            self.show_instruction_pages(trial.after_pages)      # recreates the window itself
        elif trial.pause_s or trial.break_message:
            self._refresh_display()     # pause / message straight into trials: recreate the window (macOS black screen)

    # ----- whole task -----

    def run(self) -> pygame.Surface:
        """
        Run the complete task.

        :return: Active display surface after the task (may be updated by fullscreen toggle)
        :rtype: pygame.Surface
        """
        n_demo = len(cfg.CLAMP_DEMO_REACHES)
        self._capture_mouse(True)
        self._refresh_display()
        try:
            for trial in self.trials:
                self._run_trial_and_post(trial, 0)

                if trial.block == "clamp_demo" and trial.tn == n_demo:
                    self._understanding_check()
                    self.show_instruction_pages(PAGES_AFTER_PRACTICE)

            logger.info("Clamp task finished")
        finally:
            self._capture_mouse(False)
            # Understanding check outcome is only logged (no results column)
            logger.info(f"Understanding check: {self.und_correct}/{self.und_attempts} (correct/attempts)")
        return self.screen


def run_clamp_task(
    screen: pygame.Surface,
    event_handler: EventHandler,
    show_pages: Callable[[pygame.Surface, Sequence[int]], pygame.Surface] | None = None,
) -> pygame.Surface:
    """
    Run the clamp task (replaces the template's practice and test blocks).

    :param screen: Current display surface
    :type screen: pygame.Surface

    :param event_handler: Centralized event handler instance
    :type event_handler: EventHandler

    :param show_pages: Shows instruction pages (slide numbers) in order; receives the display
        surface and the page numbers, and returns the display surface
    :type show_pages: Callable | None

    :return: Active display surface after the task (may be updated by fullscreen toggle)
    :rtype: pygame.Surface
    """
    return ClampTask(screen, event_handler, show_pages).run()
