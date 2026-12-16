"""Start the bridge with the pause check's decisions logged (diagnosis only; product code is unchanged).

  python diag_bridge.py --no-confirm        (instead of: python -m openskydive_bridge --no-confirm)

Wraps openskydive_bridge.hands_off.HandsOff so every acting()/acted()/started() and every
user_active() decision is written, with the idle time it read and the last-input time it derived,
to the JSONL file named by QA_DIAG_LOG. Times are time.monotonic() (the clock HandsOff uses) and
CLOCK_UPTIME_RAW ns (the clock of skydive-input's "rx"), so the decisions line up with the input tap.
The wrapper calls the original methods and returns their results unchanged.
"""
import json, os, runpy, sys, threading, time

from anthropic_proxy import point_anthropic_at_proxy
from openskydive_bridge import hands_off as H

LOG = open(os.environ["QA_DIAG_LOG"], "a", buffering=1)
LOCK = threading.Lock()


def log(kind, **f):
    with LOCK:
        LOG.write(json.dumps({"k": kind, "mono": time.monotonic(), "uptime_ns": time.clock_gettime_ns(time.CLOCK_UPTIME_RAW),
                              "wall": time.time(), **f}) + "\n")


orig = {n: getattr(H.HandsOff, n) for n in ("started", "acting", "acted", "user_active", "_read")}


def started(self):
    log("started"); return orig["started"](self)


def acting(self):
    log("acting"); return orig["acting"](self)


def acted(self):
    r = orig["acted"](self); log("acted", own=self._own); return r


def _read(self):
    idle = orig["_read"](self); self._qa_idle = idle; return idle


def user_active(self):
    r = orig["user_active"](self)
    idle = getattr(self, "_qa_idle", None)
    if r or (idle is not None and idle < H.ACTIVE_WITHIN):  # only the reads that saw recent input
        log("check", active=r, idle=idle, last_input=(self._clock() - idle) if idle is not None else None,
            own=self._own, acting_since=self._acting_since, ignore_until=self._ignore_until)
    return r


for name, f in (("started", started), ("acting", acting), ("acted", acted), ("_read", _read), ("user_active", user_active)):
    setattr(H.HandsOff, name, f)
log("clock", note="mono and uptime_ns read together")
point_anthropic_at_proxy()
sys.argv = ["openskydive_bridge", *sys.argv[1:]]
runpy.run_module("openskydive_bridge", run_name="__main__", alter_sys=True)
