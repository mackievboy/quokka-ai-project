"""Standalone backend process for the automatic ad execution worker.

Never runs inside FastAPI request handlers or BackgroundTasks.
Disabled by default: requires explicit environment opt-in, CLI flag, and an
approved runtime factory returning an active AutoWorkerRunner.
"""
import argparse
import asyncio
import importlib
import inspect
import logging
import os
import re

from app.core.logging import configure_logging
from app.services.ad_auto_worker import AutoWorkerRunner, BoundWorkerSupervisor, WorkerRunSummary
from app.services.ad_execution import ExecutionError

FEATURE_FLAG_ENV = 'QUOKKA_AUTO_WORKER_ENABLED'
APPROVED_FACTORY_RE = re.compile(r'app\.services\.auto_worker_[a-z][a-z0-9_]{0,63}:create_runtime')


def feature_enabled(environ=None) -> bool:
    source = os.environ if environ is None else environ
    return source.get(FEATURE_FLAG_ENV, '').strip().lower() == 'true'


def load_approved_factory(factory_name: str):
    if type(factory_name) is not str or APPROVED_FACTORY_RE.fullmatch(factory_name) is None:
        raise ExecutionError('AUTO_WORKER_FACTORY_NOT_APPROVED')
    module_name, attr_name = factory_name.split(':', 1)
    factory = getattr(importlib.import_module(module_name), attr_name)
    if not callable(factory) or inspect.iscoroutinefunction(factory):
        raise ExecutionError('AUTO_WORKER_FACTORY_NOT_APPROVED')
    return factory


async def run_worker_process(
    factory_name: str | None,
    *,
    cli_enabled: bool = False,
    environ=None,
    max_cycles: int | None = None,
    install_signals: bool = True,
    factory_override=None,
) -> WorkerRunSummary:
    if not cli_enabled or not feature_enabled(environ):
        return WorkerRunSummary(disabled=True, stopped_gracefully=True)

    factory = factory_override if factory_override is not None else load_approved_factory(factory_name or '')
    if not callable(factory) or inspect.iscoroutinefunction(factory):
        raise ExecutionError('AUTO_WORKER_FACTORY_NOT_APPROVED')

    runtime = factory()
    if not hasattr(runtime, '__aenter__') or not hasattr(runtime, '__aexit__'):
        raise ExecutionError('AUTO_WORKER_FACTORY_NOT_APPROVED')

    async with runtime as active:
        runner = getattr(active, 'runner', active)
        if not isinstance(runner, AutoWorkerRunner) or not isinstance(runner.worker, BoundWorkerSupervisor):
            raise ExecutionError('AUTO_WORKER_FACTORY_NOT_APPROVED')
        return await runner.run_forever(max_cycles=max_cycles, install_signals=install_signals)


def main(argv=None, *, environ=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--enable-auto-worker',
        action='store_true',
        help=f'Explicit CLI gate (also requires {FEATURE_FLAG_ENV}=true)',
    )
    parser.add_argument(
        '--factory',
        default=None,
        help='Approved app.services.auto_worker_*:create_runtime entrypoint',
    )
    parser.add_argument(
        '--max-cycles',
        type=int,
        default=None,
        help='Optional bounded number of poll cycles before clean exit',
    )
    parser.add_argument(
        '--log-level',
        default='INFO',
        choices=('DEBUG', 'INFO', 'WARNING', 'ERROR'),
        help='Safe console log level',
    )
    args = parser.parse_args(argv)
    configure_logging(getattr(logging, args.log_level))

    if not args.enable_auto_worker or not feature_enabled(environ):
        print('ad-auto-worker disabled: no DB or external calls performed.')
        return 0
    if not args.factory:
        parser.error('--factory is required when --enable-auto-worker is active')

    try:
        summary = asyncio.run(
            run_worker_process(
                args.factory,
                cli_enabled=args.enable_auto_worker,
                environ=environ,
                max_cycles=args.max_cycles,
                install_signals=True,
            )
        )
    except ExecutionError as error:
        print(f'ad-auto-worker stopped: {error.code}')
        return 1
    except Exception:
        print('ad-auto-worker stopped: AUTO_WORKER_UNAVAILABLE')
        return 1

    print(
        'ad-auto-worker stopped cleanly: '
        f'cycles={summary.cycles} registered={summary.registered} '
        f'steps={summary.steps_executed} errors={summary.step_errors} '
        f'policy_denials={summary.policy_denials}'
    )
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
