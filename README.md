# patch_gc_nocon

patch_gc_nocon is a Python script that patches decompressed GameCube-edition Ocarina of Time ROMs (GC-EU, GC-EU-MQ, GC-US, GC-US-MQ) to restore the NO CONTROLLER message that was removed in the GC port, making the title screen behave identically to the original N64 releases when no controller is plugged in.

The script was written as part of a reverse engineering study of the title screen overlay in OoT, and how the GC editions handle controller detection differently from the N64 originals.

## Background

On the original N64 releases, the logo screen init routine reads a controller status byte from the controller data. If no controller is detected (the byte equals zero), it writes the sentinel value `0xFEDC` into a 16-bit field shared between the two title screen checks (referred to here as the file index field). Two routines in the title screen overlay then read this field:

- **Update routine**: if the file index field is not `0xFEDC`, the PRESS START sequence runs normally
- **Draw routine**: if the file index field equals `0xFEDC`, the NO CONTROLLER text is drawn

On the GC editions the logo init routine was changed to unconditionally write `0xFF` to the file index field, bypassing the controller check entirely. Since `0xFF != 0xFEDC`, the update routine always runs the PRESS START sequence and the draw routine never draws NO CONTROLLER.

This patch replaces both checks in the title screen overlay with a direct read of the controller status byte at runtime, restoring the original behaviour without changing the ROM size or requiring a code cave.

## GC-US / GC-US-MQ timing fix

The GC-US and GC-US-MQ draw routine contains an additional early-exit path: a `beql` (branch-likely) instruction that fires when the logo fade counter is still zero, early in the title screen animation. It jumps into the middle of the draw check sequence, skipping the first instruction (the `lbu` that reads the controller status byte) and landing directly at the `andi`.

In a branch-likely instruction the delay slot only executes when the branch is taken. The original delay slot was `lw $tN, offset($s3)`, loading the file index field (always `0xFF` on GC). This meant that during the early animation window the `andi` would always receive `0xFF`, giving a result of `1`, and the NO CONTROLLER drawing would be unconditionally skipped regardless of whether a controller was connected.

The fix patches this single delay-slot word to load the controller status byte instead, so both the early and late paths of the draw routine read the same live value.

## Patches

Each version receives two or three patches. The ROM version is auto-detected by scanning for a build date string embedded in the ROM.

| Version | Patch | ROM offset | Change |
|---------|-------|------------|--------|
| GC-EU | Update | `0x00DF8A0C` | Replace file index field load + `0xFEDC` compare with controller status byte read |
| GC-EU | Draw | `0x00DFA52C` | Same |
| GC-EU-MQ | Update | `0x00DF8974` | Replace file index field load + `0xFEDC` compare with controller status byte read |
| GC-EU-MQ | Draw | `0x00DFA50C` | Same |
| GC-US | Update | `0x00DFA32C` | Replace file index field load + `0xFEDC` compare with controller status byte read |
| GC-US | Draw | `0x00DFC2E0` | Same (`$s3`-relative addressing, no separate `lui`) |
| GC-US | beql delay slot | `0x00DFC0E0` | Replace file index field load with controller status byte read |
| GC-US-MQ | Update | `0x00DFA294` | Replace file index field load + `0xFEDC` compare with controller status byte read |
| GC-US-MQ | Draw | `0x00DFC350` | Same (`$s3`-relative addressing, no separate `lui`) |
| GC-US-MQ | beql delay slot | `0x00DFC150` | Replace file index field load with controller status byte read |

## Usage

    python3 patch_gc_nocon.py <decompressed.z64> <output.z64>

The input must be a decompressed ROM. GC-EU, GC-EU-MQ, GC-US, and GC-US-MQ are all supported and auto-detected.

Example:

    python3 patch_gc_nocon.py input.z64 output.z64

## Requirements

Python 3. No external packages required.
