"""Clean-room Model II boot strap and boot disk.

This is not TRSDOS or any preserved ROM code.  The 2K synthetic boot strap
mirrors the documented handoff: it banks itself out, selects drive 0 in FM
mode, reads track 0 sector 1 into ``0x0E00`` and jumps there.  The 128-byte
boot sector clears the 2K VRAM window and prints a banner plus a synthetic
directory line at the same ``FD00`` display origin used by TRSDOS 2.0.
[C for hardware path, S for synthetic payload and display bias]
"""
from __future__ import annotations

from machine.minidos import _Asm

from .disk import make_model2_dmk
from .spec import ROM_SIZE, VRAM_BASE, VRAM_DISPLAY_ORIGIN, VRAM_SIZE

SYNTHETIC_BANNER = b'MODEL 2 SYNTHETIC DISK'
SYNTHETIC_LISTING = b'BOOT 128  DIR 256'
BOOT_LOAD = 0x0E00


def _build_boot_rom() -> bytes:
    a = _Asm(0x0000)

    # Keep the ROM mapped while this code runs.  The loaded boot sector at
    # 0x0E00 is outside the ROM window and will bank the ROM out itself.
    a.b(0x31)                # LD SP,FFFF (upper RAM, safe while ROM is mapped)
    a.word(0xFFFF)

    # Drive 0, side 0, FM; track 0, sector 1.
    a.b(0x3E, 0x4E)          # EF D3-D0 active-low drive 0, D6=1 side 0, FM
    a.b(0xD3, 0xEF)
    a.b(0x3E, 0x00)          # LD A,0 / OUT (0xE5),A -- track 0
    a.b(0xD3, 0xE5)
    a.b(0x3E, 0x01)          # LD A,1 / OUT (0xE6),A -- sector 1
    a.b(0xD3, 0xE6)
    a.b(0x3E, 0x80)          # LD A,80 / OUT (0xE4),A -- read sector
    a.b(0xD3, 0xE4)

    # Wait for DRQ, then read the 128-byte sector into 0x0E00.
    a.label('WAIT_DRQ')
    a.b(0xDB, 0xE4)          # IN A,(0xE4) -- WD1791 status
    a.b(0xE6, 0x02)          # AND DRQ
    a.jr('WAIT_DRQ', 'Z')
    a.ld_hl_nn(BOOT_LOAD)
    a.b(0x06, 0x80)          # LD B,128
    a.label('READ_LOOP')
    a.b(0xDB, 0xE7)          # IN A,(0xE7) -- WD1791 data
    a.b(0x77, 0x23, 0x05)    # LD (HL),A / INC HL / DEC B
    a.jr('READ_LOOP', 'NZ')
    a.b(0xC3)                # JP BOOT_LOAD
    a.word(BOOT_LOAD)

    return a.finish().ljust(ROM_SIZE, b'\x00')


def _build_boot_sector() -> bytes:
    a = _Asm(BOOT_LOAD)

    # Bank the boot ROM out, then map VRAM at F800-FFFF, 80 columns, video on.
    a.b(0x3E, 0x00)          # LD A,0
    a.b(0xD3, 0xF9)          # OUT (0xF9),A -- disable ROM
    a.b(0x3E, 0x81)          # LD A,FF.D7 | bank 1
    a.b(0xD3, 0xFF)          # OUT (0xFF),A
    a.ld_hl_nn(VRAM_BASE)
    a.b(0x16, 0x20)          # LD D,' '
    a.ld_bc_nn(VRAM_SIZE)
    a.label('CLS')
    a.b(0x72, 0x23, 0x0B)    # LD (HL),D / INC HL / DEC BC
    a.b(0x78, 0xB1)          # LD A,B / OR C
    a.jr('CLS', 'NZ')

    a.ld_de_nn(VRAM_BASE + VRAM_DISPLAY_ORIGIN)
    a.ld_hl_nn(0)            # patched to BANNER
    banner_fix = len(a.buf) - 2
    a.call('PRINT')

    a.ld_de_nn(VRAM_BASE + VRAM_DISPLAY_ORIGIN + 80)
    a.ld_hl_nn(0)            # patched to LISTING
    listing_fix = len(a.buf) - 2
    a.call('PRINT')

    a.label('HALT')
    a.jr('HALT')

    a.label('PRINT')
    a.b(0x7E, 0xB7)          # LD A,(HL) / OR A
    a.jr('PRINT_DONE', 'Z')
    a.b(0x12, 0x23, 0x13)    # LD (DE),A / INC HL / INC DE
    a.jr('PRINT')
    a.label('PRINT_DONE')
    a.b(0xC9)                # RET

    a.label('BANNER')
    a.db(SYNTHETIC_BANNER)
    a.b(0x00)
    a.label('LISTING')
    a.db(SYNTHETIC_LISTING)
    a.b(0x00)

    code = bytearray(a.finish())
    code[banner_fix:banner_fix + 2] = a.labels['BANNER'].to_bytes(2, 'little')
    code[listing_fix:listing_fix + 2] = a.labels['LISTING'].to_bytes(2, 'little')
    return bytes(code).ljust(128, b'\x00')


BOOT_ROM = _build_boot_rom()
MODEL2_BOOT_SECTOR = _build_boot_sector()


def make_synthetic_boot_disk():
    """Build an 8" mixed-density DMK with the synthetic boot sector in track 0."""
    return make_model2_dmk({(0, 1): MODEL2_BOOT_SECTOR})
