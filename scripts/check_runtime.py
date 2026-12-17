"""Exits non-zero unless this Python can run the agent, its native helper and the bridge's MCP server, and
every module of the packages the app runs its own code from imports (openskydive_bridge.doctor.runtime_problem).

Run it with PYTHONPATH set to the bridge folder being checked.
"""

import importlib
import sys

from openskydive_bridge.doctor import runtime_problem

problem = runtime_problem(importlib.import_module)
if problem:
    sys.exit(problem)
print(f"The agent runtime is ready: {sys.prefix}")
