"""Tests for CAPTCHA solvers."""

import pytest

from bharat_courts.captcha.base import CaptchaSolver
from bharat_courts.captcha.manual import ManualCaptchaSolver


class MockCaptchaSolver(CaptchaSolver):
    async def solve(self, image_bytes: bytes) -> str:
        return "ABC123"


@pytest.mark.asyncio
async def test_mock_solver():
    solver = MockCaptchaSolver()
    result = await solver.solve(b"fake_image_data")
    assert result == "ABC123"


@pytest.mark.asyncio
async def test_manual_solver_with_sync_callback():
    def callback(image_bytes: bytes) -> str:
        assert image_bytes == b"test_image"
        return "SOLVED"

    solver = ManualCaptchaSolver(callback=callback)
    result = await solver.solve(b"test_image")
    assert result == "SOLVED"


@pytest.mark.asyncio
async def test_manual_solver_with_async_callback():
    async def callback(image_bytes: bytes) -> str:
        return "ASYNC_SOLVED"

    solver = ManualCaptchaSolver(callback=callback)
    result = await solver.solve(b"test_image")
    assert result == "ASYNC_SOLVED"


def test_default_solver_returns_captcha_solver():
    """default_solver() returns a CaptchaSolver regardless of installed packages."""
    from bharat_courts.captcha import default_solver

    solver = default_solver()
    assert isinstance(solver, CaptchaSolver)


def _fake_ocr_module(monkeypatch):
    """Install a stand-in ``bharat_courts.captcha.ocr`` so tests don't need ddddocr."""
    import sys
    from unittest.mock import MagicMock

    fake_module = MagicMock()
    fake_module.OCRCaptchaSolver = type(
        "OCRCaptchaSolver", (CaptchaSolver,), {"solve": lambda self, img: "mocked"}
    )
    monkeypatch.setitem(sys.modules, "bharat_courts.captcha.ocr", fake_module)


def test_default_solver_is_manual_even_with_ocr_installed(monkeypatch):
    """Installing the [ocr] extra must NOT switch automated solving on by itself."""
    from bharat_courts.captcha import default_solver
    from bharat_courts.config import config

    _fake_ocr_module(monkeypatch)
    monkeypatch.setattr(config, "captcha_solver", "manual")

    assert isinstance(default_solver(), ManualCaptchaSolver)


def test_default_solver_uses_ocr_when_opted_in(monkeypatch):
    """BHARAT_COURTS_CAPTCHA_SOLVER=ocr is the explicit opt-in."""
    from bharat_courts.captcha import default_solver
    from bharat_courts.config import config

    _fake_ocr_module(monkeypatch)
    monkeypatch.setattr(config, "captcha_solver", "OCR")

    assert type(default_solver()).__name__ == "OCRCaptchaSolver"


def test_config_default_is_manual(monkeypatch):
    from bharat_courts.config import BharatCourtsConfig

    monkeypatch.delenv("BHARAT_COURTS_CAPTCHA_SOLVER", raising=False)
    assert BharatCourtsConfig(_env_file=None).captcha_solver == "manual"


def test_get_solver_rejects_unknown_name():
    from bharat_courts.captcha import get_solver

    with pytest.raises(ValueError, match="Unknown CAPTCHA solver"):
        get_solver("2captcha")


def test_get_solver_missing_extra_raises_instead_of_falling_back(monkeypatch):
    """If the user asked for automation and it can't run, say so — no silent fallback."""
    import builtins

    from bharat_courts.captcha import get_solver

    real_import = builtins.__import__

    def _blocked_import(name, *args, **kwargs):
        if name == "bharat_courts.captcha.ocr":
            raise ImportError("no ocr")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _blocked_import)
    with pytest.raises(ImportError):
        get_solver("ocr")


@pytest.mark.asyncio
async def test_manual_solver_without_terminal_raises_unavailable(monkeypatch):
    """No callback + no TTY (script, server, CI, agent) → a clear error, not EOFError."""
    import io
    import sys

    from bharat_courts.captcha import CaptchaSolverUnavailableError

    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    with pytest.raises(CaptchaSolverUnavailableError, match="BHARAT_COURTS_CAPTCHA_SOLVER=ocr"):
        await ManualCaptchaSolver().solve(b"img")


def test_unavailable_is_not_a_captcha_error():
    """Retry loops catch CaptchaError; a missing terminal must not be retried."""
    from bharat_courts.captcha import CaptchaSolverUnavailableError
    from bharat_courts.districtcourts.parser import CaptchaError as DCCaptchaError
    from bharat_courts.hcservices.parser import CaptchaError

    assert not issubclass(CaptchaSolverUnavailableError, CaptchaError)
    assert not issubclass(CaptchaSolverUnavailableError, DCCaptchaError)


def test_automated_notice_logged_once(monkeypatch, caplog):
    import logging

    from bharat_courts.captcha import base

    monkeypatch.setattr(base, "_AUTOMATED_NOTICE_SHOWN", False)
    with caplog.at_level(logging.WARNING, logger="bharat_courts.captcha"):
        base.notify_automated_solver()
        base.notify_automated_solver()
    notices = [r for r in caplog.records if "you are responsible" in r.getMessage()]
    assert len(notices) == 1
