"""Configure backend lifecycle logs without reconfiguring server or library loggers."""

import logging

HANDLER_NAME = "quokka-backend-console"


def configure_logging(level: int) -> None:
    """Reuse our console handler across app instances; callers log safe events only."""
    logger = logging.getLogger("app")
    if not any(handler.get_name() == HANDLER_NAME for handler in logger.handlers):
        handler = logging.StreamHandler()
        handler.set_name(HANDLER_NAME)
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
        )
        logger.addHandler(handler)
    logger.setLevel(level)
    logger.propagate = False
