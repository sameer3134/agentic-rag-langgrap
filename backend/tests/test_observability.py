"""observability.py: OTLP export to a standalone Phoenix; never breaks the app."""
from __future__ import annotations

import logging
import sys
from unittest.mock import MagicMock

import pytest

import observability


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(observability, "_initialized", False)
    monkeypatch.delenv("PHOENIX_PORT", raising=False)
    monkeypatch.delenv("PHOENIX_COLLECTOR_ENDPOINT", raising=False)


@pytest.fixture
def phoenix(monkeypatch):
    otel = MagicMock(name="phoenix.otel")
    instr = MagicMock(name="instrumentation")
    monkeypatch.setitem(sys.modules, "phoenix", MagicMock())
    monkeypatch.setitem(sys.modules, "phoenix.otel", otel)
    monkeypatch.setitem(sys.modules, "openinference", MagicMock())
    monkeypatch.setitem(sys.modules, "openinference.instrumentation", MagicMock())
    monkeypatch.setitem(sys.modules, "openinference.instrumentation.langchain", instr)
    return SimpleOtel(otel.register, instr.LangChainInstrumentor)


class SimpleOtel:
    def __init__(self, register, instrumentor):
        self.register = register
        self.instrumentor = instrumentor


def test_registers_exporter_and_instruments_langchain(phoenix):
    observability.setup_observability()

    phoenix.register.assert_called_once_with(project_name="crag-pipeline", endpoint="http://localhost:6006/v1/traces")
    phoenix.instrumentor.return_value.instrument.assert_called_once_with()


def test_endpoint_follows_port_and_can_be_overridden(phoenix, monkeypatch):
    monkeypatch.setenv("PHOENIX_PORT", "7007")
    observability.setup_observability()
    assert phoenix.register.call_args.kwargs["endpoint"] == "http://localhost:7007/v1/traces"

    monkeypatch.setattr(observability, "_initialized", False)
    monkeypatch.setenv("PHOENIX_COLLECTOR_ENDPOINT", "http://phoenix:6006/v1/traces")
    observability.setup_observability()
    assert phoenix.register.call_args.kwargs["endpoint"] == "http://phoenix:6006/v1/traces"


def test_is_idempotent(phoenix):
    for _ in range(3):
        observability.setup_observability()
    phoenix.register.assert_called_once()
    phoenix.instrumentor.return_value.instrument.assert_called_once()


def test_failure_is_logged_not_raised_and_not_retried(phoenix, caplog):
    phoenix.register.side_effect = ConnectionError("phoenix down")
    with caplog.at_level(logging.WARNING, logger="observability"):
        observability.setup_observability()
        observability.setup_observability()

    assert "Observability unavailable" in caplog.text and "phoenix down" in caplog.text
    phoenix.register.assert_called_once()  # marked initialised: no retry storm per request


def test_missing_packages_are_tolerated(monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "phoenix", None)  # makes `import phoenix...` raise ImportError
    monkeypatch.setitem(sys.modules, "phoenix.otel", None)
    with caplog.at_level(logging.WARNING, logger="observability"):
        observability.setup_observability()
    assert "Observability unavailable" in caplog.text
