"""GUI-Actor-2B on MLX: Qwen2-VL from mlx-vlm plus a port of GUI-Actor's pointer head.

One forward pass over system prompt + image + instruction + ``pyautogui.click(<|pointer_start|>
<|pointer_pad|>``; the head scores every image token from the pointer token's last hidden state
(GUI-Actor src/gui_actor/modeling.py VisionHead_MultiPatch, inference.py). The prompt stops at the
pointer token (causal: ``<|pointer_end|>)`` cannot change it), and nothing is projected to the
vocabulary. Options: ``side`` (max input side), ``cache_prefix`` (system prompt KV computed once),
``quant`` (4/8-bit language model).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .base import Point, unit_to_frame
from .loop_candidates import GUI_ACTOR_2B, _GA_SYSTEM, _ga_region_point, model_input


class PointerHead:
    """VisionHead_MultiPatch in MLX (eval mode: dropout off)."""

    def __init__(self, w: dict, d: int, heads: int = 8):
        import mlx.core as mx

        self.mx, self.d, self.h = mx, d, heads
        g = lambda k: w[k]
        self.in_w, self.in_b = g("self_attention.in_proj_weight"), g("self_attention.in_proj_bias")
        self.out_w, self.out_b = g("self_attention.out_proj.weight"), g("self_attention.out_proj.bias")
        self.ln_w, self.ln_b = g("layer_norm.weight"), g("layer_norm.bias")
        self.enc = [(g(f"projection_enc.{i}.weight"), g(f"projection_enc.{i}.bias")) for i in (0, 2)]
        self.dec = [(g(f"projection_dec.{i}.weight"), g(f"projection_dec.{i}.bias")) for i in (0, 2)]

    def _mlp(self, x, layers):
        import mlx.nn as nn

        (w0, b0), (w1, b1) = layers
        return nn.gelu(x @ w0.T + b0) @ w1.T + b1

    def logits(self, enc, dec):
        """Unnormalised match of the pointer query with every image token (before the softmax)."""
        mx, d, h = self.mx, self.d, self.h
        n = enc.shape[0]
        qkv = enc @ self.in_w.T + self.in_b
        q, k, v = (t.reshape(n, h, d // h).transpose(1, 0, 2) for t in mx.split(qkv, 3, axis=-1))
        a = mx.fast.scaled_dot_product_attention(q[None], k[None], v[None], scale=1 / math.sqrt(d // h))[0]
        a = a.transpose(1, 0, 2).reshape(n, d) @ self.out_w.T + self.out_b
        ctx = mx.fast.layer_norm(enc + a, self.ln_w, self.ln_b, 1e-5)
        return ((self._mlp(dec, self.dec) @ self._mlp(ctx, self.enc).T) / math.sqrt(d)).astype(mx.float32)

    def __call__(self, enc, dec):
        return self.mx.softmax(self.logits(enc, dec), axis=-1)


@dataclass(frozen=True)
class Look:
    """One answer with its evidence: the softmax scores and raw logits per image token
    (``(rows, cols)``), and ``yes``: the model's own yes-minus-no logit for the question asked
    with the look (None without a question)."""

    point: Point
    scores: np.ndarray
    logits: np.ndarray
    yes: float | None = None


class GuiActorMLX:
    name = "gui-actor-mlx"
    model_id = GUI_ACTOR_2B
    token_px = 28  # one image token after the 2x2 merge of 14 px patches

    def __init__(self, side: int = 448, cache_prefix: int = 1, quant: int = 0):
        import mlx.core as mx
        from huggingface_hub import snapshot_download
        from mlx_vlm import load

        self.mx = mx
        path = Path(snapshot_download(GUI_ACTOR_2B, allow_patterns=["*.json", "*.safetensors", "*.txt"]))
        # strict=False: the checkpoint also holds the pointer head (loaded below), which mlx-vlm does not know
        self.model, self.proc = load(str(path), strict=False)
        w = {}
        for f in path.glob("*.safetensors"):
            for k, v in mx.load(str(f)).items():
                if k.startswith("multi_patch_pointer_head."):
                    w[k.removeprefix("multi_patch_pointer_head.")] = v
        d = self.model.config.text_config.hidden_size
        self.head = PointerHead(w, d)
        if quant:
            import mlx.nn as nn

            nn.quantize(self.model.language_model, group_size=64, bits=quant)
        mx.eval(self.model.parameters(), list(w.values()))
        self.runtime = f"MLX (mlx-vlm Qwen2-VL + ported pointer head), {'bf16' if not quant else f'{quant}-bit LM'}"
        tok = self.proc.tokenizer
        self.pad_id = tok.convert_tokens_to_ids("<|pointer_pad|>")
        self.img_id = tok.convert_tokens_to_ids("<|image_pad|>")
        self.vs_id = tok.convert_tokens_to_ids("<|vision_start|>")
        one = lambda words: [i[0] for i in (tok.encode(w, add_special_tokens=False) for w in words) if len(i) == 1]
        self.yes_ids, self.no_ids = one(["Yes", "yes", " Yes", " yes"]), one(["No", "no", " No", " no"])
        self.side, self.cache_prefix = side, bool(cache_prefix)
        self._prefix = None
        self.last_input_size = None

    def locate(self, pixels, instruction):
        return self.look(pixels, instruction).point

    TAIL = "<|im_end|>\n<|im_start|>assistant<|recipient|>os\npyautogui.click(<|pointer_start|><|pointer_pad|>"

    def look(self, pixels, instruction, question: str | None = None) -> "Look":
        """``locate`` plus what the answer rests on; with ``question`` also the model's yes/no
        answer to it (see :meth:`look_many`)."""
        if question is not None:
            return self.look_many(pixels, [(instruction, question)])[0]
        enc, ids, full, emb, pos, p, cache = self._prepare(pixels, instruction)
        lm = self.model.language_model.model
        try:
            hs = lm(full[:, p:], inputs_embeds=emb[:, p:], cache=cache, position_ids=pos[..., p:])
            img_rows = self.mx.array(np.nonzero(ids == self.img_id)[0])
            pad_row = int(np.nonzero(ids == self.pad_id)[0][-1]) - p
            raw = np.asarray(self.head.logits(emb[0, img_rows], hs[0, pad_row:pad_row + 1])[0])
        finally:
            if cache is not None:
                for c in cache:
                    c.trim(c.offset - p)
        return self._answer(raw, enc, pixels, None)

    def look_many(self, pixels, asks: list[tuple[str, str | None]]) -> list["Look"]:
        """Several things asked of one frame: for each ``(instruction, question)`` the located
        point, and the model's yes-minus-no logit to the yes/no ``question`` (None: not asked).
        The image goes through the vision tower and the language model once; every instruction and
        question continues from that cached state, so each costs a few text tokens, not a pass.
        Needs ``cache_prefix``."""
        mx = self.mx
        if not self.cache_prefix:
            raise ValueError("look_many needs cache_prefix=1")
        enc, ids, full, emb, pos, p, cache = self._prepare(pixels, asks[0][0])
        lm, tok = self.model.language_model.model, self.proc.tokenizer
        llm = self.model.language_model  # tied weights: the embedding doubles as the output layer
        out_layer = llm.lm_head if "lm_head" in llm else lm.embed_tokens.as_linear
        img = np.nonzero(ids == self.img_id)[0]
        start = int(img[-1]) + 2  # after <|vision_end|>
        img_emb = emb[0, mx.array(img)]

        def cont(text):  # the model's last hidden state after `text`, continuing from the image
            t = mx.array(tok(text, add_special_tokens=False, return_tensors="np")["input_ids"])
            tpos = pos[..., start:start + 1] + mx.arange(t.shape[1]).astype(pos.dtype)
            return lm(t, inputs_embeds=lm.embed_tokens(t), cache=cache, position_ids=tpos)[:, -1]

        looks = []
        try:
            lm(full[:, p:start], inputs_embeds=emb[:, p:start], cache=cache, position_ids=pos[..., p:start])
            mx.eval([c.state for c in cache])
            for instruction, question in asks:
                raw = np.asarray(self.head.logits(img_emb, cont(instruction + self.TAIL))[0])
                for c in cache:
                    c.trim(c.offset - start)
                yes = None
                if question is not None:
                    out = np.asarray(out_layer(cont(question + "<|im_end|>\n<|im_start|>assistant\n"))[0].astype(mx.float32))
                    yes = float(out[self.yes_ids].max() - out[self.no_ids].max())
                    for c in cache:
                        c.trim(c.offset - start)
                looks.append(self._answer(raw, enc, pixels, yes))
        finally:
            for c in cache:
                c.trim(c.offset - p)
        return looks

    def _prepare(self, pixels, instruction):
        """Processor output, embeddings and the cached system-prompt state for one frame."""
        mx = self.mx
        im = model_input(pixels, self.side, 28)
        self.last_input_size = im.size
        text = ("<|im_start|>system\n" + _GA_SYSTEM + "<|im_end|>\n<|im_start|>user\n"
                "<|vision_start|><|image_pad|><|vision_end|>" + instruction + self.TAIL)
        enc = self.proc(text=[text], images=[im], return_tensors="np")
        ids = np.asarray(enc["input_ids"][0])
        full = mx.array(enc["input_ids"])
        feats = self.model.get_input_embeddings(full, mx.array(enc["pixel_values"]),
                                                image_grid_thw=mx.array(enc["image_grid_thw"]),
                                                mask=mx.array(enc["attention_mask"]))
        emb, pos = feats.inputs_embeds, feats.position_ids
        lm = self.model.language_model.model
        p = 0
        cache = None
        if self.cache_prefix:
            from mlx_vlm.models.cache import make_prompt_cache

            p = int(np.nonzero(ids == self.vs_id)[0][0])
            if self._prefix is None or not np.array_equal(self._prefix[0], ids[:p]):
                c = make_prompt_cache(self.model.language_model)
                lm(full[:, :p], inputs_embeds=emb[:, :p], cache=c, position_ids=pos[..., :p])
                mx.eval([x.state for x in c])
                self._prefix = (ids[:p].copy(), c)
            cache = self._prefix[1]
        return enc, ids, full, emb, pos, p, cache

    def _answer(self, raw, enc, pixels, yes) -> "Look":
        e = np.exp(raw - raw.max())
        scores = e / e.sum()
        th, tw = (np.asarray(enc["image_grid_thw"][0])[1:] // 2).tolist()
        u, v, _ = _ga_region_point(scores, tw, th)
        h, w = pixels.shape[:2]
        x, y = unit_to_frame(u, v, w, h)
        return Look(Point(x, y, min(1.0, float(scores.max()))), scores.reshape(th, tw), raw.reshape(th, tw), yes)

    def reset_peak(self):
        self.mx.reset_peak_memory()

    def peak_mb(self):
        return self.mx.get_peak_memory() / 2**20
