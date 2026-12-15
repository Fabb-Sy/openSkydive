"""GUI-Actor-2B as a click engine for the live loop (PyTorch MPS).

Copied from the model bake-off's wrapper (benchmarks/models/candidates.py on branch
claude/model-bakeoff-5c7bed: ``GuiActorTorch``, ``_GAHead``, ``_ga_region_point``, ``model_input``),
which follows github.com/microsoft/GUI-Actor src/gui_actor/{modeling.py, inference.py}. Kept
verbatim apart from the class name and the default side (448, the bake-off's best accuracy/latency
point on the 16x16 grid: 484 ms median, 98.1% hits). Replace with the bake-off's own engine module
once it lands in openskydive/engines.

GUI-Actor-2B: Qwen2-VL with an attention pointer head over the image patches, one forward pass, no
decoding. Needs ``uv sync --extra models``; weights (4.47 GB) come from the Hugging Face cache.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from .base import Point, bgra_to_rgb, fit_size, unit_to_frame

GUI_ACTOR_2B = "microsoft/GUI-Actor-2B-Qwen2-VL"


def model_input(pixels: np.ndarray, side: int, multiple: int) -> Image.Image:
    """The frame as the RGB image the model sees: uniform resize, sides multiples of `multiple`."""
    rgb = bgra_to_rgb(pixels)
    h, w = rgb.shape[:2]
    size = fit_size(w, h, side, multiple)
    im = Image.fromarray(rgb)
    return im if size == (w, h) else im.resize(size, Image.BILINEAR)

_GA_SYSTEM = (
    "You are a GUI agent. Given a screenshot of the current GUI and a human instruction, your task is to locate the "
    "screen element that corresponds to the instruction. You should output a PyAutoGUI action that performs a click "
    "on the correct position. To indicate the click location, we will use some special tokens, which is used to "
    "refer to a visual patch later. For example, you can output: pyautogui.click(<your_special_token_here>).")


def _ga_region_point(scores: np.ndarray, nw: int, nh: int, thr: float = 0.3) -> tuple[float, float, float]:
    """GUI-Actor's get_prediction_region_point: patches above thr * max, 4-connected regions, the
    region with the highest mean score, its score-weighted centre in [0, 1]. Returns (u, v, mean score)."""
    g = scores.reshape(nh, nw)
    on = g > g.max() * thr
    seen = np.zeros_like(on)
    best = None
    for y0, x0 in zip(*np.nonzero(on)):
        if seen[y0, x0]:
            continue
        stack, cells = [(y0, x0)], []
        seen[y0, x0] = True
        while stack:
            y, x = stack.pop()
            cells.append((y, x))
            for yy, xx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= yy < nh and 0 <= xx < nw and on[yy, xx] and not seen[yy, xx]:
                    seen[yy, xx] = True
                    stack.append((yy, xx))
        ys, xs = np.array(cells).T
        s = g[ys, xs]
        mean = float(s.mean())
        if best is None or mean > best[2]:
            best = (float((((xs + 0.5) / nw) * s).sum() / s.sum()), float((((ys + 0.5) / nh) * s).sum() / s.sum()), mean)
    return best


class GuiActorEngine:
    name = "gui-actor-2b-torch"
    runtime = "PyTorch MPS (transformers, bf16, sdpa)"
    model_id = GUI_ACTOR_2B

    def __init__(self, side: int = 448, dtype: str = "bfloat16"):
        import torch
        from huggingface_hub import snapshot_download
        from safetensors.torch import load_file
        from torch import nn
        from transformers import AutoProcessor, Qwen2VLForConditionalGeneration

        self.torch = torch
        self.dev = torch.device("mps")
        dt = getattr(torch, dtype)
        path = Path(snapshot_download(GUI_ACTOR_2B, allow_patterns=["*.json", "*.safetensors", "*.txt"]))
        self.model = Qwen2VLForConditionalGeneration.from_pretrained(
            path, dtype=dt, attn_implementation="sdpa").to(self.dev).eval()
        self.proc = AutoProcessor.from_pretrained(path)
        d = self.model.config.text_config.hidden_size if hasattr(self.model.config, "text_config") else self.model.config.hidden_size
        self.head = _GAHead(d, nn).to(self.dev, dt).eval()
        sd = {}
        for f in path.glob("*.safetensors"):
            for k, v in load_file(f).items():
                if k.startswith("multi_patch_pointer_head."):
                    sd[k.removeprefix("multi_patch_pointer_head.")] = v
        missing, unexpected = self.head.load_state_dict(sd, strict=True), None
        tok = self.proc.tokenizer
        self.pad_id = tok.convert_tokens_to_ids("<|pointer_pad|>")
        self.img_id = tok.convert_tokens_to_ids("<|image_pad|>")
        self.side, self.merge = side, 2
        self.last_input_size = None

    def locate(self, pixels, instruction):
        torch = self.torch
        im = model_input(pixels, self.side, 28)
        self.last_input_size = im.size
        text = ("<|im_start|>system\n" + _GA_SYSTEM + "<|im_end|>\n<|im_start|>user\n"
                "<|vision_start|><|image_pad|><|vision_end|>" + instruction + "<|im_end|>\n"
                "<|im_start|>assistant<|recipient|>os\npyautogui.click(<|pointer_start|><|pointer_pad|><|pointer_end|>)")
        enc = self.proc(text=[text], images=[im], return_tensors="pt").to(self.dev)
        with torch.no_grad():
            out = self.model.model(**enc, output_hidden_states=True, use_cache=False)
            hs = out.hidden_states
            ids = enc["input_ids"][0]
            img = hs[0][0][ids == self.img_id]
            dec = hs[-1][0][ids == self.pad_id]
            scores = self.head(img, dec)[0].float().cpu().numpy()
        _, th, tw = (enc["image_grid_thw"][0] // self.merge).tolist()
        u, v, conf = _ga_region_point(scores, tw, th)
        h, w = pixels.shape[:2]
        x, y = unit_to_frame(u, v, w, h)
        return Point(x, y, min(1.0, float(scores.max())))

    def reset_peak(self):
        self.torch.mps.empty_cache()

    def peak_mb(self):
        return self.torch.mps.driver_allocated_memory() / 2**20


def _GAHead(d: int, nn):
    import torch
    import torch.nn.functional as F

    class VisionHeadMultiPatch(nn.Module):  # same parameter names as GUI-Actor's VisionHead_MultiPatch
        def __init__(self):
            super().__init__()
            self.projection_enc = nn.Sequential(nn.Linear(d, d), nn.GELU(), nn.Linear(d, d))
            self.projection_dec = nn.Sequential(nn.Linear(d, d), nn.GELU(), nn.Linear(d, d))
            self.self_attention = nn.MultiheadAttention(embed_dim=d, num_heads=8, batch_first=True)
            self.layer_norm = nn.LayerNorm(d)

        def forward(self, enc, dec):
            e = enc.unsqueeze(0)
            a, _ = self.self_attention(e, e, e, need_weights=False)
            ctx = self.layer_norm(e + a).squeeze(0)
            logits = self.projection_dec(dec) @ self.projection_enc(ctx).T / d ** 0.5
            return F.softmax(logits.float(), dim=-1)

    return VisionHeadMultiPatch()


