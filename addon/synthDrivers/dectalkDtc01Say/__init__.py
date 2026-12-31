"""NVDA synthesizer driver for the DECtalk DTC-01.

The DTC-01 is the 1984 DECtalk: Dennis Klatt's first commercial formant
synthesizer, the machine behind "Perfect Paul". The engine is the DECtalk
DTC-01 Reborn build, in which the original firmware was decompiled back to C,
together with its say.exe front end.

say.exe runs as a hidden child process and writes a WAV; the driver reads the
samples and plays them through NVDA's own audio output. Rate, voice and average
pitch are passed to the engine as its own DECtalk commands, so they are the real
hardware controls rather than an audio effect.

Text is rendered in sentence-sized pieces and fed to the player as it arrives,
so the first words are heard while the rest of a long utterance is still being
rendered, and index marks are placed by the audio position of each piece.
"""

import collections
import threading

import addonHandler

addonHandler.initTranslation()

import config
import nvwave
from logHandler import log
from autoSettingsUtils.driverSetting import DriverSetting, NumericDriverSetting
from synthDriverHandler import SynthDriver as SynthDriverBase
from synthDriverHandler import VoiceInfo, synthIndexReached, synthDoneSpeaking
from speech.commands import BreakCommand, IndexCommand

from . import _dsp
from . import _engine

#: Everything is played at this rate; the engine's 10 kHz is resampled to it.
OUT_RATE = 22050

#: How much text is rendered by one engine run. A sentence or two keeps the
#: first audio close to the key press, and keeps one WAV small.
CHUNK_CHARS = 400

#: DECtalk voice commands and their default average pitch, in Hz.
VOICES = (
    ("paul", "Perfect Paul", "np", 122),
    ("betty", "Beautiful Betty", "nb", 208),
    ("harry", "Huge Harry", "nh", 92),
)


def _append(parts, text, length):
    """Append text, inserting a space if the two pieces would otherwise touch."""
    if parts and text and not parts[-1][-1:].isspace() and not text[:1].isspace():
        parts.append(" ")
        length += 1
    parts.append(text)
    return length + len(text)


def _sequence_to_text(speechSequence):
    """The text to speak, and where each index falls in it."""
    parts = []
    offsets = []
    length = 0
    for item in speechSequence:
        if isinstance(item, str):
            length = _append(parts, item, length)
        elif isinstance(item, IndexCommand):
            offsets.append((length, item.index))
        elif isinstance(item, BreakCommand):
            # DECtalk's own pause is its punctuation; one comma per 200 ms of a
            # break, capped so a long break cannot become a run of commas.
            commas = max(1, min(6, int(item.time / 200) or 1))
            length = _append(parts, " ," * commas, length)
    text = "".join(parts)
    # Leading whitespace would shift every index; strip it and move the marks.
    stripped = len(text) - len(text.lstrip())
    text = text.strip()
    if stripped:
        offsets = [(max(0, offset - stripped), index) for offset, index in offsets]
    if text:
        # An index at the very end of the utterance belongs to the last
        # character, so it is reported when the last audio has played.
        offsets = [(min(offset, len(text) - 1), index) for offset, index in offsets]
    return text, offsets


def _chunks(text, size):
    """Split ``text`` into (start, piece) pairs at word boundaries."""
    start = 0
    total = len(text)
    while start < total:
        end = min(total, start + size)
        if end < total:
            space = text.rfind(" ", start + size // 2, end)
            if space > start:
                end = space + 1
        yield start, text[start:end]
        start = end


class SynthDriver(SynthDriverBase):
    name = "dectalkDtc01Say"
    description = "DECtalk DTC-01 (1984)"

    supportedSettings = (
        DriverSetting(
            "voice",
            _("&Voice"),
            availableInSettingsRing=True,
            displayName=pgettext("synth setting", "Voice"),
        ),
        NumericDriverSetting(
            "rate",
            _("&Rate"),
            availableInSettingsRing=True,
            defaultVal=50,
            displayName=pgettext("synth setting", "Rate"),
        ),
        NumericDriverSetting(
            "pitch",
            _("&Pitch"),
            availableInSettingsRing=True,
            defaultVal=50,
            displayName=pgettext("synth setting", "Pitch"),
        ),
        NumericDriverSetting(
            "volume",
            _("V&olume"),
            availableInSettingsRing=True,
            defaultVal=100,
            normalStep=5,
            displayName=pgettext("synth setting", "Volume"),
        ),
    )
    supportedCommands = {IndexCommand, BreakCommand}
    supportedNotifications = {synthIndexReached, synthDoneSpeaking}

    @classmethod
    def check(cls):
        if not _engine.windows_is_64bit():
            # The engine is a 64-bit Windows program.
            return False
        return _engine.available()

    def __init__(self):
        super().__init__()
        self._rate = 50
        self._pitch = 50
        self._volume = 100
        self._voices = collections.OrderedDict(
            (key, VoiceInfo(key, label, "en")) for key, label, command, pitch in VOICES
        )
        self._voice = VOICES[0][0]
        self._cancel_event = threading.Event()
        self._cancel_event.set()
        self._worker = None
        self._player = None

    # -- settings ---------------------------------------------------------

    def _get_available_voices(self):
        return self._voices

    # NVDA before 2026.3 asks for the voice list through the old camelCase hook.
    _getAvailableVoices = _get_available_voices

    def _get_voice(self):
        return self._voice

    def _set_voice(self, value):
        if value in self._voices:
            self._voice = value

    def _get_rate(self):
        return self._rate

    def _set_rate(self, value):
        self._rate = _clamp(value, 0, 100, self._rate)

    def _get_pitch(self):
        return self._pitch

    def _set_pitch(self, value):
        self._pitch = _clamp(value, 0, 100, self._pitch)

    def _get_volume(self):
        return self._volume

    def _set_volume(self, value):
        self._volume = _clamp(value, 0, 100, self._volume)

    def _voice_command(self):
        for key, label, command, pitch in VOICES:
            if key == self._voice:
                return command, pitch
        return VOICES[0][2], VOICES[0][3]

    def _words_per_minute(self):
        """NVDA's 0 to 100 as DECtalk's own words per minute, 75 to 600."""
        rate = self._rate
        if rate <= 50:
            return 75 + (rate / 50.0) * (180 - 75)
        return 180 + ((rate - 50) / 50.0) * (600 - 180)

    def _pitch_hz(self):
        """NVDA's 0 to 100 as DECtalk's average pitch, around the voice's default."""
        command, base = self._voice_command()
        offset = (self._pitch - 50) / 50.0
        if offset < 0:
            return max(60, base * (1.0 + 0.45 * offset))
        return base * (1.0 + 0.8 * offset)

    # -- audio ------------------------------------------------------------

    def _get_player(self):
        if self._player is not None:
            return self._player
        settings = dict(channels=1, samplesPerSec=OUT_RATE, bitsPerSample=16)
        try:
            device = config.conf["audio"]["outputDevice"]
        except Exception:
            device = None
        if device:
            settings["outputDevice"] = device
        self._player = nvwave.WavePlayer(**settings)
        return self._player

    def _notify_done(self):
        try:
            synthDoneSpeaking.notify(synth=self)
        except Exception:
            log.debugWarning("DECtalk DTC-01: could not report the end of speech", exc_info=True)

    def _notify_index(self, index):
        try:
            synthIndexReached.notify(synth=self, index=index)
        except Exception:
            log.debugWarning("DECtalk DTC-01: could not report an index", exc_info=True)

    # -- speech -----------------------------------------------------------

    def speak(self, speechSequence):
        self.cancel()
        text, offsets = _sequence_to_text(speechSequence)
        if not text:
            self._notify_done()
            return
        try:
            player = self._get_player()
        except Exception:
            log.error("DECtalk DTC-01: could not open the audio output", exc_info=True)
            self._notify_done()
            return
        cancel = threading.Event()
        self._cancel_event = cancel
        self._worker = threading.Thread(
            target=self._speak,
            args=(text, offsets, cancel, player),
            name="dectalkDtc01Say",
            daemon=True,
        )
        self._worker.start()

    def _speak(self, text, offsets, cancel, player):
        voice = self._voice_command()[0]
        words_per_minute = self._words_per_minute()
        pitch_hz = self._pitch_hz()
        gain = self._volume / 100.0
        try:
            for start, piece in _chunks(text, CHUNK_CHARS):
                if cancel.is_set():
                    return
                if not piece.strip():
                    continue
                samples, rate = _engine.synthesize(
                    piece,
                    voice=voice,
                    rate_wpm=words_per_minute,
                    pitch_hz=pitch_hz,
                    cancel=cancel,
                )
                if cancel.is_set():
                    return
                if not len(samples):
                    continue
                pcm = _dsp.resample(samples, float(rate) / OUT_RATE, gain)
                if not len(pcm):
                    continue
                data = _dsp.to_bytes(pcm)
                self._feed(player, data, start, len(piece), offsets, cancel)
        except _engine.Cancelled:
            return
        except Exception:
            log.error("DECtalk DTC-01: synthesis failed", exc_info=True)
        if cancel.is_set():
            return
        try:
            # Report the end of speech once the audio has actually been played,
            # not when it was handed to the player.
            player.sync()
            if cancel.is_set():
                return
            player.idle()
        except Exception:
            log.debugWarning("DECtalk DTC-01: could not wait for the audio to finish", exc_info=True)
        if cancel.is_set():
            return
        self._notify_done()

    def _feed(self, player, data, start, length, offsets, cancel):
        """Feed one rendered piece, with an index callback at each index mark."""
        marks = collections.OrderedDict()
        for offset, index in offsets:
            if start <= offset < start + length:
                position = int((offset - start) / float(length) * len(data))
                marks.setdefault(max(0, position), []).append(index)
        previous = 0
        for position in sorted(marks):
            indexes = marks[position]
            if position <= 0:
                # The mark is at the very start of this piece: it has arrived.
                for index in indexes:
                    self._notify_index(index)
                continue
            if position > len(data):
                position = len(data)
            if position <= previous:
                continue
            if cancel.is_set():
                return
            player.feed(
                data[previous:position],
                onDone=lambda indexes=tuple(indexes): [self._notify_index(index) for index in indexes],
            )
            previous = position
        if previous < len(data) and not cancel.is_set():
            player.feed(data[previous:])

    def cancel(self):
        self._cancel_event.set()
        player = self._player
        if player is not None:
            try:
                player.stop()
            except Exception:
                log.debugWarning("DECtalk DTC-01: could not stop the audio", exc_info=True)

    def terminate(self):
        self.cancel()
        worker = self._worker
        if worker is not None and worker.is_alive() and worker is not threading.current_thread():
            worker.join(2.0)
        self._worker = None
        player, self._player = self._player, None
        if player is not None:
            try:
                player.close()
            except Exception:
                log.debugWarning("DECtalk DTC-01: could not close the audio output", exc_info=True)
        super().terminate()


def _clamp(value, low, high, fallback):
    try:
        value = int(value)
    except (TypeError, ValueError):
        return fallback
    if value < low:
        return low
    if value > high:
        return high
    return value
