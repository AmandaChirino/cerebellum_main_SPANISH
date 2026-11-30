# ./src/utils/config.py
"""
Application configuration module.

This module defines and centralizes all meta-parameters
used to control application behavior.
"""

# ---------- Runtime Condition Assignment ----------
PID: str | None = None                  # participant ID
MAPPING: int | None = None              # task mapping (1 / 2)
MODE: str | None = "full"               # task mode (demo / full)
DH: str | None = None                   # participant's dominant hand (left / right)
UH: str | None = None                   # hand used during task (left / right)
GROUP: int | None = None                # group index (1..6)
SESSION: int | None = None              # session index (1..6)
RUN_SUFFIX: str = ""                    # "" on a PID's first run, then "_v02", "_v03", ...
GLOBAL_START_TIME: str | None = None           # task start time (ISO format)
GLOBAL_END_TIME: str | None = None             # task end time (ISO format)

_is_fullscreen: bool = True         # current fullscreen state
_input_source: str | None = None    # response input source (key = keyboard / joy = joystick)
_start_time: str | None = None      # block start time (ISO format)
_end_time: str | None = None        # block end time (ISO format)
key_response: str | None = None     # actual keyboard key pressed
joy_response: str | None = None     # actual joystick direction


# ---------- Pygame UI ----------

# color
RED_RGB = (255, 72, 72)     # FF4848
BLUE_RGB = (72, 197, 255)   # 48C5FF
COCO_RGB = "#C0C0C0"      # Text
BLACK_RGB = (0,0,0)         # 000000
GRAY_RGB = (128,128,128)    # 808080
YELLOW_RGB = (255,255,0)    # FFFF00
FONT = "resources\OpenSans.ttf"
# screen size
SCREEN_WIDTH = 1600
SCREEN_HEIGHT = 900
WINDOW_W = SCREEN_WIDTH     # windowed-mode width
WINDOW_H = SCREEN_HEIGHT    # windowed-mode height
SCREEN_W = WINDOW_W         # current display width (set when the window is created)
SCREEN_H = WINDOW_H         # current display height (set when the window is created)
PAGE_MAX_FRAC = 0.9         # images fit within this fraction of the screen width and height
TEXT_INPUT_ON = False       # keep pygame text input (IME) off so letter keys reach the task

# font size
FONT_SIZE = 48
FONT_SMALL = 48

TASK: str = "VF"

# ---------- MODE Settings ----------

def initialize_mode_settings():
    """Initialize settings that depend on MODE."""
    global MIN_READING_TIME, RECORDING_SECONDS,BREAK_DURATION, STIMULI_COUNT_PRAC, STIMULI_COUNT_EXPERIMENTAL

    # DEMO
    if MODE == "demo":  
        MIN_READING_TIME = 10
        BREAK_DURATION = 1000              # duration in milliseconds of the break between blocks
        STIMULI_COUNT_PRAC = 1
        STIMULI_COUNT_EXPERIMENTAL = 8
        RECORDING_SECONDS = 5              # duration in seconds of each recorded response
    else:
    # FULL
        MIN_READING_TIME = 1000
        BREAK_DURATION = 10000             # duration in milliseconds of the break between blocks
        STIMULI_COUNT_PRAC = 1
        STIMULI_COUNT_EXPERIMENTAL = 8
        RECORDING_SECONDS = 60             # duration in seconds of each recorded response

# ---------- Transcription (WhisperX) ----------

# True  = transcribe this run's .wav files when the task ends, but only if WhisperX is
#         installed on this computer (detected automatically; a computer without it just
#         keeps the .wav files, to be transcribed elsewhere).
# False = never transcribe.
TRANSCRIBE_AFTER_TASK = True
WHISPER_DEVICE: str | None = None   # "cuda" / "cpu"; None = use the GPU if available
WHISPER_MODEL_GPU = "large-v3"      # model used on a CUDA GPU
WHISPER_MODEL_CPU = "medium"        # smaller model on CPU so transcription stays practical
WHISPER_BATCH_SIZE = 8              # lower this if you run out of GPU memory

# ---------- Instructions ----------

INSTRUCTIONS_COUNT = 10

# ---------- Joystick Control ----------

dz_x = 0.5  # deadzone for x-axis
dz_y = 0.75  # deadzone for y-axis

js_mode = 2 # how many options can the joystick maps to