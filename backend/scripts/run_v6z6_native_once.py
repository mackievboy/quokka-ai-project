"""Operate one approved v6z6 binding from an explicit private factory.

No default factory, dotenv, migration or automatic retry exists. Register is an
explicitly gated operation; each advance invokes only one worker run_once step.
"""
import argparse
import asyncio
import importlib
import inspect
import re
from uuid import UUID

from app.services.ad_execution import ExecutionError
from app.services.llm_ad_execution_sql import V6ExecutionRepository
from app.services.pipeline import ExecutionWorker


async def run_operation(factory_name, operation, *, dispatch_id=None, allow_register=False):
    if (type(factory_name) is not str
            or re.fullmatch(r'app\.services\.v6z6_[a-z_]{1,64}:create_runtime', factory_name) is None):
        raise ExecutionError('V6_NATIVE_FACTORY_NOT_APPROVED')
    module, name = factory_name.split(':', 1)
    factory = getattr(importlib.import_module(module), name)
    if not callable(factory) or inspect.iscoroutinefunction(factory):
        raise ExecutionError('V6_NATIVE_FACTORY_NOT_APPROVED')
    runtime = factory(storage_recovery=True) if operation == 'reconcile-storage' else factory()
    if not hasattr(runtime, '__aenter__') or not hasattr(runtime, '__aexit__'):
        raise ExecutionError('V6_NATIVE_FACTORY_NOT_APPROVED')
    async with runtime as active:
        worker = getattr(active, 'worker', None)
        repository = getattr(worker, 'repository', None)
        if (type(worker) is not ExecutionWorker or type(repository) is not V6ExecutionRepository
                or repository.target_binding is None
                or getattr(active, 'binding', None) != repository.target_binding):
            raise ExecutionError('V6_NATIVE_FACTORY_NOT_APPROVED')
        if not callable(getattr(active, 'operate', None)):
            raise ExecutionError('V6_NATIVE_FACTORY_NOT_APPROVED')
        return await active.operate(operation, dispatch_id=dispatch_id,
                                    allow_register=allow_register)


async def run_once(factory_name):
    return await run_operation(factory_name, 'advance')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--factory', required=True,
                        help='Approved app.services.v6z6_*:create_runtime entrypoint')
    parser.add_argument('--run-once', action='store_true',
                        help='compatibility alias for one advance step')
    parser.add_argument('--allow-register', action='store_true',
                        help='separate explicit gate; private registration settings also required')
    parser.add_argument('operation', nargs='?', choices=('preflight','preflight-brief',
                        'register','register-brief','advance','advance-brief',
                        'reconcile-image','reconcile-channel','reconcile-storage'))
    parser.add_argument('dispatch_id', nargs='?')
    args = parser.parse_args(argv)
    operation = args.operation or ('advance' if args.run_once else None)
    if (operation is None or (args.run_once and args.operation is not None)
            or (args.allow_register and operation not in ('register', 'register-brief'))
            or (operation in ('reconcile-channel','reconcile-storage')) != (args.dispatch_id is not None)):
        parser.error('Choose exactly one operation; channel and storage reconciliation need one dispatch ID')
    try:
        dispatch_id = UUID(args.dispatch_id) if args.dispatch_id is not None else None
    except ValueError:
        parser.error('dispatch ID must be a UUID')
    try:
        result = asyncio.run(run_operation(args.factory, operation, dispatch_id=dispatch_id,
                                          allow_register=args.allow_register))
    except Exception as error:
        code = error.code if isinstance(error, ExecutionError) else 'V6_NATIVE_RUN_UNAVAILABLE'
        print(f'v6z6 single-job run stopped: {code}')
        return 1
    print(f'v6z6 {operation}: {result}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
