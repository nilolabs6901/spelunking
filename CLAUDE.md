# Notes for coding agents

Read `CONTRIBUTING.md` before changing anything. It holds the rules that must keep
holding, the layout, and how to run the tests.

Two things first, because getting them wrong touches a person's machine:

- Never start `spelunking`, `spelunking --demo`, `spelunking --selftest`,
  `spelunking --once` or `spelunking --listen-test` unless the person is at the Mac and
  asked for it.
- Never call an Accessibility function, create an event tap, capture the screen, request a
  macOS permission or post an input event from a remote or unattended session.

Tests come first: write the failing test, watch it fail, then write the code.

```
QT_QPA_PLATFORM=offscreen python -m pytest -q
```
