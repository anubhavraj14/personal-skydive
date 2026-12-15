"""Push-to-talk recording + local Whisper transcription."""

import numpy as np
import sounddevice as sd

from . import config

SAMPLE_RATE = 16000


class Recorder:
    """Toggle-style recorder: start() begins capture, stop() returns mono float32 audio."""

    def __init__(self, sample_rate: int = SAMPLE_RATE):
        self.sample_rate = sample_rate
        self._chunks = []
        self._stream = None

    @property
    def recording(self) -> bool:
        return self._stream is not None

    def start(self) -> None:
        if self.recording:
            return
        self._chunks = []
        self._stream = sd.InputStream(
            samplerate=self.sample_rate, channels=1, dtype="float32",
            callback=lambda indata, frames, t, status: self._chunks.append(indata.copy()),
        )
        self._stream.start()

    def stop(self) -> np.ndarray:
        if not self.recording:
            return np.zeros(0, dtype=np.float32)
        self._stream.stop()
        self._stream.close()
        self._stream = None
        if not self._chunks:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(self._chunks, axis=0).flatten()


def transcribe(audio: np.ndarray) -> str:
    """Transcribe mono float32 audio with mlx-whisper. Returns text."""
    import gc
    import mlx_whisper
    import mlx.core as mx
    if audio.size == 0:
        return ""
    try:
        result = mlx_whisper.transcribe(audio, path_or_hf_repo=config.WHISPER_REPO)
        return result.get("text", "").strip()
    finally:
        # Release MLX's Metal buffers promptly — matters on 8 GB machines.
        mx.clear_cache()
        gc.collect()


def warmup() -> None:
    """Pre-import mlx_whisper and load the model (transcribes 0.5 s of silence).
    Call once from a background thread at startup."""
    import mlx_whisper  # noqa: F401  (heavy import — do it off the main thread)
    transcribe(np.zeros(int(SAMPLE_RATE * 0.5), dtype=np.float32))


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
