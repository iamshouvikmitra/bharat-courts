"""Abstract base for CAPTCHA solvers."""

import logging
from abc import ABC, abstractmethod

_logger = logging.getLogger("bharat_courts.captcha")

_AUTOMATED_NOTICE_SHOWN = False

AUTOMATED_SOLVER_NOTICE = (
    "Automated CAPTCHA solving is enabled. This is an optional add-on that you chose "
    "to turn on: you are responsible for making sure your use complies with the "
    "portal's terms and applicable law. Prefer the archive backend (no CAPTCHA) where "
    "it can answer your query, and keep request volumes low. "
    "See https://github.com/iamshouvikmitra/bharat-courts/blob/main/docs/about/responsible-use.md"
)


class CaptchaSolverUnavailableError(RuntimeError):
    """Raised when the configured solver cannot run in this environment.

    Typically: the default manual solver was asked to prompt on stdin, but there is
    no interactive terminal (a script, a server, CI, an AI agent). Deliberately
    *not* a ``CaptchaError`` — retrying with a fresh session cannot help.
    """


def notify_automated_solver() -> None:
    """Log the responsibility notice once per process, the first time an
    automated solver is constructed."""
    global _AUTOMATED_NOTICE_SHOWN
    if _AUTOMATED_NOTICE_SHOWN:
        return
    _AUTOMATED_NOTICE_SHOWN = True
    _logger.warning(AUTOMATED_SOLVER_NOTICE)


class CaptchaSolver(ABC):
    """Base class for solving eCourts Securimage CAPTCHAs."""

    @abstractmethod
    async def solve(self, image_bytes: bytes) -> str:
        """Given raw CAPTCHA image bytes, return the solved text.

        Args:
            image_bytes: PNG/JPEG bytes of the CAPTCHA image.

        Returns:
            The CAPTCHA text as a string.
        """
        ...
