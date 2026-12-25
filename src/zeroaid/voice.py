"""Voice: push-to-talk questions, spoken advice, and the speech priority queue.

sounddevice is imported inside functions so this module loads on machines without
PortAudio or a display (tests, servers).
"""

import heapq
import io
import logging
import math
import re
import threading
import time
import wave
from collections.abc import Callable
from functools import cached_property

import httpx2

from zeroaid.config import Endpoint, Speech

log = logging.getLogger(__name__)

PRIORITY = {"alert": 0, "answer": 1, "tip": 2}
TIP_QUIET = 20.0  # seconds after an alert during which tips are dropped
RATE = 16000
MIN_SECONDS = 0.3
NOT_HEARD = "I could not understand you, Your Highness. Speech recognition is unavailable."
NO_MIC = "I cannot hear you, Your Highness. No microphone is available."
SILENT = "I heard nothing, Your Highness. Check that zeroAiD may use the microphone."
DTYPES = {1: "uint8", 2: "int16", 4: "int32"}


ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen"
    " fifteen sixteen seventeen eighteen nineteen"
).split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def number_words(n: int) -> str:
    """English words for 0..999999; DeepSeek TTS reads bare digits as Chinese."""
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("-" + ONES[n % 10] if n % 10 else "")
    if n < 1000:
        return ONES[n // 100] + " hundred" + (" " + number_words(n % 100) if n % 100 else "")
    if n < 1_000_000:
        rest = n % 1000
        return number_words(n // 1000) + " thousand" + (" " + number_words(rest) if rest else "")
    return str(n)


def spell_numbers(text: str) -> str:
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text)  # "1,500" would read as "one, five hundred"
    text = re.sub(r"(\d+)\s*/\s*(\d+)", r"\1 of \2", text)  # population "45/50"
    return re.sub(r"\d+", lambda m: number_words(int(m.group())), text)


Show = Callable[[], object] | None


class SpeechQueue:
    """Alerts before answers before tips. A new alert cuts off a playing tip, never an answer."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.interrupt = threading.Event()
        self.playing: str | None = None
        self._heap: list[tuple[int, int, str, str, Show]] = []
        self._n = 0
        self._last_alert = -math.inf
        self._cond = threading.Condition()

    def put(self, kind: str, text: str, show: Show = None) -> None:
        """Queue a line; show() runs when it starts playing (e.g. posts it to chat)."""
        with self._cond:
            if kind == "alert":
                self._last_alert = self.clock()
                if self.playing == "tip":
                    self.interrupt.set()
            elif kind == "tip" and self._quiet():
                return  # stale: neither spoken nor shown
            self._n += 1
            heapq.heappush(self._heap, (PRIORITY[kind], self._n, kind, text, show))
            self._cond.notify()

    def get(self, timeout: float | None = None) -> tuple[str, str, Show] | None:
        with self._cond:
            while self._cond.wait_for(lambda: self._heap, timeout):
                _, _, kind, text, show = heapq.heappop(self._heap)
                if kind == "tip" and self._quiet():
                    continue
                self.playing = kind
                self.interrupt.clear()
                return kind, text, show
            return None

    def clear(self) -> None:
        """Drop queued lines and cut off a playing tip, e.g. when a new match starts."""
        with self._cond:
            self._heap.clear()
            if self.playing == "tip":
                self.interrupt.set()

    def done(self) -> None:
        with self._cond:
            self.playing = None

    def _quiet(self) -> bool:
        return self.clock() - self._last_alert < TIP_QUIET


def wav_bytes(pcm: bytes) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return buffer.getvalue()


class Voice:
    def __init__(
        self,
        stt: Endpoint,
        tts: Speech,
        timeout: float,
        queue: SpeechQueue,
        on_question: Callable[[str], object],
    ) -> None:
        self.stt, self.tts, self.queue, self.on_question = stt, tts, queue, on_question
        stt.api_key(), tts.api_key()  # a missing keychain item fails now, not on the first request
        self.timeout = timeout
        self._stream = None
        self._frames: list[bytes] = []
        self._last_error = -math.inf

    @cached_property
    def stt_client(self):
        return self.stt.client(self.timeout)

    @cached_property
    def tts_client(self):
        return self.tts.client(self.timeout)

    def start(self) -> None:
        threading.Thread(target=self._speak_forever, daemon=True).start()

    def start_recording(self) -> None:
        """Open the microphone; called when the in-game talk key goes down."""
        if self._stream is not None:
            return
        try:
            import sounddevice as sd

            self._frames = []
            self._stream = sd.RawInputStream(
                samplerate=RATE,
                channels=1,
                dtype="int16",
                callback=lambda data, frames, when, status: self._frames.append(bytes(data)),
            )
            self._stream.start()
        except Exception as e:  # no microphone or access denied: tell the player, keep running
            self._stream = None
            self._error("microphone", e)
            self.queue.put("answer", NO_MIC)

    def stop_recording(self) -> None:
        """Close the microphone and ask the recorded question, if it is long enough."""
        if self._stream is None:
            return
        stream, self._stream = self._stream, None
        stream.stop()
        stream.close()
        pcm = b"".join(self._frames)
        if len(pcm) >= MIN_SECONDS * RATE * 2:
            threading.Thread(target=self._ask, args=(pcm,), daemon=True).start()

    def _deepseek(self, endpoint: Endpoint, tool: str, **kw) -> httpx2.Response:
        response = httpx2.post(
            f"{endpoint.base_url.rstrip('/')}/tools/{tool}",
            headers={"Authorization": f"Bearer {endpoint.api_key()}"},  # cached
            timeout=self.timeout,
            **kw,
        )
        response.raise_for_status()
        return response

    def transcribe(self, pcm: bytes) -> str:
        if self.stt.api == "deepseek":
            files = {"file": ("question.wav", wav_bytes(pcm), "audio/wav")}
            return self._deepseek(self.stt, "asr", files=files).json()["text"].strip()
        result = self.stt_client.audio.transcriptions.create(
            model=self.stt.model, file=("question.wav", wav_bytes(pcm), "audio/wav")
        )
        return result.text.strip()

    def synthesize(self, text: str, voice: str | None = None) -> bytes:
        voice = self.tts.voice_id(voice)
        if self.tts.api == "deepseek":
            body = {"text": spell_numbers(text), "voice_id": voice}
            return self._deepseek(self.tts, "tts", json=body).content
        response = self.tts_client.audio.speech.create(
            model=self.tts.model, voice=voice, input=text, response_format="wav"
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

    def _ask(self, pcm: bytes) -> None:
        try:
            text = self.transcribe(pcm)
        except Exception as e:  # endpoint failures must not kill the listener
            self._error("speech-to-text", e)
            self.queue.put("answer", NOT_HEARD)
            return
        if not text:
            # All-zero audio means macOS denied the microphone to this process without a prompt.
            peak = max(memoryview(pcm).cast("h"), key=abs, default=0)
            log.info(
                "empty transcript, %.1f s, peak level %d of 32767", len(pcm) / 2 / RATE, abs(peak)
            )
            self.queue.put("answer", SILENT)
            return
        log.info("question: %s", text)
        self.on_question(text)

    def _speak_forever(self) -> None:
        while True:
            if item := self.queue.get():
                self._speak_one(item)

    def _speak_one(self, item: tuple[str, str, Show]) -> None:
        kind, text, show = item
        audio = None
        try:
            audio = self.synthesize(text, self.tts.alert_voice if kind == "alert" else None)
        except Exception as e:  # keep speaking later lines if one fails
            self._error("text-to-speech", e)
        try:
            if show:
                show()  # the chat line appears as its speech starts, or at once if synthesis failed
            if audio:
                self._play(audio)
        except Exception as e:
            self._error("audio playback", e)
        finally:
            self.queue.done()

    def _error(self, what: str, error: Exception) -> None:
        if time.monotonic() - self._last_error >= 60:
            log.warning("%s failed: %s", what, error)
            self._last_error = time.monotonic()
