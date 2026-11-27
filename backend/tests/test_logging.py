"""Ensure configuring multiple app instances does not duplicate lifecycle logs."""

import io
import logging
import unittest
from unittest.mock import patch

from app.core.logging import configure_logging


class BackendLoggingTests(unittest.TestCase):
    def setUp(self):
        self.logger = logging.getLogger("app")
        self.original = (self.logger.handlers[:], self.logger.level, self.logger.propagate)
        self.logger.handlers = []

    def tearDown(self):
        for handler in self.logger.handlers:
            handler.close()
        self.logger.handlers, level, self.logger.propagate = self.original
        self.logger.setLevel(level)

    def test_multiple_configurations_emit_one_message(self):
        output = io.StringIO()
        with patch("sys.stderr", output):
            configure_logging(logging.INFO)
            configure_logging(logging.INFO)
            logging.getLogger("app.test_event").info("safe lifecycle event")
        self.assertEqual(output.getvalue().count("safe lifecycle event"), 1)

    def test_configured_level_filters_messages(self):
        output = io.StringIO()
        with patch("sys.stderr", output):
            configure_logging(logging.WARNING)
            logging.getLogger("app.test_event").info("hidden event")
            logging.getLogger("app.test_event").warning("visible event")
        self.assertNotIn("hidden event", output.getvalue())
        self.assertIn("visible event", output.getvalue())

    def test_backend_configuration_preserves_root_handlers(self):
        root = logging.getLogger()
        before = root.handlers[:]
        configure_logging(logging.INFO)
        self.assertEqual(root.handlers, before)
