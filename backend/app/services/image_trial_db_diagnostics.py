"""RC2-only DB timing. Never record SQL text, arguments, DSNs or driver messages."""

from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
import json
import math
import re
import sys
import time


def exception_chain(error):
    result, seen = [], set()
    while isinstance(error, BaseException) and id(error) not in seen and len(result) < 8:
        seen.add(id(error))
        item = {"type": type(error).__name__}
        for name, pattern in (("code", r"[A-Z][A-Z0-9_]{0,79}"), ("sqlstate", r"[0-9A-Z]{5}")):
            try:
                value = getattr(error, name, None)
            except Exception:
                value = None
            if type(value) is str and re.fullmatch(pattern, value):
                item[name] = value
        result.append(item)
        error = error.__cause__ if error.__cause__ is not None else error.__context__
    return result


def write_diagnostic(record):
    try:
        print(json.dumps(record, ensure_ascii=True, allow_nan=False), file=sys.stderr, flush=True)
    except Exception:
        pass


class TrialDBDiagnostics:
    def __init__(self, pool_name, job_id, revision, *, command_timeout_seconds=None, sink=None, clock=None):
        if pool_name not in ("execution", "source"):
            raise ValueError("Unknown RC2 pool label.")
        self.identity = {"component": "rc2_db", "pool": pool_name,
                         "job_id": str(job_id), "revision": revision}
        self.sink = sink if sink is not None else write_diagnostic
        self.clock = clock if clock is not None else time.monotonic
        self.command_timeout_seconds = command_timeout_seconds

    def emit(self, event, phase, **fields):
        try:
            self.sink({**self.identity, "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                       "event": event, "phase": phase, **fields})
        except Exception:
            # A broken diagnostic output must not alter transaction semantics.
            pass

    @contextmanager
    def span(self, phase, **fields):
        start = self.clock()
        self.emit("start", phase, **fields)
        try:
            yield
        except BaseException as error:
            self.emit("error", phase, elapsed_ms=round((self.clock() - start) * 1000, 3),
                      causes=exception_chain(error))
            raise
        else:
            self.emit("finish", phase, elapsed_ms=round((self.clock() - start) * 1000, 3))

    def query_done(self, record):
        try:
            self._query_done(record)
        except Exception as error:
            # asyncio would otherwise print the callback's complete LoggedQuery,
            # including its SQL arguments and connection parameters.
            self.emit("error", "diagnostic_callback", causes=[{"type": type(error).__name__}])

    def _query_done(self, record):
        # Inspect only the SQL template to choose a fixed label; never emit it.
        query = record.query.lstrip().upper()
        command = query.split(None, 1)[0].rstrip(";") if query else "UNKNOWN"
        if command not in {"SELECT", "INSERT", "UPDATE", "DELETE", "SET", "BEGIN", "COMMIT", "ROLLBACK", "START", "RESET"}:
            command = "OTHER"
        phase = "sql"
        if command in {"BEGIN", "START", "COMMIT", "ROLLBACK"}:
            phase = {"BEGIN": "begin", "START": "begin", "COMMIT": "commit", "ROLLBACK": "rollback"}[command]
        elif " AS CURRENT_ROLE" in query and " AS SESSION_ROLE" in query:
            phase = "audit_identity"
        elif " AS SCHEMA_CREATE" in query and " AS OWNS_OBJECTS" in query:
            phase = "audit_catalog"
        elif "FROM AD_EXECUTION.CONTROL" in query:
            phase = "control_lock"
        elif command == "UPDATE" and "AD_EXECUTION.WORKFLOWS" in query:
            phase = "workflow_write"
        elif "FROM AD_EXECUTION.WORKFLOWS" in query:
            phase = "workflow_read"
        elif "AD_EXECUTION.IMAGE_RUNTIME_PINS" in query:
            phase = "image_pin"
        elif command == "UPDATE" and "AD_EXECUTION.RUNS" in query:
            phase = "run_write"
        elapsed = record.elapsed
        fields = {"command": command, "causes": exception_chain(record.exception)}
        timeout = getattr(record, "timeout", None)
        if type(timeout) not in (int, float) or not math.isfinite(timeout):
            timeout = self.command_timeout_seconds
        fields["timeout_seconds"] = timeout
        if type(elapsed) in (float, int) and math.isfinite(elapsed):
            fields["elapsed_ms"] = round(elapsed * 1000, 3)
        self.emit("query", phase, **fields)

    def wrap_pool(self, pool):
        return _TracedPool(pool, self)


class _TracedPool:
    def __init__(self, pool, trace):
        self.pool, self.trace = pool, trace

    @asynccontextmanager
    async def acquire(self, **kwargs):
        manager = self.pool.acquire(**kwargs)
        with self.trace.span("acquire", timeout_seconds=kwargs.get("timeout")):
            connection = await manager.__aenter__()
        added = False
        try:
            connection.add_query_logger(self.trace.query_done)
            added = True
            # This span includes BEGIN, caller SQL and COMMIT/ROLLBACK.
            with self.trace.span("transaction"):
                yield connection
        finally:
            failure = sys.exc_info()
            if added:
                try:
                    connection.remove_query_logger(self.trace.query_done)
                except Exception as error:
                    self.trace.emit("error", "detach_logger", causes=exception_chain(error))
            with self.trace.span("release"):
                await manager.__aexit__(*failure)
