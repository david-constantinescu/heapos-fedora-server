# Upgrading an existing Fedora or NixOS to HeapOS

HeapOS can be put on top of a computer that already runs Fedora or NixOS, without erasing anything. Your files,
users, disks, boot loader, network set-up and SSH stay as they are. There are four ways, one per edition:

| You have | You get | Files used |
| --- | --- | --- |
| Fedora Workstation (or any Fedora desktop) | HeapOS Desktop (Fedora) | `fedora/scripts/upgrade-fedora.sh` |
| Fedora Server | HeapOS Server (Fedora) | `fedora/scripts/upgrade-fedora.sh` |
| NixOS with a desktop | HeapOS Desktop (NixOS) | `scripts/upgrade-nixos.sh` |
| NixOS server | HeapOS Server (NixOS) | `scripts/upgrade-nixos.sh` |

## Run it

```bash
curl -fsSL https://raw.githubusercontent.com/david-constantinescu/cache/main/scripts/upgrade.sh | sudo bash -s -- --dry-run
```

`--dry-run` only checks and tells you what would happen. Leave it out to do the upgrade. The script works out the
distribution and the edition (desktop if the computer starts a graphical session, otherwise server; force it with
`--edition desktop` or `--edition server`), downloads the matching HeapOS files, and asks before it changes anything.
From a copy of the repository: `sudo ./scripts/upgrade.sh`.

Restart when it says so. A desktop shows the HeapOS login screen; sign in with your usual user and password.

## What happens on Fedora

1. Checks: root, Fedora on x86_64, free space (12 GB desktop, 4 GB server), internet.
2. Copies the settings files it will replace to `/var/lib/heap-upgrade/backup` (same paths).
3. Adds RPM Fusion, then installs the HeapOS package list (`fedora/packages.txt` or `fedora/server/packages.txt`).
   Boot and kernel-development packages that a running system already has its own of are left out.
4. Desktop: installs the login screen (ReGreet) from Fedora if it is packaged, otherwise builds it, and on a Mac
   the fan control. Server: nothing extra.
5. Installs HeapOS's programs and settings (`install-files.sh` / `install-server-files.sh`), enables its services,
   and on a desktop makes greetd the login screen instead of GDM/SDDM/LightDM.
6. Network, name lookup, firewall and SSH are **not** changed. You can join a fleet at once with
   `--fleet-hub URL --fleet-token TOKEN` (server).

To go back: `/var/lib/heap-upgrade/heap-upgrade-undo.txt` lists what was enabled and replaced.

## What happens on NixOS

1. Checks: root, NixOS, 15 GB free, internet. If `/etc/nixos` is a flake, the script stops and shows how to add the
   HeapOS modules to it yourself, because that system is already yours to extend.
2. Copies HeapOS to `/etc/heap` and your old configuration (`/etc/nixos`) to `/etc/heap/local/legacy`. HeapOS is
   added **on top of** that configuration, so your boot loader, disks, users and host name carry over.
3. Evaluates the combined system **before** anything on the computer changes. If the two cannot be combined, the
   script says so and leaves the computer as it was.
4. Builds it and makes it the next boot entry (`--now` switches straight away; a desktop session is cut off).
5. Afterwards `heap upgrade` updates it like any HeapOS.

To go back: pick the previous entry in the boot menu, or `nixos-rebuild switch --rollback`. `/etc/nixos` is untouched.

Known limits: configurations that depend on channels (`<nixpkgs>`) or `NIX_PATH` imports do not evaluate as a flake;
`networking.wireless` (wpa_supplicant) is replaced by NetworkManager, so the script refuses unless you set
`HEAP_UPGRADE_FORCE=1`.

## Status

The scripts check out and the Nix side evaluates; they have not yet been run end to end on a real Fedora or NixOS
machine, so try `--dry-run` first and keep a backup.
