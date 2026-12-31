Engine folder for the DECtalk DTC-01 add-on.

build.py copies these two files from here into the add-on at
  synthDrivers/dectalkDtc01Say/bin/
which is where the driver looks for them at runtime:

  say.exe        20480 bytes   the console front end
  DECtalk.dll   280064 bytes   the engine say.exe loads, in the same folder

Both are 64-bit Windows programs, carried unmodified from the DECtalk DTC-01
Reborn release v1.8, DECtalk.DTC-01.Reborn.V1.zip:
https://github.com/rommix0/DECtalk-DTC-01-Reborn

If this folder is emptied, build.py still builds a driver-only add-on and says
so; the driver's check() then returns False, so NVDA does not offer the
synthesizer at all rather than offering one that cannot speak.
