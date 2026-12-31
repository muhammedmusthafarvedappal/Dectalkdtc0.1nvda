"""Run the DECtalk DTC-01 command-line program and read the WAV it writes.

The DECtalk DTC-01 Reborn release contains DECtalk.dll, a decompiled build of
the 1984 firmware, and say.exe, a small console front end. say.exe is the
stable, documented entry point: ``say -w out.wav -pre "[:np] [:ra 180]"`` reads
the text from standard input and writes a 10 kHz, 16-bit, mono WAV.

Driving the DLL directly from Python would need a hidden window and a message
pump, because the classic DECtalk API reports through window messages; the
console program already does that work. It also keeps the engine in a process
of its own, so a crash there costs one utterance rather than NVDA.

Both files in ``bin`` are 64-bit Windows programs. They are started as a child
process and never loaded into NVDA's address space, so no DLL of the engine's
bitness is ever mapped into NVDA.
"""

import os
import subprocess
import tempfile
import time
import wave
from array import array

from logHandler import log

#: The engine's own sample rate: 10 kHz, 16-bit, mono.
SRC_RATE = 10000

_CREATE_NO_WINDOW = 0x08000000

EXE_NAME = "say.exe"
DLL_NAME = "DECtalk.dll"


class Cancelled(Exception):
    """The utterance was cancelled while the engine was running."""


def bin_dir():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin")


def exe_path():
    return os.path.join(bin_dir(), EXE_NAME)


def dll_path():
    return os.path.join(bin_dir(), DLL_NAME)


def available():
    return os.path.isfile(exe_path()) and os.path.isfile(dll_path())


def windows_is_64bit():
    """Whether this Windows can run the 64-bit engine.

    A 32-bit process on 64-bit Windows reports x86 in PROCESSOR_ARCHITECTURE and
    the real architecture in PROCESSOR_ARCHITEW6432, so both are checked.
    """
    architecture = os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get("PROCESSOR_ARCHITECTURE") or ""
    return architecture.strip().lower() in ("amd64", "arm64", "x86_64")


def _startupinfo():
    try:
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = 0
        return info
    except Exception:
        return None


def _encoding():
    # say.exe hands the bytes straight to the engine, whose own character set is
    # 8-bit. cp1252 keeps Western European letters; anything else becomes "?".
    return "cp1252" if os.name == "nt" else "utf-8"


def read_wav(path):
    with wave.open(path, "rb") as w:
        channels = w.getnchannels()
        width = w.getsampwidth()
        rate = w.getframerate()
        data = w.readframes(w.getnframes())
    if channels != 1 or width != 2:
        raise RuntimeError("unexpected WAV layout: %d channels, %d bytes per sample" % (channels, width))
    samples = array("h")
    samples.frombytes(data)
    return samples, rate


def commands(voice, rate_wpm, pitch_hz):
    """The DECtalk command prefix: voice, rate, average pitch."""
    parts = []
    if voice:
        parts.append("[:%s]" % voice)
    if rate_wpm:
        parts.append("[:ra %d]" % int(rate_wpm))
    if pitch_hz:
        parts.append("[:dv ap %d]" % int(pitch_hz))
    return " ".join(parts)


def timeout_for(text):
    """A generous limit for rendering ``text``, in seconds.

    The engine renders faster than real time, but a slow machine and a slow rate
    together still need room; a fixed limit either cuts long text short or lets
    a hung engine sit there.
    """
    return max(15.0, len(text) * 0.05)


def _kill(process):
    try:
        process.kill()
    except Exception:
        pass
    try:
        process.wait(timeout=5)
    except Exception:
        pass


def synthesize(text, voice=None, rate_wpm=180, pitch_hz=122, timeout=None, cancel=None):
    """Return (array('h') samples, sampleRate) for ``text``.

    The text goes to the engine on standard input rather than on the command
    line: it needs no quoting, it cannot be mistaken for an option, it is not
    limited by the command-line length, and no console encoding is involved.
    """
    if not text or not text.strip():
        return array("h"), SRC_RATE
    if not available():
        raise RuntimeError("the DECtalk DTC-01 engine is missing from this add-on")
    if timeout is None:
        timeout = timeout_for(text)
    handle, wav_path = tempfile.mkstemp(prefix="dtc01-", suffix=".wav")
    os.close(handle)
    try:
        command = [exe_path(), "-w", wav_path]
        prefix = commands(voice, rate_wpm, pitch_hz)
        if prefix:
            command.extend(["-pre", prefix])
        options = dict(
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            cwd=bin_dir(),
            startupinfo=_startupinfo(),
        )
        if os.name == "nt":
            options["creationflags"] = _CREATE_NO_WINDOW
        try:
            process = subprocess.Popen(command, **options)
        except OSError as error:
            raise RuntimeError("could not start the DECtalk DTC-01 engine: %s" % error)
        try:
            try:
                process.stdin.write(text.encode(_encoding(), "replace"))
                process.stdin.close()
            except OSError:
                # The engine may exit before reading everything; the WAV and the
                # exit code below are what decide the outcome.
                log.debug("DECtalk DTC-01: could not write the whole utterance to the engine")
            deadline = time.time() + timeout
            while process.poll() is None:
                if cancel is not None and cancel.is_set():
                    _kill(process)
                    raise Cancelled()
                if time.time() > deadline:
                    _kill(process)
                    raise RuntimeError("the DECtalk DTC-01 engine did not finish within %d seconds" % int(timeout))
                time.sleep(0.02)
            error_output = b""
            try:
                error_output = process.stderr.read() or b""
                process.stderr.close()
            except Exception:
                pass
            if error_output:
                log.debug("DECtalk DTC-01 engine said: %r", error_output[:500])
            if process.returncode:
                raise RuntimeError(
                    "the DECtalk DTC-01 engine failed (exit %s): %s"
                    % (process.returncode, error_output.decode("mbcs", "replace").strip() or "no message")
                )
            if os.path.getsize(wav_path) < 44:
                raise RuntimeError("the DECtalk DTC-01 engine wrote no audio")
            return read_wav(wav_path)
        finally:
            if process.poll() is None:
                _kill(process)
    finally:
        try:
            os.remove(wav_path)
        except OSError:
            pass
