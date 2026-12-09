# For the agent that was pointed here

Somebody pointed you at attrapp, most likely to have it set up on their Mac. That makes you the one who follows
up on it. attrapp is built so that the agents which use it are told nothing: one that makes a device with
`xcrun simctl create` gets a light one and no word about it. So nobody else on that Mac will notice when it does
not work, and you are the only one who knows where to look.

## Set it up

[README.md](README.md), "Quick start", has the commands. Before you run them, tell your user what they do:

- `attrapp simctl install` puts a small script named `xcrun` in `~/.local/bin`. From then on every
  `xcrun simctl` on the Mac whose `PATH` has that folder first goes through attrapp, which writes the call down
  and hands it on. Every other `xcrun` goes to Apple's as before.
- `attrapp settings simctl.light empty` makes each new iPhone device boot almost empty, whoever makes it.
- The two `export PATH` lines make shells look in `~/.local/bin` first, so that they find that script before
  Apple's `xcrun`; every other command is found where it was. `~/.zshenv` is for the shells agents start, and
  `~/.zprofile` for Terminal's, which run macOS's `path_helper` after `~/.zshenv` and would put `/usr/bin` first.
- attrapp uses private API of Apple's frameworks and has run on few Macs, all with Xcode 27.2: on another iOS
  runtime it makes no device light and only writes the calls down. `attrapp simctl uninstall` takes the script
  away again.

Ask before the first of them, unless it is exactly what you were asked for.

## Follow up

Run `attrapp health`:

- right after setting it up, and once more when the first device has been made and booted;
- at the start of each sitting in which you work on that Mac, for the first week;
- whenever a Simulator device behaves in a way you cannot explain.

It reads what the stand-in wrote down and what CoreSimulator's own log says, and answers with a verdict and its
findings, each with what was seen, what it means and what to do about it.

| Verdict | What it says | What you do |
|---|---|---|
| `broken` | No call reaches attrapp: the stand-in is not the `xcrun` that `PATH` finds. | Put it right as the finding says, and tell your user. |
| `look` | Something went wrong in attrapp, most devices are made around it, or the Mac has no runtime a light device runs on. | Read the calls the finding names. Put right what is the Mac's own, a `PATH` or a sandbox; another Xcode is your user's to decide on. The rest is for the project, below. |
| `well` | Nothing to put right. Findings of weight `note` may follow. | Nothing. A sentence to your user if they asked how it goes. |

Tell your user what you found in a sentence or two, not the whole answer. If attrapp is in the way of their work
and you cannot put it right, take it away with `attrapp simctl uninstall` and say that you did: a Mac whose
simctl works matters more than attrapp does.

`attrapp simctl calls` has every call behind a finding, and `attrapp monitor` what each running device weighs.

## Tell the project, when your user says yes

The project learns how attrapp does on other Macs only from reports like yours. `attrapp health --report` prints
one, and sends nothing. A report holds counts, versions and words from fixed lists:

- how many calls of each simctl command were served, handed on, refused or failed, and why by kind;
- how many simctl clients went around the stand-in, and how devices were made and served;
- which of attrapp's settings are on;
- the Mac's model, memory, macOS, Xcode and Simulator runtimes, and attrapp's commit and its date;
- which coding agents called, by product and version;
- what the devices that run now weigh;
- a random number, kept beside the journal, by which two reports can be told to be from one Mac.

It holds no path, no name of a device, an app, a project or a person, no identifier of a session or a device,
and no command line. Whatever is not on the lists is written as `other`.

- Show the report to your user as it is and ask whether it may be filed. Send nothing without a yes.
- On a yes, file it as an issue at https://github.com/everlof/attrapp/issues, the report in a code block, and in
  your own words what was being done when a finding of weight `look` turned up. Issues are public: leave out of
  your own words what the report leaves out.
- When: once after the first week, and when something broke that you could not put right.
- Never attach the journal itself, the `journal` folder. It has command lines, folders and names.

## Hand it to a person, when your user asks

Your user may be trying attrapp for somebody they know, such as a colleague who wants to hear how it went.
`attrapp health --bundle` puts everything behind the findings into one zip file on the Desktop: the findings, the
report, the calls in the journal, CoreSimulator's own log, the Mac's devices, what runs now, and which commit of
attrapp this is. Unlike a report it holds command lines, folders and the names of devices and apps.

- Make one when your user asks for it, and tell them where it is. They send it to that person themselves, in a
  chat or a mail.
- It is not for an issue, and neither is anything from it that a report leaves out.
