# polybar config

Status bars for a GNOME/X11 laptop with two external monitors, aimed at a
ROS 2 / colcon + docker workflow. The bars sit at the **bottom** so they do not
fight GNOME's own top panel, and one bar is pinned per connected output.

```
                                    FS 34% | CPU  8% | RAM 41% | DOCKER 3 | VPN off | TS 2 | CL 12%(3h01m)·65% | ETH 10.0.0.14 | USBHUB down | WIFI mynet 192.168.1.20 | VOL 40% | BAT 92% | 16:28
```

Two things here are not stock polybar and are the reason this is a repo rather
than a single config file:

- **`supervise.sh`** keeps exactly one bar alive per connected output. polybar
  shuts a bar down when its monitor disappears, so a suspend/resume or a dock
  cycle permanently kills the external bars under the usual one-shot launcher.
- **`scripts/claude-usage.py`** shows Claude Code's rate-limit usage — the same
  numbers `/usage` prints — plus a live countdown to the session window reset.

It contains machine-specific names (monitor outputs, network interfaces). See
[Adapting to a different machine](#adapting-to-a-different-machine); `doctor.sh`
finds them for you.

## Requirements

| | |
|---|---|
| **Required** | `polybar` ≥ 3.7, `python3` ≥ 3.11, X11 (not Wayland) |
| **Optional** | `docker`, `openvpn3`, `tailscale` — the module for a missing tool just shows a dim "off"/"0" |

`python3` must be ≥ 3.11 for `datetime.fromisoformat` to parse the API's
timestamps. Debian/Ubuntu: `sudo apt install polybar python3`.

## Install on another PC

```bash
git clone <this-repo> ~/.config/polybar
~/.config/polybar/install.sh
```

Then, if this machine has a NIC on a USB hub, `cp local.env.example local.env`
and fill it in — see [`local.env`](#machine-local-values-localenv).

`install.sh` is safe to re-run. It checks dependencies, marks the scripts
executable, links `systemd/polybar.service` into `~/.config/systemd/user/`,
enables and starts it, disables a leftover GNOME autostart entry that would
double-start the bars, and finally runs `doctor.sh` to tell you which names in
`config.ini` do not exist on the new machine.

It does **not** edit `config.ini` — see the next section for that.

> **Keeping the clone elsewhere.** `supervise.sh`, the systemd unit and
> `config.ini`'s `exec =` lines all refer to `~/.config/polybar` by absolute
> path. If you clone into a wider dotfiles repo instead, `install.sh` symlinks
> `~/.config/polybar` to the checkout for you.

## Adapting to a different machine

Everything in `config.ini` is portable **except four kinds of name**, all
assigned by the kernel or the display server:

```bash
~/.config/polybar/doctor.sh
```

It prints every configured name, whether it exists here, and what is available
instead — so you can copy the replacement straight in. Exit status is 1 if
anything is missing. Run it again any time a bar vanishes or a module starts
reading "down".

```
Monitors (X outputs):
  ok      [bar/primary] monitor = DP-2
  MISSING [bar/secondary-hdmi1] monitor = HDMI-1
  available outputs:
    DP-2
    eDP-1

Network interfaces:
  MISSING [module/eth] interface = enp0s31f6
  available interfaces (en* = wired, wl* = wireless):
    eno1
    wlp3s0
```

After editing `config.ini`:

```bash
systemctl --user restart polybar.service
```

### Network interfaces

The three network modules each name an interface, and **none of these names will
match another machine**:

| Module | Value | Where to set it |
|---|---|---|
| `[module/eth]` | `enp0s31f6` — onboard NIC, named after its PCI address | `config.ini` |
| `[module/wlan]` | `wlp0s20f3` — wifi, also a PCI address | `config.ini` |
| `[module/usbhub]` | `${env:POLYBAR_USBHUB_IFACE:usb0}` — a NIC on a USB hub | `local.env` |

Replace each `interface =` with a name from `doctor.sh`'s list (`en*`/`eth*` are
wired, `wl*` wireless). A module pointed at a nonexistent interface is harmless
— it just shows a dim `down` forever — so if the new machine has no USB NIC,
either leave it or drop `usbhub` from the `modules-right` lines and delete the
`[module/usbhub]` section.

#### Machine-local values: `local.env`

udev names a USB NIC after **the adapter's own MAC** (`enx<mac>`), so that value
follows the dongle rather than the machine, and it is a hardware address. It is
therefore kept out of this repo:

```bash
cp local.env.example local.env      # then put your interface name in it
systemctl --user restart polybar.service
```

`local.env` is gitignored. `polybar.service` loads it via
`EnvironmentFile=-` (the `-` makes a missing file non-fatal) and `config.ini`
reads it with `${env:NAME:fallback}`, so a fresh clone with no `local.env` starts
fine — `[module/usbhub]` just shows `USBHUB down` until you fill it in.

The PCI-named interfaces and the monitor outputs stay in `config.ini`: they
identify a machine model, not a device. `doctor.sh` sources `local.env` too, so
it reports the name the bars actually resolve, and says where it came from:

```
  ok      [module/usbhub] interface = enx… (from ${env:POLYBAR_USBHUB_IFACE:usb0})
```

`internal/network` needs an exact name; it does not accept wildcards. If your
interface names are unstable, `ip -o link show` at login is the reliable way to
find the current one.

### Monitors

Each bar is pinned to one output:

| Bar | Output | Contents |
|---|---|---|
| `bar/primary` | `DP-2` | workspaces + all modules + system tray |
| `bar/secondary-edp1` | `eDP-1` | same modules, no tray or workspaces |
| `bar/secondary-hdmi1` | `HDMI-1` | same |

Only the primary bar carries the tray — a second tray on another bar gets you
duplicate icons.

To match a different setup, edit the `monitor =` lines, and add or delete
`bar/secondary-*` sections. **`supervise.sh` needs no changes:** it parses
`config.ini` for `[bar/...]` sections that declare a `monitor =` of their own, so
adding a bar there is enough for it to be managed. The template sections
(`bar/base`, `bar/secondary`) declare no monitor and are correctly skipped.

A bar pinned to a **missing** output will not start at all — polybar exits with
`Monitor "HDMI-1" not found or disconnected`. This is expected while the output
is unplugged; the supervisor starts the bar when it reappears.

### Battery, and desktops

`[module/battery]` uses `battery = BAT0` / `adapter = AC`, which are entries in
`/sys/class/power_supply/`. On a desktop there are none: delete `battery` from
the `modules-right` lines and drop the `[module/battery]` section.

### Filesystem, fonts, colours

`mount-0 = /` and `font-0 = monospace;2` are portable as-is. Colours are the
Tomorrow Night palette in `[colors]`; the custom scripts hardcode the same hex
values (polybar does not expand `${colors.*}` inside script output), so if you
change the palette, update the constants at the top of `scripts/claude-usage.py`
and the `%{F#...}` codes in the `scripts/*.sh` one-liners too.

## The Claude Code module

```
CL 12%(3h01m)·65%
   │   │       └── 7-day window utilization
   │   └────────── time until the 5-hour session window resets
   └────────────── 5-hour session window utilization
```

Colours track the numbers: plain below 70%, amber (`#F0C674`) from 70%, red
(`#A54242`) from 90%, and a non-normal `severity` from the server escalates at
least to amber. The countdown is dim because it is context, not something to
react to.

| Display | Meaning |
|---|---|
| `CL 12%(3h01m)·65%` | normal |
| `CL ~12%·65%` | `~` = the last fetch failed; these numbers are older |
| `CL --` | no usable numbers at all (see below) |

The countdown disappears on its own once the reset moment passes, and comes back
with the next successful fetch.

### Where the numbers come from

`GET https://api.anthropic.com/api/oauth/usage` — the endpoint Claude Code itself
calls. They are **not** derivable from anything on disk:
`~/.claude/projects/*/*.jsonl` record per-message token counts but carry no
rate-limit state, and `~/.claude/stats-cache.json` is only recomputed when you
open `/stats` (it was 15 days stale when this was written).

The OAuth token is read from `~/.claude/.credentials.json` in-process and sent as
a header. It is deliberately never put on a command line — argv is world-readable
through `/proc`, so `curl -H "Authorization: Bearer $TOK"` would leak it to any
local user running `ps`. Nothing in the script prints it either.

**`CL --` means one of:** Claude Code has never logged in on this machine (no
credentials file), the machine is offline, or the endpoint refused the request.
It is never an error to fix on the polybar side; the module retries on its own.

### Polling

`interval = 60` in `config.ini`, but the API is called only once per
`CACHE_TTL` (300 s). The two rates are separate on purpose: the countdown wants a
per-minute redraw, the percentages move slowly and cost a call each. Every run
reads `~/.cache/polybar-claude-usage.json` and recomputes the countdown from the
local clock; only an expired cache triggers a fetch.

That is once per 300 s across **all** bars, not once each. polybar runs one
instance of the script per bar — three here — and they poll in near-lockstep off
that one shared cache file. So the attempt marker is written *before* the
request: the first instance to come due makes the call and the other two serve
the cache. Written afterwards, all three would pass the gate and fire concurrent
requests. Net API load stays ~12 calls an hour however many bars you run.

The gate is keyed on the last *attempt*, not the last success, so an outage
cannot turn a 60-second bar into one call a minute. **The endpoint answers HTTP
429 to a burst** — a handful of calls in quick succession is enough — which is
why testing it in a loop is a bad idea.

A cached window whose reset moment has passed counts as expired, so the numbers
refresh promptly after a rollover rather than sitting stale for the rest of the
TTL.

### If your plan has an Opus slice

`WINDOWS` at the top of the script lists which windows to show. This plan's
`seven_day_opus` is null; if yours is not, add:

```python
("opus", "weekly_scoped", "seven_day_opus"),
```

Add `"opus"` to `COUNTDOWNS` too if you want a countdown on it.

## Tests

`scripts/claude-usage.py` has a stdlib-only suite — no pytest, so it runs on a
fresh machine straight after cloning. It touches neither the network nor the real
cache file:

```bash
cd ~/.config/polybar && python3 -m unittest discover -s tests
```

39 tests, covering the countdown formatting boundaries, both response shapes
(`limits[]` and the `five_hour`/`seven_day` fallback), the polybar `%%` escaping,
and the caching behaviour — cache hit, expiry, reset rollover, a failing fetch
falling back to stale values, retry-once-per-TTL under an outage, the fetch slot
being claimed before the request rather than after, and corrupt or old-format
cache files.

## How it stays running

`polybar.service` runs `supervise.sh`, which every 5 seconds starts any bar that
is missing while its monitor is present. Two details worth knowing:

- It identifies a live bar by reading `/proc/<pid>/cmdline` rather than trusting
  the process name, so an already-exited process can never be mistaken for a
  running bar (the kernel reports an empty cmdline for one).
- It filters `Error while creating inotify watch` out of its own log. polybar
  retries a failed inotify watch several times a second, and on a machine that
  has exhausted `fs.inotify.max_user_instances` (128 by default, and a dozen
  VS Code processes will eat it) `internal/battery` emits that line ~9 times a
  second forever. The module still works via its `poll-interval` fallback, so
  the message is pure noise. To remove the cause instead:

  ```bash
  sudo sysctl -w fs.inotify.max_user_instances=512
  echo 'fs.inotify.max_user_instances=512' | sudo tee /etc/sysctl.d/90-inotify.conf
  ```

Per-unit `LogRateLimitIntervalSec`/`LogRateLimitBurst` were tried in the unit
file and measured ineffective — journald does not apply them to a *user* unit's
stdout stream.

`DISPLAY` and `XAUTHORITY` come from the user manager's environment, which
gnome-session populates on login; the unit deliberately does not hardcode them.

## Troubleshooting

| Symptom | Cause |
|---|---|
| A bar is missing | Its `monitor =` output is disconnected, or the name is wrong — run `doctor.sh`. Check `journalctl --user -u polybar -n 50`. |
| No bars at all | `systemctl --user status polybar.service`. Outside a graphical session there is no `DISPLAY` to connect to. |
| A module shows `down`/`off`/`0` | Its interface name is wrong (`doctor.sh`), or the optional tool is not installed. |
| Config change not applied | `systemctl --user restart polybar.service`, or `./launch.sh`, which does the same. |
| Duplicate bars or two trays | A GNOME autostart entry is starting bars alongside the unit; `install.sh` disables it. |
| `CL --` | See [the Claude module](#the-claude-code-module). |

Useful commands:

```bash
journalctl --user -u polybar -f          # live logs
polybar --list-monitors                  # what polybar sees
./scripts/claude-usage.py                # run a module by hand, see its raw output
```

## Uninstall

```bash
systemctl --user disable --now polybar.service
rm ~/.config/systemd/user/polybar.service
systemctl --user daemon-reload
rm -rf ~/.config/polybar ~/.cache/polybar-claude-usage.json
```

## Layout

```
config.ini              bars, modules, colours -- the only file with machine-specific names
launch.sh               restart the bars now (restarts the unit; the unit owns their lifecycle)
supervise.sh            one bar per connected output; survives suspend/resume and docking
doctor.sh               config.ini vs. this machine: what exists, what to replace it with
install.sh              set up on a fresh machine; idempotent
local.env.example       template for local.env (gitignored) -- machine-local values
systemd/
  polybar.service       user unit that runs the supervisor
scripts/
  claude-usage.py       Claude Code rate-limit usage + session reset countdown
  docker-count.sh       running container count
  vpn-status.sh         openvpn3 session name
  tailscale-status.sh   reachable tailnet peers
tests/
  test_claude_usage.py  stdlib-only suite for the Claude module
```
