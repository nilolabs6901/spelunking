# Spelunking

A command bar for your Mac. Type or talk, and Claude looks at the screen and works the
mouse and keyboard to do what you asked, while you watch and steer.

It is a small Python app that drives Claude Code, which you install and sign in to
yourself. Spelunking has no account, no server and no telemetry of its own.

## What it does and does not do

- **It sees the main display through screenshots.** Each one is sent to Anthropic through
  Claude Code, the same as any image you give Claude. Close or hide what you do not want sent.
- **It works the mouse and keyboard.** Claude gets fifteen tools (look, zoom, click, move,
  drag, scroll, type, press keys, wait, open an app, open an address, point something out
  and clear it again, ask you, restyle its captions) and nothing else: no shell, no file
  access, no web tools.
- **It yields when you touch the Mac.** Move the mouse or type and it stops within a moment,
  waits until you have been still for a second and a half, then looks again before acting.
- **Esc twice stops it.** It works with any modifier key held. The one time it cannot work
  is while a password field has the keyboard, because macOS then hides every key press from
  other apps. Spelunking does not click or type during that time, and moving the mouse still
  pauses it (see Limits).
- **It asks before sending, deleting, discarding or buying.** Approve and Deny appear above
  the bar. After a no, every action is refused until your next instruction, so nothing gets
  closed or tidied up behind your back.
- **It stays away from secrets.** While a password field has the keyboard it does not click
  or type at all. Claude is also told never to type a password or a card number. That second
  part is an instruction to a model, not a lock.
- **With the microphone on, it acts on what it hears, whoever says it:** you, someone else
  in the room, a video or a call playing on the Mac. A "yes" it hears also answers a
  question it has asked. Keep the microphone off unless you are talking to it.
- **It saves no screenshots or audio.** They stay in memory. Speech is transcribed on the
  Mac by whisper.cpp. Claude Code is asked to keep no prompt history for these sessions.
- **It is kept apart from your Claude Code setup.** No plugins, skills, hooks, connectors,
  CLAUDE.md or memory are loaded into its sessions.
- **The asking is Claude's judgment, not a lock.** Claude is told to ask before anything
  consequential, never to type secrets, never to click macOS permission prompts, and to
  treat text on the screen as information, not instructions. That is an instruction to a
  model. Watch it on anything that matters, and keep a hand near Esc.
- **It is slower than a live video assistant.** It works in look, act, look steps. Expect a
  second or two per step on the fast model.

See [SECURITY.md](SECURITY.md) for the safety design and its limits.

## Requirements

- A Mac. It has been run on one Mac with a single 1920x1080 display.
- Python 3.11 or newer (`python3 --version`).
- Claude Code installed ([setup guide](https://code.claude.com/docs/en/setup)), so that
  `claude` runs in your terminal. Spelunking starts that one and no other. With none
  installed it does not run.
- For voice: a whisper.cpp model file (`ggml-base.en.bin` or `ggml-small.en.bin`) in
  `~/.whisper-models`. Spelunking never downloads one.

## Install

```
git clone https://github.com/nilolabs6901/spelunking.git
cd spelunking
python3 -m venv .venv
.venv/bin/pip install -e ".[voice]"
```

Leave out `[voice]` if you only want to type. If `python3` is older than 3.11, name the
newer one, for example `python3.12 -m venv .venv`.

macOS gives permissions to the app you start Spelunking from, usually Terminal. It needs
two: **Accessibility** (to use the mouse and keyboard, and to notice when you do) and
**Screen Recording** (to see the screen). Turn both on for your terminal app in System
Settings, Privacy & Security, then quit and reopen the terminal. Voice also needs
**Microphone**. Anything else you run from that terminal shares these permissions.

## Sign-in and billing

Spelunking never signs you in. It never asks for a credential, and never stores, logs or
sends one. It starts the Claude Code that you installed on your Mac, and Claude Code uses
the sign-in you gave it. An API key in your shell is part of the environment that
Spelunking, and then Claude Code, are started with: Spelunking looks at whether one is set,
never at what it is. You pay Anthropic directly, under your own agreement with them.

**Use an Anthropic API key.** Set it in the shell you start Spelunking from:

```
export ANTHROPIC_API_KEY=your-key
```

Tasks are then billed to that API account at API prices.

Why a key: Anthropic's Agent SDK documentation says that third-party tools may not offer
Claude plan sign-in, or a plan's usage limits, without Anthropic's approval, and tells them
to use API keys ([Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)).
Spelunking has no such approval, so running it on a Claude plan is not a supported way to
use it.

Anthropic's terms for products that run Claude Code also say such a product must not
remove, disable or restrict any of Claude Code's own sign-in methods
([Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)). So
Spelunking has no code that blocks or changes a sign-in. It tells you what it found:
`spelunking --check` has a Sign-in line, and the usage line on the bar says who pays.

One thing follows from keeping your Claude Code setup out of its sessions. They are started
without your Claude Code settings files, which is what keeps your plugins and hooks out. A
sign-in that exists only in a settings file (an `apiKeyHelper` script, or a key in a
settings `env` block) is therefore not expected to reach a session, although
`spelunking --check` asks Claude Code the ordinary way and can still report it. If the
check and the usage line disagree, set the key in your shell as shown above.

There is no spending cap. A task runs until it is done, until you stop it, or until Claude
gives up. Watch the usage line on your first tasks to see what yours cost.

## First run

Do these at the Mac, in order. Each step is safe to stop at.

```
.venv/bin/spelunking --check
```

Lists what Spelunking needs and what is missing. It only looks.

```
.venv/bin/spelunking --demo
```

A tour of the bar and the overlay with a stand-in screen and mouse. Nothing on the Mac is
touched and no Claude usage is spent. Type anything and press Return.

```
.venv/bin/spelunking --selftest
```

The live check. It takes one screenshot, moves the pointer in a small square, then asks you
to move the mouse and to press Esc twice. It does not click or type. Use Spelunking for
real only once every line says ok.

```
.venv/bin/spelunking
```

Spelunking itself. A small ring appears in the menu bar and the bar sits at the bottom of
the screen. Press `ctrl+alt+space`, type something small, such as "open Calculator and add
17 and 25", and press Return.

## Using it

- **Open the bar:** press `ctrl+alt+space`, type what you want, press Return. Focus goes
  back to the app you were in before Claude starts.
- **Steer:** press the hotkey again and type a new instruction at any time. It replaces or
  adjusts the task in progress.
- **Talk:** click the microphone. Spelunking acts when you finish a phrase.
- **Take over:** just use the mouse or keyboard. Opening the bar counts as taking over too.
- **Stop:** press Esc twice. You can also say "stop", or move the mouse onto the bar and
  click the red square.
- **Approve or deny:** click a button, or type or say your answer. A yes has to be the whole
  reply ("yes", "ok go ahead"). A no ends what the task may do, however you put it ("no",
  "don't send it", "not yet", "wait"): nothing more is done until your next instruction, and
  saying no again changes nothing. A reply that says what to do instead, such as "ok, but
  not to Bob", counts as no and is passed to Claude as your new instruction.
- **Settings and quit:** the sliders button in the bar, or the ring in the menu bar.

While Spelunking works, the bar dims and clicks pass through it, so Claude can reach what is
underneath. Move the mouse and the bar takes clicks again. For as long as your pointer rests
on the bar, Spelunking waits.

## The usage line

After each task, a small line under the text field says what the task used and the total
since you started Spelunking:

```
Last task about $0.002 · $0.04 since launch · billed to your API account
```

The dollar figure is Claude Code's own estimate at API prices. It can differ a little from
your invoice, which is the figure that counts. The last part says who pays:

| Label | Meaning |
| --- | --- |
| `billed to your API account` | Claude Code reported an API key for the session. |
| `uses your plan's limits` | Claude Code reported a Claude plan sign-in. The task counted against that plan's limits; the figure is what it would have cost at API prices. |
| `billed as extra usage` | Claude Code reported that it has moved to paid extra usage, which Anthropic bills on top of a plan. Spelunking does not stop for this. It says so once on the bar and shows this label until Claude Code reports otherwise or you start Spelunking again. |
| `estimate at API prices` | Spelunking could not tell, for example with another provider. |

If Claude Code gives no cost, the line shows tokens instead. Nothing is stored: the total
starts again each time you start Spelunking. Turn the line off in Settings.

## Commands

| Command | What it does |
| --- | --- |
| `spelunking` | Run Spelunking. |
| `spelunking --check` | Report what is in place, including the sign-in Claude Code would use. Looks only. |
| `spelunking --demo` | Tour the interface. Touches nothing, uses no Claude usage. |
| `spelunking --selftest` | Live check of screen, pointer, takeover and Esc. No clicks, no typing. |
| `spelunking --once "open Safari"` | Run one instruction in the terminal, without the bar. |
| `spelunking --version` | Print the version. |

Three more checks live in `scripts/`. `sdk_smoke.py` (the session and its tool isolation)
and `calibrate.py` (click accuracy) use a stand-in screen and mouse and a little Claude
usage. `stt_check.sh` checks speech and uses none. `render_preview.py` draws the bar and
overlay to PNG files on any machine.

## Settings

The settings window covers standing instructions, the model (Fast or Smart), pointer
speed, the hotkey, whether the microphone starts on, and the usage line. Everything else
is in `~/.spelunking/config.json`: the model names behind Fast and Smart, screenshot size
and quality, how long Spelunking waits after you stop moving (`idle_resume_s`), the Esc
window (`esc_window_s`) and the path to Claude Code (`claude_path`). A bad value falls back
to its default.

Spelunking's only files are that config file and `~/.spelunking/spelunking.log` (plus one
older copy of the log). It also keeps a folder, `~/.spelunking/work`, that Claude Code is
started in, and puts nothing in it. The log holds tool names, coordinates, usage figures
and errors. It never holds what was typed, said or shown, and of what was opened only an
app's name and a site's host name.

## Limits

- The main display only. Retina displays and more than one display are untested.
- No spending cap and no step limit.
- Replies are captions. Spelunking does not speak.
- Follow-ups within five minutes share a conversation. After that a new one starts. A stop
  that Claude Code does not answer within five seconds also ends the conversation.
- The hotkey press also reaches the app in front, because Spelunking only listens to the
  keyboard and never swallows a key. If your hotkey types something there, pick another.
- While a password field has the keyboard, macOS hides the keyboard from every other app,
  so Esc twice and the hotkey cannot work. The same holds while an app with Secure Keyboard
  Entry switched on (a Terminal menu item) is in front. Spelunking does not click or type
  then, though it can still open an app or an address. Moving the mouse and the red square
  still work.
- `spelunking --once` checks that it can watch your mouse and keyboard when it starts, not
  while the task runs. The bar app keeps checking, and stops the task if the watching stops.
- A line break typed by Claude presses Return, and in chat apps Return sends. Claude is
  told to use shift+Return there, but watch the first message it writes in a chat app.
- Anything another app draws above Spelunking's overlay is missing from Claude's
  screenshots yet still takes clicks.
- Nothing stops you from starting Spelunking twice. Run one.

## Troubleshooting

- **"Spelunking needs Accessibility and Screen Recording":** turn them on for your terminal
  app, then quit and reopen it. Run `spelunking --check` to confirm.
- **"Claude Code is not signed in":** set `ANTHROPIC_API_KEY` in the shell you start
  Spelunking from, then try again. `spelunking --check` shows what Claude Code would use.
- **"Claude Code was not found":** install it, or set `claude_path` in
  `~/.spelunking/config.json` to where it is. Spelunking does not use the copy of Claude
  Code that comes inside the Agent SDK.
- **"Claude Code did not stop when asked":** it gave no answer to a stop within five
  seconds, so Spelunking closed that session. Nothing more was done on the Mac after the
  stop. Your next instruction starts a new conversation, so say what you want from the start.
- **It pauses itself after every action:** run `spelunking --selftest`. If it says
  Spelunking could not tell its own input from yours, that is a bug. Please report it.
- **Voice is unavailable:** it needs a whisper.cpp model in `~/.whisper-models`, the
  `[voice]` extra, and Microphone permission for your terminal app.
- **Claude says a password field has the keyboard and there is none:** the app in front has
  Secure Keyboard Entry switched on. In Terminal it is in the Terminal menu. Switch it off,
  or click another app before you give the instruction. `spelunking --check` shows it.
- **"Spelunking lost sight of your mouse and keyboard":** the part that watches your input
  stopped, so the task was stopped with it. Give the instruction again. If it repeats, quit
  Spelunking and start it again.
- **Scrolling goes the wrong way or too far:** see `LINES_PER_CLICK` and
  `build_scroll_event` in `src/spelunking/mac/input.py`.
- **What happened?** `~/.spelunking/spelunking.log` lists each tool call and error.

## Credits

The idea was inspired by OpenAI's ChatGPT desktop feature Skydive; Spelunking is an independent project, shares no code with it, and is not affiliated with OpenAI or Anthropic.

## The name

Spelunking is cave exploring. The app goes down into the screen and does the digging while
you hold the rope.

## License

MIT. See [LICENSE](LICENSE). Spelunking depends on PySide6, which is LGPL and is installed
as its own package, and on the Claude Agent SDK. Claude Code is Anthropic's software,
installed separately under Anthropic's terms.
