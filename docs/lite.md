# HeapOS Lite (plan)

A HeapOS for very old computers: the same look and ideas (one bar at the top, search that takes a sentence,
Control Center, the Store, `heap` commands), on a base that fits in a few hundred megabytes of memory.

## Choices

| Part | Choice | Why |
| --- | --- | --- |
| Base | Alpine Linux (x86 and x86-64 images) | Smallest real distribution: about 130 MB installed, OpenRC instead of systemd, and an i686 build for pre-2008 machines. |
| Compositor | labwc (wlroots) | Hyprland needs a GPU with OpenGL ES 2; labwc also runs on software rendering (pixman). Floating windows, like the full edition. |
| Toolkit | the same GTK 4 apps, drawn with the cairo renderer (`GSK_RENDERER=cairo`) | Reuses the dock, Settings, Store, launcher and Control Center unchanged. |
| Swap | zram plus a small swap file | Keeps 1 GB machines usable. |
| Defaults | blur, shadows and animations off | These are the settings that cost the most on weak graphics. |

Floor: 1 GB of memory and a 2008-or-later processor is the honest minimum for the GTK 4 apps. Below that, only the
text-mode server edition makes sense; a GTK 3 port of the bar is the way to go lower.

## What is in the repository

All of it lives in `lite/` (and `apps/dock/labwc.py`, `apps/dock/wm.py`). Tests: `tests/lite_test.py`.

| Part | Where | State |
| --- | --- | --- |
| Image build | `lite/build.sh`, `Containerfile`, `mkimg.heap.sh`, `genapkovl-heap.sh`, `packages.txt` | written, **never run** |
| labwc config | `lite/files/etc/xdg/labwc/{rc.xml,menu.xml,autostart,environment}`, theme `Heap` | written, **never loaded by labwc** |
| Fn row | `lite/files/etc/keyd/default.conf` | written, untested |
| Dock window list | `apps/dock/labwc.py` (via `lswt -j`, `wlrctl`) behind `apps/dock/wm.py`; same functions as `hypr.py` | parsing and commands unit-tested with sample JSON; **not run against a real labwc**, and the JSON field names of `lswt` are from memory |
| Services | OpenRC: `heap-update` (hourly through crond), `heap-zram`; dock, password window, mako etc. are kept alive by `heap-keep` from labwc's autostart | written, never booted |
| `heap install/remove/search` | `lite/scripts/{heap,helper}.sh` use `apk` | tested with a fake `apk` |
| systemd stand-ins | `lite/files/usr/bin/{systemctl,systemd-run,systemd-inhibit,uwsm}` answer the few calls the dock makes | written, untested |

Deliberate differences from the plan: the services for the dock and the password window are not OpenRC services
(OpenRC has no per-user session; they would start before the session bus exists), so labwc's autostart keeps them alive.
Terminal is `foot`, files is `thunar` (Ptyxis and Nautilus are too heavy for 512 MB).

## Not done / known gaps

* The Store (`apps/store/system.py`) still reads the package list as on Fedora (rpm); on Lite it will not show apk apps.
* The installer (`heap-installer`) is the Fedora/NixOS one: Lite is a live image for now, there is no install-to-disk.
* `heap-apps` is the launcher, not the nwg-drawer grid; `heap-super` therefore toggles the launcher.
* Lock screen and idle use `swaylock`/`swayidle`, not hyprlock/hypridle.
* Control Center items that need systemd (night light and screen recording use the `systemd-run` stand-in) are unchecked.
* Package names in `lite/packages.txt` are Alpine 3.22 names written from memory; `build.sh` checks them before building and stops on any that do not exist.

## Status

**Not built and not booted.** On 2026-12-19 the test machine (david-heap, 192.168.100.10) was suspended and unreachable
(no route to host), and nothing else here has podman and KVM, so the ISO was not built, no idle memory was measured and
nothing was learned about what fails at 1024 MB or 512 MB. Those numbers belong here once the build has run:

| Memory | Boots | Idle used | What failed |
| --- | --- | --- | --- |
| 1024 MB | not tried | – | – |
| 512 MB | not tried | – | – |

To finish: wake david-heap, then `sh lite/build.sh x86_64 ~/lite-out` on it (needs the repository copied there), then
`qemu-system-x86_64 -enable-kvm -m 1024 -cdrom ~/lite-out/*.iso` (and `-m 512`).

Alpine 3.22 is used, not 3.21: `gtk4-layer-shell` (the bar cannot start without it) is not in 3.21. `cliphist` is only in
Alpine edge/testing, so the clipboard history (Super+Shift+V) is missing on Lite for now; `crond` comes from busybox.
