"""GUI-Decisions reader logic, without weights or MLX."""

import numpy as np
import pytest

from openskydive.engines.gui_decisions import decode_slots, local_peak, mlx_config


def test_local_peak_one_hot_is_bin_centre():
    p = np.zeros(256)
    p[100] = 1.0
    u, mass = local_peak(p)
    assert u == pytest.approx(100.5 / 256) and mass == pytest.approx(1.0)


def test_local_peak_refines_between_bins_and_ignores_far_mass():
    p = np.zeros(256)
    p[10], p[11] = 0.4, 0.4
    p[200] = 0.2  # outside the +-2 window
    u, mass = local_peak(p)
    assert u == pytest.approx(11.0 / 256) and mass == pytest.approx(0.8)


def test_local_peak_at_the_edge():
    p = np.zeros(256)
    p[0] = 1.0
    assert local_peak(p)[0] == pytest.approx(0.5 / 256)


def test_decode_slots_maps_bins_to_frame_pixels():
    lx = np.full(256, -50.0)
    ly = np.full(256, -50.0)
    lx[64], ly[192] = 10.0, 10.0
    pt = decode_slots(lx, ly, 1280, 640)
    assert pt.x == pytest.approx(64.5 / 256 * 1280)
    assert pt.y == pytest.approx(192.5 / 256 * 640)
    assert 0.99 < pt.confidence <= 1.0


def test_mlx_config_translates_transformers5_keys():
    cfg = {"model_type": "qwen3_vl",
           "text_config": {"rope_parameters": {"rope_theta": 5000000, "rope_type": "default",
                                               "mrope_section": [24, 20, 20], "mrope_interleaved": True}},
           "vision_config": {"model_type": "qwen3_vl_vision", "rope_parameters": {"rope_theta": 10000.0}}}
    out = mlx_config(cfg)
    assert out["text_config"]["rope_theta"] == 5000000
    assert out["text_config"]["rope_scaling"] == {"rope_type": "default", "mrope_section": [24, 20, 20],
                                                  "mrope_interleaved": True}
    assert "rope_parameters" not in out["text_config"] and "rope_parameters" not in out["vision_config"]
    assert out["vision_config"]["model_type"] == "qwen3_vl"
    assert cfg["text_config"]["rope_parameters"]  # input untouched


def test_mlx_config_leaves_old_style_alone():
    cfg = {"model_type": "qwen3_vl", "text_config": {"rope_theta": 1, "rope_scaling": {}},
           "vision_config": {"model_type": "qwen3_vl"}}
    assert mlx_config(cfg) == cfg
