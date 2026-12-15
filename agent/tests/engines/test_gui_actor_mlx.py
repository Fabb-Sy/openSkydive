"""The MLX port of GUI-Actor's pointer head gives the same scores as the PyTorch head on the same
weights; the MLX engine is selectable by name."""

import numpy as np
import pytest

from openskydive.loop.engines import ENGINES


def test_mlx_engine_is_selectable_next_to_pytorch():
    assert {"gui-actor", "gui-actor-mlx"} <= set(ENGINES)


def test_mlx_pointer_head_matches_the_pytorch_head():
    torch = pytest.importorskip("torch")
    mx = pytest.importorskip("mlx.core")
    from torch import nn

    from openskydive.engines.gui_actor_mlx import PointerHead
    from openskydive.engines.loop_candidates import _GAHead

    d, n = 64, 37
    torch.manual_seed(0)
    ref = _GAHead(d, nn).eval()
    for p in ref.parameters():
        p.data.normal_(0, 0.2)
    head = PointerHead({k: mx.array(v.detach().numpy()) for k, v in ref.state_dict().items()}, d)
    rng = np.random.default_rng(0)
    enc, dec = rng.normal(size=(n, d)).astype(np.float32), rng.normal(size=(1, d)).astype(np.float32)
    with torch.no_grad():
        want = ref(torch.from_numpy(enc), torch.from_numpy(dec)).numpy()
    with mx.stream(mx.cpu):  # exact float32 matmuls: a wrong port shows, GPU rounding does not
        got = np.asarray(head(mx.array(enc), mx.array(dec)))
    assert got.shape == want.shape == (1, n)
    np.testing.assert_allclose(got, want, atol=1e-5)


def test_default_engine_is_mlx_only_on_apple_silicon(monkeypatch):
    import importlib.util
    import platform
    import sys

    from openskydive.loop.engines import default_engine

    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    assert default_engine() == "gui-actor-mlx"
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    assert default_engine() == "gui-actor"
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    assert default_engine() == "gui-actor"
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    assert default_engine() == "gui-actor"
