# HeapOS: Fedora server

A text-only Fedora server that installs from one answers file, runs container apps and reports to a fleet dashboard.

**[Website](https://os.soft-hoarders.com)** · **[Download](https://os.soft-hoarders.com/download)** · **[Server documentation](https://os.soft-hoarders.com/docs/server-install)**

![The HeapOS fleet dashboard](https://os.soft-hoarders.com/img/fleet.jpg)

This is an early release: try it on a spare machine first. The installer can erase the disk you choose, use its free space, or replace one partition.

To build the installer yourself: `cd fedora && ./build-server.sh` (needs Docker)

HeapOS also comes as desktop and server editions on NixOS, Fedora and Debian, plus Lite for old computers. All the source is in [david-constantinescu/heap](https://github.com/david-constantinescu/heap).


## Licence

HeapOS is free software under the [GNU General Public License v3.0](LICENSE). Third-party software, drivers and pictures that come with it keep their own licences.
