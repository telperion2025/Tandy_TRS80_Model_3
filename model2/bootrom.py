"""Clean-room Model II boot strap matching the documented TRSDOS handoff.

This is not the preserved ROM dump or a transcription of the reconstructed
listing.  It implements the same observable boot path: select drive 0 in FM
mode, read logical sectors 1..26 of track 0 into ``0x0E00``, check ``BOOT`` at
``0x1000`` and ``DIAG`` at ``0x1400``, call ``0x1404`` and jump to ``0x1004``.
The real ROM also runs power-on diagnostics; those checks are not needed for a
bootable disk in this emulator.  [C per docs/trs80-model-2/port-tables.md]
"""
from __future__ import annotations

from machine.minidos import _Asm

from .spec import ROM_SIZE

BOOT_LOAD = 0x0E00
BOOT_SIGNATURE = 0x1000
DIAG_SIGNATURE = 0x1400
BOOT_ENTRY = 0x1004
DIAG_ENTRY = 0x1404


def _djnz(a: _Asm, target: str) -> None:
    """Emit DJNZ e; its displacement uses the same JR fixup rule."""
    a.b(0x10)
    pos = len(a.buf)
    a.b(0)
    a.fixups.append(('jr', target, pos))


def _build_boot_rom() -> bytes:
    a = _Asm(0x0000)

    # The ROM stays mapped while this code executes; the loaded boot sector
    # at 0x1000 is above the 2K chip-select and banks the ROM out itself.
    # The preserved DIAG prologue tests 0x0000-0x0FFF and 0x8000-0xFFFE, so a
    # stack at the top of RAM would be scribbled by that test's own calls.
    # 0x7FFF is outside both ranges and below the loaded boot code. [S]
    a.b(0x31)                         # LD SP,7FFF
    a.word(0x7FFF)

    # Drive 0, side 0, FM; track 0.  [C per 0xEF/0xE5 wiring]
    a.b(0x3E, 0x4E)                   # LD A,4E
    a.b(0xD3, 0xEF)                   # OUT (EF),A
    a.b(0x3E, 0x00)                   # LD A,0
    a.b(0xD3, 0xE5)                   # OUT (E5),A -- track 0

    a.ld_hl_nn(BOOT_LOAD)             # HL = destination pointer
    a.b(0x0E, 0x01)                   # LD C,1 -- first logical sector
    a.b(0x06, 26)                     # LD B,26 -- one full track

    a.label('SECTOR')
    a.b(0x79)                         # LD A,C
    a.b(0xD3, 0xE6)                   # OUT (E6),A -- sector register
    a.b(0x3E, 0x80)                   # LD A,80
    a.b(0xD3, 0xE4)                   # OUT (E4),A -- read sector

    a.label('WAIT_DRQ')
    a.b(0xDB, 0xE4)                   # IN A,(E4)
    a.b(0xE6, 0x02)                   # AND DRQ
    a.jr('WAIT_DRQ', 'Z')

    a.b(0x16, 0x80)                   # LD D,128
    a.label('READ')
    a.b(0xDB, 0xE7)                   # IN A,(E7)
    a.b(0x77, 0x23, 0x15)             # LD (HL),A / INC HL / DEC D
    a.jr('READ', 'NZ')

    # WD1791 asserts BUSY until the command-completion delay expires.
    a.label('WAIT_BUSY')
    a.b(0xDB, 0xE4)                   # IN A,(E4)
    a.b(0xE6, 0x01)                   # AND BUSY
    a.jr('WAIT_BUSY', 'NZ')

    a.b(0x0C)                         # INC C -- next logical sector
    _djnz(a, 'SECTOR')

    # Both signatures must survive the 26-sector load.  A shared subroutine
    # leaves Z clear on mismatch and set after the final matching byte.
    a.ld_hl_nn(0)                     # patched to BOOT signature text
    boot_sig_fix = len(a.buf) - 2
    a.ld_de_nn(BOOT_SIGNATURE)
    a.b(0x06, 4)
    a.b(0xCD)                         # CALL CHECK
    a.word(a.labels.get('CHECK', 0))  # patched after layout
    check_call_fix = len(a.buf) - 2
    a.jr('BAD', 'NZ')

    a.ld_hl_nn(0)                     # patched to DIAG signature text
    diag_sig_fix = len(a.buf) - 2
    a.ld_de_nn(DIAG_SIGNATURE)
    a.b(0x06, 4)
    a.b(0xCD)                         # CALL CHECK
    a.word(0)
    check_call_fix2 = len(a.buf) - 2
    a.jr('BAD', 'NZ')

    a.b(0xCD)                         # CALL DIAG_ENTRY
    a.word(DIAG_ENTRY)
    a.b(0xC3)                         # JP BOOT_ENTRY
    a.word(BOOT_ENTRY)

    a.label('BAD')
    a.jr('BAD')

    a.label('CHECK')
    a.label('CHECK_LOOP')
    a.b(0x1A)                         # LD A,(DE)
    a.b(0xBE)                         # CP (HL)
    a.b(0xC0)                         # RET NZ -- mismatch
    a.b(0x13, 0x23)                   # INC DE / INC HL
    _djnz(a, 'CHECK_LOOP')
    a.b(0xC9)                         # RET -- Z from final CP

    a.label('SIG_BOOT')
    a.db(b'BOOT')
    a.label('SIG_DIAG')
    a.db(b'DIAG')

    code = bytearray(a.finish())
    check_addr = a.labels['CHECK']
    for fix in (check_call_fix, check_call_fix2):
        code[fix:fix + 2] = check_addr.to_bytes(2, 'little')
    code[boot_sig_fix:boot_sig_fix + 2] = a.labels['SIG_BOOT'].to_bytes(2, 'little')
    code[diag_sig_fix:diag_sig_fix + 2] = a.labels['SIG_DIAG'].to_bytes(2, 'little')
    return bytes(code).ljust(ROM_SIZE, b'\x00')


TRSDOS_HANDOFF_ROM = _build_boot_rom()
