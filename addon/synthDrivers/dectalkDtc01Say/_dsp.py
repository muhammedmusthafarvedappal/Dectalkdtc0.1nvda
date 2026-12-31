"""Sample helpers for the DECtalk DTC-01 driver.

Plain Python and the standard library only: NVDA ships no numpy, and an add-on
that needs one has to carry it.
"""

from array import array

_MAX = 32767
_MIN = -32768


def resample(samples, step, gain=1.0):
    """Linear-interpolation resampler with an optional gain, in one pass.

    ``step`` is the distance, in source samples, between output samples. A step
    above 1 gives a shorter, faster, higher result; below 1, a longer, slower,
    lower one. ``gain`` (0.0 to 1.0) is the volume; applying it here rather than
    in a second pass keeps the per-sample work down, which matters because this
    loop is pure Python.
    """
    if not len(samples) or step <= 0:
        return array("h")
    out_n = int(len(samples) / step)
    if out_n < 1:
        out_n = 1
    if gain <= 0.0:
        return array("h", bytes(out_n * 2))
    out = array("h", bytes(out_n * 2))
    last = len(samples) - 1
    attenuate = gain < 0.999
    pos = 0.0
    for i in range(out_n):
        idx = int(pos)
        if idx >= last:
            value = samples[last]
        else:
            fraction = pos - idx
            value = samples[idx] + (samples[idx + 1] - samples[idx]) * fraction
        if attenuate:
            value *= gain
        if value > _MAX:
            value = _MAX
        elif value < _MIN:
            value = _MIN
        out[i] = int(value)
        pos += step
    return out


def to_bytes(samples):
    """PCM bytes for nvwave. NVDA only runs on little-endian Windows."""
    return samples.tobytes()
