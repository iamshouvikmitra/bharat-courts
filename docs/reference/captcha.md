# CAPTCHA solvers

The live portals are Securimage-CAPTCHA gated. Solving is pluggable: implement the
`CaptchaSolver` ABC, or use one of the bundled solvers. The default is
`ManualCaptchaSolver`; `OCRCaptchaSolver` and `ONNXCaptchaSolver` are opt-in add-ons.
See the [CAPTCHA guide](../guides/captcha.md) and [Responsible use](../about/responsible-use.md).

## Choosing a solver

::: bharat_courts.captcha.default_solver

::: bharat_courts.captcha.get_solver

::: bharat_courts.captcha.base.CaptchaSolverUnavailableError

## CaptchaSolver (base class)

::: bharat_courts.captcha.base.CaptchaSolver

## OCRCaptchaSolver (opt-in)

::: bharat_courts.captcha.ocr.OCRCaptchaSolver

## ONNXCaptchaSolver (opt-in)

::: bharat_courts.captcha.onnx.ONNXCaptchaSolver

## ManualCaptchaSolver (default)

::: bharat_courts.captcha.manual.ManualCaptchaSolver
