import io
import wave

from zeroaid.voice import SpeechQueue, wav_bytes


def queue_at(t):
    return SpeechQueue(clock=lambda: t[0])


def test_priority_alert_answer_tip_and_fifo_within_kind():
    t = [100.0]
    q = queue_at(t)
    q.put("tip", "tip")
    q.put("answer", "first")
    q.put("answer", "second")
    assert [q.get(0)[1] for _ in range(3)] == ["first", "second", "tip"]
    q.put("answer", "answer")
    q.put("alert", "alert")
    assert q.get(0) == ("alert", "alert")


def test_tips_dropped_within_quiet_period_after_alert():
    t = [0.0]
    q = queue_at(t)
    q.put("alert", "attack")
    q.get(0)
    t[0] = 10.0
    q.put("tip", "too soon")
    assert q.get(0) is None
    t[0] = 25.0
    q.put("tip", "now")
    assert q.get(0) == ("tip", "now")


def test_queued_tip_dropped_when_alert_arrives_first():
    t = [100.0]
    q = queue_at(t)
    q.put("tip", "tip")
    q.put("alert", "alert")
    assert q.get(0) == ("alert", "alert")
    assert q.get(0) is None


def test_alert_interrupts_tip_but_not_answer():
    t = [100.0]
    q = queue_at(t)
    q.put("tip", "tip")
    q.get(0)
    q.put("alert", "alert")
    assert q.interrupt.is_set()
    q.get(0)
    q.done()
    q.put("answer", "answer")
    q.get(0)
    q.put("alert", "again")
    assert not q.interrupt.is_set()


def test_wav_bytes_roundtrip():
    with wave.open(io.BytesIO(wav_bytes(b"\x00\x00" * 160))) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (
            1,
            2,
            16000,
            160,
        )


def test_speech_to_text_failure_is_spoken():
    from types import SimpleNamespace

    from zeroaid.config import Endpoint, Speech
    from zeroaid.voice import NOT_HEARD, Voice

    q = SpeechQueue()
    voice = Voice(Endpoint(base_url="x", model="m"), Speech(base_url="x", model="m"), 1, q, print)

    def down(**kwargs):
        raise ConnectionError("stt down")

    voice.stt_client = SimpleNamespace(
        audio=SimpleNamespace(transcriptions=SimpleNamespace(create=down))
    )
    voice._ask(b"\x00\x00" * 16000)
    assert q.get(0) == ("answer", NOT_HEARD)


def make_voice(queue):
    from zeroaid.config import Endpoint, Speech
    from zeroaid.voice import Voice

    stt, tts = Endpoint(base_url="x", model="m"), Speech(base_url="x", model="m")
    return Voice(stt, tts, 1, queue, print)


class FakeStream:
    """Stands in for sounddevice.RawInputStream; feed() plays the audio callback."""

    last = None

    def __init__(self, callback, **kwargs):
        self.callback = callback
        FakeStream.last = self

    def start(self):
        pass

    def stop(self):
        pass

    def close(self):
        pass

    def feed(self, pcm):
        self.callback(pcm, len(pcm) // 2, None, None)


def test_missing_microphone_is_spoken_not_raised(monkeypatch):
    import sys
    from types import SimpleNamespace

    from zeroaid.voice import NO_MIC

    def no_device(**kwargs):
        raise OSError("no default input device")

    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(RawInputStream=no_device))
    q = SpeechQueue()
    voice = make_voice(q)
    voice.start_recording()
    assert q.get(0) == ("answer", NO_MIC)
    voice.stop_recording()


def test_recording_asks_only_for_long_enough_clips(monkeypatch):
    import sys
    import threading
    from types import SimpleNamespace

    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(RawInputStream=FakeStream))
    voice = make_voice(SpeechQueue())
    asked = threading.Event()
    voice._ask = lambda pcm: asked.set()
    voice.start_recording()
    FakeStream.last.feed(b"\x00\x00" * 100)
    voice.stop_recording()
    assert not asked.wait(0.2)
    voice.start_recording()
    voice.start_recording()  # a second press while recording is ignored
    FakeStream.last.feed(b"\x00\x00" * 16000)
    voice.stop_recording()
    assert asked.wait(1)
