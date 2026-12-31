# DECtalk DTC-01 for NVDA, version 1.0

An NVDA synthesizer add-on for the DECtalk DTC-01, the 1984 machine Dennis
Klatt built and the voice of Perfect Paul. The engine is the decompiled DTC-01
firmware from
[DECtalk DTC-01 Reborn](https://github.com/rommix0/DECtalk-DTC-01-Reborn),
carried unchanged.

## The engine

`engines/dtc01/` carries the engine, and `build.py` copies it into the add-on
at `synthDrivers/dectalkDtc01Say/bin/`, which is where the driver looks for it
at runtime:

| File | Size | Goes into the add-on as |
|---|---|---|
| `say.exe` | 20480 bytes | `synthDrivers/dectalkDtc01Say/bin/say.exe` |
| `DECtalk.dll` | 280064 bytes | `synthDrivers/dectalkDtc01Say/bin/DECtalk.dll` |

Both are 64-bit Windows programs taken unmodified from the DECtalk DTC-01
Reborn release v1.8, `DECtalk.DTC-01.Reborn.V1.zip`
(https://github.com/rommix0/DECtalk-DTC-01-Reborn). `say.exe` loads
`DECtalk.dll` from its own folder, so both must be present.

`python3 build.py` with `engines/dtc01/` empty still builds, as a driver-only
add-on, and says so. A driver-only build is safe: the driver's `check()`
returns False, so NVDA does not offer the synthesizer at all instead of
offering one that cannot speak.

## What the engine offers

The release contains a 64-bit `DECtalk.dll` with the full classic DECtalk API
(`TextToSpeechStartup`, `TextToSpeechSpeak`, `TextToSpeechOpenInMemory`,
`TextToSpeechAddBuffer`, `TextToSpeechReturnBuffer`, `TextToSpeechGetStatus`,
`TextToSpeechSetRate`, `TextToSpeechSetSpeaker` and about ninety more), plus
`say.exe`, a console front end:

```
say -w out.wav -pre "[:np :ra 180]" < text
```

That writes a 10 kHz, 16-bit, mono WAV. The classic API reports buffers and
errors through Windows messages to a window handle, which inside NVDA would
mean creating a window and pumping messages from a synth driver. `say.exe`
already does that work in a process of its own, so this driver uses it: a
hidden child process per piece of an utterance, then the WAV is read and played
through `nvwave`. A crash in the engine cannot take NVDA down.

Voice, rate and pitch go to the engine as DECtalk's own commands in `-pre`:

| Setting | Command | Range |
|---|---|---|
| Voice | `[:np]`, `[:nb]`, `[:nh]` | Paul, Betty, Harry |
| Rate | `[:ra N]` | 75 to 600 words per minute |
| Pitch | `[:dv ap N]` | average pitch in Hz, around each voice's default |

## Layout

```
addon/
  manifest.ini
  doc/en/readme.html
  synthDrivers/dectalkDtc01Say/__init__.py   the SynthDriver
  synthDrivers/dectalkDtc01Say/_engine.py    runs say.exe, reads the WAV
  synthDrivers/dectalkDtc01Say/_dsp.py       resampling and volume
engines/dtc01/          say.exe and DECtalk.dll (staged into the add-on by build.py)
build.py
DESCRIPTION.txt
```

## What was wrong in 0.1, and what changed

The module could not load at all. It imported `SynthCommand` from
`synthDriverHandler`, which has not existed there for years: `SynthCommand` is
a class in `speech.commands`, and `supportedCommands` is a set of command
*classes*, not of enum values. `from synthDriverHandler import ... SynthCommand`
raised ImportError, so NVDA never saw the driver.

No audio could ever have played. `nvwave.WavePlayer` takes `bitsPerSample`;
0.1 passed `bitsPerSec`, which raised TypeError, and its fallback dropped the
argument altogether and raised again. The device was also read from
`config.conf["speech"]["outputDevice"]`, a section that has not held it since
the move to `audio`, so the driver passed `None` as a device name.

The synthesizer could not be selected once chosen. `SynthDriver.name` was
`dectalkDtc01Say` while the module was `dtc01say`, and NVDA loads a synthesizer
by importing `synthDrivers.<name>`. The module directory is now
`dectalkDtc01Say`, so the two agree.

The settings were not declared the way NVDA needs them: the voice accessor was
camelCase (`_getAvailableVoices`), and the numeric settings relied on factory
methods rather than being declared as `NumericDriverSetting` with
`availableInSettingsRing=True`. NVDA's settings ring drops settings that are not
marked for it, and classifies a numeric setting that is not a
`NumericDriverSetting` as a string setting, which fails when the ring reads its
value. Both are now explicit.

The end of speech was reported from a timer, not from the audio. 0.1 fed the
whole utterance to the player and then slept for the length of the audio, so
the notification drifted with device latency and could arrive before the sound
did. The driver now feeds the audio in pieces with an `onDone` callback for
each index mark, then waits with `sync()` and `idle()`; `synthDoneSpeaking` is
notified only after that returns.

Long text was cut off. `MAX_TEXT = 20000` truncated anything longer, and the
whole utterance was one `say.exe` run with a fixed 30 second timeout, which a
long utterance at a slow rate cannot meet. Text is now rendered in
sentence-sized pieces, each with its own timeout.

Errors were never logged. 0.1 called `proc.stderr.read()` after
`subprocess.run()` had already consumed and closed the pipe, so the message it
tried to log was always lost.

The text went to the engine as a command-line argument, where a leading `-` or
`/` could be read as an option and the console encoding applied. It now goes to
the engine on standard input, which needs no quoting and has no length limit.

Cancelling left the engine running to the end of its utterance. The child
process is now killed on cancel.

`terminate()` did not call `super().terminate()`, so the driver's config-save
callback stayed registered after a synthesizer switch. It does now.

The manifest was 0.1, with unquoted values (the developer guide requires every
string value quoted), an author without an address, and a description that said
the add-on was untested.

## What was verified, and how

Both drivers were driven through NVDA's own code, not a reimplementation of it:
`synthDriverHandler`, `synthSettingsRing`, `driverHandler`, `AutoSettings`,
`driverSetting`, `baseObject` and `speech.commands` were taken from the NVDA
tree, with only `nvwave` replaced by a player that consumes audio in real time
and calls `onDone` when a chunk has actually been played. The driver package
was imported as `synthDrivers.dectalkDtc01Say`, exactly as NVDA imports it, and
`getSynthInstance()` was used to load it.

With the engine staged in `bin/`:

* `check()` returns True; with `bin/` empty it returns False, and on a 32-bit
  Windows it returns False.
* the four settings are `DriverSetting`/`NumericDriverSetting` with
  `availableInSettingsRing=True`, the settings ring is built with Voice, Rate,
  Pitch and Volume, and changing rate from the ring moves it 50 to 55;
* `getSynthInstance()` starts no process and returns in about 2 ms;
* all three voices render: Paul, Betty and Harry each produce 1.651 s of audio,
  peaking at -9.6, -10.7 and -5.8 dBFS;
* `speak()` returns at once and never blocks on the engine: the engine runs on
  the driver's worker thread, not on NVDA's main thread;
* both index marks arrive, the second at the end of the audio, and
  `synthDoneSpeaking` arrives after the player reports the audio finished;
* cancelling mid-utterance stops the player and does not notify done-speaking;
* `terminate()` unregisters the config-save callback.

The harness lives outside this tree, because it embeds NVDA's own modules. The
engine used for that run was the same DTC-01 Reborn source built for Linux,
because a 64-bit Windows program cannot run on this machine; the driver's
command line, WAV handling and DSP path are identical either way. The shipped
`say.exe` and `DECtalk.dll` were checked as 64-bit Windows binaries (PE machine
0x8664) but not executed here.

## Building

```
python3 build.py
```

writes `dectalkDtc01Say-1.0.nvda-addon` next to this file.

## Licences

* Driver code here: free to use and change.
* DECtalk DTC-01 Reborn: published at github.com/rommix0/DECtalk-DTC-01-Reborn;
  the repository states no licence. The engine is carried exactly as that
  project published it.
