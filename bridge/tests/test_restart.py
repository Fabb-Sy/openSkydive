"""An app that quit or restarted: the apps listed before a task's first call, and after a call meets it."""

from types import SimpleNamespace

from openskydive_bridge.restart import LIST_APPS, NOT_LISTED_NOTE, RESTART_NOTE, Refresher

STALE = "ComputerUseError: inspect [native request]: target process exited or changed"


def output(ok: bool, text: str):
    return SimpleNamespace(success=ok, data={"content": text}, error=None if ok else text)


class Driver:
    """A connection that remembers Calculator's old instance until the apps are listed."""

    def __init__(self, stale: bool = True, hangs: bool = False):
        self.stale = stale
        self.hangs = hangs
        self.calls: list[str] = []
        self.listed = 0

    async def call(self, name, inputs):  # the toolkit's call, as the model's computer_use reaches it
        self.calls.append(inputs["code"])
        return output(False, STALE) if self.stale else output(True, "Tree: full\n4 text ‎0")

    async def connection_call(self, name, inputs):
        import asyncio

        assert inputs["code"] == LIST_APPS
        if self.hangs:
            await asyncio.sleep(60)
        self.listed += 1
        self.stale = False
        return SimpleNamespace(isError=False, content=[])


class Looks:
    """The part of the Authorizer the bridge's own listing uses."""

    def __init__(self, refuse=None):
        self.refuse = refuse
        self.asked: list[str] = []

    async def may_look(self, code):
        self.asked.append(code)
        return self.refuse


def refresher(driver, looks=None, marks=None):
    looks = looks or Looks()
    marks = [] if marks is None else marks
    return Refresher(driver.call, driver.connection_call, lambda: looks,
                     lambda event, **fields: marks.append((event, fields)))


async def test_the_apps_are_listed_before_the_first_call_of_each_task_only():
    driver = Driver()
    r = refresher(driver)
    await r.before_call()
    await r.before_call()
    first = await r.call("computer_use", {"title": "Read", "code": 'computer.app("Calculator").read()'})
    assert first.success and driver.listed == 1
    r.started()
    await r.before_call()
    assert driver.listed == 2


async def test_a_call_that_meets_a_restarted_app_lists_the_apps_and_is_never_run_again():
    """(review 4, item 2) A read by name opens an app that is not running: after a task quit the app,
    reading it again would start it. So nothing is read again; the model is told."""
    for code in ('print(computer.app("Calculator").read().text)', 'computer.app("Calculator").element(9).click()'):
        driver, marks = Driver(), []
        out = await refresher(driver, marks=marks).call("computer_use", {"title": "x", "code": code})
        assert not out.success and out.data["content"].endswith(RESTART_NOTE)
        assert driver.calls == [code] and driver.listed == 1
        assert marks[0][0] == "apps_listed" and marks[0][1]["why"] == "after_restart" and "ms" in marks[0][1]


async def test_private_mode_lists_nothing_and_the_model_is_told():
    driver, marks = Driver(), []
    looks = Looks(refuse="Not run: Private mode shares only Calculator")
    r = refresher(driver, looks, marks)
    await r.before_call()
    out = await r.call("computer_use", {"title": "Read", "code": 'computer.app("Calculator").read()'})
    assert driver.listed == 0 and out.data["content"].endswith(NOT_LISTED_NOTE)
    assert ("apps_not_listed", {"why": "before_task"}) in marks


async def test_no_run_s_authorizer_lists_nothing():
    driver = Driver()
    r = Refresher(driver.call, driver.connection_call, lambda: (lambda title, code: None))
    await r.before_call()
    assert driver.listed == 0


async def test_a_listing_that_hangs_gives_up_after_its_own_timeout(monkeypatch):
    import openskydive_bridge.restart as restart

    monkeypatch.setattr(restart, "LIST_TIMEOUT", 0.05)
    driver, marks = Driver(hangs=True), []
    await refresher(driver, marks=marks).before_call()
    assert marks[0][0] == "apps_listed" and marks[0][1]["ok"] is False and marks[0][1]["timed_out"]


async def test_a_listing_that_times_out_is_not_cancelled_as_the_driver_resets_after_a_cancelled_call(monkeypatch):
    """(review 5, item 2) computer-use's connection resets the session after a cancelled call, which drops
    the model's variables and numbers the apps anew; a slow listing is left to finish instead."""
    import asyncio

    import openskydive_bridge.restart as restart

    monkeypatch.setattr(restart, "LIST_TIMEOUT", 0.02)
    finished, cancelled = [], []

    async def slow(name, inputs):
        try:
            await asyncio.sleep(0.1)
        except asyncio.CancelledError:
            cancelled.append(True)
            raise
        finished.append(True)
        return SimpleNamespace(isError=False, content=[])

    driver = Driver()
    r = Refresher(driver.call, slow, lambda: Looks())
    assert await r.list("before_task") is False
    await asyncio.sleep(0.15)
    assert finished == [True] and cancelled == []


async def test_other_tools_pass_through():
    driver = Driver()
    r = refresher(driver)

    async def route(name, inputs):
        return "routed"
    r._call = route
    assert await r.call("route_task", {}) == "routed" and driver.listed == 0


async def test_the_default_agent_s_toolkit_gets_the_same_refresh():
    """The default path's computer_use goes through its toolkit's call too (computer_use_agent's
    ComputerUseAgent keeps the toolkit as .toolkit)."""
    from openskydive_bridge.real_agent import RealAgent

    driver = Driver()
    toolkit = SimpleNamespace(call=driver.call, connection=SimpleNamespace(call=driver.connection_call))
    agent = RealAgent({})
    agent._authorize = Looks()
    agent._refresh_apps(toolkit)
    await agent._refresher.before_call()
    out = await toolkit.call("computer_use", {"title": "Read", "code": 'computer.app("Calculator").read()'})
    assert out.success and driver.listed == 1
