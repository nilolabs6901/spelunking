# Security

## What Spelunking can do on your Mac

It takes screenshots of the main display and it moves the pointer, clicks, scrolls and
types, with the permissions you gave your terminal app. Whatever you could do at the
keyboard in the app in front, a task can do. Screenshots go to Anthropic through Claude
Code as part of the conversation. Treat it like handing the mouse to someone for a while:
stay at the Mac while it works.

## The safety design

1. **You can stop it.** Esc twice stops the task, with one blind spot described below.
   Moving the mouse or typing pauses it at once. A stop lasts until Claude has let go of
   the task: no new instruction starts before that, and if Claude Code gives no answer to a
   stop within five seconds its session is closed. If Spelunking cannot watch your input
   when you give an instruction, it does not act.
2. **Nothing acts on an old view.** A click or keystroke is refused unless Claude has a
   screenshot taken after your last instruction and after your last use of the Mac.
3. **A no is enforced, not just requested.** Claude is told to ask before sending, deleting,
   discarding, buying, installing or changing settings. After a reply that is a no and
   nothing else ("no", "don't send it", "not yet", the Deny button), every action is refused
   in code until you give a new instruction.
4. **It stays away from secrets.** While a password field has the keyboard, it does not
   click or type. Claude is told never to type passwords or card numbers.
5. **The session is boxed in.** Claude gets fifteen tools for the screen, mouse and
   keyboard. It has no shell, no file access and no web tools, and none of your Claude Code
   plugins, skills, hooks, connectors or memory.
6. **Little is kept.** Screenshots and audio stay in memory. The log holds tool names and
   numbers, never what was typed, said or shown.

## What the design does not cover

Points 3 and 4 depend partly on a model following instructions. Claude decides when
something is consequential enough to ask, and it can decide wrongly. A no that comes with
something else ("no, send it to Bob") is passed on as your new instruction. Nothing in code
holds Claude back then. It is only told not to close, discard or undo anything you did not
ask for.

Esc has a blind spot. While a password field has the keyboard, or an app with
Secure Keyboard Entry switched on is in front, macOS hides key presses from every other
app, so Esc twice and the hotkey cannot be seen. Spelunking does not click or type during
that time, but it can still open an app or an address. The mouse still pauses it and the
red square still stops it. Whether a password field has the keyboard is something
Spelunking asks macOS. If macOS gives no answer, it is taken as no. A text is typed in
pieces with that check between them, so the first few characters after a Tab into a
password field may still be typed.

The bar app keeps checking that it can watch your input and stops a task when it cannot.
`spelunking --once` only checks when it starts.

With the microphone on, anything it hears is taken as coming from you, whoever says it:
another person, a video, a call. A "yes" it hears answers a question it has asked. Keep
the microphone off when you are not talking to it.

Text on the screen is treated as information, not instructions, and Claude is told to say
so when a page or message asks for something you did not. That is also an instruction to
a model. A web page, an email or a document can still mislead it. Do not leave a task
running unattended on content you do not trust.

Spelunking does not sandbox the apps it drives, has no spending cap and no step limit, and
cannot see what another app draws above its overlay.

## Reporting a problem

Please report security problems through GitHub's private vulnerability reporting on this
repository (Security tab, "Report a vulnerability"), not in a public issue. Say what you
did, what happened, and the version (`spelunking --version`).
