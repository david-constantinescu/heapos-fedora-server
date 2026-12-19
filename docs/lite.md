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

## Status (2026-12-19)

An ISO has been built (`lite/build.sh`, Alpine 3.22, x86-64, 518 MB) and booted in QEMU with KVM on david-heap (one CPU,
`-m 1024`). The Alpine installation of HeapOS Lite **is not finished**: the numbers below come from the first image plus
fixes tried by hand inside the running VM. The image with those fixes built in was started but not finished (david-heap
suspended during the build), so it has not been booted.

What was learned from real boots:

| Finding | Consequence |
| --- | --- |
| The first ISO booted to a console login but had **no desktop**: the apkovl did not list the packages (`/etc/apk/world`), so nothing from `packages.txt` was installed, and `modloop` was not in the boot runlevel (no kernel modules, so no `/dev/dri`, no `/dev/input`). | Fixed in `genapkovl-heap.sh` (world file, modloop, udev). |
| With the whole package set installed by hand, the HeapOS bar came up on labwc with the pixman renderer at **1024 MB**: wallpaper, bar, Wi-Fi and sound icons, clock (screenshot taken with QEMU's `screendump`). | The dock, labwc config and cairo renderer work together. |
| The live system keeps its root in RAM (tmpfs), 50% of memory by default (483 MB at 1024 MB). The desktop needs **about 640 MB** installed (mesa pulls in LLVM, 170 MB; GTK 4, Python and GStreamer's libraries are most of the rest). | It does not fit at 1024 MB without `root_size=90%` (added), and then the files alone use about two thirds of the memory. At 512 MB the live image cannot hold the desktop at all. **A usable Lite needs to be installed to disk** (squashfs or ext4 root), which has not been built. |
| Memory with the desktop running at 1024 MB (root tmpfs 644 MB, hand-started session): `used` 153 MB, `buff/cache` ~700 MB, `available` 70 MB. | Idle processes are small (labwc and the bar a few tens of MB); the files in RAM are the problem, not the programs. |
| `lswt -j` prints the window identifier unquoted, so it is not valid JSON; neither `lswt` output says which window is active; `lswt -w` only prints plain lines. | `apps/dock/labwc.py` now reads `lswt -c ait`, asks `wlrctl toplevel find ... state:active` for the active window, and watches `lswt -w` (focus changes are picked up by a three-second look). Tested on the Mac with the real output format; **not yet run again against labwc after the rewrite**. |
| Missing from the package set: a polkit agent (`polkit-gnome` added), GSettings schemas (`gsettings-desktop-schemas`, `dconf` added). | Added. |

| Memory | Boots | Idle used | What failed |
| --- | --- | --- | --- |
| 1024 MB | boots to the bar (hand-assisted, see above) | 153 MB used + 644 MB of files in RAM | first image had no desktop; see above |
| 512 MB | not tried | – | expected: the files do not fit in RAM |

Lite is therefore **not offered on the download page**. Next steps, in order: finish and boot the image with the fixes,
measure again at 1024 MB, then build the install-to-disk path (`setup-disk` into a squashfs or ext4 root) and measure
that at 1024 and 512 MB; those are the numbers that matter for old computers.
