# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Clean-room Model 4 boot ROM and synthetic disk bootstrap.

This module builds a small 14K Z80 ROM from hand-written bytes.  It is not
Tandy code and contains no proprietary strings: it selects OPREG map 0 with
80-column video, clears both 1K VRAM pages, prints a short monitor banner and
accepts ``DIR`` or ``B`` (boot the mounted synthetic disk).  ``B`` performs a
minimal WD1793 restore/read-sector sequence, loads track 0 sector 1 at
``0x4300`` and jumps to it, so ``machine.minidos.BOOT_SECTOR`` can run without
the preserved ROM.  [S for the hardware law, C for the WD1793 register bits]

The small two-pass assembler from :mod:`machine.minidos` is reused so all
branch targets remain reviewable source-level labels.
"""
from machine.minidos import _Asm
from machine.model4 import ROM_SIZE

BUFFER = 0x4400
SCREEN = 0x3C00
BOOT_LOAD = 0x4300


class _M4Asm(_Asm):
    """The MINIDOS opcode subset plus the Model 4 monitor instructions."""

    def di(self) -> None:
        self.b(0xF3)

    def ld_sp_nn(self, value: int) -> None:
        self.b(0x31)
        self.word(value)

    def ld_a_n(self, value: int) -> None:
        self.b(0x3E, value)

    def ld_a_b(self) -> None:
        self.b(0x78)

    def ld_a_d(self) -> None:
        self.b(0x7A)

    def ld_a_mem_hl(self) -> None:
        self.b(0x7E)

    def ld_mem_hl_a(self) -> None:
        self.b(0x77)

    def ld_h_a(self) -> None:
        self.b(0x67)

    def ld_l_e(self) -> None:
        self.b(0x6B)

    def ld_mem_de_a(self) -> None:
        self.b(0x12)

    def and_n(self, value: int) -> None:
        self.b(0xE6, value)

    def add_n(self, value: int) -> None:
        self.b(0xC6, value)

    def cp_n(self, value: int) -> None:
        self.b(0xFE, value)

    def or_a(self) -> None:
        self.b(0xB7)

    def xor_a(self) -> None:
        self.b(0xAF)

    def inc_hl(self) -> None:
        self.b(0x23)

    def inc_de(self) -> None:
        self.b(0x13)

    def dec_bc(self) -> None:
        self.b(0x0B)

    def out_a_n(self, port: int) -> None:
        self.b(0xD3, port)

    def in_a_n(self, port: int) -> None:
        self.b(0xDB, port)

    def push_af(self) -> None:
        self.b(0xF5)

    def pop_af(self) -> None:
        self.b(0xF1)

    def ret(self) -> None:
        self.b(0xC9)

    def djnz(self, target: str) -> None:
        self.b(0x10)
        pos = len(self.buf)
        self.b(0)
        self.fixups.append(('jr', target, pos))


def _build_rom() -> bytes:
    a = _M4Asm(0)
    a.jp('START')

    # Reset: keep ROM mapped in map 0, enable the 80x24 latch and use RAM well
    # above the 0x4300 disk-load buffer for the stack.
    a.label('START')
    a.di()
    a.ld_sp_nn(0x7FFF)
    a.call('CLEAR_BOTH')

    strings = []

    def print_at(row: int, text: bytes) -> None:
        a.ld_de_nn(row * 80)
        a.ld_hl_nn(0)                   # patched after finish()
        strings.append((len(a.buf) - 2, text))
        a.call('PRINT_AT')

    print_at(2, b'TRS-80 MODEL 4 SYNTHETIC ROM\0')
    print_at(3, b'CLEAN-ROOM BOOT MONITOR - 80x24\0')
    print_at(5, b'COMMANDS: DIR, B (BOOT DISK)\0')

    # -- command loop -------------------------------------------------------
    a.label('PROMPT')
    print_at(23, b'>\0')
    a.ld_hl_nn(BUFFER)
    a.b(0x06, 0x00)                     # LD B,0 (command length)

    a.label('KEYLOOP')
    a.call('GETKEY')
    a.or_a()
    a.jr('KEYLOOP', 'Z')
    a.cp_n(0x0D)
    a.jr('ENTER', 'Z')
    a.ld_mem_hl_a()
    a.inc_hl()
    a.b(0x04)                           # INC B
    a.ld_a_b()
    a.cp_n(4)
    a.jr('KEYLOOP', 'NZ')

    a.label('ENTER')
    a.ld_a_b()
    a.cp_n(1)
    a.jr('CHECK_DIR', 'NZ')
    a.ld_a_nn(BUFFER)                   # 'B' boots the synthetic disk
    a.cp_n(0x42)
    a.jp('BOOT_DISK', 'Z')
    a.jp('UNKNOWN')

    a.label('CHECK_DIR')
    a.cp_n(3)
    a.jr('UNKNOWN', 'NZ')
    a.ld_hl_nn(BUFFER)
    for expected in (0x44, 0x49, 0x52):  # DIR
        a.ld_a_mem_hl()
        a.cp_n(expected)
        a.jr('UNKNOWN', 'NZ')
        a.inc_hl()

    print_at(8, b'VOLUME: SYNTHETIC\0')
    print_at(9, b'FILE1    COM\0')
    print_at(10, b'FILE2    BAS\0')
    print_at(11, b'README   TXT\0')
    a.jp('PROMPT')

    a.label('UNKNOWN')
    print_at(21, b'?\0')
    a.jp('PROMPT')

    # -- PRINT_AT: HL = NUL-terminated text, DE = 0..2047 logical VRAM offset
    a.label('PRINT_AT')
    a.push_af()
    a.label('PRINT_LOOP')
    a.ld_a_mem_hl()
    a.or_a()
    a.jr('PRINT_DONE', 'Z')
    a.b(0xE5)                           # PUSH HL (PUTCHAR clobbers H/L)
    a.call('PUTCHAR')
    a.b(0xE1)                           # POP HL
    a.inc_hl()
    a.jp('PRINT_LOOP')
    a.label('PRINT_DONE')
    a.pop_af()
    a.ret()

    # -- PUTCHAR: A = byte, DE = logical offset; DE is incremented ----------
    # Bit 10 of the logical offset selects the second 1K page; map 0 keeps
    # the ROM visible while OPREG bit 7 swaps the CPU-visible 1K page.
    a.label('PUTCHAR')
    a.push_af()
    a.ld_a_d()
    a.and_n(0x04)
    a.ld_a_n(0x04)
    a.jr('PUT_PAGE', 'Z')
    a.ld_a_n(0x84)
    a.label('PUT_PAGE')
    a.out_a_n(0x84)
    a.pop_af()
    a.push_af()
    a.ld_a_d()
    a.and_n(0x03)
    a.add_n(0x3C)
    a.ld_h_a()
    a.ld_l_e()
    a.pop_af()
    a.ld_mem_hl_a()
    a.inc_de()
    a.ret()

    # -- clear both 1K pages ------------------------------------------------
    a.label('CLEAR_BOTH')
    a.ld_a_n(0x04)
    a.out_a_n(0x84)
    a.call('CLEAR_PAGE')
    a.ld_a_n(0x84)
    a.out_a_n(0x84)
    a.call('CLEAR_PAGE')
    a.ld_a_n(0x04)
    a.out_a_n(0x84)
    a.ret()

    a.label('CLEAR_PAGE')
    a.ld_hl_nn(SCREEN)
    a.ld_bc_nn(0x0400)
    a.label('CLS_LOOP')
    a.b(0x36, 0x20)                     # LD (HL),' '
    a.inc_hl()
    a.dec_bc()
    a.ld_a_b()
    a.or_a()
    a.jr('CLS_LOOP', 'NZ')
    a.ret()

    # -- GETKEY: poll B/D/I/R/ENTER, wait for release, return ASCII --------
    a.label('GETKEY')
    keys = (
        (0x3801, 0x04, 0x42, 'REL_B'),
        (0x3801, 0x10, 0x44, 'REL_D'),
        (0x3802, 0x02, 0x49, 'REL_I'),
        (0x3804, 0x04, 0x52, 'REL_R'),
        (0x3840, 0x01, 0x0D, 'REL_ENTER'),
    )
    for addr, mask, _, label in keys:
        a.ld_a_nn(addr)
        a.and_n(mask)
        a.jr(label, 'NZ')
    a.xor_a()
    a.ret()
    for addr, mask, code, label in keys:
        a.label(label)
        a.ld_a_nn(addr)
        a.and_n(mask)
        a.jr(label, 'NZ')
        a.ld_a_n(code)
        a.ret()

    # -- BOOT_DISK: minimal clean-room WD1793 read-sector bootstrap ---------
    a.label('BOOT_DISK')
    a.call('CLEAR_BOTH')
    a.ld_a_n(0x81)                      # drive 0, MFM, side 0
    a.out_a_n(0xF4)
    a.ld_a_n(0x00)                      # restore (step rate 0)
    a.out_a_n(0xF0)
    a.label('WAIT_RESTORE')
    a.in_a_n(0xF0)
    a.and_n(0x01)
    a.jr('WAIT_RESTORE', 'NZ')

    a.xor_a()
    a.out_a_n(0xF1)                     # track 0
    a.ld_a_n(1)
    a.out_a_n(0xF2)                     # sector 1
    a.ld_a_n(0x80)                      # read sector, single record
    a.out_a_n(0xF0)

    a.label('WAIT_DRQ')
    a.in_a_n(0xF0)
    a.and_n(0x02)
    a.jr('WAIT_DRQ', 'Z')

    a.ld_hl_nn(BOOT_LOAD)
    a.b(0x06, 0x00)                     # LD B,0 => 256 bytes
    a.label('READ_LOOP')
    a.in_a_n(0xF3)
    a.ld_mem_hl_a()
    a.inc_hl()
    a.djnz('READ_LOOP')
    a.b(0xC3)                           # JP BOOT_LOAD
    a.word(BOOT_LOAD)

    code = bytearray(a.finish())

    # Each print_at call stored its LD HL,nn operand slot.  Append the strings
    # once, then point every slot at its matching string address.
    data_start = len(code)
    offsets = []
    for _, text in strings:
        offsets.append(data_start)
        code.extend(text)
        data_start += len(text)
    for (pos, _), addr in zip(strings, offsets):
        code[pos:pos + 2] = bytes((addr & 0xFF, addr >> 8))

    if len(code) > ROM_SIZE:
        raise ValueError(f"synthetic Model 4 ROM is {len(code)} bytes")
    return bytes(code).ljust(ROM_SIZE, b'\xFF')


BOOT_ROM = _build_rom()


def _build_synthetic_boot_sector() -> bytes:
    """A 256-byte 80-column boot sector loaded by the ROM's ``B`` command."""
    a = _M4Asm(0x4300)
    strings: list[tuple[int, bytes]] = []

    def print_at(addr: int, text: bytes) -> None:
        a.ld_de_nn(addr)
        a.ld_hl_nn(0)                   # patched after finish()
        strings.append((len(a.buf) - 2, text))
        a.call('PRINT_AT')

    print_at(0x3CA0, b'MODEL 4 SYNTHETIC DISK\0')   # row 2
    print_at(0x3D90, b'>\0')                       # row 5

    a.ld_hl_nn(BUFFER)
    a.b(0x06, 0x00)                     # LD B,0
    a.label('KEYLOOP')
    a.call('GETKEY')
    a.or_a()
    a.jr('KEYLOOP', 'Z')
    a.cp_n(0x0D)
    a.jr('ENTER', 'Z')
    a.ld_mem_hl_a()
    a.inc_hl()
    a.b(0x04)                           # INC B
    a.ld_a_b()
    a.cp_n(4)
    a.jr('KEYLOOP', 'NZ')

    a.label('ENTER')
    a.ld_a_b()
    a.cp_n(3)
    a.jr('UNKNOWN', 'NZ')
    a.ld_hl_nn(BUFFER)
    for expected in (0x44, 0x49, 0x52):  # DIR
        a.ld_a_mem_hl()
        a.cp_n(expected)
        a.jr('UNKNOWN', 'NZ')
        a.inc_hl()
    print_at(0x3E30, b'DIR: SYNTHETIC\0')
    print_at(0x3E80, b'FILE1    COM\0')
    a.jp('PROMPT')
    a.label('UNKNOWN')
    print_at(0x3ED0, b'?\0')
    a.label('PROMPT')
    a.jp('KEYLOOP')

    # -- PRINT_AT: HL = NUL-terminated text, DE = absolute VRAM address -----
    a.label('PRINT_AT')
    a.ld_a_mem_hl()
    a.or_a()
    a.jr('PRINT_DONE', 'Z')
    a.ld_mem_de_a()
    a.inc_de()
    a.inc_hl()
    a.jp('PRINT_AT')
    a.label('PRINT_DONE')
    a.ret()

    # -- GETKEY: same matrix poll as the ROM, without the BOOT key ----------
    a.label('GETKEY')
    keys = (
        (0x3801, 0x10, 0x44, 'REL_D'),
        (0x3802, 0x02, 0x49, 'REL_I'),
        (0x3804, 0x04, 0x52, 'REL_R'),
        (0x3840, 0x01, 0x0D, 'REL_ENTER'),
    )
    for addr, mask, _, label in keys:
        a.ld_a_nn(addr)
        a.and_n(mask)
        a.jr(label, 'NZ')
    a.xor_a()
    a.ret()
    for addr, mask, code, label in keys:
        a.label(label)
        a.ld_a_nn(addr)
        a.and_n(mask)
        a.jr(label, 'NZ')
        a.ld_a_n(code)
        a.ret()

    code = bytearray(a.finish())
    data_start = 0x4300 + len(code)
    offsets = []
    for _, text in strings:
        offsets.append(data_start)
        code.extend(text)
        data_start += len(text)
    for (pos, _), addr in zip(strings, offsets):
        code[pos:pos + 2] = bytes((addr & 0xFF, addr >> 8))

    if len(code) > 256:
        raise ValueError(f"synthetic Model 4 boot sector is {len(code)} bytes")
    return bytes(code).ljust(256, b'\0')


MODEL4_BOOT_SECTOR = _build_synthetic_boot_sector()


def make_model4_synthetic_disk():
    """Return a synthetic JV3 disk for the clean-room Model 4 ROM."""
    from machine.disk import make_jv3
    volume = b'VOLUME: SYNTHETIC M4\0'.ljust(256, b'\0')
    return make_jv3({
        (0, 1): MODEL4_BOOT_SECTOR,
        (0, 2): volume,
    }, tracks=35, sides=2, density=1)
