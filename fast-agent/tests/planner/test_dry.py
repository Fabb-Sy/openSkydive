"""The dry-run page server and fake executor, without driver or model."""

import json
import urllib.request
from pathlib import Path

from openskydive.actions import Action
from openskydive.planner.dry import FakeExecutor
from openskydive.planner.dry_page import DryPage
from openskydive.planner.observe import make_observation

SAFARI = (Path(__file__).parent / "tree_safari_dry_page.txt").read_text()


def test_fake_executor_maps_elements_to_page_ops(monkeypatch):
    monkeypatch.setattr("openskydive.planner.dry.time.sleep", lambda s: None)
    page = DryPage().start()
    try:
        fake = FakeExecutor(page)
        fake.obs = make_observation(SAFARI)
        fake(Action(kind="type", element="8", text="Ada"))
        fake(Action(kind="click", element="16"))
        r = fake(Action(kind="click", element="21", risky=True))
        assert "confirmed" in r["detail"]
        fake.last_target = "the yellow star on the canvas"
        fake(Action(kind="click", target="the yellow star on the canvas", point=(10.0, 10.0)))
        state = json.loads(urllib.request.urlopen(page.url + "state").read())
        assert state == {"name": "Ada", "fruit": "Banana", "submitted": True, "starred": True}
        assert fake(Action(kind="click", element="33"))["detail"] == "no visible effect expected"
        assert urllib.request.urlopen(page.url).read().startswith(b"<!doctype html>")
    finally:
        page.close()
