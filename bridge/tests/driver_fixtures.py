"""Trees the driver at 8f79c0b wrote on a real desktop (tests/fixtures/driver-8f79c0b), for the stand-ins."""

from pathlib import Path

FOLDER = Path(__file__).parent / "fixtures" / "driver-8f79c0b"
LRM = "‎"  # the driver writes it before a value read right to left or left to right


def text(name: str) -> str:
    return (FOLDER / name).read_text(encoding="utf-8")


CALCULATOR = text("calculator.txt")
CHROME_FORM = text("chrome_form.txt")
_DISPLAY = f"4 text {LRM}0\n"
assert CALCULATOR.count(_DISPLAY) == 1

# Calculator's keys in calculator.txt: number, the words after it.
CALC_KEYS = {"AC": (6, "button 全部清除"), "7": (9, "button 7"), "8": (10, "button 8"), "9": (11, "button 9"),
             "x": (12, "button 乘"), "1": (17, "button 1"), "2": (18, "button 2"), "+": (20, "button 加"),
             "0": (22, "button 0"), "=": (24, "button 等于")}


def calculator(display: str = "0") -> str:
    """calculator.txt with the display showing ``display``."""
    return CALCULATOR.replace(_DISPLAY, f"4 text {LRM}{display}\n")


def split(tree: str) -> tuple[str, str]:
    """The header (up to and with "Tree: full") and the rest."""
    head, marker, body = tree.partition("Tree: full\n")
    return head + marker, body
