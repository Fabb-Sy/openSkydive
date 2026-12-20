"""Carries out the app's commands against one agent, one task at a time."""

import asyncio
import base64
import binascii
import inspect
import logging
from typing import Callable
from uuid import uuid4

from .agent_port import AgentPort
from .arbiter import (VOICE, VOICE_HOLDS, VOICE_SOFT, Arbiter, new_instruction, pause_button, resume_button, stop, user_input, voice_pause,
                      voice_resume, voice_soft_hold)
from .app_notes import with_app_notes
from .authorizer import YOU_MOVED, Authorizer
from .confirmation import Confirmations
from .driver import NO_TASK, Driver, Driving
from .foreground import Foreground
from .gate import Gate
from .preamble import with_preamble
from .hands import READY_TIMEOUT as HANDS_TIMEOUT
from .keys import READY_TIMEOUT
from .protocol import Command, Event, StepAnswer
from . import voice_screen
from .live_voice import PRIVATE_REFUSAL, LiveVoice, VoiceHands
from .scope import OneApp, Scope
from .hands_off import HandsOff
from .run import CALL_ENDED, Run, sends_input

BRAIN_PRIVATE = "Private mode is on, so the Qwen brain stopped. Run the task again: your own model runs it."

log = logging.getLogger(__name__)

WATCH_EVERY = 0.25  # how often to look for your mouse and keyboard while the agent works

DEFAULT_MODE = "act"
RECAP = 'Earlier in this task you were asked: "{request}". It ended with: "{summary}". Carry on from there.'
PAUSED_BY_USER = "Paused"
DRIVING_OFF = "This bridge cannot be driven by another agent"
NO_LIVE_VOICE = "Cloud voice is not set up: no GEMINI_API_KEY"
RUNNING_REFUSAL = "Cloud voice is turned on before a task, not while one runs"
VOICE_STEER_WAIT_S = 3.0  # how long a spoken change waits for the app to send it on


def _with_recap(command: Command, text: str) -> str:
    """The follow-up, after what the app says the task asked for and how it ended, when it says."""
    request = command.fields.get("previous_request")
    summary = command.fields.get("previous_summary")
    if not isinstance(request, str) or not request.strip():
        return text
    summary = summary.strip() if isinstance(summary, str) and summary.strip() else "no summary"
    return RECAP.format(request=request.strip(), summary=summary) + "\n\n" + text


UI_PICTURES = "confirm_picture"  # the overlay shows a question's picture, and allows nothing without it


def _shows_pictures(command: Command) -> bool:
    ui = command.fields.get("ui")
    return isinstance(ui, list) and UI_PICTURES in ui


def _with_notes(command: Command, text: str, scope: Scope) -> str:
    """The request with the notes of the apps it is for, from those the app sent with it."""
    notes = command.fields.get("notes", {})
    return with_app_notes(scope.notes_for(notes, text, command.fields.get("front_app", "")), text)


def _shown_when_refused(mode: str, run: Run) -> Callable[[str, str], None]:
    """How a step the gate refuses still reaches the user: as the plan, as guidance, or not at all."""
    if mode == "dry":
        return lambda title, code: run.planned(title)
    if mode == "guide":
        return run.guided
    return lambda title, code: None


class Session:
    def __init__(
        self,
        agent: AgentPort,
        emit: Callable[[Event], None],
        confirm: bool = True,
        confirm_all: bool = False,
        keys_timeout: float = READY_TIMEOUT,
        hands_off: HandsOff | None = None,
        watch_every: float = WATCH_EVERY,
        screen: tuple[float, float] | None = None,
        driving: Driving | None = None,
        *,
        scope: Scope,
        foreground: Foreground | None = None,
        hands_timeout: float = HANDS_TIMEOUT,
        on_app_gone: Callable[[], None] = lambda: None,
        live_voice: Callable[[VoiceHands, Callable[[Event], None]], LiveVoice] | None = None,
        task_model: tuple[str, bool] | None = None,
    ):
        self._agent = agent
        self._task_model = task_model
        self._brain_stopped = False  # Private mode came on while this bridge's agent is the Qwen brain
        self._scope = scope
        self._app_is_gone = False
        self._on_app_gone = on_app_gone
        self._emit = self._to_the_app(emit)
        self._confirm = confirm
        self._confirm_all = confirm_all
        self._keys_timeout = keys_timeout
        self._hands_timeout = hands_timeout
        self._hands_off = hands_off
        self._watch_every = watch_every
        self._screen = screen
        self._driving = driving
        self._foreground = foreground
        self._driver: Driver | None = None
        self._mode = DEFAULT_MODE
        self._conversations: dict[str, str] = {}
        self._confirmations = Confirmations()
        self._arbiter = Arbiter(confirming=lambda: self._confirmations.waiting)
        self._run: Run | None = None
        self._authorize: Authorizer | None = None
        self._worker: asyncio.Task | None = None
        self._commands = {
            "start": self._start,
            "follow_up": self._follow_up,
            "stop": self._stop,
            "pause": self._pause,
            "resume": self._resume,
            "answer": self._answer,
            "set_mode": self._set_mode,
            "keys_ready": self._keys_ready,
            "hands_ready": self._hands_ready,
            "drive": self._drive_task,
            "step": self._step,
            "finish": self._finish,
            "set_live_voice": self._set_live_voice,
            "voice_pcm": self._voice_pcm,
            "voice_device_failed": self._device_failed,
            "private_mode": self._private_mode,
        }
        # The overlay's switches for pictures to cloud voice (set_live_voice), off until it turns voice on with them.
        self._voice_screen = self._voice_screen_idle = False
        self._private = False  # Private mode chosen since this bridge started (its scope is still the one it started with)
        self._voice_steers: list[tuple[str, str, asyncio.Future]] = []  # spoken changes handed to the app, not yet sent
        self.live: LiveVoice | None = live_voice(self._voice_hands(), emit) if live_voice is not None else None

    async def handle(self, command: Command) -> None:
        await self._commands[command.type](command)

    def _to_the_app(self, emit: Callable[[Event], None]) -> Callable[[Event], None]:
        """``emit``, for as long as the app reads what it writes.

        When writing fails the app is gone (ended by force, say): the current run is stopped there and then, before
        its agent can make another call, and nothing more is written. Raising instead would reach code that is
        handling the stop itself, and turn the cancellation into an error the agent takes as one failed call.
        No run begins after that either (``_begin``)."""

        def send(event: Event) -> None:
            if self._app_is_gone:
                return
            try:
                emit(event)
            except OSError as error:
                self._app_is_gone = True
                log.warning("The app no longer reads the bridge (%s): stopping the task", type(error).__name__)
                self._app_gone()

        return send

    def _app_gone(self) -> None:
        if self._run is not None and not self._run.ended:
            self._arbiter.signal(stop())
        if self._worker is not None:
            self._worker.cancel()
        self._on_app_gone()

    async def close(self) -> None:
        """Stop whatever is running; call when the app goes away.

        The app may be gone already (ended by force): then telling it fails, and the run is stopped all the same.
        """
        try:
            await self._halt()
        except OSError as error:
            log.info("Stopped the task; the app could not be told (%s)", type(error).__name__)
        if self.live is not None:
            await self.live.turn_off()

    async def _start(self, command: Command) -> None:
        self._mode = command.mode
        self._conversations[command.task] = uuid4().hex
        await self._begin(command.task, self._scope.instructions(with_preamble(self._mode, _with_notes(command, command.text, self._scope))), self._agent, pictures=_shows_pictures(command))

    def _steer(self, command: Command) -> bool:
        """A new instruction for the running task (a ``follow_up`` for it), typed or said: whether the agent took it.
        A question open now is withdrawn, answered no; the app hears ``steer`` taken or not_taken."""
        instruction = self._scope.instructions(_with_notes(command, command.text, self._scope))
        if self._arbiter.signal(new_instruction(instruction)):
            self._confirmations.withdraw()
            self._run.say("steer", state="taken")
            return True
        self._run.say("steer", state="not_taken")
        return False

    async def _follow_up(self, command: Command) -> None:
        # The task is still running. An agent that takes instructions mid-run carries on with this one at
        # its next model call, in the same run (no "stopped", the step numbers go on). A question open now
        # was asked for the old instruction: it is withdrawn, answered no, never taken as a yes; a pause
        # stays. An agent that cannot take one (classic, a driven task), or a run being stopped, goes on as
        # it was: the app says so, and nothing is started over. Words the app typed while the task ran
        # ("steer") are never a new run, also when the run has ended meanwhile.
        if self._running() and self._run.task == command.task:
            self._voice_steer_sent(command, self._steer(command))
            return
        if command.fields.get("steer") is True:
            self._emit(Event("steer", {"task": command.task, "state": "not_taken"}))
            self._voice_steer_sent(command, False)
            return
        text = command.text
        if command.task not in self._conversations:
            # A bridge started after the task began (for example after a model change)
            # has no memory of it, so the app says what came before.
            self._conversations[command.task] = uuid4().hex
            text = _with_recap(command, text)
        await self._begin(command.task, self._scope.instructions(with_preamble(self._mode, _with_notes(command, text, self._scope))), self._agent, pictures=_shows_pictures(command))

    def _voice_steer_sent(self, command: Command, taken: bool) -> None:
        """The app sent a change on: if it is the one voice handed it, voice hears whether the agent took it."""
        if command.fields.get("steer") is not True:
            return
        for task, text, answer in self._voice_steers:
            if task == command.task and text == command.text.strip() and not answer.done():
                answer.set_result(taken)
                return

    async def _drive_task(self, command: Command) -> None:
        """Start a task whose steps come from another agent, one step command at a time."""
        if self._driving is None:
            self._emit(Event("failed", {"task": command.task, "reason": DRIVING_OFF, "detail": "nothing changed"}))
            return
        self._mode = command.mode
        self._conversations[command.task] = uuid4().hex
        await self._begin(command.task, command.text, Driver(self._driving))

    async def _step(self, command: Command) -> None:
        driver = self._driver_of(command.task)
        if driver is None:
            if self._driving is not None:
                self._driving.answer(StepAnswer(command.id, "no_task", note=NO_TASK))
            return
        driver.step(command.id, command.title, command.code)

    async def _finish(self, command: Command) -> None:
        driver = self._driver_of(command.task)
        if driver is not None:
            driver.finish(command.summary)

    def _driver_of(self, task: str) -> Driver | None:
        """The driver of this task while it runs; None for a task the app's own agent runs, or none."""
        if not self._running() or self._run.task != task:
            return None
        return self._driver

    async def _stop(self, command: Command) -> None:
        await self._halt()
        # With no task going too: what an earlier task's code left running in the driver's worker ends.
        clear = getattr(self._agent, "clear", None)
        if callable(clear):
            cleared = clear()
            if inspect.isawaitable(cleared):
                await cleared

    async def _pause(self, command: Command) -> None:
        if self._arbiter.signal(pause_button(PAUSED_BY_USER), running=self._running()) and self._authorize is not None:
            self._authorize.paused(by_your_input=False)

    async def _resume(self, command: Command) -> None:
        if self._arbiter.signal(resume_button(), running=self._running()) and self._authorize is not None:
            self._authorize.resumed()

    async def _answer(self, command: Command) -> None:
        if self._hands_off is not None:
            self._hands_off.started()
        self._confirmations.answer(command.id, command.allow)

    async def _voice_pcm(self, command: Command) -> None:
        if self.live is None or not self.live.on or self._private or isinstance(self._scope, OneApp):
            return
        if len(command.pcm) != 856:  # exactly 320 mono PCM16 samples
            return
        try:
            frame = base64.b64decode(command.pcm, validate=True)
        except (ValueError, binascii.Error):
            return
        if len(frame) == 640:
            self.live.feed(frame)

    async def _device_failed(self, command: Command) -> None:
        if self.live is not None and self.live.on:
            await self.live.turn_off("Cloud voice stopped. Allow Microphone in System Settings → Privacy & Security, check audio devices, then turn Cloud voice on again.")

    async def _private_mode(self, command: Command) -> None:
        """The app's core says Private mode was chosen or left while this bridge runs: cloud voice goes off at once,
        and so does the Qwen brain. Its run ends now with why, and this bridge asks it nothing more (the core starts
        another bridge, without the brain, for the next task)."""
        self._private = command.on
        if command.on and self.live is not None and self.live.on:
            await self.live.turn_off(PRIVATE_REFUSAL)
        if command.on and self._task_model is not None and self._task_model[1]:
            self._brain_stopped = True
            if self._running() and self._driver is None:
                self._run.failed(RuntimeError(BRAIN_PRIVATE))
                await self._halt()

    async def _set_live_voice(self, command: Command) -> None:
        """Cloud voice on or off. Only the overlay's own switch sends this: no remote action, MCP tool or
        voice intent can make the line, and Private mode refuses it."""
        if not command.on:
            self._voice_screen = self._voice_screen_idle = False
            if self.live is not None:
                await self.live.turn_off()
            else:
                self._emit(Event("live_voice", {"on": False, "connected": False, "spent_usd": 0.0, "reason": ""}))
            return
        if self.live is not None and self.live.on:
            return  # duplicate requests cannot switch providers or hide an active microphone
        refusal = (PRIVATE_REFUSAL if isinstance(self._scope, OneApp) or self._private else NO_LIVE_VOICE if self.live is None
                   else RUNNING_REFUSAL if self._running()
                   else self.live.select_provider(command.fields.get("voice_provider", "gemini")) or self.live.missing_local())
        if refusal:
            self._emit(Event("live_voice", {"on": False, "connected": False, "spent_usd": 0.0, "reason": refusal}))
            return
        # Pictures and progress go only to the Qwen voice session (the one these were measured and written for).
        qwen = self.live.provider == "qwen"
        self._voice_screen = qwen and command.fields.get("voice_screen") is True
        self._voice_screen_idle = qwen and command.fields.get("voice_screen_idle") is True
        self.live.turn_on()

    def _voice_hands(self) -> VoiceHands:
        """What cloud voice may do: the pause button's pause and resume, a stop, a follow-up to the running task."""

        def pause() -> bool:
            changed = self._arbiter.signal(voice_pause(), running=self._running())  # takes over the speaking hold
            if changed and self._authorize is not None:
                self._authorize.paused(by_your_input=False)
            return changed

        def resume() -> bool:
            changed = self._arbiter.signal(voice_resume(), running=self._running())
            if changed and self._authorize is not None:
                self._authorize.resumed()
            return changed

        async def steer(text: str) -> bool:
            # The same path as an instruction typed while the task runs: the app sends it on as a follow_up with
            # "steer", so its own state has it (one at a time, a question held back meanwhile, kept with the task).
            # Taken only once that follow_up came and the agent took it; meanwhile the speaking hold stays, so the
            # agent does not go on with the old plan. The app may not send it (another change is on its way, your
            # hands have the desk): after VOICE_STEER_WAIT_S it was not taken, and voice says so.
            if not self._running():
                return False
            waiting = (self._run.task, text.strip(), asyncio.get_running_loop().create_future())
            self._voice_steers.append(waiting)
            self._emit(Event("voice_steer", {"task": waiting[0], "text": text}))
            try:
                return await asyncio.wait_for(asyncio.shield(waiting[2]), VOICE_STEER_WAIT_S)
            except TimeoutError:
                return False
            finally:
                self._voice_steers.remove(waiting)

        def release_soft_hold() -> bool:
            if self._arbiter.holder != VOICE_SOFT:
                return False
            # Hands on the desk in Act mode: they hold it now. Not while a question is open (your hands answer it), and
            # not in Guide or Dry run, where your hands do the work.
            hands_on = self._mode == "act" and self._hands_off is not None and self._hands_off.user_active()
            if hands_on and self._arbiter.signal(user_input(YOU_MOVED)):
                if self._authorize is not None:
                    self._authorize.paused(by_your_input=True)
                return False
            return self._arbiter.let_go_of_speaking()

        def soft_hold() -> bool:
            # A sentence that starts while the last one still holds keeps that hold: it is this sentence's to let go.
            return self._arbiter.signal(voice_soft_hold(), running=self._running()) or self._arbiter.holder == VOICE_SOFT

        def status() -> str:
            if not self._running():
                return "no task is running"
            return "a task is paused" if self._arbiter.paused else "a task is running"

        def progress() -> str:
            # Step titles are written from the screen: they go only with the task's picture switch (voice_screen).
            if not self._voice_screen:
                return ""
            step = self._run.last_step if self._running() else None
            if step is None:
                return "no step yet" if self._running() else ""
            n, title = step
            return f"{n} step{'s' if n != 1 else ''} so far; the last one: {title}"

        return VoiceHands(
            running=self._running, status=status, pause=pause, resume=resume, stop=self._halt, steer=steer,
            soft_hold=soft_hold,
            release_soft_hold=release_soft_hold,
            # The screen goes only when the user turned it on with voice, for a task that runs and is not paused,
            # never while one app is shared (Private mode). Not while the task is paused either (the hold while the
            # user speaks is no pause: they may ask about it).
            may_show=self._may_show_task,
            paused=lambda: self._running() and self._arbiter.holder == VOICE,
            # With no task: only with its own switch, and never in Private mode or while one app is shared.
            may_show_idle=self._may_show_idle,
            picture=self._voice_picture,
            progress=progress,
        )

    def _every_app_shown(self) -> bool:
        return not self._private and not isinstance(self._scope, OneApp)

    def _may_show_task(self) -> bool:
        return (self._voice_screen and self._running() and self._arbiter.holder in (None, VOICE_SOFT)
                and self._every_app_shown())

    def _may_show_idle(self) -> bool:
        return self._voice_screen_idle and not self._running() and self._every_app_shown()

    async def _voice_picture(self) -> bytes | None:
        """The picture for a sentence (``voice_screen``): while a task runs, the newest one its model was given (of the
        window it may see; no new capture); while none runs, one read of the screen through the driver. None when
        neither may go now or there is none."""
        if self._may_show_task():
            pictures = getattr(self._agent, "pictures", None)
            return pictures.take() if pictures is not None else None
        if not self._may_show_idle():
            return None
        desktop = getattr(self._driving, "desktop", None)
        if desktop is None:
            return None
        # A read not back in time is left to finish, never cancelled: a call cancelled here would leave the driver's
        # worker running it (real_desktop.reset), in the way of a task that starts next.
        reading = asyncio.ensure_future(desktop.call(voice_screen.IDLE_TITLE, voice_screen.IDLE_CODE))
        done, _ = await asyncio.wait({reading}, timeout=voice_screen.IDLE_TIMEOUT_S)
        if not done:
            reading.add_done_callback(lambda task: task.cancelled() or task.exception())
            log.info("No picture for cloud voice: the screen read was not back in time")
            return None
        if reading.exception() is not None:
            log.info("No picture for cloud voice: %s", type(reading.exception()).__name__)
            return None
        result = reading.result()
        # A task may have started, or Private mode been chosen, while the screen was read: then it does not go.
        return voice_screen.picture_of_result(result) if self._may_show_idle() else None

    async def _set_mode(self, command: Command) -> None:
        self._mode = command.mode

    async def _keys_ready(self, command: Command) -> None:
        if self._running() and self._run.task == command.task:
            self._run.keys.ready()

    async def _hands_ready(self, command: Command) -> None:
        if self._running() and self._run.task == command.task:
            self._run.hands.ready(command.agreement, command.ok)

    def _note_own_input(self, kind: str, data: dict) -> None:
        """The agent's own clicks and keys are not yours: they must not pause it."""
        if self._hands_off is None:
            return
        if kind == "tool_call" and sends_input(data):
            self._hands_off.acting()
        elif kind in CALL_ENDED:
            self._hands_off.acted()

    async def _watch(self, run: Run) -> None:
        """Pause the moment you use the mouse or keyboard, not only just before a step."""
        while not run.ended:
            await asyncio.sleep(self._watch_every)
            self._hands_off.observe()  # busy or not: input that follows on from a start is traced through
            # Input while voice holds the task (the user speaking, or a spoken pause) turns that hold into your hands'
            # pause, so nothing voice does can let the task go on under them.
            free = (self._arbiter.free or self._arbiter.holder in VOICE_HOLDS) and not self._confirmations.waiting and not run.ended
            if free and self._hands_off.user_active():
                if self._arbiter.signal(user_input(YOU_MOVED)) and self._authorize is not None:
                    self._authorize.paused(by_your_input=True)

    def _running(self) -> bool:
        return self._run is not None and not self._run.ended

    async def _begin(self, task: str, request: str, agent: AgentPort, *, pictures: bool = False) -> None:
        """``pictures``: the overlay that sent the task shows a question's picture (it said so in ``ui``)."""
        await self._halt()
        if self.live is not None:
            self.live.forget()  # a reply to words said before this task never acts on it, also if the last one never ran
        if self._app_is_gone:
            return  # nobody would see the run: it does not begin
        if self._brain_stopped and not isinstance(agent, Driver):
            self._emit(Event("failed", {"task": task, "reason": BRAIN_PRIVATE, "detail": "nothing changed"}))
            return
        self._driver = agent if isinstance(agent, Driver) else None
        run = Run(task, self._emit, self._keys_timeout, screen=self._screen, hands_timeout=self._hands_timeout)
        self._arbiter.begin(run.say, on_resume=self._resumed, steer=getattr(agent, "steer", None))
        authorize = Authorizer(
            run,
            Gate(self._mode, self._scope, self._confirm, self._confirm_all),
            self._confirmations,
            self._arbiter,
            on_refused=_shown_when_refused(self._mode, run),
            on_allowed=run.pointed if self._mode == "guide" else lambda title, code: None,
            hands_off=self._hands_off,
            foreground=self._foreground,
            pictures=pictures,
        )
        if self._hands_off is not None:
            self._hands_off.started()
        self._run = run
        self._authorize = authorize
        run.say("thinking")
        if self._task_model is not None and self._driver is None:
            model, brain = self._task_model
            run.say("task_model", model=model, brain=brain)  # the panel's label: which model this run asks
        if self._app_is_gone:
            return  # saying so found the app gone: no worker, no model call
        self._worker = asyncio.create_task(self._drive(agent, run, request, self._conversations[task], authorize))

    def _resumed(self) -> None:
        if self._hands_off is not None:
            self._hands_off.started()

    async def _halt(self) -> None:
        """End the current run, if any, and wait until its agent has let go.

        The agent is cancelled even when saying "stopped" fails: once the app is gone every event fails, and a run
        left going would carry on to its next model call and its next input with nobody watching."""
        worker, self._worker = self._worker, None
        try:
            if self._run is not None:
                self._arbiter.signal(stop())
                self._run.stopped()
        finally:
            if worker is not None:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)

    async def _drive(
        self, agent: AgentPort, run: Run, query: str, conversation_id: str, authorize: Authorizer
    ) -> None:
        worker = asyncio.current_task()

        def heard(kind: str, data: dict) -> None:
            self._note_own_input(kind, data)
            was_live = not run.ended
            run.heard(kind, data)
            if kind in CALL_ENDED:
                authorize.step_ended(kind, data)
            if was_live and run.ended:
                worker.cancel()

        watcher = asyncio.create_task(self._watch(run)) if self._hands_off and self._mode == "act" else None
        stopped = False
        try:
            summary = await agent.run(query, conversation_id, heard, authorize)
        except asyncio.CancelledError:
            stopped = True
            raise
        except Exception as error:  # noqa: BLE001 - any agent failure is reported, not raised
            log.error("Agent failed: %s", type(error).__name__)
            run.failed(error)
        else:
            run.done(summary)
        finally:
            authorize.ended(stopped)
            if watcher is not None:
                watcher.cancel()
            if self.live is not None:
                self.live.forget()  # what was said about this task is not told to a connection for the next
