"""Codex CLI as the agent's model: finding ``codex`` and talking to its app server.

The app server (``codex app-server``) speaks JSON-RPC, one message per line, on its standard input and output. It
signs in with the user's own Codex login (a ChatGPT plan or the key Codex was given): openSkydive never reads or
stores that login. One server serves the bridge for its whole life; each task gets a thread of its own
(``codex_agent``).

The parts used here (client-defined tools, isolated threads) are marked experimental by Codex, so the server is
asked for them explicitly and a refusal is reported in words, not taken for a model failure.
"""

import asyncio
import json
import logging
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping

log = logging.getLogger(__name__)

PATH_VARIABLE = "OPENSKYDIVE_CODEX_PATH"
CLIENT_NAME = "openskydive"
# How long the server may take to answer a request about itself (not a model turn).
REQUEST_TIMEOUT = 30.0
# How long a closed server may take to end by itself before it is killed.
CLOSE_TIMEOUT = 3.0
# A screenshot inside one message can be several MB; asyncio's default line limit is 64 KiB.
LINE_LIMIT = 64 * 1024 * 1024

NOT_FOUND = (
    "Codex CLI was not found. Install the Codex app or the Codex CLI and sign in to it, or set "
    f"{PATH_VARIABLE} to the full path of codex.exe."
)
NOT_SIGNED_IN = "Codex is not signed in. Open the Codex app (or run codex login) and sign in, then try again."
SERVER_ENDED = "Codex stopped unexpectedly. Try again; if it keeps happening, update the Codex app."
UNSUPPORTED = (
    "This version of Codex does not offer what openSkydive needs (tools from the client). Update the Codex app, "
    "or choose another provider in Settings → Models."
)

# Where Windows keeps the folders of the packaged apps installed for the current user (the Codex app is one).
_PACKAGES_KEY = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
_CODEX_PACKAGE = "OpenAI.Codex_"
_PACKAGED_EXE = Path("app") / "resources" / "codex.exe"


class CodexUnavailable(RuntimeError):
    """Codex cannot be used as it is: not installed, not signed in, or too old. The text says what to do."""


class ServerError(RuntimeError):
    """The app server refused a request; ``code`` is its JSON-RPC error code."""

    def __init__(self, method: str, error: Mapping[str, Any]):
        self.code = error.get("code")
        self.text = str(error.get("message") or "")
        super().__init__(f"Codex refused {method}: {self.text}")


# ---- finding codex ---------------------------------------------------------------------------------------------


def _version(folder_name: str) -> tuple[int, ...]:
    """The version in a package folder's name, OpenAI.Codex_26.1215.5372.0_x64__…, for picking the newest."""
    try:
        return tuple(int(part) for part in folder_name[len(_CODEX_PACKAGE):].split("_")[0].split("."))
    except ValueError:
        return ()


def packaged_codex() -> list[Path]:
    """The codex.exe of each Codex app package registered for this user, newest first (Windows only).

    Read from the registry: the packages' folder itself cannot be listed by the user, but a known path in it opens.
    """
    if sys.platform != "win32":
        return []
    import winreg

    roots: list[tuple[tuple[int, ...], Path]] = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PACKAGES_KEY) as packages:
            index = 0
            while True:
                try:
                    name = winreg.EnumKey(packages, index)
                except OSError:
                    break
                index += 1
                if not name.startswith(_CODEX_PACKAGE):
                    continue
                try:
                    with winreg.OpenKey(packages, name) as package:
                        root, _ = winreg.QueryValueEx(package, "PackageRootFolder")
                except OSError:
                    continue
                roots.append((_version(name), Path(root) / _PACKAGED_EXE))
    except OSError:
        return []
    return [exe for _, exe in sorted(roots, key=lambda found: found[0], reverse=True)]


def find_codex(
    env: Mapping[str, str],
    which: Callable[[str], str | None] = shutil.which,
    packaged: Callable[[], list[Path]] = packaged_codex,
    is_file: Callable[[Path], bool] = Path.is_file,
) -> Path | None:
    """The codex executable to run: the one the user named, else one on PATH, else the Codex app's own.

    On Windows only a real ``codex.exe`` is taken from PATH: npm's ``codex`` and ``codex.cmd`` are scripts, which
    cannot be started without a shell.
    """
    named = (env.get(PATH_VARIABLE) or "").strip().strip('"')
    if named:
        path = Path(named)
        return path if is_file(path) else None
    on_path = which("codex.exe" if sys.platform == "win32" else "codex")
    if on_path:
        return Path(on_path)
    return next((exe for exe in packaged() if is_file(exe)), None)


# ---- the Windows job that ends codex with the bridge -----------------------------------------------------------


def _end_with_this_process(pid: int) -> object | None:
    """Put ``pid`` in a job that Windows ends when the bridge ends, however it ends. None elsewhere or on failure.

    The app ends the bridge's whole process tree when it stops it; this covers a bridge that crashes or is killed.
    """
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.OpenProcess.restype = wintypes.HANDLE

    class IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BasicLimits), ("IoInfo", IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    kill_on_job_close, extended_limit_information = 0x2000, 9
    set_quota_and_terminate = 0x0100 | 0x0001
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return None
    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = kill_on_job_close
    process = kernel32.OpenProcess(set_quota_and_terminate, False, pid)
    try:
        if not process or not kernel32.SetInformationJobObject(
                job, extended_limit_information, ctypes.byref(limits), ctypes.sizeof(limits)):
            kernel32.CloseHandle(job)
            return None
        if not kernel32.AssignProcessToJobObject(job, process):
            kernel32.CloseHandle(job)
            return None
    finally:
        if process:
            kernel32.CloseHandle(process)
    return job  # kept open for the bridge's life; closing it ends codex


# ---- the app server --------------------------------------------------------------------------------------------

ServerRequestHandler = Callable[[str, Mapping[str, Any]], Awaitable[Any]]
NotificationHandler = Callable[[str, Mapping[str, Any]], None]
Spawn = Callable[..., Awaitable[asyncio.subprocess.Process]]


@dataclass(frozen=True)
class Account:
    """Who Codex is signed in as, by kind only: ``chatgpt`` or ``apiKey``. The address is never kept."""

    kind: str
    plan: str | None


class AppServer:
    """One running ``codex app-server`` and its JSON-RPC conversation.

    Requests are answered in any order; notifications and the server's own requests (a tool call) go to the
    handlers set by whoever runs a thread, by ``threadId``.
    """

    def __init__(self, exe: Path, spawn: Spawn = asyncio.create_subprocess_exec, version: str = "0"):
        self._exe = exe
        self._spawn = spawn
        self._version = version
        self._process: asyncio.subprocess.Process | None = None
        self._job: object | None = None
        self._next_id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._reader: asyncio.Task | None = None
        self._stderr: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()
        self.on_request: dict[str, ServerRequestHandler] = {}  # threadId -> handler of item/tool/call
        self.on_notification: dict[str, NotificationHandler] = {}  # threadId -> handler
        self.ended = asyncio.Event()

    @property
    def running(self) -> bool:
        return self._process is not None and not self.ended.is_set()

    async def start(self) -> None:
        flags = 0x0800_0000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW: no console takes the foreground
        self._process = await self._spawn(
            str(self._exe), "app-server",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            limit=LINE_LIMIT, **({"creationflags": flags} if flags else {}))
        self._job = _end_with_this_process(self._process.pid)
        self._reader = asyncio.create_task(self._read())
        self._stderr = asyncio.create_task(self._drain_stderr())
        try:
            await self.request("initialize", {
                "clientInfo": {"name": CLIENT_NAME, "title": "openSkydive", "version": self._version},
                "capabilities": {"experimentalApi": True},
            })
        except ServerError as error:
            await self.close()
            raise CodexUnavailable(UNSUPPORTED) from error
        except (asyncio.TimeoutError, CodexUnavailable) as error:
            await self.close()
            raise CodexUnavailable(SERVER_ENDED) from error
        self.notify("initialized")

    async def request(self, method: str, params: Mapping[str, Any], timeout: float | None = REQUEST_TIMEOUT) -> Any:
        if not self.running:
            raise CodexUnavailable(SERVER_ENDED)
        self._next_id += 1
        ident = self._next_id
        answer = asyncio.get_running_loop().create_future()
        self._pending[ident] = answer
        self._send({"id": ident, "method": method, "params": dict(params)})
        try:
            return await asyncio.wait_for(answer, timeout)
        finally:
            self._pending.pop(ident, None)

    def notify(self, method: str, params: Mapping[str, Any] | None = None) -> None:
        self._send({"method": method, **({"params": dict(params)} if params is not None else {})})

    async def account(self) -> Account | None:
        """Who Codex is signed in as, or None when it is not."""
        reply = await self.request("account/read", {})
        account = reply.get("account") if isinstance(reply, dict) else None
        if not isinstance(account, dict) or not account.get("type"):
            return None
        plan = account.get("planType")
        return Account(kind=str(account["type"]), plan=plan if isinstance(plan, str) else None)

    async def usage(self) -> dict[str, Any] | None:
        """The plan's usage limits as Codex reports them (percent used, window, reset time), or None."""
        try:
            reply = await self.request("account/rateLimits/read", {})
        except (ServerError, asyncio.TimeoutError):
            return None
        limits = reply.get("rateLimits") if isinstance(reply, dict) else None
        return limits if isinstance(limits, dict) else None

    async def close(self) -> None:
        process = self._process
        if process is None:
            return
        if process.stdin is not None and not process.stdin.is_closing():
            process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), CLOSE_TIMEOUT)
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()
        for task in (self._reader, self._stderr):
            if task is not None:
                task.cancel()
        self._end_pending()
        self.ended.set()

    # ---- wire ----

    def _send(self, message: Mapping[str, Any]) -> None:
        process = self._process
        if process is None or process.stdin is None or process.stdin.is_closing():
            raise CodexUnavailable(SERVER_ENDED)
        process.stdin.write((json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8"))

    async def _read(self) -> None:
        assert self._process is not None and self._process.stdout is not None
        try:
            while line := await self._process.stdout.readline():
                try:
                    message = json.loads(line)
                except ValueError:
                    log.warning("Codex sent a line that is not JSON (%d bytes)", len(line))
                    continue
                if isinstance(message, dict):
                    self._take(message)
        finally:
            self.ended.set()
            self._end_pending()

    def _take(self, message: dict[str, Any]) -> None:
        method = message.get("method")
        if "id" in message and method is not None:
            task = asyncio.create_task(self._serve(message["id"], str(method), message.get("params") or {}))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        elif "id" in message:
            answer = self._pending.get(message["id"])
            if answer is not None and not answer.done():
                if isinstance(message.get("error"), dict):
                    answer.set_exception(ServerError("request", message["error"]))
                else:
                    answer.set_result(message.get("result"))
        elif method is not None:
            params = message.get("params") or {}
            handler = self.on_notification.get(_thread_of(params))
            if handler is not None:
                handler(str(method), params)

    async def _serve(self, ident: Any, method: str, params: Mapping[str, Any]) -> None:
        handler = self.on_request.get(_thread_of(params))
        if handler is None:
            # Nothing of ours asked for it (an approval, a question for the user): turned down, never answered yes.
            self._reply_error(ident, f"openSkydive does not handle {method}")
            return
        try:
            result = await handler(method, params)
        except Exception as error:  # noqa: BLE001 - the server is told, the turn goes on or ends by itself
            log.warning("Handling Codex's %s failed: %s", method, type(error).__name__)
            self._reply_error(ident, "openSkydive could not carry out this call")
            return
        if self.running:
            self._send({"id": ident, "result": result})

    def _reply_error(self, ident: Any, text: str) -> None:
        if self.running:
            self._send({"id": ident, "error": {"code": -32601, "message": text}})

    async def _drain_stderr(self) -> None:
        """Codex's own log, which may hold paths or account details: only its size is kept."""
        assert self._process is not None and self._process.stderr is not None
        while line := await self._process.stderr.readline():
            log.debug("Codex wrote %d bytes to its log", len(line))

    def _end_pending(self) -> None:
        for answer in self._pending.values():
            if not answer.done():
                answer.set_exception(CodexUnavailable(SERVER_ENDED))
        self._pending.clear()


def _thread_of(params: Any) -> str:
    return str(params.get("threadId") or "") if isinstance(params, Mapping) else ""


async def start_server(env: Mapping[str, str], version: str = "0", spawn: Spawn = asyncio.create_subprocess_exec,
                       find: Callable[[Mapping[str, str]], Path | None] = find_codex) -> AppServer:
    """A started, signed-in app server, or CodexUnavailable saying what the user can do."""
    exe = find(env)
    if exe is None:
        raise CodexUnavailable(NOT_FOUND)
    server = AppServer(exe, spawn=spawn, version=version)
    try:
        await server.start()
    except OSError as error:
        raise CodexUnavailable(NOT_FOUND) from error
    try:
        account = await server.account()
    except (ServerError, asyncio.TimeoutError):
        account = None
    if account is None:
        await server.close()
        raise CodexUnavailable(NOT_SIGNED_IN)
    return server



async def check(env: Mapping[str, str], start: Callable[..., Awaitable[AppServer]] = start_server) -> str | None:
    """Whether Codex can be used now, without a model call: None, or what the user can do about it."""
    try:
        server = await start(env)
    except CodexUnavailable as error:
        return str(error)
    await server.close()
    return None
