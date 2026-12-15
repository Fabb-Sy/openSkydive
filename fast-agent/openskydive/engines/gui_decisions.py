"""GUI-Decisions-2B on MLX: a click position from one forward pass.

GUI-Decisions-2B (https://huggingface.co/infinitylogesh/GUI-Decisions-2B, MIT; a fine-tune of
GUI-Owl-1.5-2B, Qwen3-VL architecture) answers a computer-use step as a slot layout
``action: ___ x: ___ y: ___ ...`` and is trained so that each slot is the next-token distribution
over 256 label tokens at the token before its placeholder: bin ``k`` means ``(k + 0.5) / 256`` of
the image width (x) or height (y). Reading x and y therefore takes a single forward pass and no
text generation. Reader logic follows the authors' ``slotread`` package
(github.com/infinitylogesh/gui-decisions: local.py, numbers.py, client.py).

Speed levers used here (see benchmarks/models/RESULTS.md):
- the frame is resized so its longer side is ``side`` pixels before the vision tower;
- the system prompt (identical every frame, before the image) is kept as a KV cache, so each
  frame only runs image + instruction + slot tokens;
- the prompt stops after ``y: ___`` (the layout is causal, later slots cannot change x and y) and
  only the slot rows are projected to the vocabulary.

Needs ``uv sync --extra models`` (mlx-vlm) and downloads 4.27 GB of weights on first use.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .base import Point, bgra_to_rgb, fit_size, unit_to_frame

REPO = "infinitylogesh/GUI-Decisions-2B"
USER_TEMPLATE = ("Please generate the next move according to the UI screenshot, instruction and previous actions."
                 "\n\nInstruction: {instruction}\n\nPrevious actions:\nNone")
SLOTS = "action: ___ x: ___ y: ___"


def softmax(x: np.ndarray) -> np.ndarray:
    e = np.exp(x - x.max())
    return e / e.sum()


def local_peak(p: np.ndarray) -> tuple[float, float]:
    """The argmax bin refined by the probability-weighted mean of its +-2 neighbours, in [0, 1]
    (slotread.numbers.local_peak), and the probability mass of that window."""
    k, n = int(p.argmax()), len(p)
    lo, hi = max(0, k - 2), min(n, k + 3)
    w = p[lo:hi]
    return float(((np.arange(lo, hi) + 0.5) * w).sum() / w.sum()) / n, float(w.sum())


def decode_slots(x_logits: np.ndarray, y_logits: np.ndarray, width: int, height: int) -> Point:
    """Label logits of the x and y slots to a frame position; confidence = the smaller window mass."""
    u, cu = local_peak(softmax(np.asarray(x_logits, np.float64)))
    v, cv = local_peak(softmax(np.asarray(y_logits, np.float64)))
    x, y = unit_to_frame(u, v, width, height)
    return Point(x, y, min(cu, cv))


def mlx_config(cfg: dict) -> dict:
    """Rewrite a transformers-5 style Qwen3-VL config (``rope_parameters``, ``qwen3_vl_vision``) into
    the keys mlx-vlm 0.8 reads. Returns a new dict; an already compatible config comes back equal."""
    cfg = json.loads(json.dumps(cfg))
    t = cfg.get("text_config", {})
    if "rope_parameters" in t:
        rp = dict(t.pop("rope_parameters"))
        t["rope_theta"] = rp.pop("rope_theta")
        t["rope_scaling"] = rp
    v = cfg.get("vision_config", {})
    v.pop("rope_parameters", None)  # mlx-vlm's vision tower uses its fixed rotary base (10000)
    if v.get("model_type", "").endswith("_vision"):
        v["model_type"] = cfg["model_type"]
    return cfg


def mlx_model_dir(repo: str = REPO, cache: Path | None = None) -> Path:
    """A folder mlx-vlm can load: the downloaded repo as symlinks with a translated config.json."""
    from huggingface_hub import snapshot_download

    src = Path(snapshot_download(repo, allow_patterns=["*.json", "*.jinja", "*.safetensors", "*.txt"]))
    cfg = json.loads((src / "config.json").read_text())
    fixed = mlx_config(cfg)
    if fixed == cfg:
        return src
    dst = (cache or Path.home() / ".cache" / "openskydive" / "mlx") / repo.replace("/", "--")
    dst.mkdir(parents=True, exist_ok=True)
    for f in src.iterdir():
        if f.name != "config.json" and not (dst / f.name).exists():
            (dst / f.name).symlink_to(f.resolve())
    (dst / "config.json").write_text(json.dumps(fixed, indent=1))
    return dst


class GuiDecisionsEngine:
    """``locate(frame, instruction)`` with GUI-Decisions-2B on MLX (Apple Silicon)."""

    name = "gui-decisions-2b-mlx"

    def __init__(self, side: int = 448, quant: int = 0, repo: str = REPO, cache_prefix: bool = True):
        import mlx.core as mx
        from huggingface_hub import hf_hub_download
        from mlx_vlm import load

        self.mx = mx
        self.model, self.proc = load(str(mlx_model_dir(repo)))
        if quant:
            import mlx.nn as nn

            nn.quantize(self.model.language_model, group_size=64, bits=quant)
            mx.eval(self.model.parameters())
        self.runtime = f"MLX (mlx-vlm), {'bf16' if not quant else f'{quant}-bit language model'}"
        self.model_id = repo
        self.cfg = json.loads(Path(hf_hub_download(repo, "slotread_config.json")).read_text())
        self.side = min(side, int(self.cfg["image_cap"] ** 0.5))  # trained at <= 1 MP
        labels = self.cfg["tasks"]["agent"]["labels"]
        self.lx, self.ly = mx.array(labels["x"]), mx.array(labels["y"])
        self.placeholder = self.cfg["placeholder"]
        self.vision_start = self.model.config.vision_start_token_id
        self.cache_prefix = cache_prefix
        self._prefix = None
        self.last_input_size = None

    def _messages(self, image, instruction):
        return [{"role": "system", "content": [{"type": "text", "text": self.cfg["tasks"]["agent"]["system"]}]},
                {"role": "user", "content": [{"type": "image", "image": image},
                                             {"type": "text", "text": USER_TEMPLATE.format(instruction=instruction)}]},
                {"role": "assistant", "content": [{"type": "text", "text": SLOTS}]}]

    def locate(self, pixels: np.ndarray, instruction: str) -> Point:
        from PIL import Image

        mx = self.mx
        rgb = bgra_to_rgb(pixels)
        h, w = rgb.shape[:2]
        size = fit_size(w, h, self.side, 32)  # Qwen3-VL: patch 16 x merge 2
        im = Image.fromarray(rgb)
        if size != (w, h):
            im = im.resize(size, Image.BILINEAR)
        self.last_input_size = size
        enc = self.proc.apply_chat_template(
            self._messages(im, instruction), tokenize=True, return_dict=True, return_tensors="np",
            add_generation_prompt=False, continue_final_message=True, enable_thinking=False)
        ids = np.asarray(enc["input_ids"][0])
        ph = np.nonzero(ids == self.placeholder)[0]
        px, py = int(ph[-2]) - 1, int(ph[-1]) - 1  # x and y: the token before their placeholders
        keep = len(ids) - px
        full = mx.array(enc["input_ids"])
        pv, thw, mask = mx.array(enc["pixel_values"]), mx.array(enc["image_grid_thw"]), mx.array(enc["attention_mask"])
        if not self.cache_prefix:
            lg = self.model(full, pv, mask=mask, image_grid_thw=thw, logits_to_keep=keep).logits[0]
        else:
            lg = self._cached_forward(ids, full, pv, thw, mask, keep)
        x_logits = lg[0, self.lx].astype(mx.float32)
        y_logits = lg[py - px, self.ly].astype(mx.float32)
        return decode_slots(np.asarray(x_logits), np.asarray(y_logits), w, h)

    def _cached_forward(self, ids, full, pv, thw, mask, keep):
        mx = self.mx
        from mlx_vlm.models.cache import make_prompt_cache

        p = int(np.nonzero(ids == self.vision_start)[0][0])
        lm = self.model.language_model
        if self._prefix is None or not np.array_equal(self._prefix[0], ids[:p]):
            cache = make_prompt_cache(lm)
            lm(mx.array(ids[None, :p]), cache=cache)
            mx.eval([c.state for c in cache])
            self._prefix = (ids[:p].copy(), cache)
        cache = self._prefix[1]
        feats = self.model.get_input_embeddings(full, pv, image_grid_thw=thw, mask=mask)
        lm._position_ids, lm._rope_deltas = None, None
        try:
            out = lm(full[:, p:], inputs_embeds=feats.inputs_embeds[:, p:], cache=cache,
                     position_ids=feats.position_ids, rope_deltas=feats.rope_deltas,
                     visual_pos_masks=feats.visual_pos_masks,
                     deepstack_visual_embeds=feats.deepstack_visual_embeds, logits_to_keep=keep)
            lg = out.logits[0]
            mx.eval(lg)
        finally:
            for c in cache:  # back to the bare system prompt for the next frame
                c.trim(c.offset - p)
        return lg

    def reset_peak(self):
        self.mx.reset_peak_memory()

    def peak_mb(self) -> float:
        return self.mx.get_peak_memory() / 2**20
