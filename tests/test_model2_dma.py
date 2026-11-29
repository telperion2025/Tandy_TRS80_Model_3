#!/usr/bin/env python3
"""Model II Z80 DMA acceptance: instruction stream, transfer, IM2 and FDC."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from model2.disk import make_model2_dmk                 # noqa: E402
from model2.machine import Model2                       # noqa: E402
from model2.spec import (                               # noqa: E402
    PORT_DMA, PORT_FDC_COMMAND, PORT_FDC_DATA, PORT_FDC_DRIVE,
    PORT_FDC_PIO_A_CONTROL, PORT_FDC_SECTOR, PORT_FDC_TRACK,
    PORT_ROM_ENABLE, PORT_STATUS_BANK,
)
from model2.dma import (                                # noqa: E402
    REG_BLOCK_L, REG_INT_CTRL, REG_INT_VECTOR, REG_PORTA_H, REG_PORTA_L,
    REG_PORTB_H, WR0, WR1, WR2, WR4, WR5,
)

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"{'PASS' if cond else 'FAIL'}  {name} {detail}".rstrip())
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def program(machine, stream):
    for value in stream:
        machine.bus.port_out(PORT_DMA, value)


def test_instruction_stream():
    print("Model II DMA instruction decode:")
    m = Model2(b'', fdc=True)
    dma = m.bus.dma
    check("FDC machine fits a DMA", dma is not None)
    # The byte stream traced from preserved TRSDOS-II: fixed memory source at
    # 0x172F, incrementing memory destination at 0x2100, block length 0x50
    # (0x51 actual bytes on the real Z80 DMA).
    program(m, [
        0x8B, 0xC3,
        0x7D, 0x2F, 0x17, 0x50, 0x00,
        0x24, 0x10,
        0xBD, 0x00, 0x21,
        0x10, 0xB0, 0x82,
        0xCF, 0xB3, 0xAF, 0x87,
    ])
    check("WR0 selects transfer from Port A", dma.regs[WR0] == 0x7D)
    check("Port A load address decoded",
          dma.regs[REG_PORTA_L] == 0x2F and dma.regs[REG_PORTA_H] == 0x17)
    check("block length decoded", dma.regs[REG_BLOCK_L] == 0x50)
    check("WR1/WR2 address modes decoded",
          dma.regs[WR1] == 0x24 and dma.regs[WR2] == 0x10)
    check("WR4 interrupt control decoded", dma.regs[REG_INT_CTRL] == 0x10)
    check("Port B high byte decoded", dma.regs[REG_PORTB_H] == 0x21)
    check("WR5 ready mode decoded", dma.regs[WR5] == 0x82)
    check("LOAD captured both ports and count",
          dma.address_a == 0x172F and dma.address_b == 0x2100 and
          dma.count == 0x51)
    check("FORCE READY and ENABLE DMA took effect",
          dma.force_ready and dma.enabled)
    m.bus.port_out(PORT_DMA, 0x83)
    check("WR6 disable stops DMA", not dma.enabled)


def test_memory_copy():
    print("Model II DMA memory-to-memory copy:")
    m = Model2(b'', fdc=True)
    m.bus.port_out(PORT_ROM_ENABLE, 0)
    payload = bytes((i * 7 + 3) & 0xFF for i in range(17))
    for offset, value in enumerate(payload):
        m.bus.ram[0x172F + offset] = value
    program(m, [
        0x7D, 0x2F, 0x17, 0x10, 0x00,  # Port A source, len 0x10
        0x14, 0x10,                    # A/B incrementing memory pointers
        0x82,                          # active-low RDY, byte transfers
        0xCF, 0xB3, 0x87,              # load, force ready, enable
    ])
    m.bus.tick(17 * 8)
    check("block copied to Port B destination",
          bytes(m.bus.ram[0x0000:0x0011]) == payload,
          bytes(m.bus.ram[0x0000:0x0011]).hex())
    check("source advanced through the payload", m.bus.dma.address_a == 0x1740,
          hex(m.bus.dma.address_a))
    check("end of block disabled DMA", not m.bus.dma.enabled)
    check("status reports end of block", not (m.bus.dma.status & 0x20),
          hex(m.bus.dma.status))


def test_im2_vector():
    print("Model II DMA IM2 vector:")
    m = Model2(b'', fdc=True)
    m.bus.ram[0x2000] = 0x5A
    program(m, [
        0x79, 0x00, 0x30, 0x01, 0x00,  # Port A destination at 0x3000, two bytes
        0x14,                          # Port A incrementing memory pointer
        0x20,                          # Port B fixed memory source
        0x9D, 0x00, 0x20, 0x32, 0xB0,  # WR4 -> B=0x2000, EOB vector mode
        0xA0,                          # WR3 interrupt enable
        0xCF, 0xB3, 0x87,              # load, force ready, enable
    ])
    m.bus.tick(2 * 8)
    check("DMA raised its IRQ", m.bus.dma_irq)
    check("CPU INT line follows DMA", m._int_pending())
    check("status port is not the IM2 vector",
          m.bus.port_in(PORT_STATUS_BANK) != 0xB4)
    vector = m.bus.port_in(0xFFFF)
    check("IM2 acknowledge returns status-modified vector",
          vector == 0xB4, hex(vector))
    check("acknowledge lowered the IRQ", not m.bus.dma_irq)


def test_fdc_pio_vector():
    print("Model II FDC PIO IM2 vector:")
    m = Model2(b'', fdc=True)
    # DIAG programs PIO Port A in bit-control mode: vector, mode, I/O
    # register, interrupt control word, then the active-high D0 mask.
    for value in (0xB2, 0xCF, 0xF7, 0xB7, 0xFE):
        m.bus.port_out(PORT_FDC_PIO_A_CONTROL, value)
    pio = m.bus.pio_a
    check("PIO vector decoded from control stream", pio.vector == 0xB2,
          hex(pio.vector))
    check("PIO bit-control mode decoded", pio.mode == pio.MODE_BIT_CONTROL)
    check("PIO INTRQ interrupt enabled", pio.ie)
    check("PIO mask selects INTRQ only", pio.mask == 0xFE and pio.ior == 0xF7)

    m.bus.fdc_intrq()
    check("INTRQ raises the PIO INT line", m.bus.pio_irq and
          m._int_pending())
    check("FDC vector wins after DMA", m.bus.port_in(0xFFFF) == 0xB2)
    check("ack clears pending but holds INT off", not m.bus.pio_irq and
          pio.ius)

    m.bus.ram[0x8000:0x8002] = b'\xED\x4D'   # RETI
    m.cpu.pc, m.cpu.sp = 0x8000, 0x9000
    m.step()
    check("RETI ends interrupt-under-service", not pio.ius)

    m.bus.fdc_intrq_clear()
    check("INTRQ clear releases PIO match", not m.bus.fdc_irq and
          not pio.match and not m.bus.pio_irq)

    # TRSDOS reprograms the same vector register to 0xCE after DIAG.
    m.bus.port_out(PORT_FDC_PIO_A_CONTROL, 0xCE)
    check("PIO vector can be reprogrammed", pio.vector == 0xCE,
          hex(pio.vector))


def test_fdc_drq_source():
    print("Model II DMA FDC DRQ source:")
    m = Model2(b'', fdc=True)
    disk = make_model2_dmk({(0, sector): bytes(range(128))
                            for sector in range(1, 27)})
    m.mount_disk(0, disk)
    m.bus.port_out(PORT_FDC_DRIVE, 0x4E)
    m.bus.port_out(PORT_FDC_TRACK, 0)
    m.bus.port_out(PORT_FDC_SECTOR, 1)
    m.bus.port_out(PORT_FDC_COMMAND, 0x80)
    m.bus.tick(5000)
    # Port B is the fixed I/O source at E7; Port A is the incrementing memory
    # destination at 0x3000.  RDY comes from WD1791 DRQ via bus.tick().
    program(m, [
        0x79, 0x00, 0x30, 0x03, 0x00,  # B source; A=3000; four bytes (N-1)
        0x14,                          # Port A incrementing memory destination
        0x28,                          # Port B fixed I/O source
        0x8D, 0xE7, 0x00,              # WR4 -> Port B address 0x00E7
        0x8A,                          # active-high RDY from WD1791 DRQ
        0xCF, 0x87,                    # load and enable (no FORCE READY)
    ])
    m.bus.tick(4 * 8)
    check("DRQ-driven bytes landed in RAM",
          bytes(m.bus.ram[0x3000:0x3004]) == bytes(range(4)),
          bytes(m.bus.ram[0x3000:0x3004]).hex())
    check("DMA count completed", m.bus.dma.byte_counter == 4,
          str(m.bus.dma.byte_counter))


TESTS = {
    "stream": test_instruction_stream,
    "memory": test_memory_copy,
    "im2": test_im2_vector,
    "fdc-pio": test_fdc_pio_vector,
    "fdc": test_fdc_drq_source,
}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    names = argv or sorted(TESTS)
    for name in names:
        TESTS[name]()
    if FAILURES:
        print("\nFAILURES:")
        for failure in FAILURES:
            print(f"  {failure}")
        return 1
    print("\nALL MODEL II DMA CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
