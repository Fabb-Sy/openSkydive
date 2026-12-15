"""The executor: the only component that touches the desktop driver.

An engine proposes a click (:class:`Proposal`); the :class:`Executor` checks the
:class:`Rules`, converts the frame pixel to a screen point and sends it through a
:class:`Driver`. :func:`guard` stops a run on user mouse or Esc input.
"""

from .core import Driver, Executor, Proposal, Rules, StepDriver, StepResult, StopReport
from .risk import local_risk, normalize_chord
from .watch import InputEvent, InputMonitoringPermissionError, InputWatch, guard

__all__ = ["Driver", "Executor", "Proposal", "Rules", "StepDriver", "StepResult", "StopReport", "local_risk", "normalize_chord", "InputEvent", "InputMonitoringPermissionError",
           "InputWatch", "guard"]
