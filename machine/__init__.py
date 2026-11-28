"""TRS-80 Model III machine layer (boot, cassette, optional floppy)."""
from machine.model3 import Model3, load_rom          # noqa: F401
from machine.disk import load_image, make_jv3       # noqa: F401
