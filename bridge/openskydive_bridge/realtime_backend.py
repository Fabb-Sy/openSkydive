"""Realtime provider selection. An explicit provider never falls back to another."""
from . import live_gemini, live_openai, live_qwen


def create_backend(env, *, provider=None, video=False):
    name = provider if provider is not None else env.get("OPENSKYDIVE_LIVE_BACKEND", "gemini")
    if name == "gemini":
        return live_gemini.GeminiLive(env)
    if name == "qwen":
        return live_qwen.QwenLive(env)
    if name == "gpt-live":
        return live_openai.GPTLive(env, video=video)
    raise ValueError("Unknown live voice provider")
