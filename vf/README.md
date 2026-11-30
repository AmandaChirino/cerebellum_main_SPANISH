# Verbal Fluency Task

### Intel Macs: no transcription, transcribe it later

WhisperX needs torch >= 2.5.1, and PyTorch has no macOS Intel (x86_64) build after 2.2.2,
so WhisperX cannot be installed on an Intel Mac. There the task notices it is missing and
skips transcription: the `.wav` files are saved as usual, the log says where, and nothing
else changes. Install the task on that computer with `requirements-intel.txt`.

To transcribe those recordings, copy each `results/{PID}/` folder into
`TRANSCRIBE_FROM_INTEL/recordings/`, bring that folder to a Mac that has WhisperX, and run
`python transcribe_here.py` inside it. It uses the same engine as the automatic
transcription, so every participant is transcribed with the same model and settings.
Step-by-step instructions: `TRANSCRIBE_FROM_INTEL/READ_ME_FIRST.md`.

Keep the participant folder names exactly as they are: each recording is matched to its
folder by name.

To transcribe several participants already in `results/`, run `python -m core.transcribe_all`
from `src/` (`--root PATH`, `--overwrite`); it loads the model once for the whole batch.


Install dependencies with `python -m pip install -r requirements.txt`, then run
`python src/main.py`.

### trials.py

- Creates "GO!" and "STOP" associated tones
- Has variables for:
  - Fixation cross duration
  - Duration of "GO!" text
  - Waiting time until "GO!" presents

### stimuli.py

- Parses `stimuli.csv` into semantic or phonemic, item, and practice or not

### transcription.py

- When the task finishes or is interrupted (and the window closes), every `.wav` saved by that run is
  transcribed with [WhisperX](https://github.com/m-bain/whisperx) into
  `results/{PID}/transcriptions/<wav name>.txt`. Recordings that already have a transcript are skipped.
- Each transcript lists every word with start/end times in seconds to the millisecond
  (relative to the start of the `.wav`), plus the full text and segments.
- The filename tells the transcriber what to expect, and it gets primed with example words:
  animals (cat, dog, gorilla, flamingo, ...). The hint lists live in `SEMANTIC_HINTS` / `PHONEMIC_HINTS`.
- Language comes from the PID (U = English, M = Spanish).
- Settings (model, CPU/GPU, on/off) are under "Transcription" in `utils/config.py`.
- Re-run manually from `src/`: `python -m core.transcription US_Demo_01 [--overwrite]`.
- No ffmpeg needed. The first run downloads the Whisper model (~1.5 GB for `medium`).

### Results layout

```
results/
  {PID}/
    {PID}_VF_results_YYYY_MM_DD.csv
    audio/            one .wav per trial
    transcriptions/   one .txt per .wav
  {PID}_v02/          same PID run again (then _v03, ...)
    {PID}_VF_results_YYYY_MM_DD_v02.csv
    audio/            .wav names end in _v02
    transcriptions/
```

Nothing is overwritten. The `participant_id` column keeps the original PID. To transcribe a
repeated run manually, pass the folder name: `python -m core.transcription {PID}_v02`.

