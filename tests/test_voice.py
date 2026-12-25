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
    assert q.get(0) == ("alert", "alert", None)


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
    assert q.get(0) == ("tip", "now", None)


def test_queued_tip_dropped_when_alert_arrives_first():
    t = [100.0]
    q = queue_at(t)
    q.put("tip", "tip")
    q.put("alert", "alert")
    assert q.get(0) == ("alert", "alert", None)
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
    assert q.get(0) == ("answer", NOT_HEARD, None)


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
    assert q.get(0) == ("answer", NO_MIC, None)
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


def test_deepseek_speech_tools(monkeypatch):
    import httpx2

    from zeroaid.config import Endpoint, Speech
    from zeroaid.voice import Voice

    calls = []

    def post(url, **kw):
        calls.append((url, kw))
        body = b'{"text": " Wo ist mein Heer? "}' if url.endswith("asr") else b"RIFF"
        return httpx2.Response(200, content=body, request=httpx2.Request("POST", url))

    monkeypatch.setattr(httpx2, "post", post)
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    base = "https://api.deepseek.com/v1/"
    stt = Endpoint(base_url=base, api="deepseek")
    tts = Speech(base_url=base, api="deepseek", voice="male")
    voice = Voice(stt, tts, 1, SpeechQueue(), print)

    assert voice.transcribe(b"\0\0" * 1600) == "Wo ist mein Heer?"
    assert voice.synthesize("Hail") == b"RIFF"
    (asr_url, asr), (tts_url, tts_kw) = calls
    assert asr_url == "https://api.deepseek.com/v1/tools/asr"
    assert asr["headers"] == {"Authorization": "Bearer k"}
    assert asr["files"]["file"][1][:4] == b"RIFF"
    assert tts_url.endswith("/tools/tts") and tts_kw["json"] == {"text": "Hail", "voice_id": "tide"}
    voice.synthesize("Raid!", "female")
    assert calls[-1][1]["json"]["voice_id"] == "stella"


def test_openai_endpoint_still_needs_a_model():
    import pytest
    from pydantic import ValidationError

    from zeroaid.config import Endpoint

    with pytest.raises(ValidationError, match="model is required"):
        Endpoint(base_url="x")


def test_empty_transcript_is_spoken_and_logs_level(caplog):
    import logging

    from zeroaid.voice import SILENT

    q = SpeechQueue()
    voice = make_voice(q)
    voice.transcribe = lambda pcm: ""
    with caplog.at_level(logging.INFO):
        voice._ask(b"\x00\x00" * 8000)
    assert q.get(0) == ("answer", SILENT, None)
    assert "peak level 0" in caplog.text


def test_spell_numbers_for_deepseek_tts():
    from zeroaid.voice import spell_numbers

    assert spell_numbers("1,500 wood") == "one thousand five hundred wood"
    assert spell_numbers("we hoard 3964 food") == (
        "we hoard three thousand nine hundred sixty-four food"
    )
    assert spell_numbers("pop 45/50, 0 idle, 100000 wood") == (
        "pop forty-five of fifty, zero idle, one hundred thousand wood"
    )


def test_queue_carries_the_show_callback():
    q = queue_at([100.0])
    shown = []
    q.put("alert", "attack", lambda: shown.append("attack"))
    q.put("answer", "plain")
    kind, text, show = q.get(0)
    show()
    assert (kind, text, shown) == ("alert", "attack", ["attack"])
    assert q.get(0) == ("answer", "plain", None)


def test_chat_shows_when_playback_starts_or_synthesis_fails(monkeypatch):
    voice = make_voice(SpeechQueue())
    order = []
    monkeypatch.setattr(voice, "synthesize", lambda text, v: order.append(("synth", v)) or b"wav")
    monkeypatch.setattr(voice, "_play", lambda data: order.append("play"))
    voice.tts.alert_voice = "male"
    voice._speak_one(("alert", "attack", lambda: order.append("show")))
    assert order == [("synth", "male"), "show", "play"], "an alert takes the alert voice"
    order.clear()
    voice._speak_one(("tip", "build", None))
    assert order[0] == ("synth", None), "a tip takes the default voice"

    def broken(text, voice):
        raise RuntimeError("tts down")

    order.clear()
    monkeypatch.setattr(voice, "synthesize", broken)
    voice._speak_one(("alert", "attack", lambda: order.append("show")))
    assert order == ["show"]
    assert voice.queue.playing is None


def test_dropped_tips_are_not_shown():
    t = [100.0]
    q = queue_at(t)
    shown = []
    q.put("tip", "queued", lambda: shown.append("queued"))
    q.put("alert", "attack")
    q.put("tip", "too soon", lambda: shown.append("too soon"))
    assert q.get(0)[1] == "attack"
    assert q.get(0) is None
    assert shown == []  # a stale tip is neither spoken nor shown
