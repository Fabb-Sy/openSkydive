"""The CUA desktop driver behind the executor's one-method seam."""

from __future__ import annotations

import os

# Executable of the driver process that posts our clicks; its pid is the source pid of
# every event we cause (see openskydive.executor.watch).
DRIVER_EXECUTABLE_SUFFIX = "/Jiuwen CUA.app/Contents/MacOS/computer-use-driver"


LINES_PER_PAGE = 10  # Action scroll amounts are lines; the driver scrolls in viewport pages


def _scroll_moves(dx: float, dy: float) -> list[tuple[str, float]]:
    moves = []
    if dy:
        moves.append(("down" if dy > 0 else "up", abs(dy) / LINES_PER_PAGE))
    if dx:
        moves.append(("right" if dx > 0 else "left", abs(dx) / LINES_PER_PAGE))
    return moves


# Where `openskydive setup ax-reader` puts the tree-read engine it builds (see README).
AX_READ_CACHE = os.path.expanduser("~/Library/Caches/openskydive/ax-read")


def _use_prebuilt_read_engine() -> None:
    """Accessibility-tree reads need the SDK's Rust engine (``_ax_read``), which fails to build
    without Rust at install time. ``OPENSKYDIVE_AX_READ_DIR`` may name the directory of a
    prebuilt ``_ax_read`` module of the same SDK version; otherwise the one built by
    ``openskydive setup ax-reader`` is used if present. It is then importable."""
    import computer_use.interaction.read.accessibility as acc

    if any(f.startswith("_ax_read.") and f.endswith(".so") for d in acc.__path__ for f in os.listdir(d)):
        return  # the install built it
    extra = os.environ.get("OPENSKYDIVE_AX_READ_DIR") or (AX_READ_CACHE if os.path.isdir(AX_READ_CACHE) else None)
    if extra:
        import computer_use.interaction.read.accessibility as acc

        if extra not in acc.__path__:
            acc.__path__.append(extra)


class CuaDriver:
    """One ``computer_use.Computer`` session kept alive for a whole run.

    The agent-pointer overlay is switched off (``COMPUTER_USE_POINTER=0`` before the session
    starts): with it on, 20-40% of closely spaced clicks stall for 260-500 ms.
    """

    def __init__(self):
        os.environ["COMPUTER_USE_POINTER"] = "0"
        from computer_use import Computer  # optional extra "cua"

        _use_prebuilt_read_engine()
        # Element numbers from app.read(view="tree") are bound to this session: planners that
        # put them in Action.element must read through this same object.
        self.computer = self._computer = Computer(allow_global_input=True)
        self._apps: dict[str, object] = {}

    def click(self, x: float, y: float) -> None:
        self._computer.click(at=(x, y))

    # -- step actions (Executor.execute) -------------------------------------------------

    def double_click(self, x: float, y: float) -> None:
        from computer_use import ClickOption

        self._computer.click(ClickOption(count=2), at=(x, y))

    def type_text(self, text: str) -> None:
        self._computer.type_text(text)

    def press_key(self, chord: str) -> None:
        self._computer.press_key(chord)

    def scroll(self, x: float, y: float, dx: float, dy: float) -> None:
        for direction, pages in _scroll_moves(dx, dy):
            self._computer.scroll(direction, at=(x, y), pages=pages)

    def drag(self, x0: float, y0: float, x1: float, y1: float) -> None:
        self._computer.drag((x0, y0), (x1, y1))

    def element_click(self, element: str, count: int) -> None:
        from computer_use import ClickOption

        self._element(element).click(ClickOption(count=count) if count != 1 else None)

    def element_type(self, element: str, text: str) -> None:
        # Element.type_text refuses web fields in Chrome ("Scoped Unicode typing is unavailable
        # for the selected local Web receiver"): focus the element, then type to the focus.
        self._element(element).focus()
        self._computer.type_text(text)

    def element_key(self, element: str, chord: str) -> None:
        self._element(element).press_key(chord)

    def _element(self, element: str):
        """``"<app selector>#<number>"``, e.g. ``"instance:8913748D-...:18#11"``: the selector
        from the first line of ``app.read(view="tree")`` text and the element's number there."""
        selector, sep, num = element.rpartition("#")
        if not sep or not selector or not num.isdigit():
            raise ValueError(f"element {element!r} is not '<app selector>#<number>'")
        return self.app_for(selector).element(int(num))

    def app_for(self, selector: str):
        """The one ``App`` object per selector that element actions use. Element numbers are only
        valid on the App object that read them, so observers must read through this one too."""
        app = self._apps.get(selector)
        if app is None:
            app = self._apps[selector] = self._computer.app(selector)
        return app

    def bind(self, selector: str, app) -> None:
        """Use ``app`` for element ids under ``selector``: for a tree whose header names no
        selector (an app with several windows), the run picks one for the App object it reads with."""
        self._apps[selector] = app

    def close(self) -> None:
        self._computer.close()

    def __enter__(self) -> "CuaDriver":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
