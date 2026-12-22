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
- Start `spelunking`, `spelunking --demo`, `spelunking --selftest`, `spelunking --once` or
  `spelunking --listen-test` unless the person is at the Mac and asked for it. The listen
  test opens the microphone, and macOS may ask for permission.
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
- **Speech that is dropped is never logged, shown or sent.** The rules in
  `voice/attention.py` decide what happens to a phrase. A phrase they drop goes nowhere: no
  caption, no Claude session, no file. A voice log line holds an action and a reason code
  (`voice: drop name_only`) and a count for a run of the same line, never a word that was
  said, and never the name of another app.
- **A model's guess never approves.** While a question waits, `decide` passes only a plain
  no, a stop phrase or speech that says the name, and the judge is not asked. A judge's
  yes is weighed by the rules once more before anything is sent
  (`SpelunkingApp._on_judged`), with the stop count from when the phrase was heard. A
  spoken stop or no does not move that count, so it clears what is still with the judge
  itself (`_drop_waiting`), and so does switching the microphone off (`_set_mic`). The
  second look covers the time from when the phrase was begun until now, so a call that
  started while the judge was thinking counts. A phrase weighed a second time never counts
  as said after the name. Never let a judge, built-in or a model, answer a question or outrank a stop. A
  judge that hangs must not gather a line: `_JudgeThread.ask` refuses past `JUDGE_LINE`.
- **Holding the talk key is the name.** `InputArbiter` turns the key going down and up
  into "down", "up" or "cancel" (another key pressed while it is held is a shortcut).
  `MicListener.press` and `release` queue behind the captured audio, so a hold covers
  exactly that audio, and the times are read when the key moves. A held phrase passes as
  the name does (`Scene.held`), a stop is still a stop, and a microphone opened only for
  the hold is closed when it ends.
- **The conversation window comes after the question and the call checks.** In
  `decide`, `Scene.following` is weighed after a waiting question (a yes still takes the
  name) and after the check for other apps on the microphone. `_follow_until` is infinite
  while a task runs and gets its seconds when the task ends. Everything that changes the
  orb's listening look goes through `_update_listening_look`.
- **The conversation window is not an open door.** What is said in it without the name goes
  to the judge with `Asked.following`, which allows more than a request out of nowhere
  (`RulesJudge._continues`) and still refuses talk. A yes given that way counts only while
  the window is open. It renews the window for `FOLLOW_LIMIT_S` after the last call and no
  longer (`_called_at`), or a talkative room would keep it open all day. After a question
  from Claude one short answer passes unweighed, once per call (`_may_answer`): without
  that limit each answer's reply could ask again and let the whole room through.
- **A stop or a no is never the name.** `decide` weighs a stop phrase and a plain no
  before it looks for the name, and `reserved_name` keeps Settings from accepting a name
  or a spelling within a letter of one. Both halves are needed: the match is loose.
- **The eight seconds run on the microphone's own times.** They start when the name
  stopped being spoken (`Heard.ended`, read before transcription) and a phrase is in time
  when it began before they ran out (`Heard.started`). Never count them from when a
  transcript arrived: the speech model takes as long as it likes. One taken phrase ends
  them, and so does a question that appears.
- **Rules are tuned on the `dev` rows only.** `tests/data/addressing.tsv` and
  `tests/data/window.tsv` (the conversation window, and calls by an everyday name) mark
  each phrase `dev` or `held`. Change `RulesJudge` against `dev` rows; run `held` rows only to measure.
  `scripts/judge_report.py --misses` prints `dev` rows and never a `held` one. If the held
  numbers fail the bar in `tests/test_judge.py`, move the misjudged rows to `dev` and write
  new held rows before tuning again. `test_the_rules_keep_their_numbers_on_the_rows_they_are_tuned_on`
  holds the `dev` numbers. The held rows are not a blind test (same author, same way of
  writing phrases), and the README says so: keep it saying so, with the numbers as they
  are after your change.
- **Every window of the app stays out of the screenshots.** The orb is a window of its
  own. Its id goes into `Backends.exclude_ids` with the bar's and the overlay's
  (`shell.style(bar, overlay, orb)`), or Claude would see the orb and click on it. A new
  window needs the same.
- **The orb never holds the app up.** Frames are drawn on their own thread and never
  queue. If drawing fails, the orb closes, the bar shows as it did before, and the log
  gets one line with the error's name. The same holds at the start: `load_texture` turns
  every error from a damaged file into words, and `_build_orb` falls back to the bar when
  the window cannot be built.
- **The orb takes clicks only on the ball.** A window takes clicks over its whole frame
  or not at all, and the orb's frame is a square that floats above every app. So it lets
  clicks through unless the pointer is on the ball (`SpelunkingApp._watch_orb`), and
  always while Claude works or the settings window is open.
- **Where the orb goes is plain arithmetic.** `ui/orb_spot.py` keeps it wholly on the
  usable screen, stores its place per screen as a share of the screen (so it survives a
  new resolution) in `orb_spots`, and puts the text field next to it. The key is the whole
  screen's size: the usable part changes by a pixel whenever the Dock does. A press on the
  ball is a click unless it moves more than the system's drag distance.
- **The orb's window never changes size.** Only the ball in it does, about the point that
  `OrbWindow._drawn` gives: as far into the window as the window is into the screen. Clicks,
  drags, the microphone mark and the mask all ask `_drawn`, so none of them may assume the
  middle of the window. At rest the renderer draws a smaller frame from the same clock.
- **The orb's picture is the user's file.** The app reads `~/.spelunking/orb.png` and never
  copies, uploads or logs it. Tests use the disc that `tests/orb_fixtures.py` draws. Do not
  add artwork to the repository. The orb drawn by code (`builtin_texture`) stays switched
  off (`BUILTIN_ORB_READY`) until its look is settled.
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
  voice/   phrases, VAD, whisper.cpp transcriber, microphone, attention (the rules for
           speech), judge, micwatch (who else uses audio), listen_test
  mac/     Quartz input, capture, event tap, AppKit windows, permissions, micuse (Core Audio)
  ui/      bar, orb, orb_render, orb_texture, fold, overlay, settings, bridge (Qt signals), theme
tests/       runs anywhere; UI tests use Qt's offscreen platform
tests/data/  addressing.tsv, the phrases judges are measured on
tests/mac/   Mac only; posts nothing, shows nothing
scripts/     sdk_smoke.py, calibrate.py, stt_check.sh, render_preview.py, make_orb.py,
             orb_stills.py, orb_bench.py, judge_report.py
```

Pure logic imports no Qt, no pyobjc and no SDK at import time, so it tests anywhere.
`spelunking/mac` and `spelunking/ui` are imported lazily.

Threads: Qt on the main thread; sessions, Claude and tools on the agent thread
(`AgentThread`); blocking mouse and capture calls in worker threads; the tap, the
microphone, the orb's frames, the judge and the watch for other apps' audio each on a
thread of their own. Other threads reach widgets only through Qt signals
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
