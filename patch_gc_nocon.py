"""
Patch GC OoT ROMs to restore the NO CONTROLLER message.

Supported ROMs (auto-detected by build_data_signature):
  gc-eu, gc-eu-mq, gc-us, gc-us-mq

Background:
  On GC, the logo screen init routine unconditionally writes 0xFF to the
  file index field.  On N64, the same routine reads the controller status
  byte first; if no controller is detected it writes 0xFEDC instead.  The
  file index field then controls two checks in the title screen overlay:

    update routine:  if (file index field != 0xFEDC) -> PRESS START sequence runs
    draw routine:    if (file index field == 0xFEDC) -> NO CONTROLLER text is drawn

  Both checks are replaced with a live read of the controller status byte,
  restoring the original behaviour:
    controller status byte == 0  ->  NO CONTROLLER message, input ignored
    controller status byte != 0  ->  PRESS START screen, normal input

  ROM size is NOT changed.  No code cave.

GC-US / GC-US-MQ timing fix (Patch 3):
  The draw routine has an early-exit beql that jumps past the lbu and lands
  at the andi -- the delay slot only executes when the branch IS taken (i.e.
  when the logo fade counter is still zero, early in the animation).  The
  original delay slot loads the file index field (always 0xFF on GC), so andi
  gives 1 and the branch that skips NO CONTROLLER drawing fires
  unconditionally during the early window.  Patch 3 replaces that single
  delay-slot word with the same lbu as Patch 2 index 0, so the early path
  reads the controller status byte instead and shows NO CONTROLLER at the
  correct time.

Usage:
  python patch_gc_nocon.py <input.z64> <output.z64>
"""

import struct
import sys


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _u32be(data, offset):
    return struct.unpack_from('>I', data, offset)[0]


def _check_window(rom, off, expected, label):
    for i, exp in enumerate(expected):
        got = _u32be(rom, off + i * 4)
        if got != exp:
            sys.exit(
                "ERROR: %s word[%d] at ROM 0x%08X: "
                "got 0x%08X, expected 0x%08X\n"
                "Wrong ROM version or already patched?" %
                (label, i, off + i * 4, got, exp)
            )


def _write_window(rom, off, words):
    for i, w in enumerate(words):
        struct.pack_into('>I', rom, off + i * 4, w)


def _already_patched(rom, off, patched):
    return _u32be(rom, off + 4) == patched[1]


# ---------------------------------------------------------------------------
# ROM profiles
#
# Each profile has two patches, with a third for GC-US / GC-US-MQ:
#   (1) title screen update routine  -- guards the PRESS START sequence
#   (2) title screen draw routine    -- guards the NO CONTROLLER drawing
#   (3) beql delay-slot fix        -- fixes early-path timing (US/US-MQ only)
#
# MIPS encoding summary:
#
#   EU/EU-MQ/US/US-MQ -- update (5 instructions):
#     lui   $t6, 0x8012                   ; base = 0x80120000
#     lbu   $t6, -offset($t6)             ; controller status byte
#     andi  $t6, $t6, 0x1                 ; isolate controller-1 bit
#     beq   $t6, $zero, +N               ; no controller -> skip PRESS START
#     li    $at, 0x8000                   ; [delay slot, unchanged]
#
#   EU/EU-MQ -- draw (6 instructions):
#     lui   $REG, 0x8012
#     lbu   $REG, -offset($REG)           ; controller status byte
#     andi  $REG, $REG, 0x1
#     lui   $a1, 0xE700                   ; [unrelated, unchanged]
#     bne   $REG, $zero, +M              ; controller present -> skip NO CTRL
#     lw    $tX, 0x80($sp)               ; [delay slot, unchanged]
#
#   US/US-MQ -- draw (5 instructions, $s3-relative addressing):
#     lbu   $REG, 0x3252($s3)             ; controller status byte via saved base
#     andi  $REG, $REG, 0x1
#     lw    $t7, 0x1c0/$1c8($sp)         ; [unrelated, unchanged]
#     bne   $REG, $zero, +M              ; controller present -> skip NO CTRL
#     lw    $t2, 0x80($sp)               ; [delay slot, unchanged]
#
#   US/US-MQ -- beql delay-slot fix (1 instruction, Patch 3):
#     The beql at ~0x00DFC0DC/0x00DFC14C jumps to draw[1] (the andi),
#     bypassing draw[0].  Replace the delay-slot lw (file index field) with
#     the same lbu (controller status byte) so the early path gets the right
#     value.
# ---------------------------------------------------------------------------

PROFILES = {

    # ------------------------------------------------------------------
    # GC-EU  (PAL GameCube)
    # ------------------------------------------------------------------
    'gc-eu': dict(
        build_data_signature=bytes.fromhex(
            '7A656C6461407372643032326A00000030332D30322D32312032303A31323A3233'
        ),

        # title screen update routine  ROM 0x00DF8A0C
        # Original reads file index field (VRAM 0x80119CAC) and compares to 0xFEDC.
        update_rom_off=0x00DF8A0C,
        update_orig=(
            0x3C0E8012,  # lui  $t6, 0x8012
            0x8DCE9CAC,  # lw   $t6, -0x6354($t6)  ; file index field (0x80119CAC)
            0x3401FEDC,  # li   $at, 0xFEDC
            0x11C10089,  # beq  $t6, $at, +0x89
            0x34018000,  # li   $at, 0x8000
        ),
        update_patch=(
            0x3C0E8012,  # lui  $t6, 0x8012         (unchanged)
            0x91CEBBA8,  # lbu  $t6, -0x4458($t6)   ; controller status byte (0x8011BBA8)
            0x31CE0001,  # andi $t6, $t6, 0x1
            0x11C00089,  # beq  $t6, $zero, +0x89
            0x34018000,  # li   $at, 0x8000          (unchanged)
        ),

        # title screen draw routine  ROM 0x00DFA52C
        # Original reads file index field and compares to 0xFEDC.
        draw_rom_off=0x00DFA52C,
        draw_orig=(
            0x3C188012,  # lui  $t8, 0x8012
            0x8F189CAC,  # lw   $t8, -0x6354($t8)   ; file index field (0x80119CAC)
            0x3401FEDC,  # li   $at, 0xFEDC
            0x3C05E700,  # lui  $a1, 0xE700          (unrelated, unchanged)
            0x17010078,  # bne  $t8, $at, +0x78
            0x8FA90080,  # lw   $t1, 0x80($sp)
        ),
        draw_patch=(
            0x3C188012,  # lui  $t8, 0x8012          (unchanged)
            0x9318BBA8,  # lbu  $t8, -0x4458($t8)    ; controller status byte (0x8011BBA8)
            0x33180001,  # andi $t8, $t8, 0x1
            0x3C05E700,  # lui  $a1, 0xE700           (unchanged)
            0x17000078,  # bne  $t8, $zero, +0x78
            0x8FA90080,  # lw   $t1, 0x80($sp)        (unchanged)
        ),
    ),

    # ------------------------------------------------------------------
    # GC-EU-MQ  (PAL GameCube Master Quest)
    # ------------------------------------------------------------------
    'gc-eu-mq': dict(
        build_data_signature=bytes.fromhex(
            '7A656C6461407372643032326A00000030332D30322D32312032303A33373A3139'
        ),

        # title screen update routine  ROM 0x00DF8974
        # File index field at 0x80119C8C, controller status byte at 0x8011BB88.
        update_rom_off=0x00DF8974,
        update_orig=(
            0x3C0E8012,  # lui  $t6, 0x8012
            0x8DCE9C8C,  # lw   $t6, -0x6374($t6)   ; file index field (0x80119C8C)
            0x3401FEDC,  # li   $at, 0xFEDC
            0x11C1008B,  # beq  $t6, $at, +0x8B
            0x34018000,  # li   $at, 0x8000
        ),
        update_patch=(
            0x3C0E8012,  # lui  $t6, 0x8012          (unchanged)
            0x91CEBB88,  # lbu  $t6, -0x4478($t6)    ; controller status byte (0x8011BB88)
            0x31CE0001,  # andi $t6, $t6, 0x1
            0x11C0008B,  # beq  $t6, $zero, +0x8B
            0x34018000,  # li   $at, 0x8000           (unchanged)
        ),

        # title screen draw routine  ROM 0x00DFA50C
        draw_rom_off=0x00DFA50C,
        draw_orig=(
            0x3C088012,  # lui  $t0, 0x8012
            0x8D089C8C,  # lw   $t0, -0x6374($t0)   ; file index field (0x80119C8C)
            0x3401FEDC,  # li   $at, 0xFEDC
            0x3C05E700,  # lui  $a1, 0xE700           (unrelated, unchanged)
            0x15010078,  # bne  $t0, $at, +0x78
            0x8FAA0080,  # lw   $t2, 0x80($sp)
        ),
        draw_patch=(
            0x3C088012,  # lui  $t0, 0x8012           (unchanged)
            0x9108BB88,  # lbu  $t0, -0x4478($t0)     ; controller status byte (0x8011BB88)
            0x31080001,  # andi $t0, $t0, 0x1
            0x3C05E700,  # lui  $a1, 0xE700            (unchanged)
            0x15000078,  # bne  $t0, $zero, +0x78
            0x8FAA0080,  # lw   $t2, 0x80($sp)         (unchanged)
        ),
    ),

    # ------------------------------------------------------------------
    # GC-US  (NTSC-U GameCube)
    # ------------------------------------------------------------------
    'gc-us': dict(
        build_data_signature=bytes.fromhex(
            '7A656C6461407372643032326A00000030322D31322D31392031333A32383A3039'
        ),

        # title screen update routine  ROM 0x00DFA32C
        # File index field at 0x8011C49C (0x80120000 - 0x3B64).
        # Controller status byte at 0x8011E39A (0x80120000 - 0x1C66).
        update_rom_off=0x00DFA32C,
        update_orig=(
            0x3C0E8012,  # lui  $t6, 0x8012
            0x8DCEC49C,  # lw   $t6, -0x3B64($t6)   ; file index field (0x8011C49C)
            0x3401FEDC,  # li   $at, 0xFEDC
            0x11C10089,  # beq  $t6, $at, +0x89
            0x34018000,  # li   $at, 0x8000
        ),
        update_patch=(
            0x3C0E8012,  # lui  $t6, 0x8012           (unchanged)
            0x91CEE39A,  # lbu  $t6, -0x1C66($t6)     ; controller status byte (0x8011E39A)
            0x31CE0001,  # andi $t6, $t6, 0x1
            0x11C00089,  # beq  $t6, $zero, +0x89
            0x34018000,  # li   $at, 0x8000            (unchanged)
        ),

        # title screen draw routine  ROM 0x00DFC2E0
        # Uses $s3-relative addressing (no separate lui).
        # $s3 + 0x1354 = file index field;  $s3 + 0x3252 = controller status byte (0x8011E39A).
        draw_rom_off=0x00DFC2E0,
        draw_orig=(
            0x8E781354,  # lw   $t8, 0x1354($s3)     ; file index field
            0x3401FEDC,  # li   $at, 0xFEDC
            0x8FAF01C0,  # lw   $t7, 0x1C0($sp)       (unrelated, unchanged)
            0x17010077,  # bne  $t8, $at, +0x77
            0x8FAA0080,  # lw   $t2, 0x80($sp)
        ),
        draw_patch=(
            0x92783252,  # lbu  $t8, 0x3252($s3)      ; controller status byte (0x8011E39A)
            0x33180001,  # andi $t8, $t8, 0x1
            0x8FAF01C0,  # lw   $t7, 0x1C0($sp)        (unchanged)
            0x17000077,  # bne  $t8, $zero, +0x77
            0x8FAA0080,  # lw   $t2, 0x80($sp)          (unchanged)
        ),

        # beql delay-slot fix  ROM 0x00DFC0E0
        # beql at 0x00DFC0DC fires when the logo fade counter is zero (early
        # in the animation) and jumps to draw_patch[1] (the andi), skipping
        # draw_patch[0].  Delay slot executes only when branch is taken.
        # Original lw loads the file index field (always 0xFF on GC) ->
        # andi=1 -> NO CTRL drawing skipped unconditionally during the early
        # window.  Fix: replace with lbu to read the controller status byte.
        beql_ds_rom_off=0x00DFC0E0,
        beql_ds_orig=(0x8E781354,),  # lw  $t8, 0x1354($s3)  ; file index field
        beql_ds_patch=(0x92783252,), # lbu $t8, 0x3252($s3)  ; controller status byte
    ),

    # ------------------------------------------------------------------
    # GC-US-MQ  (NTSC-U GameCube Master Quest)
    # ------------------------------------------------------------------
    'gc-us-mq': dict(
        build_data_signature=bytes.fromhex(
            '7A656C6461407372643032326A00000030322D31322D31392031343A30353A3432'
        ),

        # title screen update routine  ROM 0x00DFA294
        # File index field at 0x8011C47C (0x80120000 - 0x3B84).
        # Controller status byte at 0x8011E37A (0x80120000 - 0x1C86).
        update_rom_off=0x00DFA294,
        update_orig=(
            0x3C0E8012,  # lui  $t6, 0x8012
            0x8DCEC47C,  # lw   $t6, -0x3B84($t6)   ; file index field (0x8011C47C)
            0x3401FEDC,  # li   $at, 0xFEDC
            0x11C1008B,  # beq  $t6, $at, +0x8B
            0x34018000,  # li   $at, 0x8000
        ),
        update_patch=(
            0x3C0E8012,  # lui  $t6, 0x8012           (unchanged)
            0x91CEE37A,  # lbu  $t6, -0x1C86($t6)     ; controller status byte (0x8011E37A)
            0x31CE0001,  # andi $t6, $t6, 0x1
            0x11C0008B,  # beq  $t6, $zero, +0x8B
            0x34018000,  # li   $at, 0x8000            (unchanged)
        ),

        # title screen draw routine  ROM 0x00DFC350
        # $s3 + 0x1354 = file index field;  $s3 + 0x3252 = controller status byte (0x8011E37A).
        draw_rom_off=0x00DFC350,
        draw_orig=(
            0x8E6B1354,  # lw   $t3, 0x1354($s3)     ; file index field
            0x3401FEDC,  # li   $at, 0xFEDC
            0x8FAF01C8,  # lw   $t7, 0x1C8($sp)       (unrelated, unchanged)
            0x15610078,  # bne  $t3, $at, +0x78
            0x8FAA0080,  # lw   $t2, 0x80($sp)
        ),
        draw_patch=(
            0x926B3252,  # lbu  $t3, 0x3252($s3)      ; controller status byte (0x8011E37A)
            0x316B0001,  # andi $t3, $t3, 0x1
            0x8FAF01C8,  # lw   $t7, 0x1C8($sp)        (unchanged)
            0x15600078,  # bne  $t3, $zero, +0x78
            0x8FAA0080,  # lw   $t2, 0x80($sp)          (unchanged)
        ),

        # beql delay-slot fix  ROM 0x00DFC150
        # beql at 0x00DFC14C, same early-path timing issue as GC-US.
        beql_ds_rom_off=0x00DFC150,
        beql_ds_orig=(0x8E6B1354,),  # lw  $t3, 0x1354($s3)  ; file index field
        beql_ds_patch=(0x926B3252,), # lbu $t3, 0x3252($s3)  ; controller status byte
    ),
}


# ---------------------------------------------------------------------------
# ROM detection
# ---------------------------------------------------------------------------

def detect_version(rom):
    for name, p in PROFILES.items():
        if p['build_data_signature'] in rom:
            return name
    known = ', '.join(PROFILES)
    sys.exit(
        "Could not auto-detect ROM version.\n"
        "Known versions: %s\n"
        "Is this a supported GC ROM?" % known
    )


# ---------------------------------------------------------------------------
# Patch
# ---------------------------------------------------------------------------

def patch_rom(input_path, output_path):
    print("Reading %s ..." % input_path)
    with open(input_path, 'rb') as f:
        rom = bytearray(f.read())

    version = detect_version(bytes(rom))
    p = PROFILES[version]
    has_beql = 'beql_ds_rom_off' in p
    print("Detected ROM version: %s" % version)

    # Already patched?
    if (_already_patched(rom, p['update_rom_off'], p['update_patch']) and
            _already_patched(rom, p['draw_rom_off'], p['draw_patch']) and
            (not has_beql or
             _u32be(rom, p['beql_ds_rom_off']) == p['beql_ds_patch'][0])):
        sys.exit("ROM appears already patched.")

    # Verify originals
    _check_window(rom, p['update_rom_off'], p['update_orig'], 'title screen update routine')
    _check_window(rom, p['draw_rom_off'],   p['draw_orig'],   'title screen draw routine')
    print("  title screen update routine ROM 0x%08X: original instructions verified [OK]"
          % p['update_rom_off'])
    print("  title screen draw routine   ROM 0x%08X: original instructions verified [OK]"
          % p['draw_rom_off'])
    if has_beql:
        _check_window(rom, p['beql_ds_rom_off'], p['beql_ds_orig'], 'beql delay slot')
        print("  beql delay slot           ROM 0x%08X: original instruction  verified [OK]"
              % p['beql_ds_rom_off'])

    # Apply
    _write_window(rom, p['update_rom_off'], p['update_patch'])
    _write_window(rom, p['draw_rom_off'],   p['draw_patch'])
    if has_beql:
        _write_window(rom, p['beql_ds_rom_off'], p['beql_ds_patch'])

    with open(output_path, 'wb') as f:
        f.write(rom)

    print("")
    print("Patched ROM written to: %s" % output_path)
    print("ROM size unchanged: 0x%X bytes" % len(rom))
    print("")
    print("Patch 1 -- title screen update routine at ROM 0x%08X:" % p['update_rom_off'])
    for w in p['update_patch']:
        print("    %08X" % w)
    print("")
    print("Patch 2 -- title screen draw routine at ROM 0x%08X:" % p['draw_rom_off'])
    for w in p['draw_patch']:
        print("    %08X" % w)
    if has_beql:
        print("")
        print("Patch 3 -- beql delay slot at ROM 0x%08X:" % p['beql_ds_rom_off'])
        for w in p['beql_ds_patch']:
            print("    %08X" % w)
    print("")
    print("Result:")
    print("  controller status byte == 0  ->  NO CONTROLLER message")
    print("  controller status byte != 0  ->  PRESS START screen")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    if len(sys.argv) != 3:
        print("Usage: python3 %s <input.z64> <output.z64>" % sys.argv[0])
        sys.exit(0)
    patch_rom(sys.argv[1], sys.argv[2])
