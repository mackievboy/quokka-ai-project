"""Explicit single-worker verification factory; process settings only, no DB."""

from contextlib import AsyncExitStack, asynccontextmanager
import logging

from app.core.config import ConfigurationError, load_jwt_settings, load_log_level, load_nts_settings
from app.core.logging import configure_logging
from app.main import create_app as create_backend_app
from app.security.jwt import jwt_verifier
from app.services.nts import NtsClient
from app.services.verification import VerificationRuntime

logger = logging.getLogger(__name__)


def create_app():
    @asynccontextmanager
    async def lifespan(application):
        application.state.verification_runtime = None
        async with AsyncExitStack() as resources:
            try:
                configure_logging(load_log_level(env_file=None))
                jwt_settings = load_jwt_settings(env_file=None)
                nts_settings = load_nts_settings(env_file=None)
                verifier = await resources.enter_async_context(jwt_verifier(jwt_settings))
                client = await resources.enter_async_context(NtsClient(nts_settings))
                current = VerificationRuntime(verifier, client)
            except ConfigurationError:
                logger.error("Verification startup failed: configuration error.")
                raise
            except Exception:
                logger.error("Verification startup failed: client initialization error.")
                raise RuntimeError("Verification clients could not be initialized.") from None
            application.state.verification_runtime = current
            try:
                yield
            finally:
                # Revoke access before closing either client, also on cancellation.
                application.state.verification_runtime = None

    application = create_backend_app(
        verification_runtime=lambda: application.state.verification_runtime,
        lifespan_handler=lifespan,
    )
    application.state.verification_runtime = None
    return application
