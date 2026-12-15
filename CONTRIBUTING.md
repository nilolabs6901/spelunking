# Contributing

Thanks for looking. Spelunking moves a real mouse on a real Mac, so a few rules are not
negotiable. They are listed here so that people and coding agents can both find them.

## Tests first

Write the test, watch it fail, then write the code. Run everything with:

```
pip install -e ".[dev]"
QT_QPA_PLATFORM=offscreen python -m pytest -q
```

The suite runs on any machine, with stand-ins for the screen, the mouse, the keyboard and
Claude. The tests in `tests/mac` run only on a Mac. Mac backends are tested by building
events and checking them, never by posting them. Anything that needs a live Mac goes in
`spelunking --selftest`, which a person runs.

Because the Mac tests do not run where the rest does, `tests/test_mac_tests_static.py`
reads their source on any machine: every name they patch in the app must still exist, and
every check they run must be given its own policy and environment. Run the Mac tests on a
Mac after changing anything they touch.

## Never do these from a remote or unattended session

They put a dialog on someone's screen or move their machine:

- Call `AXIsProcessTrusted` or any other Accessibility (AX) function. On recent macOS even
  the plain check can raise the system warning dialog. Use `mac/perms.py`, which is silent.
- Create an event tap, capture the screen, call a `CGRequest...Access` function, or post
  any event. A fixture in `tests/mac` turns each of these into a test failure on purpose.
- Start `spelunking`, `spelunking --demo`, `spelunking --selftest` or `spelunking --once`
  unless the person is at the Mac and asked for it.
- Start a real Claude session from a test. A test that builds the real session object
  hands it a stand-in client (`tests/sdk_fakes.py`) or calls `forbid_real_sessions` from
  `tests/fakes.py`.

`spelunking --check`, the test suite and `scripts/render_preview.py` are safe anywhere.

## Rules that must keep holding

- **Sign-in is Claude Code's business.** Spelunking never asks for, stores, logs or sends a
  credential, never signs anyone in, and has no code that blocks or changes a sign-in.
  `policy.py` is the one place that looks at sign-in, and the policy that ships only
  reports. Changes that add a sign-in flow, store a key or token, or steer users toward one
  kind of sign-in in code will not be accepted. See "Sign-in and billing" in the README.
- **A policy is never optional below the command.** `cli.main` is the only place that
  chooses the open policy as a default. Everything it calls takes a policy as a required
  argument and checks it with `policy.required`, so code that loses its policy on the way
  fails at once. Never add a default or an `or OpenPolicy()` below `cli.main`: someone who
  embeds the app with a stricter policy must never be downgraded without an error.
- **Only the installed Claude Code is started,** never the copy inside the Agent SDK.
  `build_options` refuses to be built without the path that `claude_cli.find_claude` found.
- **Session isolation.** `build_options` sets `tools=[]`, `setting_sources=[]`, `skills=[]`,
  `strict_mcp_config=True`, `permission_mode="dontAsk"`, `allowed_tools=["mcp__spelunking__*"]`
  and four environment switches. The user's plugins, hooks, connectors and CLAUDE.md must
  never load into a session.
- **Nothing on disk** but `~/.spelunking/config.json`, `~/.spelunking/spelunking.log` with
  one older copy, and the empty folder `~/.spelunking/work` that sessions are started in.
  No screenshots, no audio, no transcripts.
- **Logs carry names and numbers only.** A log line may hold a tool's name, coordinates,
  counts, usage figures and error names. It never holds what was typed, said or shown, and
  of what was opened only an app's name and a site's host name (`ToolRunner._log_call`).
- **Every tool call passes the Gate.** Killed refuses. Paused waits. After a plain no,
  actions are refused until the next instruction. A stale view refuses actions until Claude
  has a current one. New tools go through `ToolRunner` so they inherit all of this.
- **A plain no is a no and nothing else.** `is_plain_no` accepts a reply made only of
  refusal phrases ("no", "don't send it", "not yet"). It sets the block, and while the block
  is on another plain no keeps it and is not passed to Claude. A no that says what to do
  instead is a new instruction: it does not block, so never widen `is_plain_no` to take one.
- **A view is stale until proven fresh.** A new gate, `reset()`, every instruction
  (`Session.submit` calls `mark_stale`), any user input during a task and any hold all make
  it stale. Only a capture that started after that makes it fresh: a screenshot, or the
  picture sent along with an instruction (`ToolRunner.instruction_view`). Do not add a path
  that reaches `brain.send` without `mark_stale`.
- **The app never types into its own windows.** The hotkey counts as taking over, opening
  the bar calls `user_active`, and the bar, the settings dialog and a pointer resting on
  the bar each place a hold. A new window that can take the keyboard needs a hold too.
- **A stop always wins.** `SessionManager.kill` bumps `stop_count`; an instruction given
  before a stop is dropped if it has not reached Claude, including one whose picture of the
  screen was still being taken (`AgentSdkBrain._begin`). When the session stops listening to
  Claude Code for any reason it kills the gate first, then disconnects. Esc counts with any
  modifiers held. A task is stopped if the event tap goes away.
- **A stop is in progress until Claude has let go.** Nothing may open the gate again or
  send an instruction before that: `Session.submit` and `SessionManager.submit` wait for
  `stop_finished`. A stop that gets no answer within `INTERRUPT_WAIT_S` ends the session
  (`AgentSdkBrain._give_up`): the gate stays shut, and the manager starts a new session for
  the next instruction. Never reuse a session whose stop was not answered.
- **A yes is the whole reply.** `parse_yes_no` approves only when every word is an approval
  phrase. Never go back to matching on the first word.
- **Not near passwords.** While macOS secure keyboard entry is on, the controller reports
  `blocked()` and nothing clicks or types. Opening an app or an address is still allowed.
- **A cancelled tool call stops its worker thread** and waits for it (`_blocking`,
  `_stop_worker`). Run anything that posts input through `_blocking`, never bare
  `asyncio.to_thread`.
- **Coordinates.** Claude speaks screenshot pixels. Controllers take logical points. Only
  `ToolRunner` converts, through `ScreenGeometry`.
- **The event tap only listens.** It never changes or swallows an event. The app's own
  events carry `MAGIC` in `kCGEventSourceUserData`; that is how they are told from the
  user's.
- **On a real Mac the app does not act without the tap running.** No tap means it could
  not yield to the user or see Esc.
- **Wording.** User-facing text is plain and short. No em dashes, in the interface, the
  prompt, the docs or log lines.

## Layout

```
src/spelunking/
  config.py geometry.py keys.py speed.py   pure helpers
  gate.py arbiter.py                       the safety logic
  control.py screen.py                     Controller and Screen protocols, stand-ins
  tools.py                                 the 15 tools Claude gets (ToolRunner)
  prompts.py                               the system prompt
  policy.py claude_cli.py                  the sign-in policy; finding Claude Code
  brain.py sdk_brain.py                    Brain protocol, ScriptedBrain, the Agent SDK session
  session.py manager.py                    one session; when sessions start and end
  usage.py                                 what a task used, and the line on the bar
  agent_thread.py log.py messages.py       plumbing
  check.py selftest.py headless.py demo.py cli.py app.py
  voice/   phrases, VAD, whisper.cpp transcriber, microphone
  mac/     Quartz input, capture, event tap, AppKit windows, permissions
  ui/      bar, overlay, settings, bridge (Qt signals), theme
tests/       runs anywhere; UI tests use Qt's offscreen platform
tests/mac/   Mac only; posts nothing, shows nothing
scripts/     sdk_smoke.py, calibrate.py, stt_check.sh, render_preview.py
```

Pure logic imports no Qt, no pyobjc and no SDK at import time, so it tests anywhere.
`spelunking/mac` and `spelunking/ui` are imported lazily.

Threads: Qt on the main thread; sessions, Claude and tools on the agent thread
(`AgentThread`); blocking mouse and capture calls in worker threads; the tap and the
microphone on their own threads. Other threads reach widgets only through Qt signals
(`ui/bridge.py`, `app._Signals`). `Gate` and `SessionManager.hold/release/user_active/kill`
are safe from any thread.

## Adding a tool

Add a `ToolSpec` and a handler in `tools.py` (call `gate.checkpoint`, action or not), a
test in `tests/test_tools.py`, an entry in `ui/bar.py` `ACTIVITY`, and a line in the system
prompt if Claude needs to know when to use it.

## Looking at interface changes

```
QT_QPA_PLATFORM=offscreen python scripts/render_preview.py /tmp/preview
```

draws the bar and the overlay to PNG files in a few states, on any machine.
