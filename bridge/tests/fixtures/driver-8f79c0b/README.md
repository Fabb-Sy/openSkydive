# What the computer-use driver at 8f79c0b wrote on a real desktop

Each file is one reply of the driver, as it was, with only the app instance's id replaced by zeros.
The stand-in desktops in the tests build their trees from these; they are not written by hand.

- `calculator.txt`: Calculator (macOS 26, Chinese), read in the background with `read(view="tree")`
  through the bridge's own driver connection (`ComputerUseDesktop`), 2026-12-16 16:17, the first read
  of it on that connection, so the whole tree. The display is `4 text ‎0`: a U+200E before the value
  and no quotes.
- `calculator_typing.txt`: Calculator while a sum is typed, as run_plan's report wrote it after the
  steps AC, 1, x, 7 (QA plan_check, 2026-12-16 20:28): the display shows the whole sum,
  `4 text ‎1‎×‎7`, a U+200E before each number and operator, and AC has become 清除 (C).
- `chrome_form.txt`: the QA suite's local test form ("Planner test page", served on 127.0.0.1) in a
  Chrome window, as the default agent's first read of it, 2026-12-16 08:58 (the bridge's run log of
  the form task). The image section after the tree is left out. Name and password fields share one
  line; the window header has no title (`Window 0: (main, current, reports input); window=0`).

The driver on this machine was cloned at 8f79c0b on 2026-12-16 00:40 and built at 00:42; it is the only
driver installed and its version did not change after that, so both are 8f79c0b's output.
Record new ones on a driver upgrade, and keep only the replies, never a user's own windows.
