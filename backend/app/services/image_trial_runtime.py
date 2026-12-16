"""Run one operation for a server-approved Image trial."""

import argparse
import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from importlib import import_module
import json
import sys
from uuid import UUID

from app.core.config import DatabaseSettings
from app.core.database import close_database, open_database
from app.services.ad_execution import Budgets, ExecutionError, RevisionBinding, WorkflowPlan
from app.services.image_trial_repository import TrialExecutionRepository
from app.services.execution_producer import ExecutionProducer, ImageValidation, PreparedExecution
from app.services.image_candidate import ImageCandidatePins, ImageTrialApproval
from app.services.image_client import ImageAccess, ImageClient, ImageRoute
from app.services.llm_stages import LLMContracts, LLMStages
from app.services.pipeline import ExecutionWorker
from app.services.service_http import ServiceHTTP
from app.services.image_ready_check import check_image_ready
from app.services.image_trial_db_diagnostics import TrialDBDiagnostics, exception_chain, write_diagnostic
from app.services.storage import R2PrivateStore

DATABASE_TRANSACTION_SECONDS = 10
DATABASE_COMMAND_SECONDS = 10


@dataclass(frozen=True, repr=False)
class ImageTrialRuntime:
    """Private configuration supplied by a trusted deployment factory."""

    approval: ImageTrialApproval
    database: DatabaseSettings
    image_http: ServiceHTTP
    image_route: ImageRoute
    image_credentials: Callable[[RevisionBinding, str, float], Awaitable[ImageAccess]]
    ready_validator: Callable[[RevisionBinding, dict, ImageRoute], object]
    resolve: Callable[..., Awaitable[PreparedExecution]]
    image_validation: ImageValidation
    llm_contracts: LLMContracts
    storage: R2PrivateStore
    frozen_brief: dict | None = None
    registration: tuple[Budgets, WorkflowPlan, UUID] | None = None


async def run_trial(runtime: ImageTrialRuntime, operation: str, *, dispatch_id: UUID | None = None) -> str:
    if operation not in ("register", "preflight", "advance", "reconcile-image", "reconcile-channel") or (
        operation == "reconcile-channel" and not isinstance(dispatch_id, UUID)
    ) or (operation != "reconcile-channel" and dispatch_id is not None):
        raise ExecutionError("INVALID_IMAGE_TRIAL_OPERATION")

    if (type(runtime) is not ImageTrialRuntime or type(runtime.approval) is not ImageTrialApproval
            or type(runtime.database) is not DatabaseSettings
            or not isinstance(runtime.database.user, str)
            or runtime.database.user.split(".", 1)[0] != "quokka_ad_executor_login"
            or type(runtime.image_http) is not ServiceHTTP
            or type(runtime.storage) is not R2PrivateStore):
        raise ExecutionError("INVALID_IMAGE_TRIAL_RUNTIME")

    approval = runtime.approval
    approval.__post_init__()
    if operation in ("register", "preflight", "advance") and datetime.now(timezone.utc) < approval.expires_at:
        approval.verify_brief(runtime.frozen_brief)
    if operation in ("register", "preflight") and datetime.now(timezone.utc) >= approval.expires_at:
        raise ExecutionError("IMAGE_TRIAL_APPROVAL_EXPIRED")

    candidate = approval.candidate
    trace = TrialDBDiagnostics("execution", candidate.binding.job_id, candidate.binding.revision,
                               command_timeout_seconds=DATABASE_COMMAND_SECONDS)
    database = replace(runtime.database, command_timeout=DATABASE_COMMAND_SECONDS)
    with trace.span("connect", connect_timeout_seconds=database.connect_timeout,
                    command_timeout_seconds=database.command_timeout,
                    transaction_timeout_seconds=DATABASE_TRANSACTION_SECONDS):
        pool = await open_database(database)
    try:
        repository = TrialExecutionRepository(pool, trace, db_timeout=DATABASE_TRANSACTION_SECONDS)
        image = ImageClient(
            runtime.image_http, runtime.image_route, runtime.image_credentials, runtime.ready_validator,
            candidates={candidate.binding.image_job_id: candidate},
            candidate_pins=ImageCandidatePins(repository),
        )
        # The trial uses the frozen Brief validator. This separate transport stays closed.
        llm = LLMStages(ServiceHTTP(runtime.image_http.settings), runtime.llm_contracts, preserve_meta=True)
        producer = ExecutionProducer(llm, image, runtime.resolve, runtime.image_validation)
        worker = ExecutionWorker(repository, producer, runtime.storage)

        async with runtime.image_http, runtime.storage:
            if operation in ("register", "preflight"):
                binding = candidate.binding
                source = await producer._load(binding, 10, generate=True)
                producer._dispatch(binding, source, brief=runtime.frozen_brief)
                if operation == "preflight":
                    access = await runtime.image_credentials(binding, "readiness", 10)
                    if type(access) is not ImageAccess or (access.store_id, access.scope) != (binding.store_id, candidate.scope):
                        raise ExecutionError("IMAGE_SCOPE_MISMATCH")
                    await check_image_ready(
                        runtime.image_http, runtime.image_route, access.credential,
                        runtime_revision=candidate.runtime_revision, runtime_sha256=candidate.runtime_sha256,
                        ready_validator=runtime.ready_validator, timeout_seconds=10,
                    )
                    return "ready"
                if runtime.registration is None:
                    raise ExecutionError("INVALID_IMAGE_TRIAL_RUNTIME")
                budgets, plan, request_key = runtime.registration
                if plan.engine != binding.engine or datetime.now(timezone.utc) >= approval.expires_at:
                    raise ExecutionError("INVALID_IMAGE_TRIAL")
                revision = await repository.enqueue(
                    binding.store_id, binding.job_id, binding.source_asset_id, binding.source_sha256,
                    budgets, request_key, plan=plan, image_job_id=binding.image_job_id,
                )
                if revision != binding.revision:
                    raise ExecutionError("IMAGE_CANDIDATE_BINDING_REJECTED")
                await ImageCandidatePins(repository).ensure(candidate)
                return "registered"
            if operation == "advance":
                advanced = await worker.run_image_trial_once(approval, runtime.frozen_brief)
                return "advanced" if advanced else "idle"
            if operation == "reconcile-image":
                await worker.reconcile_trial_image(approval)
            else:
                await worker.reconcile_trial_channel(approval, dispatch_id)
            return "reconciled"
    finally:
        with trace.span("close"):
            await close_database(pool, database.connect_timeout)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--factory", required=True, metavar="MODULE:FUNCTION",
                        help="trusted deployment function returning ImageTrialRuntime")
    commands = parser.add_subparsers(dest="operation", required=True)
    commands.add_parser("register", help="register the approved fixed Image ID without generation")
    commands.add_parser("preflight", help="validate source and one authenticated readyz GET with admission closed")
    commands.add_parser("advance", help="advance one stage for the approved job")
    commands.add_parser("reconcile-image", help="look up the same approved Image job")
    channel = commands.add_parser("reconcile-channel", help="recover one dispatch for the approved job")
    channel.add_argument("dispatch_id", type=UUID)
    args = parser.parse_args(argv)

    module, separator, name = args.factory.partition(":")
    if not separator or not name.isidentifier() or not all(part.isidentifier() for part in module.split(".")):
        parser.error("--factory requires MODULE:FUNCTION")

    try:
        factory = getattr(import_module(module), name)
        status = asyncio.run(run_trial(factory(), args.operation, dispatch_id=getattr(args, "dispatch_id", None)))
    except Exception as error:
        write_diagnostic({"component": "rc2_db", "event": "operation_error",
                          "operation": args.operation, "causes": exception_chain(error)})
        print("Image trial failed. Check approved configuration and existing execution state privately.",
              file=sys.stderr)
        return 1

    print(json.dumps({"operation": args.operation, "status": status}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
