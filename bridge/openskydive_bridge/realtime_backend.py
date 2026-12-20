"""Realtime provider selection. An explicit provider never falls back to another."""
from . import live_gemini, live_qwen


def create_backend(env):
    name = env.get("OPENSKYDIVE_LIVE_BACKEND", "gemini")
    if name == "gemini":
        return live_gemini.GeminiLive(env)
    if name == "qwen":
        return live_qwen.QwenLive(env)
    raise ValueError("Unknown live voice provider")
