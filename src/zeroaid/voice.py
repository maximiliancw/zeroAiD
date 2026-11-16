"""Voice: push-to-talk questions, spoken advice, and the speech priority queue.

sounddevice and pynput are imported inside functions so this module loads on machines without
PortAudio or a display (tests, servers).
"""

import heapq
import io
import logging
import math
import threading
import time
import wave
from collections.abc import Callable

from zeroaid.config import Endpoint, Speech

log = logging.getLogger(__name__)

PRIORITY = {"alert": 0, "answer": 1, "tip": 2}
TIP_QUIET = 20.0  # seconds after an alert during which tips are dropped
RATE = 16000
MIN_SECONDS = 0.3
NOT_HEARD = "I could not understand you, Sire. Speech recognition is unavailable."
DTYPES = {1: "uint8", 2: "int16", 4: "int32"}


class SpeechQueue:
    """Alerts before answers before tips. A new alert cuts off a playing tip, never an answer."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.interrupt = threading.Event()
        self.playing: str | None = None
        self._heap: list[tuple[int, int, str, str]] = []
        self._n = 0
        self._last_alert = -math.inf
        self._cond = threading.Condition()

    def put(self, kind: str, text: str) -> None:
        with self._cond:
            if kind == "alert":
                self._last_alert = self.clock()
                if self.playing == "tip":
                    self.interrupt.set()
            elif kind == "tip" and self._quiet():
                return
            self._n += 1
            heapq.heappush(self._heap, (PRIORITY[kind], self._n, kind, text))
            self._cond.notify()

    def get(self, timeout: float | None = None) -> tuple[str, str] | None:
        with self._cond:
            while self._cond.wait_for(lambda: self._heap, timeout):
                _, _, kind, text = heapq.heappop(self._heap)
                if kind == "tip" and self._quiet():
                    continue
                self.playing = kind
                self.interrupt.clear()
                return kind, text
            return None

    def done(self) -> None:
        with self._cond:
            self.playing = None

    def _quiet(self) -> bool:
        return self.clock() - self._last_alert < TIP_QUIET


def wav_bytes(pcm: bytes, rate: int = RATE) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buffer.getvalue()


def hotkey_allowed() -> bool:
    """False if macOS blocks the global key listener (Input Monitoring). Unverified elsewhere."""
    from pynput import keyboard

    listener = keyboard.Listener()
    listener.start()
    listener.wait()
    allowed = getattr(listener, "IS_TRUSTED", True)
    listener.stop()
    return bool(allowed)


class Voice:
    def __init__(
        self,
        stt: Endpoint,
        tts: Speech,
        timeout: float,
        hotkey: str,
        queue: SpeechQueue,
        on_question: Callable[[str], object],
    ) -> None:
        self.stt, self.tts, self.queue, self.on_question = stt, tts, queue, on_question
        self.stt_client = stt.client(timeout)
        self.tts_client = tts.client(timeout)
        self.hotkey_name = hotkey
        self._stream = None
        self._frames: list[bytes] = []
        self._last_error = -math.inf

    def start(self) -> None:
        from pynput import keyboard

        self.hotkey = getattr(keyboard.Key, self.hotkey_name.lower(), None) or (
            keyboard.KeyCode.from_char(self.hotkey_name)
        )
        threading.Thread(target=self._speak_forever, daemon=True).start()
        self.listener = keyboard.Listener(on_press=self._press, on_release=self._release)
        self.listener.start()

    def transcribe(self, pcm: bytes) -> str:
        result = self.stt_client.audio.transcriptions.create(
            model=self.stt.model, file=("question.wav", wav_bytes(pcm), "audio/wav")
        )
        return result.text.strip()

    def synthesize(self, text: str) -> bytes:
        response = self.tts_client.audio.speech.create(
            model=self.tts.model, voice=self.tts.voice, input=text, response_format="wav"
        )
        return response.content

    def _play(self, data: bytes) -> None:
        import sounddevice as sd

        with wave.open(io.BytesIO(data)) as w:
            rate, chunk = w.getframerate(), w.getframerate() // 10
            dtype = DTYPES[w.getsampwidth()]
            with sd.RawOutputStream(samplerate=rate, channels=w.getnchannels(), dtype=dtype) as out:
                while (frames := w.readframes(chunk)) and not self.queue.interrupt.is_set():
                    out.write(frames)

    def _press(self, key) -> None:
        if key != self.hotkey or self._stream is not None:
            return  # other key, or key auto-repeat while recording
        import sounddevice as sd

        self._frames = []
        self._stream = sd.RawInputStream(
            samplerate=RATE,
            channels=1,
            dtype="int16",
            callback=lambda data, frames, when, status: self._frames.append(bytes(data)),
        )
        self._stream.start()

    def _release(self, key) -> None:
        if key != self.hotkey or self._stream is None:
            return
        self._stream.stop()
        self._stream.close()
        self._stream = None
        pcm = b"".join(self._frames)
        if len(pcm) >= MIN_SECONDS * RATE * 2:
            threading.Thread(target=self._ask, args=(pcm,), daemon=True).start()

    def _ask(self, pcm: bytes) -> None:
        try:
            text = self.transcribe(pcm)
        except Exception as e:  # endpoint failures must not kill the listener
            self._error("speech-to-text", e)
            self.queue.put("answer", NOT_HEARD)
            return
        if text:
            log.info("question: %s", text)
            self.on_question(text)

    def _speak_forever(self) -> None:
        while True:
            item = self.queue.get()
            if item is None:
                continue
            try:
                self._play(self.synthesize(item[1]))
            except Exception as e:  # keep speaking later lines if one fails
                self._error("text-to-speech", e)
            finally:
                self.queue.done()

    def _error(self, what: str, error: Exception) -> None:
        if time.monotonic() - self._last_error >= 60:
            log.warning("%s failed: %s", what, error)
            self._last_error = time.monotonic()
