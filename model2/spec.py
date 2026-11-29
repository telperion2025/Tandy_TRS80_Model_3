"""Model II constants.  Confidence marks follow the house spec style.

Nothing here changes the Z80 core; a different clock is expressed only in the
machine scheduler.  Port/memory facts are from
``docs/trs80-model-2/port-tables.md``.
"""
# [C] 8 MHz master divided to 4 MHz for normal operation.
CPU_HZ = 4_000_000

# [S] 60 Hz raster frame budget; the RTC is /2 from VSYNC (30 Hz) [C].
FRAME_HZ = 60
RTC_HZ = 30
T_PER_FRAME = CPU_HZ // FRAME_HZ  # 66,666 at 4 MHz / 60 Hz
T_PER_RTC = CPU_HZ // RTC_HZ      # 133,333 at 4 MHz / 30 Hz

ADDRESS_SPACE = 0x10000
ROM_SIZE = 0x800       # [C] 2K boot strap, decoded over a 4K window
ROM_WINDOW = 0x1000    # [C] 0000-0FFF while 0xF9 D0 = 1
VRAM_SIZE = 0x800      # [C] 2K video RAM
VRAM_BASE = 0xF800     # [C] overlay window when 0xFF D7 = 1
VRAM_WIDTH = 80        # [C] 80-column mode
VRAM_HEIGHT = 24       # [C] 24 rows
# [S] TRSDOS 2.0 places the live screen at CPU FD00, i.e. VRAM offset 0x500.
# The CRTC start-address registers stay zero, so the text view uses this
# stable bias rather than trying to infer an origin from stale VRAM contents.
VRAM_DISPLAY_ORIGIN = 0x500

# [C] The character generator has 128 glyphs addressed by seven bits; VRAM
# D7 is a reverse-video flag, not another glyph address.  Codes 0..30 are the
# forms-drawing glyphs and 0x1F is an arrow; setting D7 gives the reverse
# video mirrors at 0x80..0x9F [C per TRM video module p.82 and MAME's
# crtc_update_row].  BOX_* name the historical 0x80..0x9E forms subset.
FORM_START = 0x00
FORM_END = 0x1F
BOX_START = 0x80
BOX_END = 0x9E
FORM_HIGH_START = 0x80
FORM_HIGH_END = 0x9F

# Port assignments [C per TRM].
PORT_CTC_BASE = 0xF0
PORT_CTC_CHANNELS = 4
PORT_DMA = 0xF8
PORT_ROM_ENABLE = 0xF9
PORT_FDC_STATUS = 0xE0
PORT_FDC_PIO_A_CONTROL = 0xE2
PORT_FDC_PIO_B_CONTROL = 0xE3
PORT_FDC_COMMAND = 0xE4
PORT_FDC_TRACK = 0xE5
PORT_FDC_SECTOR = 0xE6
PORT_FDC_DATA = 0xE7
PORT_FDC_DRIVE = 0xEF
PORT_KEYBOARD_CRTC = 0xFC
PORT_CRTC_DATA = 0xFD
PORT_RTC_CLEAR = 0xFE
PORT_STATUS_BANK = 0xFF
