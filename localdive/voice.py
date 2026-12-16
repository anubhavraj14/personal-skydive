"""Push-to-talk recording + local Whisper transcription."""

import numpy as np
import sounddevice as sd

from . import config

SAMPLE_RATE = 16000
SILENCE_PEAK = 0.02
# Biases Whisper toward command vocabulary ("Open Safari", not "O pensafari").
COMMAND_HINT = ("Open Safari. Open Google Chrome. Search for the weather. "
                "Go to youtube.com. Click the button. Type hello.")


class Recorder:
    """Toggle-style recorder over ONE persistent input stream.

    The stream is opened on the first start() and never stopped/closed while the
    app runs: on some macOS versions PortAudio's stop/close blocks forever when
    called from another thread. start()/stop() only flip a flag, so they can
    never hang (and recording begins instantly).
    """

    def __init__(self, sample_rate: int = SAMPLE_RATE):
        self.sample_rate = sample_rate
        self._chunks = []
        self._stream = None
        self.recording = False
        self.level = 0.0

    def _callback(self, indata, frames, t, status):
        # Cheap RMS of the latest chunk for the UI level meter; runs even when
        # not recording so the meter always reflects the mic.
        self.level = float(np.sqrt(np.mean(np.square(indata)))) if indata.size else 0.0
        if self.recording:
            self._chunks.append(indata.copy())

    def start(self) -> None:
        if self.recording:
            return
        self._chunks = []
        if self._stream is None:
            self._stream = sd.InputStream(
                samplerate=self.sample_rate, channels=1, dtype="float32",
                callback=self._callback,
            )
            self._stream.start()
        self.recording = True

    def stop(self) -> np.ndarray:
        if not self.recording:
            return np.zeros(0, dtype=np.float32)
        self.recording = False
        chunks, self._chunks = self._chunks, []
        if not chunks:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(chunks, axis=0).flatten()


def transcribe(audio: np.ndarray) -> str:
    """Transcribe mono float32 audio with mlx-whisper. Returns text."""
    import gc
    import mlx_whisper
    import mlx.core as mx
    # Whisper hallucinates words ("Sorry.", "Thank you.") on near-silence.
    if audio.size < SAMPLE_RATE * 0.3 or float(np.abs(audio).max()) < SILENCE_PEAK:
        return ""
    try:
        result = mlx_whisper.transcribe(audio, path_or_hf_repo=config.WHISPER_REPO,
                                        initial_prompt=COMMAND_HINT)
        return result.get("text", "").strip()
    finally:
        # Release MLX's Metal buffers promptly — matters on 8 GB machines.
        mx.clear_cache()
        gc.collect()


def warmup() -> None:
    """Pre-import mlx_whisper and load the model (transcribes 0.5 s of silence).
    Call once from a background thread at startup."""
    import mlx_whisper  # (heavy import — do it off the main thread)
    import mlx.core as mx
    mlx_whisper.transcribe(np.zeros(int(SAMPLE_RATE * 0.5), dtype=np.float32),
                           path_or_hf_repo=config.WHISPER_REPO)
    mx.clear_cache()


def load_wav(path: str) -> np.ndarray:
    """Load a mono 16-bit PCM WAV into 16 kHz float32 (stdlib only, no ffmpeg)."""
    import wave
    with wave.open(path, "rb") as w:
        frames = w.readframes(w.getnframes())
        audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        if w.getnchannels() > 1:
            audio = audio.reshape(-1, w.getnchannels()).mean(axis=1)
        return audio


def transcribe_file(path: str) -> str:
    return transcribe(load_wav(path))
