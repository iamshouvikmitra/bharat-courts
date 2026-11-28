# Responsible Use

bharat-courts is a general-purpose, open-source client for public Indian court
data. This page sets out what the project is and isn't, where responsibility
sits, and how to use the live portals considerately.

!!! warning "Not legal advice"
    Nothing on this page is legal advice. If you are building a commercial product,
    running high volumes, or republishing data, get advice from a lawyer qualified
    in Indian technology law.

## What this project is — and isn't

- **Independent.** bharat-courts is not affiliated with, endorsed by, or operated
  in partnership with the e-Committee of the Supreme Court of India, the eCourts
  project, NIC, or any court.
- **No special permission.** The project has not obtained any permission,
  licence, API agreement or exception to access the eCourts portals. The live
  clients use the same public web pages any visitor can open in a browser.
- **No hosted service.** The project runs nothing on your behalf. Every request the
  live clients make comes from your machine, under your control.
- **Provided as is.** The software is MIT-licensed and comes with no warranty.
  Results from the live portals are not certified copies; verify anything you
  rely on against the official record.

## CAPTCHAs: your decision, your responsibility

The live portals (HC Services, District Courts, the judgments portal, Calcutta
High Court) put a CAPTCHA in front of their search forms. How that CAPTCHA gets
answered is up to you:

| Mode | How to enable | Who reads the CAPTCHA |
|---|---|---|
| **Manual (default)** | Nothing — this is what you get | You, in the terminal, or in your own UI via `ManualCaptchaSolver(callback=...)` |
| **Automated (optional add-on)** | Install `[ocr]` or `[onnx]` **and** opt in: pass `OCRCaptchaSolver()` to a client, set `BHARAT_COURTS_CAPTCHA_SOLVER=ocr`, or use `--captcha-solver ocr` on the CLI | Software on your machine |

Automated solving is never switched on just because a package is installed, and
`pip install bharat-courts[all]` does not include it. The first time an automated
solver is created in a process, the SDK logs a one-time reminder that you chose to
enable it.

**If you turn automated solving on, you are responsible for that choice**,
including checking that your use complies with the portal's terms of use and with
the law that applies to you. As the maintainers understand it, no Indian law
specifically prohibits solving a CAPTCHA with software, and court judgments and
orders may be freely reproduced (Copyright Act, 1957, s.52(1)(q)). But a CAPTCHA is
a signal that the site owner expects a human, and courts haven't settled whether
automated access past one counts as access "without permission" under the
Information Technology Act, 2000 (s.43). Weigh that for your own situation.

## Prefer the archive

Most research questions about **decided** judgments can be answered from the
[historical archive](../guides/archive.md): public AWS Open Data buckets
(CC-BY-4.0), with no CAPTCHA, no rate limits, and no load on the court portals.
The `Judgments` facade already routes structured and CNR queries there. Use the
live portals for what only they have: current case status, cause lists and
freshly uploaded orders.

## Be considerate with the live portals

The eCourts portals are public infrastructure that lawyers and litigants depend
on every day.

- **Keep volumes low.** Don't raise concurrency or lower
  `BHARAT_COURTS_REQUEST_DELAY` (default 1 second) to scrape in bulk. Heavy load
  that degrades the service for others can be unlawful in its own right (IT Act
  s.43(f)).
- **Don't evade blocks.** If a portal blocks or throttles you, stop. Don't rotate
  IPs or proxies to get around it.
- **Ask for official access** if you need volume. The e-Committee is the right
  contact for institutional or API access.

## Personal data

Court records name litigants, witnesses and advocates, and sometimes carry
sensitive details. Data that is public by law is broadly outside the Digital
Personal Data Protection Act, 2023 (s.3(c)(ii)), but what you *do* with it, such
as profiling individuals, building searchable people-indexes, or republishing
records that courts have masked, can still carry legal and ethical risk. Handle it
with care, honour any anonymisation in the source, and attribute data as described
in [Data & licensing](data-sources.md).

## Questions

Open an issue on GitHub. The maintainers can explain how the SDK works, but they
can't advise you on whether your particular use is lawful.
