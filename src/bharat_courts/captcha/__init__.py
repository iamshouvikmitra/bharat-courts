"""CAPTCHA solving for eCourts portals.

The default is :class:`ManualCaptchaSolver` — a human reads the CAPTCHA.
Automated solving (``OCRCaptchaSolver`` / ``ONNXCaptchaSolver``) is an optional
add-on that is only used when you turn it on explicitly, either by passing a
solver to a client or by setting ``BHARAT_COURTS_CAPTCHA_SOLVER=ocr|onnx``.
Whether to automate is your decision and your responsibility — see
``docs/about/responsible-use.md``.
"""

from bharat_courts.captcha.base import CaptchaSolver, CaptchaSolverUnavailableError
from bharat_courts.captcha.manual import ManualCaptchaSolver

__all__ = [
    "CaptchaSolver",
    "CaptchaSolverUnavailableError",
    "ManualCaptchaSolver",
    "SOLVER_NAMES",
    "default_solver",
    "get_solver",
]

try:
    from bharat_courts.captcha.onnx import ONNXCaptchaSolver

    __all__ += ["ONNXCaptchaSolver"]
except ImportError:
    pass

try:
    from bharat_courts.captcha.ocr import OCRCaptchaSolver

    __all__ += ["OCRCaptchaSolver"]
except ImportError:
    pass

SOLVER_NAMES = ("manual", "ocr", "onnx")


def get_solver(name: str) -> CaptchaSolver:
    """Build a solver by name: ``"manual"``, ``"ocr"`` or ``"onnx"``.

    ``"ocr"`` and ``"onnx"`` are opt-in automated solvers and need their extras
    (``pip install 'bharat-courts[ocr]'`` / ``[onnx]``). A missing extra raises
    ``ImportError`` rather than silently falling back — if you asked for
    automation, you should know it isn't running.
    """
    key = (name or "manual").strip().lower()
    if key == "manual":
        return ManualCaptchaSolver()
    if key == "ocr":
        from bharat_courts.captcha.ocr import OCRCaptchaSolver

        return OCRCaptchaSolver()
    if key == "onnx":
        from bharat_courts.captcha.onnx import ONNXCaptchaSolver

        return ONNXCaptchaSolver()
    raise ValueError(f"Unknown CAPTCHA solver {name!r}; expected one of {', '.join(SOLVER_NAMES)}")


def default_solver() -> CaptchaSolver:
    """Return the solver a client uses when none is passed.

    Reads ``BHARAT_COURTS_CAPTCHA_SOLVER`` (default ``"manual"``). Installing the
    ``[ocr]`` / ``[onnx]`` extra alone does **not** switch automated solving on.
    """
    from bharat_courts.config import config

    return get_solver(config.captcha_solver)
