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
- **With the microphone on, it waits for its name.** It acts on speech that starts or ends
  with "Spelunking" (you can pick another name) and drops the rest. "Stop" needs no name,
  and neither does a plain "no" to a question it asked. A "yes" does: approving takes
  a click or the name. What it drops is not shown, not logged, and never leaves your Mac.
- **It cannot tell voices apart.** Anyone who says the name is taken as you: someone else
  in the room, a video, a call on speaker. After the name on its own, the next thing said
  is taken too, whoever says it. Set "Answer to" to Everything and it acts on all it
  hears, as versions before 0.3.0 did. Keep the microphone off unless you are talking to
  it.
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
- **Talk:** click the microphone and say the name with what you want, first or last:
  "Spelunking, open Safari" or "open Safari, Spelunking". Say the name on its own and the
  next thing you start to say within eight seconds counts. See "Who the microphone
  answers to" below.
- **Take over:** just use the mouse or keyboard. Opening the bar counts as taking over too.
- **Stop:** press Esc twice. You can also say "stop", or move the mouse onto the bar and
  click the red square.
- **Approve or deny:** click a button, or type or say your answer. A yes has to be the whole
  reply ("yes", "ok go ahead"). A no ends what the task may do, however you put it ("no",
  "don't send it", "not yet", "wait"): nothing more is done until your next instruction, and
  saying no again changes nothing. A reply that says what to do instead, such as "ok, but
  not to Bob", counts as no and is passed to Claude as your new instruction. By voice, a
  yes needs the name ("Spelunking, yes") unless "Answer to" is set to Everything. A plain
  no needs none.
- **Settings and quit:** the sliders button in the bar, or the ring in the menu bar.

While Spelunking works, the bar dims and clicks pass through it, so Claude can reach what is
underneath. Move the mouse and the bar takes clicks again. For as long as your pointer rests
on the bar, Spelunking waits.

## The orb

Spelunking can show an animated orb in place of the bar. Put a prepared picture at
`~/.spelunking/orb.png` and start Spelunking again. The orb sits at the bottom of the
screen. The text field opens above it when you press the hotkey or click the ball, and
folds away six seconds after you are done with it. Only the ball takes clicks. The glow
around it lets them through to whatever is beneath, and so does the whole orb while Claude
works. While the settings window is open the orb steps out of its way. With no picture
there, nothing changes and the bar shows as before.

To move the orb, drag the ball anywhere on the screen. It stays wholly on the screen, and
the text field and captions follow it, opening below the orb when it is at the top. It
comes back to the same place next time, kept per screen. "Put the orb back" in the menu
bar menu returns it to the bottom center. It cannot be dragged while Claude works.

While nobody needs it, the orb rests at a little under half its size. It grows to its full
size when you call it by name, hold the talk key or open the text field, and while Claude
works, waits for an answer or listens for your next command. A moment after that is over
it settles back. In a corner it rests in the corner and grows out of it. Talk in the room
moves its rings and nothing else. Untick "Small while it waits, full size in use" in
Settings to keep it full size.

To prepare a picture, start from one of a glowing ball on a dark background and say where
the ball is: its centre and its radius, in pixels.

```
.venv/bin/python scripts/make_orb.py picture.png --circle 960,540,380
```

This writes `orb.png` and a second picture with the circle drawn on it, so you can check
the fit. Copy `orb.png` to `~/.spelunking/orb.png`. The picture stays yours: Spelunking
reads the file and never copies, sends or logs it.

The orb's movement and colour say what is going on. It drifts while idle, ripples with
your voice, flares when it takes what you said, swirls faster while Claude thinks, and
sends out a ring for each click and keystroke. It turns purple while it waits for your yes
or no, amber while paused and red after an error. A small microphone on it means it is
listening, with a pause mark while another app has the microphone.

It redraws many times a second, which costs a little processor time for as long as it is
on screen. Settings has Motion: Full, Calm (slower, with fewer redraws) and Still (a
picture that only changes colour). With Reduce motion switched on in macOS it stays still,
and nothing is drawn while the display is asleep or locked. If a picture cannot be used,
or the file is damaged, Spelunking says why and shows the bar.

## Who the microphone answers to

**Hold to talk.** Hold right Option, say what you want, and let go. It listens while the
key is down even when the microphone is off, needs no name, and sends what you said as
soon as you let go, pauses and all. A yes said while holding answers a question. If you
press another key while holding, it was a shortcut (option+e and the like) and nothing is
sent. The key can be changed or switched off under "Hold to talk" in Settings. The orb
brightens while you hold. A tap shorter than a quarter of a second sends nothing.

**Keep listening.** After it takes a command, the next one needs no name for 20 seconds,
so you can go back and forth without saying the name each time. The seconds stop while it
works and start again when it is done, and the orb stays bright while they last. "That's
all" (or "thanks" with the name) ends them, and so do Stop, Esc twice and switching the
microphone off. Choose 10, 20 or 60 seconds, or Off, under "Keep listening" in Settings.

What is said in those seconds has to sound like a command: "make it bigger", "the other
one", "now open the invoice". Built-in rules weigh it, and other talk near the Mac is
dropped. What does sound like a command is taken, whoever says it. Each command it takes
starts the seconds over, but only for three minutes after you last used the name or the
talk key, not counting the time it works. When Claude's last words were a question, one
short answer goes through as it is, whatever it sounds like, once for each time you call
it. A yes to an approval question still takes the name or the talk key, so an overheard
yes approves nothing.

Settings has "Answer to", with three choices. Name only is the default.

| Choice | What is acted on |
| --- | --- |
| Name only | Speech that starts or ends with the name. |
| Smart (experimental) | The same, and speech without the name that reads as a request for this Mac. |
| Everything | All speech, as before 0.3.0. |

In every choice but Everything:

- "Stop" stops a running task without the name. Said while nothing runs, it does nothing.
- While a question waits, only a plain no, a stop or speech with the name counts. An
  overheard "yes", or any other sentence, neither approves nor turns the question down.
  The question shows how to approve by voice.
- While another app has the microphone (a call, dictation), only the name, stop and no
  count, and the microphone button shows a pause mark. To know that, Spelunking asks macOS
  about twice a second which apps are capturing or playing sound. The answer stays in
  memory and is never logged. This needs macOS 14.2 or newer. On older versions the rule
  does nothing. You can switch it off in Settings.

How the name works:

- It counts at the start of what is said or at the end, and nowhere in between. Talk
  about it is not a call: "Spelunking is fun" and "I love spelunking" are left alone. That
  is a guess from the words around it, and it is sometimes wrong. If the name is a word
  that comes up in your own talk, as "bill" and "will" do, a rarer one in Settings will be
  misheard less.
- Said on its own, it opens eight seconds. The next phrase begun in that time is taken,
  however long it is and whoever says it, and then the eight seconds are over. The name
  twice, or with only a greeting ("hey there, Spelunking"), is the name on its own. A
  question that appears closes the eight seconds, so nothing overheard answers it.
- It is matched loosely, because speech models write it in many ways. A name of five
  letters or fewer has to sound the same, or "will" would be taken for "Bill". If yours
  writes it oddly, add that spelling under Extra spellings. For the same reason Settings
  refuses a name that is, or sounds like, a word that stops, answers or greets: "Walt" is
  one letter from "halt". A stop or a plain no is never taken for the name. Extra
  spellings follow the same rules, and Settings says which ones it leaves out.

`spelunking --listen-test` prints what it hears and what would happen to it. It starts no
Claude session and writes nothing.

**Smart is experimental. It runs on built-in rules:** lists of words for working on a
computer and for people talking to each other, and the names of the apps in your
Applications folders, so that "open Figma" counts. No language model is involved and
nothing is downloaded. For two minutes after an instruction it also takes a short
follow-up, such as "again" or "the other one".

How well it does is not settled. The rules were tuned on two thirds of a list of 300
written phrases (`tests/data/addressing.tsv`) and measured on the rest. There they took
31 of 36 requests, and wrongly took 2 of 112 checks of room talk, phone calls, thinking
out loud and dictation (one phrase, checked twice). That is the best case and not a blind
test: both parts of the list came from one author and one way of writing phrases, and
none was recorded in a real room. An independent review then tried an earlier version of
the rules on phrases of its own. Of talk at home it took 0 of 50. Of talk in a warehouse
office it took 10 of 50, of a phone call 4 of 30, and of 50 requests worded its own way
it took only 19. Words such as "site", "dock", "terminal", "go back" and "refresh" have
needed more around them since. Those phrases were used to make that change, so they no
longer measure it, and no fresh measurement has been made. Expect mistakes both ways, and
more of them where people talk about computers, files or shipping. Watch it in your own
room with `--listen-test` before you rely on it, and stay on Name only if in doubt.

In the seconds after a command the rules are looser, because "send it" has something to
lean on. A second list of 120 phrases, commands and talk for exactly that moment
(`tests/data/window.tsv`), was split the same way. On the part kept aside they took 19 of
20 commands and none of 20 lines of talk, and on the kept part of the first list, asked in
that moment, 33 of 36 and 1 of 56. The same warning holds: one author, written phrases, a
best case. `scripts/judge_report.py --window` prints these numbers.

Two things soften a wrong yes: a task that Smart started stops on a plain "no" in its
first six seconds, before its first click or keystroke, and Claude still asks before
anything consequential.

A how-to video says what you would say: about a third of such lines on the list were
taken. If you play videos with Smart on, set `voice_quiet_when_playing` to `true` in the
config file. Speech without the name is then dropped while another app plays sound.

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
| `spelunking --listen-test` | Listen and print what would be taken and why. Starts no Claude session and writes nothing. |
| `spelunking --version` | Print the version. |

Three more checks live in `scripts/`. `sdk_smoke.py` (the session and its tool isolation)
and `calibrate.py` (click accuracy) use a stand-in screen and mouse and a little Claude
usage. `stt_check.sh` checks speech and uses none. `render_preview.py` draws the bar and
overlay to PNG files on any machine. `make_orb.py` prepares an orb picture, `orb_stills.py`
draws the orb in each state to one PNG, `orb_bench.py` times it, and `judge_report.py`
prints how the built-in rules do on the list of phrases.

## Settings

The settings window covers standing instructions, the model (Fast or Smart), pointer
speed, the hotkey, whether the microphone starts on, the usage line, the orb, its size at
rest and its motion, and the microphone: who it answers to, its name, extra spellings of the name, and
whether it stays quiet while another app has the microphone. A name that sounds like a
stop, a yes or a no is refused there. Everything else is in
`~/.spelunking/config.json`: the model names behind Fast and Smart, screenshot size and
quality, how long Spelunking waits after you stop moving (`idle_resume_s`), the Esc window
(`esc_window_s`), the path to Claude Code (`claude_path`) and whether speech without the
name is dropped while another app plays sound (`voice_quiet_when_playing`). A bad value
falls back to its default.

Spelunking's only files are that config file and `~/.spelunking/spelunking.log` (plus one
older copy of the log). It also keeps a folder, `~/.spelunking/work`, that Claude Code is
started in, and puts nothing in it. It reads `~/.spelunking/orb.png` if you put one there
and never writes it. The log holds tool names, coordinates, usage figures and errors. It
never holds what was typed, said or shown, and of what was opened only an app's name and a
site's host name. For speech it holds what was done with a phrase and a reason code, such
as `voice: drop name_only`, with a count when the same line repeats, and never a word that
was said.

## Limits

- The main display only. Retina displays and more than one display are untested.
- The orb, the name rules and the check for other apps on the microphone are new in 0.3.0.
  They are covered by tests that run with stand-ins. What only a real Mac can show (which
  clicks the orb takes, the check for other apps' sound, Reduce motion, a sleeping display)
  has had very little use so far, or none.
- Smart is experimental. Its numbers are a best case measured on written phrases (see "Who
  the microphone answers to").
- The name also counts at the end of a sentence. Sentences that are plainly about it are
  left alone, but one that merely ends with it can still be acted on.
- Spoken commands are English: the words for stop, yes and no, a greeting before the
  name, and all of Smart's rules. Letters outside a to z in a name are dropped, so such a
  name matches poorly. Pick a name in plain letters.
- The bar and the orb are windows on your screen. They are left out of the screenshots
  Claude gets, and they do show in a screen share or a recording made by another app.
- Without a picture at `~/.spelunking/orb.png` there is no orb. One drawn by code exists
  and is switched off until its look is settled.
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
- **It ignores what I say:** it waits for its name unless "Answer to" is set to
  Everything. Run `spelunking --listen-test` to see how the speech model writes the name,
  and add that spelling under Extra spellings in Settings. The log says why a phrase was
  dropped, for example `voice: drop name_only`.
- **It acted on something that was not meant for it:** with "Answer to" on Smart, switch to
  Name only. If a sentence ended with the name, pick a name that does not come up in talk.
- **"The picture at ~/.spelunking/orb.png cannot be the orb":** the message says why. Make
  the file with `scripts/make_orb.py`.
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
