"""Stand-ins for the area mode's input by kind and the overlay's answer to ``hands`` busy."""


class StillDesk:
    """A desk nobody touches: the pointer stays put, no key, wheel or other button, the left button up."""

    def __init__(self, at=(300.0, 200.0)):
        self.at = at

    def pointer(self):
        return self.at

    def since(self, kind):
        return 1e9

    def left_down(self):
        return False


async def overlay_ready(agreement, seconds):
    return None


def overlay_freed(agreement):
    return None
