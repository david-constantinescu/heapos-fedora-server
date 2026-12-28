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
* Installing to disk: `heap-install` ("install heapos" in the menu) is the text installer every edition shares, with Lite's own steps in `lite/installer/`. It installs from the stick without internet, on UEFI and BIOS computers, beside another system too. The graphical installer is not on Lite.
* `heap-apps` is the launcher, not the nwg-drawer grid; `heap-super` therefore toggles the launcher.
* Lock screen and idle use `swaylock`/`swayidle`, not hyprlock/hypridle.
* Control Center items that need systemd (night light and screen recording use the `systemd-run` stand-in) are unchecked.
* Package names in `lite/packages.txt` are Alpine 3.22 names written from memory; `build.sh` checks them before building and stops on any that do not exist.

## Status (2026-12-20)

The image (`lite/build.sh`, Alpine 3.22, x86-64, 672 MB; commit `5e9d11c`) builds in about 30 minutes on a 4-core laptop
(2 cores, low priority) and boots to the HeapOS desktop in QEMU with KVM (one CPU, headless; a report is written to the
serial port 90 s after boot). It is a **live** system only: the root is a tmpfs filled from the disc at every start, so the
size of the installed packages is memory that is gone before anything runs.

| Memory | Result | Idle `used` | Files in RAM | `available` |
| --- | --- | --- | --- | --- |
| 2048 MB | boots to the desktop; the browser installs itself from the disc after the start | 179 MB | 1082 MB | 578 MB |
| 1024 MB | **boots to the desktop** (bar, wallpaper, dock, polkit agent, notifications; screenshot taken) | 167 MB | 661 MB | 34 MB (483 MB zram swap) |
| 768 MB | kernel panic ("system is deadlocked on memory") at 86% of unpacking the packages | – | – | – |
| 512 MB | kernel panic in the first seconds of unpacking | – | – | – |

So the live image runs on **1 GB, with almost nothing to spare**; below that it cannot start. Where the memory goes: the
installed system is about 1030 MiB, of which Firefox 233, LLVM (needed by Mesa) 170, Mesa 137 and WebKitGTK 118. The
browser and WebKitGTK (about 417 MiB with what only they need) are therefore on the disc but not installed while starting
(`lite/packages-extra.txt`); `etc/local.d/30-heap-extras.start` installs them in the background when the computer has
1.8 GB or more. An earlier image that installed them at start needed 1.5 GB (1536 MB: 79 MB available) and panicked at 1024 MB.
The 400 MB or so that remains (Mesa and LLVM, GTK 4, Python, fonts) is the desktop itself: to go below 1 GB the system must
be installed to disk (squashfs or ext4 root) and not live in RAM. That has not been built.

Faults found by booting, and fixed in the image:

| Fault | Fix |
| --- | --- |
| First ISO booted to a text login with no desktop: no `/etc/apk/world`, no `modloop`. | Fixed in `genapkovl-heap.sh`. |
| The polkit password agent restarted every second ("No session for pid"): the automatic sign-in used BusyBox `login`, which makes no elogind session. | `util-linux-login` (PAM) in `packages.txt`; `loginctl` now shows a session on seat0 and the agent stays up. `heap-keep` also waits longer after a program that keeps ending at once. |
| The clock showed 23 July 2025: `swclock` overrode the real-time clock. | `hwclock` in the boot runlevel. |
| The live system opened the graphical installer, which cannot install Lite (no `heap-install`). | Not started, and no installer entry on Lite. |
| `lswt -j` is not valid JSON and no `lswt` output names the active window. | `apps/dock/labwc.py` reads `lswt -c ait`. Run against the real labwc: the window list and the dock's client list show the open window (checked with the installer window). The active-window lookup through `wlrctl ... state:active` was only checked by hand before the rewrite. |
| Missing: polkit agent, GSettings schemas. | `polkit-gnome`, `gsettings-desktop-schemas`, `dconf` added. |

Still seen, not fixed: in QEMU, `udiskie` tries to mount the virtual floppy and shows a "Job failed" notice (real
computers without a floppy drive do not); `xdg-open` is missing (udiskie cannot open a file browser); `nm-applet` prints
GTK warnings; the clock is UTC because no time zone is set.

Lite is **not offered on the download page**: it only starts with 1 GB or more. Next steps: the install-to-disk path
(`setup-disk` into a squashfs or ext4 root, with its own `heap-install`), measured at 1024 and 512 MB, and a time zone
choice.
