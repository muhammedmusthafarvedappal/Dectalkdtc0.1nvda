#!/usr/bin/env python3
"""Build the DECtalk DTC-01 NVDA add-on, version 1.0.

The engine is not part of this source tree. It is staged, not committed: put
say.exe and DECtalk.dll in engines/dtc01/ and this script puts them into the
add-on at synthDrivers/dectalkDtc01Say/bin/, which is where the driver looks
for them.

Without them the add-on is still built, as a driver-only build. The driver then
reports itself unavailable (check() returns False), so NVDA does not offer the
synthesizer at all; it never offers one that cannot speak.
"""

import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ADDON = os.path.join(HERE, "addon")
ENGINES = os.path.join(HERE, "engines", "dtc01")
OUT = os.path.join(HERE, "dectalkDtc01Say-1.0.nvda-addon")

#: Where the engine has to end up inside the add-on.
ENGINE_FILES = (
    ("say.exe", "synthDrivers/dectalkDtc01Say/bin/say.exe"),
    ("DECtalk.dll", "synthDrivers/dectalkDtc01Say/bin/DECtalk.dll"),
)


def main():
    if not os.path.isdir(ADDON):
        sys.exit("no addon directory at %s" % ADDON)
    if os.path.exists(OUT):
        os.remove(OUT)
    written = 0
    staged = []
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as archive:
        for root, directories, files in os.walk(ADDON):
            directories[:] = sorted(d for d in directories if d != "__pycache__")
            for name in sorted(files):
                if name.endswith((".pyc", ".pyo")):
                    continue
                full = os.path.join(root, name)
                relative = os.path.relpath(full, ADDON).replace(os.sep, "/")
                archive.write(full, relative)
                written += 1
        for source_name, target in ENGINE_FILES:
            source = os.path.join(ENGINES, source_name)
            if not os.path.isfile(source):
                continue
            archive.write(source, target)
            staged.append(source_name)
            written += 1
    print("wrote %s (%d bytes, %d files)" % (OUT, os.path.getsize(OUT), written))
    if staged:
        print("engine included: %s" % ", ".join(staged))
    else:
        print(
            "engine NOT included: nothing in %s\n"
            "This is a driver-only add-on. It installs, and NVDA does not offer the\n"
            "synthesizer until say.exe and DECtalk.dll are put there and the add-on is\n"
            "rebuilt." % ENGINES
        )


if __name__ == "__main__":
    main()
