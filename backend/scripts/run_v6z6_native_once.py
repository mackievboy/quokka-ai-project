"""Run one already approved v6z6 binding from an explicit private factory.

No default factory, dotenv, registration, migration or automatic retry exists.
The supplied factory must own all resource lifetimes and authorization checks.
"""
import argparse
import asyncio
import importlib
import inspect
import re

from app.services.ad_execution import ExecutionError
from app.services.llm_ad_execution_sql import V6ExecutionRepository
from app.services.pipeline import ExecutionWorker


async def run_once(factory_name):
    if (type(factory_name) is not str
            or re.fullmatch(r'app\.services\.v6z6_[a-z_]{1,64}:create_runtime', factory_name) is None):
        raise ExecutionError('V6_NATIVE_FACTORY_NOT_APPROVED')
    module, name = factory_name.split(':', 1)
    factory = getattr(importlib.import_module(module), name)
    if not callable(factory) or inspect.iscoroutinefunction(factory):
        raise ExecutionError('V6_NATIVE_FACTORY_NOT_APPROVED')
    runtime = factory()
    if not hasattr(runtime, '__aenter__') or not hasattr(runtime, '__aexit__'):
        raise ExecutionError('V6_NATIVE_FACTORY_NOT_APPROVED')
    async with runtime as active:
        worker = getattr(active, 'worker', None)
        repository = getattr(worker, 'repository', None)
        if (type(worker) is not ExecutionWorker or type(repository) is not V6ExecutionRepository
                or repository.target_binding is None
                or getattr(active, 'binding', None) != repository.target_binding):
            raise ExecutionError('V6_NATIVE_FACTORY_NOT_APPROVED')
        return await worker.run_once()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--factory', required=True,
                        help='Approved app.services.v6z6_*:create_runtime entrypoint')
    parser.add_argument('--run-once', action='store_true', required=True)
    args = parser.parse_args(argv)
    try:
        advanced = asyncio.run(run_once(args.factory))
    except Exception as error:
        code = error.code if isinstance(error, ExecutionError) else 'V6_NATIVE_RUN_UNAVAILABLE'
        print(f'v6z6 single-job run stopped: {code}')
        return 1
    print('v6z6 single-job run: advanced' if advanced else 'v6z6 single-job run: no eligible work')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
