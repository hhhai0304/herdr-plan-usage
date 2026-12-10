# Plan Usage

Every agent's usage meters in the herdr tab bar, plus one popup with the detail.

The tab bar line is one segment per agent, showing only the numbers that matter:
timed quotas as percentages (`GPT 12/02` = 12% of the 5-hour window, 2% of the
weekly), money meters as amounts (`DS $6.43`), and the countdown to the next reset.

```
GPT 12/02 4h21m · OR $0.00/$1.00 6d15h · DS $6.43 · AGY 00% 6d23h · CC 01/00 $69.86 3h11m
```

Where that line shows depends on the client: herdr's tab bar (`ui.tab_bar_right`),
the browser page **https://ssh-pi.haiho.net/usage/** (`web/index.html` plus the
`usage.json` that `plan-usage-web.timer` writes), and the Herdr app — beside its
tab bar, with a dialog for the detail — through the `plan-usage` mod, see
[The Herdr app](#the-herdr-app-windows-desktop). The `hc` terminal that used to
carry the line is retired, see [herdr-core](#herdr-core-hc).

`prefix+u` opens the popup: every window of every agent, a bar per window, the
reset on your own clock, and a plain-language reason when something cannot be read.
`s` in the popup opens the settings screen; `s` again goes back.

```
  ⚠ 1 agent without a reading — see below

  Codex  Plus  you@example.com                                 4h21m   24%
    5h                      ━━━━━━━━━━━━━━━━━━━  24%  4h21m · Today 19:42
    Weekly                  ━━━━━━━━━━━━━━━━━━━   4%  6d18h · Tue 09:29

  OpenCode                                                               –
    ⚠ No active subscription — renew on opencode.ai

  OpenRouter                                                   6d15h    0%
    Credits                 ━━━━━━━━━━━━━━━━━━━   0%  6d15h · Tue 07:00

  DeepSeek                                                           $6.43
    Balance                 $6.43

  Antigravity  Free                                            6d23h    0%
    Weekly · Claude and GPT ━━━━━━━━━━━━━━━━━━━   0%  6d23h · Tue 15:20

  Command Code  GOAT                                           3h11m    1%
    5h                      ━━━━━━━━━━━━━━━━━━━   1%  3h11m · Today 20:35
    Weekly                  ━━━━━━━━━━━━━━━━━━━   0%  6d18h · Thu 05:15
    Credits                 $69.86

  updated 20s ago · s setup · r refresh · q close
```

## Install

```bash
herdr plugin install hhhai0304/herdr-plan-usage
herdr plugin action invoke hhhai0304.plan-usage.setup   # prints the config snippet, `c` copies it
```

Requires Python 3.9+ reachable as `python` (what the manifest calls) — a POSIX host
that only ships `python3` needs a `python` symlink on PATH. Nothing else: no build
step, no dependencies, stdlib only.

Paste the snippet into `~/.config/herdr/config.toml`. If that file already has a
`[ui]` table, move the keys into it — TOML does not allow a second `[ui]` — and if
`tab_bar_right` already lists something, add the entry to the array instead of
replacing it.

```toml
[ui]
tab_bar_right = [
  { type = "command", command = "$HOME/.config/herdr/plugins/config/hhhai0304.plan-usage/tab-bar.sh", interval_seconds = 15, timeout_seconds = 25 },
]

[[keys.command]]
key = "prefix+u"
type = "plugin_action"
command = "hhhai0304.plan-usage.open"
description = "plan usage"
```

Then `herdr server reload-config` (or restart herdr).

`tab-bar.sh` is a one-line shim the plugin rewrites on setup and on every herdr
start, so the config keeps working when herdr's internal install path changes.
On Windows the shim is `%APPDATA%\herdr\plugins\config\hhhai0304.plan-usage\tab-bar.cmd`.

## What it detects

No provider list to maintain: a provider appears when its login is on the machine,
and disappears when it is gone. A CLI installed without a login stays hidden
until you enable it in setup.

| Agent | Login read from | Usage read from |
|---|---|---|
| **Claude Code** | `~/.claude/.credentials.json` (or `$CLAUDE_CONFIG_DIR`), macOS Keychain | `api.anthropic.com/api/oauth/usage` |
| **Codex / ChatGPT** | `$CODEX_HOME/auth.json`, then pi's `openai-codex` login | `chatgpt.com/backend-api/wham/usage` |
| **OpenCode Go** | pi's `opencode-go` key | `opencode.ai/inference/go/v1/usage` |
| **OpenRouter** | pi's `openrouter` login, `$OPENROUTER_API_KEY` | `openrouter.ai/api/v1/key` |
| **DeepSeek** | pi's `deepseek` key, `$DEEPSEEK_API_KEY` | `api.deepseek.com/user/balance` |
| **Antigravity** | `agy`'s own token (`~/.gemini/antigravity-cli/`) | Cloud Code `retrieveUserQuotaSummary` — one row per quota group, named the way Google names it (`Gemini`, `Claude`, or the free tier's combined `Claude and GPT`) |
| **Command Code** | pi's `command-code` key, `$CMD_API_KEY` / `$COMMAND_CODE_API_KEY` | `api.commandcode.ai/alpha/billing/credits` — the 5-hour and weekly windows are money spent against a dollar cap, so the percentage is computed here and the dollar pair rides along; the monthly credit pool is a balance |
| **anything else** | a `[custom.<name>]` command you write | that command's JSON output |

pi is the important one here: it holds OAuth logins for Codex and OpenRouter and
API keys for OpenCode Go, DeepSeek and Command Code, so a machine that only uses
`pi` still gets all five meters without installing a separate CLI for each vendor.

## Setup pane

`s` inside the popup, or `herdr plugin action invoke hhhai0304.plan-usage.setup`.

| Key | |
|---|---|
| `↑` `↓` | move |
| `space` | show / hide this agent |
| `b` | include / exclude it from the tab bar (the popup keeps it) |
| `l` | edit its tab bar label (Enter keeps, Esc cancels, empty resets) |
| `r` | refresh now |
| `c` | copy the config snippet |
| `s` | back to the usage screen (the standalone pane has no usage screen; `q` closes) |
| `q` | close |

Every change is written to `config.toml` in the plugin config directory
(`herdr plugin config-dir hhhai0304.plan-usage`) the moment you make it.

## Config

All keys, with defaults, live in [`config.example.toml`](config.example.toml). The
ones that change the tab bar line:

```toml
focus = "all"          # all · agent-first · agent-only (follow the focused pane's agent)
bar_errors = false     # true = an agent with no reading shows `⚠` instead of nothing
order = ["codex", "deepseek"]        # explicit order, the rest follow
separator = " · "

[codex]
label = "GPT"                        # the tab bar label
bar = true                           # false = popup only
enabled = true                       # false = hide everywhere (and stop fetching)
windows = ["session", "weekly"]      # which meters; absent = all
```

`windows` accepts window kinds (`session`, `daily`, `weekly`, `monthly`, `credits`,
`spend`, `balance`), a window's label, or a model name. An unknown token is
ignored rather than blanking the row.

### Anything not on the table

A command that prints one JSON object:

```toml
[custom.together]
name = "Together"
label = "TG"
command = "my-usage-script"
```

```json
{"plan": "Pay-as-you-go", "account": "me@example.com",
 "windows": [{"kind": "weekly", "used": 42, "resets_at": "2026-12-01T00:00:00Z"}]}
```

`kind` is one of `session`, `daily`, `weekly`, `monthly`, `credits`, `spend`,
`balance`. `amount` replaces `used` for a money meter.
(`{"kind": "balance", "amount": "$6.43"}`.)

## When it refreshes

| Who | When |
|---|---|
| tab bar | every 15 s, but it only reads the cache |
| cache | one fetch per agent per 5 minutes, in the background |
| popup / the app's dialog (`json`) | one fetch per agent per 2 minutes |
| agent turn ends | a fetch if 2 minutes have passed |
| `r` / the refresh action | one fetch per agent per 30 s |

A 429 or a network failure keeps the last good reading and records the reason;
the reason shows in the popup and `~` in the tab bar means the number is older
than `stale_after` (15 minutes by default). An agent whose subscription lapsed
keeps its explanation but leaves the tab bar alone.

## herdr-core (`hc`)

The meter does not require the TUI. To migrate its settings, copy the plugin's
`config.toml` to `$XDG_CONFIG_HOME/plan-usage/config.toml` (normally
`~/.config/plan-usage/config.toml`) or `%APPDATA%\plan-usage\config.toml` on
Windows. Standalone commands use that file when present; an explicit plugin
config directory still wins. Use `focus = "all"` for Core and `plan_usage.py
panel` for details; `open` and focused-pane detection belong to the TUI.

**Retired surface (2026-12-10).** herdr-core has no tab bar and no plugin
surface, so the line used to live in the title of an `hc` terminal named `usage`
(`hc_usage.sh watch`, started by `hc-usage.timer` on the Pi and the `HcUsage` task
on the desktop). It was removed because that terminal earned nothing: the Herdr
app draws its own line and dialog from the same cache, and the browser page
covers the Ovis/Herdr-free case. Keeping it also meant a terminal that had to be
re-created within two minutes of every `hc` core restart, reboot or closed tab.

The scripts stay, and `once` is still the way to print the line from a script or
an agent (it refreshes under the same 30 s floor):

```bash
hc_usage.sh once     # print the line after a refresh
hc_usage.ps1 once    # the Windows twin (pwsh -File hc_usage.ps1 once)
```

`start` and `watch` are still there for a machine where a terminal title *is* the
only surface, but nothing enables them any more. To bring the meter back:

```bash
systemctl --user link ~/dev/herdr-plan-usage/hc-usage.service
systemctl --user link ~/dev/herdr-plan-usage/hc-usage.timer    # every two minutes
systemctl --user enable --now hc-usage.timer
```

The timer is a local file on the Pi rather than part of this repo, so a machine
that never had it needs the unit written out first (`OnBootSec=30s`,
`OnUnitActiveSec=2min`, `WantedBy=timers.target`).

On Windows: `Enable-ScheduledTask -TaskName HcUsage`. The script finds
`herdr-core.exe` under `%LOCALAPPDATA%\Programs\herdr-core` and falls back to
`hc`/`herdr-core` on PATH.

`start` is idempotent, so restarting the unit never stacks a second terminal.
`watch` repaints the title and the body every `REFRESH_SECONDS` (120 s); the
fetches themselves still obey the same 5-minute floor, so both surfaces cost one
cache, not two. The body is `plan_usage.py detail` — `panel_lines` with its live
footer dropped, so a terminal that only repaints shows the per-window bars
instead of keys it cannot take.

### The browser page (`web/`)

The `usage` terminal already repaints the detail, but a terminal is the wrong shape
on a phone: the same data is also a page at

```
https://ssh-pi.haiho.net/usage/
```

It sits behind the Access gate that already protects Ovis, so it needs no new
hostname, tunnel route or policy. The page is static — one file, no server of its
own — and `plan_usage.py web` writes its data:

```bash
web_export.sh                    # plan_usage.py web > ~/.local/share/plan-usage-web/usage.json
plan-usage-web.timer             # systemd user timer, every 2 minutes
systemctl --user link ~/dev/herdr-plan-usage/plan-usage-web.{service,timer}
systemctl --user enable --now plan-usage-web.timer
```

nginx serves both halves from the Ovis vhost (`/usage/` → `web/`,
`/usage/usage.json` → the data file); the page reloads the file every 60 s and
labels each reading with how old it is. Nothing is fetched from a vendor by the
browser — the logins stay on the machine.

## The Herdr app (Windows desktop)

The app has no tab-bar plugin surface, and its `tabs` mod only follows the live
title of a terminal whose program is a known *agent* (`if (!lead?.program?.agent)
return base;`). So the app gets the meter from a **personal mod** that draws it:
the line sits in its own block to the right of the tab bar, and clicking it opens
the same detail as a dialog. Neither needs a terminal or `hc`: the mod asks
`plan_usage.py` for the line (`bar`) and for the rows (`json`).

| Piece | Where |
|---|---|
| `plan-usage` mod (the line, the dialog, the palette entry) | `herdr-app/mods/plan-usage/` → `~/.config/herdr-app/mods/plan-usage/` |
| `main-usage` layout (the clone whose `tab-row` holds that block) | `~/.config/herdr-app/layouts/main-usage.json` |

Install on a machine that has the app (once; both files are personal, so the app
never overwrites them):

```sh
mkdir -p ~/.config/herdr-app/mods/plan-usage
#   copy main.js + mod.json from herdr-app/mods/plan-usage/ there
herdr-app do layout.clone '{"name":"main","as":"main-usage"}'
#   then wrap the "tabs" block in a row and add the "usage" block beside it
herdr-app check ~/.config/herdr-app/mods/plan-usage
```

```json
{ "id": "tab-row", "type": "row", "size": { "px": 42 }, "resizable": false,
  "children": [
    { "id": "tabs", "type": "block", "content": { "mod": "tabs" }, "window_drag": true },
    { "id": "usage", "type": "block", "size": { "px": 260 }, "window_drag": true,
      "content": { "mod": "plan-usage", "props": { "fit": "usage" } } } ] }
```

- `"props": { "fit": "usage" }` makes the mod `layout.resize` that block to the
  width of the line as it repaints; without it the block keeps 260 px and leaves
  a gap when the line is short. The `42` is this layout's tab-bar height — keep
  whatever `main` on that machine uses.
- The mod runs `plan_usage.py bar` (same 5-minute floor) every 60 s and paints
  the last line it read; a machine without the script shows `Plan usage`.
- Clicking the line, or `Ctrl+Shift+P` → **Plan usage**, opens the dialog: the
  mod runs `plan_usage.py json` for every window of every provider, draws a bar
  per window, and re-reads it every 30 s. `r` refreshes now (`json now`, the
  same 30 s floor), `q` or Esc closes. The interactive panel (`s` setup) stays a
  shell command, `plan_usage.py panel` — a tab started from the mod outlives the
  program and leaves a shell behind.
- `mod.json` declares `"overlay": { "kind": "dialog", "width": 620 }`, which the
  app honours as it does for its own `machine-add` (checked on 0.1.18; the source
  machine for that shape ran 0.1.21).
- A clone is yours forever: app updates to the shipped `main` layout and
  `workspace-status` mod do **not** reach `main-usage` / `plan-usage`. After a
  notable app update, re-clone the layout and re-apply the `tab-row` edit.
- Deploying the repo copy is two files; the app writes `jsconfig.json` and the
  `.d.ts` beside them itself.

## Security

Read-only, by design:

- Credentials are read per fetch and sent only to that vendor's own usage endpoint,
  over TLS, with redirects refused so a bearer token cannot be forwarded.
- Nothing is refreshed or written: refreshing is each CLI's job, and rotating a
  refresh token from outside can sign that CLI out. An expired token is reported,
  never renewed.
- The cache holds plan names, percentages and reset times — no tokens, no email
  addresses are stored beyond the account label a vendor returns.

## Development

```bash
python -m unittest discover -s tests -t . -v      # 73 tests, no network, no credentials
python plan_usage.py bar --demo                    # sample line
python plan_usage.py json --demo                   # what the app's dialog draws
python plan_usage.py panel --demo                   # sample popup (q closes)
python plan_usage.py probe antigravity             # one provider's normalized answer, no cache write
herdr plugin link .                                 # develop against this checkout
```

Adding an agent: one `Provider(...)` entry in `planusage/providers.py` — its
credential source, a `fetch()` returning `{plan, account, windows}`, and a
`presence()` that answers "login / installed without login / absent". Everything
else (cache, bar, popup, setup, staleness) is generic.

## Credit

The popup layout, the tab bar shim and the event-driven refresh come from
[Plan Meter](https://github.com/JunSeo99/herdr-plan-meter) (MIT) — this is a
multi-provider rewrite of the same idea, with detection, per-agent labels and
selection. Licensed MIT, see [LICENSE](LICENSE).
