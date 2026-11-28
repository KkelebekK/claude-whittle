"""Wrapper around `claude -p`: JSON parsing, --resume, bounded retries, auth-error detection.

The `claude` executable is taken from PATH (override with the WHITTLE_CLAUDE environment variable) and
runs with whatever authentication the user already has; this module never reads or prints credentials.
"""
import json
import os
import re
import shutil
import subprocess
import time

NO_SESSION = re.compile(r"no conversation found|session.*not found|could not find session", re.I)
TRANSIENT = re.compile(r"overloaded|rate.?limit|timeout|timed out|econnreset|connection|5\d\d|temporar", re.I)
AUTH = re.compile(r"not logged in|please run /login|invalid api key|failed to authenticate|"
                  r"authentication_error|oauth token|credit balance is too low", re.I)


class AuthError(RuntimeError):
    pass


class CliError(RuntimeError):
    pass


def claude_executable():
    """Path of the claude CLI: $WHITTLE_CLAUDE, else `claude` on PATH."""
    exe = os.environ.get("WHITTLE_CLAUDE") or shutil.which("claude")
    if not exe:
        raise CliError("claude CLI not found: install Claude Code or set WHITTLE_CLAUDE to its path")
    return exe


def make_env(extra=None):
    """Environment for a claude subprocess: the current environment plus `extra`."""
    env = dict(os.environ)
    env.update(extra or {})
    return env


def is_auth_error(rc, text):
    return rc != 0 and bool(AUTH.search(text or ""))


def call(prompt, *, cwd, model, tools="", allowed=(), session=None, extra_dirs=(),
         timeout=1800, attempts=3, backoff=(5, 30, 90), env=None, journal=None, extra_flags=()):
    """One `claude -p` call. Returns {"text", "session", "cost", "raw"}.

    With `session`, the conversation is continued with --resume; if that session is gone, a new one is
    started (and logged). Raises AuthError on authentication problems, CliError once retries run out.
    """
    log = journal or (lambda m: None)
    env = env or make_env()
    last_error = ""
    for i in range(attempts):
        args = [claude_executable(), "-p", "--model", model, "--output-format", "json",
                "--permission-mode", "dontAsk", "--disable-slash-commands",
                "--tools", tools]
        if allowed:
            args += ["--allowedTools", *allowed]
        for d in extra_dirs:
            args += ["--add-dir", str(d)]
        if session:
            args += ["--resume", session]
        args += list(extra_flags)
        try:
            r = subprocess.run(args, input=prompt, cwd=str(cwd), env=env, capture_output=True,
                               text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            last_error = f"timed out ({timeout} s)"
            log(f"claude call {last_error}; attempt {i + 1}/{attempts}")
            time.sleep(backoff[min(i, len(backoff) - 1)])
            continue
        raw = r.stdout or ""
        combined = raw + "\n" + (r.stderr or "")
        if is_auth_error(r.returncode, combined):
            raise AuthError(combined.strip()[:300])
        data = None
        try:
            data = json.loads(raw)
        except ValueError:
            pass
        if data and not data.get("is_error") and r.returncode == 0:
            return {"text": data.get("result") or "", "session": data.get("session_id") or session,
                    "cost": data.get("total_cost_usd"), "raw": data}
        text = (data or {}).get("result") or r.stderr or raw
        last_error = f"rc={r.returncode} {str(text).strip()[:300]}"
        if session and NO_SESSION.search(combined):
            log(f"session {session} not found, starting a new one: {last_error}")
            session = None
            continue
        status = (data or {}).get("api_error_status")
        if status in (401, 403):
            raise AuthError(f"api {status}: {last_error}")
        log(f"claude error (attempt {i + 1}/{attempts}): {last_error}")
        time.sleep(backoff[min(i, len(backoff) - 1)])
    raise CliError(last_error)
