"""Local deterministic regressions; no live DB, network, or credentials."""
import asyncio
from contextlib import asynccontextmanager

import unittest

from app.services.image_trial_db_diagnostics import TrialDBDiagnostics, trial_transaction


class Connection:
    def __init__(self, *, commit_error=None, commit_delay=0):
        self.commit_error = commit_error
        self.commit_delay = commit_delay
        self.committed = False
        self.rolled_back = False

    async def execute(self, query):
        assert query == 'SET TRANSACTION READ WRITE'

    @asynccontextmanager
    async def transaction(self, *, isolation):
        try:
            yield
        except BaseException:
            self.rolled_back = True
            raise
        else:
            await asyncio.sleep(self.commit_delay)
            if self.commit_error:
                raise self.commit_error
            self.committed = True


class Pool:
    def __init__(self, connection, *, release_error=None, release_delay=0, acquire_delay=0):
        self.connection = connection
        self.release_error = release_error
        self.release_delay = release_delay
        self.acquire_delay = acquire_delay
        self.released = False
        self.release_started = asyncio.Event()

    @asynccontextmanager
    async def acquire(self, *, timeout):
        await asyncio.sleep(self.acquire_delay)
        try:
            yield self.connection
        finally:
            self.release_started.set()
            await asyncio.sleep(self.release_delay)
            self.released = True
            if self.release_error:
                raise self.release_error


async def audit(connection):
    pass


def tx(pool, records, timeout=.08):
    trace = TrialDBDiagnostics('execution', 'test', 1, sink=records.append)
    return trial_transaction(pool, trace, timeout=timeout, isolation='read_committed', audit=audit)



class RC2TransactionBoundaryTests(unittest.TestCase):
    def test_commit_result_survives_release_error(self):
        async def run():
            records = []
            conn = Connection()
            pool = Pool(conn, release_error=RuntimeError('must not appear in diagnostics'))
            async with tx(pool, records):
                pass
            assert conn.committed and pool.released
            assert records[-1]['commit_acknowledged'] is True
            assert 'must not appear' not in str(records)
        asyncio.run(run())

    def test_commit_result_survives_bounded_release_timeout(self):
        async def run():
            records = []
            conn = Connection()
            pool = Pool(conn, release_delay=1)
            async with tx(pool, records, timeout=.03):
                pass
            assert conn.committed
            assert records[-1]['commit_acknowledged'] is True
            assert records[-1]['causes'][0]['type'] == 'TimeoutError'
        asyncio.run(run())

    def test_acquire_and_commit_share_deadline(self):
        async def run():
            # Each part fits .3s separately, but their sum cannot. Leave margin
            # for Windows timer granularity and parallel whole-suite execution.
            conn = Connection(commit_delay=.2)
            pool = Pool(conn, acquire_delay=.2)
            with self.assertRaises(TimeoutError):
                async with tx(pool, [], timeout=.3):
                    pass
            assert not conn.committed and pool.released
        asyncio.run(run())

    def test_commit_failure_is_not_success_even_when_release_fails(self):
        async def run():
            records = []
            conn = Connection(commit_error=ValueError('commit rejected'))
            pool = Pool(conn, release_error=RuntimeError('reset failed'))
            with self.assertRaisesRegex(ValueError, 'commit rejected'):
                async with tx(pool, records):
                    pass
            assert not conn.committed
            assert records[-1]['commit_acknowledged'] is False
        asyncio.run(run())

    def test_body_failure_preserved_even_when_release_fails(self):
        async def run():
            conn = Connection()
            pool = Pool(conn, release_error=RuntimeError('reset failed'))
            with self.assertRaisesRegex(ValueError, 'audit rejected'):
                async with tx(pool, []):
                    raise ValueError('audit rejected')
            assert conn.rolled_back and not conn.committed
        asyncio.run(run())

    def test_external_cancel_during_release_not_swallowed(self):
        async def run():
            conn = Connection()
            pool = Pool(conn, release_delay=1)
            async def operation():
                async with tx(pool, [], timeout=.5):
                    pass
            task = asyncio.create_task(operation())
            await pool.release_started.wait()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            assert conn.committed
        asyncio.run(run())

    def test_late_release_exception_is_observed_without_raw_asyncio_log(self):
        async def run():
            loop=asyncio.get_running_loop();events=[];records=[]
            previous=loop.get_exception_handler()
            loop.set_exception_handler(lambda loop,context:events.append(context))
            try:
                pool=Pool(Connection(),release_delay=.06,release_error=RuntimeError('SYNTHETIC_PRIVATE_RESET'))
                trace=TrialDBDiagnostics('execution','test',1,sink=records.append)
                async with trial_transaction(pool,trace,timeout=.02,isolation='read_committed',audit=audit):
                    pass
                self.assertTrue(trace.pending_cleanups)
                await asyncio.sleep(.12)
                self.assertFalse(trace.pending_cleanups)
                self.assertTrue(pool.released)
                self.assertEqual(events,[])
                self.assertTrue(any(r.get('phase')=='release_cleanup' and r['causes']==[{'type':'RuntimeError'}] for r in records))
                self.assertNotIn('SYNTHETIC_PRIVATE_RESET',str(records))
            finally:loop.set_exception_handler(previous)
        asyncio.run(run())
