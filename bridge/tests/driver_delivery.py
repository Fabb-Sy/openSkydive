"""How the computer-use driver (8f79c0b) delivers a read on one connection, for stand-in desktops.

From its own contract test, tests/regression/compatibility/test_mcp_default_diff_delivery.py
(test_plain_stdio_client_gets_diffs_across_calls_and_between_writes), and its renderer
(interaction/read/presentation/rendering/document/formatting.py, delivery/diff/pipeline.py):

* the first read of a scope on a connection is delivered whole ("Tree: full");
* a later read is delivered against what the connection was last given of that scope: only the
  header and "Tree: unchanged" when nothing changed, or "Tree: diff" and the changed lines;
* ``full=True`` delivers the whole tree again, and it becomes the new base;
* an action's reply is its receipt ("Action [dispatched]: ...") followed by the observation the
  driver makes after the write, delivered the same way, which also becomes the new base.

The changed lines are written here as "~" and the line; the real diff marks them in its own way.
What matters for the code under test is that neither a diff nor "unchanged" holds the whole tree.
"""

FULL = "Tree: full"


def split(tree: str) -> tuple[str, str]:
    """The header (the lines before "Tree: full") and the body after it."""
    head, marker, body = tree.partition(FULL + "\n")
    return (head, body) if marker else ("", tree)


class Delivery:
    def __init__(self):
        self.base: str | None = None  # the body the connection was last given
        self.actions = 0

    def deliver(self, tree: str, *, full: bool = False) -> str:
        head, body = split(tree)
        base, self.base = self.base, body
        if full or base is None:
            return tree
        if body == base:
            return head + "Tree: unchanged\n"
        old = set(base.splitlines())
        changed = [line for line in body.splitlines() if line not in old]
        return head + "Tree: diff\n" + "".join(f"~{line.strip()}\n" for line in changed)

    def read(self, code: str, tree: str) -> str:
        return self.deliver(tree, full="full=True" in code.replace(" ", ""))

    def receipt(self, target: str, verb: str, tree: str) -> str:
        """An action's reply: the receipt, then the observation after the write."""
        self.actions += 1
        return f"Action [dispatched]: #{self.actions} Window 0 {target} / {verb}.\n" + self.deliver(tree)
