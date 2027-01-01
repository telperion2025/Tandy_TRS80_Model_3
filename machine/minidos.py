# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""A tiny synthetic DOS boot sector for Stage 4 acceptance tests.

This is deliberately *not* TRSDOS/LDOS/NEWDOS code.  It is a clean, 256-byte
Z80 program placed in track 0 sector 1 of a synthetic JV3 disk.  The real
Model III ROM performs its disk-present probe, restores drive 0, waits for
index pulses, reads that sector into 0x4300 and jumps to it through the NMI
completion vector at 0x4049.  The program clears the screen, prints a banner,
accepts ``DIR`` from the keyboard and prints a synthetic directory listing.

The bytes below are assembled by the small two-pass helper in this module so
the branch targets stay reviewable; no proprietary boot ROM or DOS image is
embedded.  [S for hardware behaviour, C for the ROM boot path]
"""
from machine.disk import make_jv3

VRAM = 0x3C00
CURSOR = 0x441E
BUFFER = 0x4420

_JR = {None: 0x18, 'NZ': 0x20, 'Z': 0x28, 'NC': 0x30, 'C': 0x38}
_JP = {None: 0xC3, 'NZ': 0xC2, 'Z': 0xCA, 'NC': 0xD2, 'C': 0xDA}


class _Asm:
    """Two-pass assembler for the small opcode subset used here."""

    def __init__(self, origin: int):
        self.origin = origin
        self.buf = bytearray()
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple[str, str, int]] = []

    @property
    def here(self) -> int:
        return self.origin + len(self.buf)

    def label(self, name: str) -> None:
        self.labels[name] = self.here

    def b(self, *values: int) -> None:
        self.buf.extend(v & 0xFF for v in values)

    def word(self, value: int) -> None:
        self.b(value & 0xFF, value >> 8)

    def db(self, text: bytes) -> None:
        self.b(*text)

    def jp(self, target: str, cond=None) -> None:
        self.b(_JP[cond])
        pos = len(self.buf)
        self.b(0, 0)
        self.fixups.append(('16', target, pos))

    def call(self, target: str) -> None:
        self.b(0xCD)
        pos = len(self.buf)
        self.b(0, 0)
        self.fixups.append(('16', target, pos))

    def jr(self, target: str, cond=None) -> None:
        self.b(_JR[cond])
        pos = len(self.buf)
        self.b(0)
        self.fixups.append(('jr', target, pos))

    def ld_a_nn(self, addr: int) -> None:
        self.b(0x3A)
        self.word(addr)

    def ld_bc_nn(self, value: int) -> None:
        self.b(0x01)
        self.word(value)

    def ld_de_nn(self, value: int) -> None:
        self.b(0x11)
        self.word(value)

    def ld_hl_nn(self, value: int) -> None:
        self.b(0x21)
        self.word(value)

    def ld_de_mem(self, addr: int) -> None:
        self.b(0xED, 0x5B)
        self.word(addr)

    def ld_mem_de(self, addr: int) -> None:
        self.b(0xED, 0x53)
        self.word(addr)

    def ld_hl_mem(self, addr: int) -> None:
        self.b(0x2A)
        self.word(addr)

    def ld_mem_hl(self, addr: int) -> None:
        self.b(0x22)
        self.word(addr)

    def finish(self) -> bytes:
        for kind, target, pos in self.fixups:
            if target not in self.labels:
                raise KeyError(f"unresolved boot-sector label {target}")
            addr = self.labels[target]
            if kind == '16':
                self.buf[pos:pos + 2] = bytes((addr & 0xFF, addr >> 8))
            else:
                offset = addr - (self.origin + pos + 1)
                if not -128 <= offset <= 127:
                    raise ValueError(f"JR {target} out of range: {offset}")
                self.buf[pos] = offset & 0xFF
        return bytes(self.buf)


def _build_boot_sector() -> bytes:
    a = _Asm(0x4300)

    # -- clear the 1K screen -------------------------------------------------
    a.ld_hl_nn(VRAM)
    a.ld_bc_nn(0x0400)
    a.label('CLS')
    a.b(0x3E, 0x20)                 # LD A,' '
    a.b(0x77)                       # LD (HL),A
    a.b(0x23)                       # INC HL
    a.b(0x0B)                       # DEC BC
    a.b(0x78, 0xB1)                 # LD A,B / OR C
    a.jr('CLS', 'NZ')

    a.ld_hl_nn(VRAM)
    a.ld_mem_hl(CURSOR)
    a.ld_hl_nn(a.labels['BANNER'] if 'BANNER' in a.labels else 0)
    # BANNER is emitted after the code; patch the literal below in finish().
    banner_literal = len(a.buf) - 2
    a.call('PRINT')

    # -- command prompt ------------------------------------------------------
    a.label('PROMPT')
    a.ld_hl_nn(0)                   # patched to PROMPT_TXT
    prompt_literal = len(a.buf) - 2
    a.call('PRINT')
    a.ld_hl_nn(BUFFER)
    a.b(0x06, 0x00)                 # LD B,0  (buffer length)

    a.label('KEYLOOP')
    a.call('GETKEY')
    a.b(0xB7)                       # OR A
    a.jr('KEYLOOP', 'Z')
    a.b(0xFE, 0x0D)                 # CP CR
    a.jr('ENTER', 'Z')
    a.b(0x77, 0x23, 0x04)           # LD (HL),A / INC HL / INC B
    a.b(0x78, 0xFE, 0x08)           # LD A,B / CP 8
    a.jr('KEYLOOP', 'NZ')

    a.label('ENTER')
    a.b(0x78, 0xFE, 0x03)           # LD A,B / CP 3
    a.jr('UNKNOWN', 'NZ')
    a.ld_hl_nn(BUFFER)
    for expected, target in ((0x44, 'CHK_I'), (0x49, 'CHK_R')):
        a.b(0x7E, 0xFE, expected)   # LD A,(HL) / CP char
        a.jr('UNKNOWN', 'NZ')
        a.b(0x23)                   # INC HL
        if target == 'CHK_I':
            a.label(target)
    a.b(0x7E, 0xFE, 0x52)           # LD A,(HL) / CP 'R'
    a.jr('UNKNOWN', 'NZ')
    a.ld_hl_nn(0)                   # patched to NL
    nl_literal = len(a.buf) - 2
    a.call('PRINT')
    a.ld_hl_nn(0)                   # patched to DIRTXT
    dir_literal = len(a.buf) - 2
    a.call('PRINT')
    a.jp('PROMPT')

    a.label('UNKNOWN')
    a.ld_hl_nn(0)                   # patched to QMARK
    q_literal = len(a.buf) - 2
    a.call('PRINT')
    a.jp('PROMPT')

    # -- PRINT: HL = NUL-terminated text; '\n' advances one VRAM row ---------
    a.label('PRINT')
    a.b(0xE5)                       # PUSH HL
    a.ld_de_mem(CURSOR)
    a.label('PRINT_LOOP')
    a.b(0x7E)                       # LD A,(HL)
    a.b(0xB7)                       # OR A
    a.jr('PRINT_DONE', 'Z')
    a.b(0xFE, 0x0A)                 # CP LF
    a.jr('PRINT_CHAR', 'NZ')
    a.b(0x7B, 0xE6, 0xC0)           # LD A,E / AND 0xC0
    a.b(0xC6, 0x40)                 # ADD A,64
    a.b(0x5F, 0x23)                 # LD E,A / INC HL (past the LF)
    a.jr('PRINT_LOOP', 'NC')
    a.b(0x14)                       # INC D
    a.jp('PRINT_LOOP')
    a.label('PRINT_CHAR')
    a.b(0x12, 0x13, 0x23)           # LD (DE),A / INC DE / INC HL
    a.jp('PRINT_LOOP')
    a.label('PRINT_DONE')
    a.ld_mem_de(CURSOR)
    a.b(0xE1, 0xC9)                 # POP HL / RET

    # -- GETKEY: poll the four keys used by the acceptance test -------------
    # D = 0x3801 bit 4, I = 0x3802 bit 1, R = 0x3804 bit 2,
    # ENTER = 0x3840 bit 0.  Each key is released before its code is returned.
    a.label('GETKEY')
    for addr, mask, wait in ((0x3801, 0x10, 'REL_D'),
                             (0x3802, 0x02, 'REL_I'),
                             (0x3804, 0x04, 'REL_R'),
                             (0x3840, 0x01, 'REL_ENTER')):
        a.ld_a_nn(addr)
        a.b(0xE6, mask)
        a.jr(wait, 'NZ')
    a.b(0xAF, 0xC9)                 # XOR A / RET  (no key)

    for addr, mask, code, label in ((0x3801, 0x10, 0x44, 'REL_D'),
                                    (0x3802, 0x02, 0x49, 'REL_I'),
                                    (0x3804, 0x04, 0x52, 'REL_R'),
                                    (0x3840, 0x01, 0x0D, 'REL_ENTER')):
        a.label(label)
        a.ld_a_nn(addr)
        a.b(0xE6, mask)
        a.jr(label, 'NZ')
        a.b(0x3E, code, 0xC9)       # LD A,code / RET

    # -- data ----------------------------------------------------------------
    a.label('BANNER')
    banner = b'MINIDOS\nSYNTHETIC DISK\n\0'
    a.db(banner)
    a.label('PROMPT_TXT')
    a.db(b'>\0')
    a.label('NL')
    a.db(b'\n\0')
    a.label('DIRTXT')
    a.db(b'DIR: SYNTH\n\0')
    a.label('QMARK')
    a.db(b'?\n\0')

    code = bytearray(a.finish())
    # The label addresses were final only after finish(); patch the five
    # LD HL,nn literals that pointed forward at strings.
    for pos, name in ((banner_literal, 'BANNER'),
                      (prompt_literal, 'PROMPT_TXT'),
                      (nl_literal, 'NL'),
                      (dir_literal, 'DIRTXT'),
                      (q_literal, 'QMARK')):
        addr = a.labels[name]
        code[pos:pos + 2] = bytes((addr & 0xFF, addr >> 8))

    if len(code) > 256:
        raise ValueError(f"synthetic boot sector is {len(code)} bytes")
    return bytes(code).ljust(256, b'\0')


BOOT_SECTOR = _build_boot_sector()


def make_minidos_disk():
    """Return a synthetic double-density JV3 boot disk."""
    return make_jv3({
        (0, 1): BOOT_SECTOR,
        (0, 2): b'VOLUME: SYNTHETIC\0'.ljust(256, b'\0'),
    }, tracks=35, sides=2, density=1)
