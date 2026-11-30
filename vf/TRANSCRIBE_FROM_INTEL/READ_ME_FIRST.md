# Transcribe recordings made on a computer without WhisperX

## What this folder is for

The verbal fluency task transcribes the recordings by itself when it finishes, but only
on a computer that has WhisperX. The Intel Mac cannot have it (WhisperX needs PyTorch
2.5.1 or newer, and PyTorch has no macOS Intel build after 2.2.2), so there the task
just saves the `.wav` files and says so in the log.

This folder brings those recordings to the Apple Silicon Mac and transcribes them there,
with the same model and the same settings the task uses. Every participant ends up
transcribed the same way, no matter which computer recorded them.

Nothing here has to be installed or set up. Two steps: copy, then run.

The recordings you paste into `recordings/` are never committed to git, so participant
audio stays on your own computers.

---

## Step 1 — On the Intel Mac: copy the recordings

Copy each participant folder from the task's `results/` folder into the `recordings/`
folder that is next to this file.

Copy the **whole folder**, not just the `.wav` files, so the results CSV travels with
its audio. When you are done, `recordings/` should look like this:

```
recordings/
  USPIL_05/
    USPIL_05_VF_results_2026_12_01.csv
    audio/
      USPIL_05_S1_practice_1_COUNTRY.wav
      USPIL_05_S1_semantic_1_ANIMALS.wav
      ...
  USPIL_06/
  USPIL_06_v02/
```

**Do not rename the folders.** Each recording is matched to its folder by name. A folder
renamed to `USPIL_06_v02` whose `.wav` files do not end in `_v02` is not recognized, and
nothing in it gets transcribed.

You can now carry this whole folder on a USB drive, or copy it over the network. It does
not matter where it ends up on the other computer: Desktop, USB drive, anywhere.

---

## Step 2 — On the Apple Silicon Mac: run it

Open Terminal and type these three lines, one at a time:

```
conda activate raynor
cd "/Users/amandachirino/Desktop/cerebellum_main/vf/TRANSCRIBE_FROM_INTEL"
python transcribe_here.py
```

The second line is the path to **this folder**. If you moved the folder (to a USB drive,
for example), use its new path instead. A shortcut: type `cd ` with a space, then drag
the folder from Finder into the Terminal window and press Return.

### What you should see

First the two paths it is using, then the model loading (up to a minute the first time),
then one pair of lines per recording:

```
Task code:  /Users/amandachirino/Desktop/cerebellum_main/vf/src
Recordings: /Users/amandachirino/Desktop/cerebellum_main/vf/TRANSCRIBE_FROM_INTEL/recordings

... | Transcribing 18 recordings from 2 of 2 participant folders in ...
... | Loading WhisperX model 'medium' on cpu (int8)
... | Transcribing 1/9: USPIL_05_S1_practice_1_COUNTRY.wav
... | Transcript saved: .../recordings/USPIL_05/transcriptions/USPIL_05_S1_practice_1_COUNTRY.txt
...
... | Done: 18 transcripts written, 0 recordings failed, 0 folders skipped.
```

Each recording takes about 10 seconds. Nine recordings (one session) take about a minute
and a half. You can leave it running and come back.

### Where the transcripts go

One `.txt` per `.wav`, inside each participant folder:

```
recordings/USPIL_05/transcriptions/USPIL_05_S1_practice_1_COUNTRY.txt
```

Each one holds the full text and every word with its start and end time in seconds, in
the same format as the transcripts the task writes by itself.

---

## Step 3 — When it is done

Move the participant folders out of `recordings/` and into the task's `results/` folder,
so the whole study lives in one place:

```
/Users/amandachirino/Desktop/cerebellum_main/vf/results/
```

Leave `PASTE_PARTICIPANT_FOLDERS_HERE.txt` where it is, so the empty folder is ready for
the next batch.

---

## If something goes wrong

| What you see | What it means | What to do |
| --- | --- | --- |
| `WhisperX is not installed in this Python environment` | The wrong environment is active. | Run `conda activate raynor` and try again. |
| `The task's src/ folder could not be found` or `Several copies of the task were found` | It does not know where the task code is. | Open `vf_src_path.txt` and write the full path to the task's `src/` folder. |
| `0 of the 9 .wav files are recognized` | That folder was renamed, so its name no longer matches its `.wav` files. | Give the folder back its original name and run again. |
| `Nothing to do: ... already transcribed` | These recordings already have their transcripts. | Nothing. This is normal if you run it twice. |
| `No participant folder with an audio/ subfolder was found` | The folders were pasted in the wrong place, or only the `.wav` files were copied. | Each participant folder goes inside `recordings/`, with its `audio/` folder inside it. |

Transcribing again never changes a transcript that already exists. If you really want to
redo them, add `--overwrite`:

```
python transcribe_here.py --overwrite
```

Only do that on purpose: a transcript is the data, and Whisper can word a difficult
recording slightly differently on a second pass.
