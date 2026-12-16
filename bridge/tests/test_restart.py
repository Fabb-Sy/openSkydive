"""An app that restarted: the apps listed before a task's first call, and a read that failed run again."""

from types import SimpleNamespace

from openskydive_bridge.restart import LIST_APPS, REREAD_NOTE, Refresher, reads_only

STALE = "ComputerUseError: inspect [native request]: target process exited or changed"


def output(ok: bool, text: str):
    return SimpleNamespace(success=ok, data={"content": text}, error=None if ok else text)


class Driver:
    """A connection that remembers Calculator's old instance until the apps are listed."""

    def __init__(self, stale: bool = True):
        self.stale = stale
        self.calls: list[str] = []
        self.listed = 0

    async def call(self, name, inputs):  # the toolkit's call, as the model's computer_use reaches it
        self.calls.append(inputs["code"])
        return output(False, STALE) if self.stale else output(True, "Tree: full\n4 text ‎0")

    async def connection_call(self, name, inputs):
        assert inputs["code"] == LIST_APPS
        self.listed += 1
        self.stale = False
        return SimpleNamespace(isError=False, content=[])


def refresher(driver, refuse=None, marks=None):
    async def authorize(title, code):
        return refuse
    marks = [] if marks is None else marks
    return Refresher(driver.call, driver.connection_call, lambda: authorize,
                     lambda event, **fields: marks.append((event, fields)))


async def test_the_apps_are_listed_before_the_first_call_of_each_task_only():
    driver = Driver()
    r = refresher(driver)
    first = await r.call("computer_use", {"title": "Read", "code": 'computer.app("Calculator").read()'})
    await r.call("computer_use", {"title": "Read", "code": 'computer.app("Calculator").read()'})
    assert first.success and driver.listed == 1
    r.started()
    await r.call("computer_use", {"title": "Read", "code": 'computer.app("Calculator").read()'})
    assert driver.listed == 2


async def test_a_read_of_an_app_that_restarted_is_run_once_more_after_listing_the_apps_and_says_so():
    driver, marks = Driver(stale=False), []
    r = refresher(driver, marks=marks)
    await r.call("computer_use", {"title": "Read", "code": "computer.list_windows(app_name='x')"})  # lists first
    driver.stale = True  # the app quits and opens again
    out = await r.call("computer_use", {"title": "Read", "code": 'print(computer.app("Calculator").read().text)'})
    assert out.success and out.data["content"].startswith(REREAD_NOTE)
    assert driver.listed == 2 and len(driver.calls) == 3
    assert ("reread_after_restart", {"ok": True}) in marks


async def test_a_call_that_acts_is_never_run_again():
    driver = Driver(stale=False)
    r = refresher(driver)
    await r.call("computer_use", {"title": "Read", "code": "computer.app('Calculator').read()"})
    driver.stale = True
    code = 'computer.app("Calculator").element(9).click()'
    out = await r.call("computer_use", {"title": "Press 7", "code": code})
    assert not out.success and driver.calls.count(code) == 1 and driver.listed == 1


async def test_private_mode_lists_nothing_and_the_model_meets_the_error_as_before():
    driver, marks = Driver(), []
    r = refresher(driver, refuse="Not run: Private mode shares only Calculator", marks=marks)
    out = await r.call("computer_use", {"title": "Read", "code": 'computer.app("Calculator").read()'})
    assert not out.success and driver.listed == 0 and len(driver.calls) == 1
    assert ("apps_not_listed", {"why": "before_task"}) in marks


async def test_other_tools_pass_through():
    driver = Driver()
    r = refresher(driver)
    calls = []

    async def route(name, inputs):
        calls.append(name)
        return "routed"
    r._call = route
    assert await r.call("route_task", {}) == "routed" and driver.listed == 0


def test_only_code_that_reads_counts_as_a_read():
    assert reads_only('app = computer.app("Calculator"); print(app.read(view="tree").text)')
    assert reads_only("print(computer.list_apps())")
    assert not reads_only('computer.app("Calculator").element(9).click()')
    assert not reads_only("computer.press_key('return')")
    assert not reads_only("import os; os.system('x')")
    assert not reads_only("getattr(computer, 'click')()")
    assert not reads_only("not python (")


async def test_the_default_agent_s_toolkit_gets_the_same_refresh():
    """The default path's computer_use goes through its toolkit's call too (computer_use_agent's
    ComputerUseAgent keeps the toolkit as .toolkit): both paths list the apps and read again."""
    from openskydive_bridge.real_agent import RealAgent

    driver = Driver()
    toolkit = SimpleNamespace(call=driver.call, connection=SimpleNamespace(call=driver.connection_call))
    agent = RealAgent({})

    async def allow(title, code):
        return None
    agent._authorize = allow
    agent._refresh_apps(toolkit)
    out = await toolkit.call("computer_use", {"title": "Read", "code": 'computer.app("Calculator").read()'})
    assert out.success and driver.listed == 1
