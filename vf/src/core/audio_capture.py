"""Continuous microphone capture with stream-clock-aligned sample extraction."""

from __future__ import annotations

from collections import deque
import threading
import time

import numpy as np
import sounddevice as sd

import utils.config as cfg


SAMPLE_RATE = 44_100
CHANNELS = 1
_BUFFER_MARGIN_SECONDS = 2
_WINDOW_WAIT_SECONDS = 2


def _buffer_retention_seconds() -> float:
    """
    How much audio to keep buffered.

    cfg.RECORDING_SECONDS is set by cfg.initialize_mode_settings() once the participant ID
    (and therefore demo / full mode) is known, which is after the microphone stream starts.
    Until then no trial can be recorded, so only a short margin is kept.
    """
    return getattr(cfg, "RECORDING_SECONDS", 0) + _BUFFER_MARGIN_SECONDS


class ContinuousAudioCapture:
    """Keep one microphone stream open and extract exact trial-length windows."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._chunks: deque[tuple[float, np.ndarray]] = deque()
        self._callback_error: str | None = None
        self._stream_clock_offset: float | None = None
        self._input_latency = 0.0

        # Resolve the system's default input device. When no microphone is found,
        # sounddevice raises PortAudioError / ValueError (or reports a device with no
        # input channels); all are surfaced as RuntimeError so the task never starts.
        try:
            device_info = sd.query_devices(kind="input")
        except (sd.PortAudioError, ValueError) as error:
            raise RuntimeError(f"No microphone input device was found ({error}).") from error
        if not device_info or device_info["max_input_channels"] < CHANNELS:
            raise RuntimeError("No microphone input device was found.")

        device_index = int(device_info["index"])
        self.device_name = str(device_info["name"])
        self.stream = sd.InputStream(
            device=device_index,
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype="int16",
            callback=self._on_audio,
        )
        try:
            self.stream.start()
        except sd.PortAudioError:
            self.stream.close()
            raise

        self.started_at = self.stream.time
        self._input_latency = float(self.stream.latency)
        self._stream_clock_offset = self.started_at - time.monotonic()

    @property
    def time(self) -> float:
        return self.stream.time

    def elapsed_seconds(self, stream_time: float) -> float:
        return stream_time - self.started_at

    def _on_audio(self, indata, frames, time_info, status) -> None:
        reported_start = float(time_info.inputBufferAdcTime)
        if self._stream_clock_offset is None:
            chunk_start = reported_start
        else:
            estimated_start = (
                time.monotonic()
                + self._stream_clock_offset
                - self._input_latency
            )
            if (
                not np.isfinite(reported_start)
                or abs(reported_start - estimated_start) > 1.0
            ):
                chunk_start = estimated_start
            else:
                chunk_start = reported_start

        chunk = indata.copy()
        chunk_end = chunk_start + frames / SAMPLE_RATE

        retention = _buffer_retention_seconds()
        with self._lock:
            if status:
                self._callback_error = str(status)
            self._chunks.append((chunk_start, chunk))
            while self._chunks:
                oldest_start, oldest_chunk = self._chunks[0]
                oldest_end = oldest_start + len(oldest_chunk) / SAMPLE_RATE
                if chunk_end - oldest_end <= retention:
                    break
                self._chunks.popleft()

    def check_healthy(self) -> None:
        with self._lock:
            callback_error = self._callback_error
        if callback_error:
            raise RuntimeError(f"Microphone stream reported an audio error: {callback_error}")

    def read_window(self, start_time: float) -> np.ndarray:
        """Return the configured recording window from the sample nearest start_time."""
        expected_frames = SAMPLE_RATE * cfg.RECORDING_SECONDS
        timeout_at = time.monotonic() + _WINDOW_WAIT_SECONDS

        while time.monotonic() < timeout_at:
            self.check_healthy()
            with self._lock:
                chunks = list(self._chunks)

            # Chunk timestamps jitter by a few ms (small gaps / overlaps between consecutive
            # chunks), so start_time can fall between two chunks. Use the last chunk that
            # starts at or before start_time; if start_time lies past its end (in a gap),
            # begin at the start of the following chunk.
            first_chunk_index: int | None = None
            first_sample_offset = 0
            for index, (chunk_start, chunk) in enumerate(chunks):
                if chunk_start > start_time:
                    break
                offset = round((start_time - chunk_start) * SAMPLE_RATE)
                if offset < len(chunk):
                    first_chunk_index, first_sample_offset = index, offset
                elif index + 1 < len(chunks):
                    first_chunk_index, first_sample_offset = index + 1, 0

            if first_chunk_index is not None:
                parts: list[np.ndarray] = []
                remaining = expected_frames
                for index in range(first_chunk_index, len(chunks)):
                    chunk = chunks[index][1]
                    offset = first_sample_offset if index == first_chunk_index else 0
                    samples = chunk[offset:, 0]
                    take = min(remaining, len(samples))
                    if take:
                        parts.append(samples[:take])
                        remaining -= take
                    if remaining == 0:
                        audio = np.concatenate(parts).astype(np.int16, copy=False)
                        self.check_healthy()
                        return audio

            time.sleep(0.005)

        raise RuntimeError(
            "The microphone stream did not provide a complete "
            f"{cfg.RECORDING_SECONDS}-second audio window."
        )

    def close(self) -> None:
        try:
            if self.stream.active:
                self.stream.stop()
        finally:
            self.stream.close()

    def __enter__(self) -> ContinuousAudioCapture:
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()
