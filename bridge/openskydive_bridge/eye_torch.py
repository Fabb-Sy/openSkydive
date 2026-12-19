"""The local eye's PyTorch backend: GUI-Owl-1.5-2B-Instruct answering a yes-or-no question about a picture.

One forward pass, no text generated: the probability of the next token being "yes" (是, Yes) against "no" (否,
No, 不), as the measurements did (model-pick notes, ``pair.py``): the question in a user turn after the
picture, the chat template with thinking off, the softmax of the last position's logits.

It needs torch, torchvision and transformers (5.27.1 or later before 6), as the hand's PyTorch backend does;
nothing imports this module unless the eye loads (``eye_model``). The device follows the hand's setting
(``OPENSKYDIVE_LOCATE_DEVICE``: CUDA first, then MPS); the CPU is never used.
"""

import threading
from pathlib import Path
from typing import Callable, Iterable, Mapping

from .eye_check import EyeError, EyeNotReady
from .locate_model import BackendError, NotNow, release
from .locate_torch import BYTES, GB, WORKING, Settings, free_bytes, pick_device, pick_dtype, system_available

PARAMETERS = 2_127_570_156  # model.safetensors holds them in bfloat16: 4255140312 bytes / 2
YES_WORDS = ("是", "Yes", "yes", " Yes")
NO_WORDS = ("否", "No", "no", " No", "不")


def settings(env: Mapping[str, str], torch, system: Callable[[], int | None] = system_available) -> Settings:
    """Where and in what precision the eye runs; never the CPU; ``NotNow`` when the memory is short now."""
    device = pick_device(env, torch)
    if device == "cpu":
        raise BackendError("the local eye does not run on the CPU")
    chosen = Settings(device, pick_dtype(env, torch, device), None)
    needs = PARAMETERS * BYTES[chosen.dtype] + WORKING
    free = free_bytes(torch, device, system)
    if free is not None and free < needs:
        raise NotNow(f"only {free / GB:.1f} GB free on {device}; the eye needs about {needs / GB:.1f} GB")
    return chosen


def first_tokens(encode: Callable[[str], list[int]], words: Iterable[str]) -> list[int]:
    """The first token of each word, once each: what the model's next token is compared against."""
    found = set()
    for word in words:
        ids = encode(word)
        if ids:
            found.add(ids[0])
    return sorted(found)


def yes_share(probabilities, yes: list[int], no: list[int]) -> float:
    """P(yes) / (P(yes) + P(no)) from the next token's probabilities; ``EyeError`` when neither has any."""
    p_yes = float(sum(float(probabilities[i]) for i in yes))
    p_no = float(sum(float(probabilities[i]) for i in no))
    if not (p_yes + p_no > 1e-9) or p_yes != p_yes or p_no != p_no:
        raise EyeError("the eye's answer was neither yes nor no")
    return p_yes / (p_yes + p_no)


class GuiOwlTorch:
    name = "gui-owl-1.5-2b-torch"

    def __init__(self, folder: Path, chosen: Settings, torch):
        import transformers
        from transformers import AutoModelForImageTextToText, AutoProcessor

        self.torch, self.settings = torch, chosen
        dtype = getattr(torch, chosen.dtype)
        key = "dtype" if (release(transformers.__version__) or (0,)) >= (4, 56) else "torch_dtype"
        model = AutoModelForImageTextToText.from_pretrained(str(folder), **{key: dtype}, local_files_only=True)
        self.model = model.to(chosen.device).eval()
        self.processor = AutoProcessor.from_pretrained(str(folder), local_files_only=True)
        tokens = self.processor.tokenizer
        encode = lambda word: tokens.encode(word, add_special_tokens=False)  # noqa: E731
        self.yes, self.no = first_tokens(encode, YES_WORDS), first_tokens(encode, NO_WORDS)
        if set(self.yes) & set(self.no) or not self.yes or not self.no:
            raise ValueError("the tokenizer does not tell yes from no")
        self._lock = threading.Lock()  # one pass at a time: a stopped check's pass may still be running

    def answer(self, image, question: str) -> float:
        torch = self.torch
        messages = [{"role": "user", "content": [{"type": "image"}, {"type": "text", "text": question}]}]
        text = self.processor.apply_chat_template(messages, add_generation_prompt=True, tokenize=False,
                                                  enable_thinking=False)
        with self._lock, torch.inference_mode():
            if self.model is None:
                raise EyeNotReady("the local eye was let go")
            encoded = self.processor(text=[text], images=[image.convert("RGB")], return_tensors="pt")
            logits = self.model(**encoded.to(self.settings.device)).logits[0, -1].float()
            probabilities = torch.softmax(logits, -1)
            if not bool(torch.isfinite(probabilities).all()):
                raise EyeError("the eye's scores were not finite numbers")
            return yes_share(probabilities.cpu(), self.yes, self.no)

    def close(self) -> None:
        """Let the weights go, so the device's memory returns to the hand alone."""
        with self._lock:
            self.model = None
            if self.settings.device.startswith("cuda"):
                self.torch.cuda.empty_cache()
            elif self.settings.device == "mps" and hasattr(self.torch, "mps"):
                self.torch.mps.empty_cache()
