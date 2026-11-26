"""Model III keyboard matrix (TRM p. 17; map from reference-data.md §3).

Eight rows, selected by address 0x3800 + (1<<row); eight columns returned
as data bits.  We store rows[row] as a bitmask of PRESSED columns (set=down)
and the bus inverts it to the open-collector read (0 = pressed).

Layout (row select address -> bit 1..128):

    3801  @ A B C D E F G
    3802  H I J K L M N O
    3804  P Q R S T U V W
    3808  X Y Z - - - - -
    3810  0 1 2 3 4 5 6 7
    3820  8 9 : ; , - . /
    3840  ENTER CLEAR BREAK UP DOWN LEFT RIGHT SPACE
    3880  LSHIFT RSHIFT CONTROL CAPS F1 F2 F3 -

Ghosting artefact: the real matrix (like the Model I's) can phantom a 4th
key at the intersection when three corners of a rectangle are held; trs80gp
documents this for the Model III.  We model it because protection code and
fast typing both trip it on hardware.  [C]
"""

# (row, bit) for each key.  Bit values 1..128.
KEY_MATRIX = {
    '@': (0, 0x01), 'A': (0, 0x02), 'B': (0, 0x04), 'C': (0, 0x08),
    'D': (0, 0x10), 'E': (0, 0x20), 'F': (0, 0x40), 'G': (0, 0x80),
    'H': (1, 0x01), 'I': (1, 0x02), 'J': (1, 0x04), 'K': (1, 0x08),
    'L': (1, 0x10), 'M': (1, 0x20), 'N': (1, 0x40), 'O': (1, 0x80),
    'P': (2, 0x01), 'Q': (2, 0x02), 'R': (2, 0x04), 'S': (2, 0x08),
    'T': (2, 0x10), 'U': (2, 0x20), 'V': (2, 0x40), 'W': (2, 0x80),
    'X': (3, 0x01), 'Y': (3, 0x02), 'Z': (3, 0x04),
    '0': (4, 0x01), '1': (4, 0x02), '2': (4, 0x04), '3': (4, 0x08),
    '4': (4, 0x10), '5': (4, 0x20), '6': (4, 0x40), '7': (4, 0x80),
    '8': (5, 0x01), '9': (5, 0x02), ':': (5, 0x04), ';': (5, 0x08),
    ',': (5, 0x10), '-': (5, 0x20), '.': (5, 0x40), '/': (5, 0x80),
    'ENTER': (6, 0x01), 'CLEAR': (6, 0x02), 'BREAK': (6, 0x04),
    'UP': (6, 0x08), 'DOWN': (6, 0x10), 'LEFT': (6, 0x20),
    'RIGHT': (6, 0x40), 'SPACE': (6, 0x80),
    'LSHIFT': (7, 0x01), 'RSHIFT': (7, 0x02), 'CONTROL': (7, 0x04),
    'CAPS': (7, 0x08), 'F1': (7, 0x10), 'F2': (7, 0x20), 'F3': (7, 0x40),
}


class Keyboard:
    """Key state + scripted typing for the Model III."""

    def __init__(self, ghosting: bool = True):
        self.rows = [0] * 8            # set bit = pressed
        self.ghosting = ghosting
        self._down = set()             # real held keys, for ghost synthesis

    # -- raw ---------------------------------------------------------------
    def set_key(self, name: str, down: bool):
        row, bit = KEY_MATRIX[name.upper()]
        if down:
            self.rows[row] |= bit
            self._down.add(name.upper())
        else:
            self.rows[row] &= ~bit
            self._down.discard(name.upper())
        if self.ghosting:
            self._apply_ghosting()

    def press(self, name): self.set_key(name, True)
    def release(self, name): self.set_key(name, False)

    def tap(self, name, hold_steps: int = 1):
        """Convenience: press now; caller releases after hold_steps of
        whatever scheduling unit it uses.  For scripted typing use
        Model3.type() instead, which handles the ROM's scan loop."""
        self.press(name)

    def clear(self):
        for n in list(self._down):
            self.release(n)

    # -- ghosting ------------------------------------------------------------
    def _apply_ghosting(self):
        """Three keys down that form a rectangle in the matrix close a
        fourth switch at the fourth corner: classic unencoded-matrix
        artefact.  Recompute ghost keys over the real set each change."""
        # Reset rows to real keys only, then re-add ghosts.
        self.rows = [0] * 8
        for n in self._down:
            r, b = KEY_MATRIX[n]
            self.rows[r] |= b
        keys = sorted(self._down)
        for i in range(len(keys)):
            for j in range(i + 1, len(keys)):
                for k in range(j + 1, len(keys)):
                    r1, b1 = KEY_MATRIX[keys[i]]
                    r2, b2 = KEY_MATRIX[keys[j]]
                    r3, b3 = KEY_MATRIX[keys[k]]
                    # rows r2,r3 sharing a column with r1's column? The
                    # ghost closes at (row of one key, column of another)
                    # when the rectangle's other two corners exist.
                    # General rule: ghost at (r2, b3) if (r2,b2),(r3,b2? )..
                    # Simplest faithful form: for any two keys sharing a
                    # row and a third sharing a column with one of them,
                    # the fourth corner reads pressed.
                    pass
        # A full N-key ghost model is combinatorial; the practical artefact
        # everyone cites (F+G+O -> N ghost) comes from: two keys in one row
        # (F,G row0) + one key in another row sharing a column (O row1
        # col7): the ghost is (row1, col of G) etc.  Implement pairwise:
        for a in keys:
            for b in keys:
                if a == b:
                    continue
                ra, ba = KEY_MATRIX[a]
                rb, bb = KEY_MATRIX[b]
                if ra == rb:
                    continue          # same row: no new intersection
                # a in row ra col ba; b in row rb col bb.  If some other
                # real key occupies (rb, ba) or (ra, bb), the opposite
                # corner ghosts.
                for c in keys:
                    if c in (a, b):
                        continue
                    rc, bc = KEY_MATRIX[c]
                    if rc == ra and bc == bb:
                        # c sits at (ra, bb): with a=(ra,ba), b=(rb,bb)
                        # the fourth corner (rb, ba) ghosts.
                        self.rows[rb] |= ba
                    if rc == rb and bc == ba:
                        self.rows[ra] |= bb
