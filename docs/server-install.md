# HeapOS Server: install guide

HeapOS Server has no desktop. It installs from a text console like Fedora Server or Ubuntu Server, on NixOS or Fedora.

## Interactive install
Boot the server medium, sign in on the first console and answer the questions (`heap-install` starts by itself).
Press Ctrl-C for a shell. `heap-remote on` lets you install over SSH from another computer.

## Unattended install with an answers file
Write a file (YAML, `.conf` INI or JSON) and give the installer its place. Three ways:

- boot parameter: `heap.answers=https://example.org/heap-answers.yaml` (add `heap.answers_sha256=HEX` to pin it)
- `heap.answers=auto`: looks on every plugged-in disk for `heap-answers.yaml|yml|conf|json` (volume labels HEAP-CONFIG, CIDATA, OEMDRV)
- by hand: `heap-install --answers SOURCE` where SOURCE is a path, an address or `/dev/sdb1:/heap-answers.yaml`

The file must name the drive and say `confirm_erase: true`, or nothing is touched.

```yaml
edition: server
install:
  disk: /dev/sda          # or: auto (only if the computer has exactly one internal drive)
  confirm_erase: true
  # use: free              # install into unused space and keep what is there (default: whole, which erases)
  # use: partition         # or replace one partition and keep the others:
  # partition: /dev/sda3
  # use: shrink            # or make a partition smaller, keeping its files, and install in the room:
  # partition: /dev/sda3
  # size_gb: 60            # default: half of what can be freed
  encrypt: false
hostname: rack-1
user: admin
password_hash: "$6$..."   # from: openssl passwd -6   (or: password: ...)
ssh_keys: ["ssh-ed25519 AAAA... me@laptop"]
ssh_password_login: false # an install with no key and no password login is refused
timezone: Europe/Bucharest
network: {mode: static, address: 192.168.1.20/24, gateway: 192.168.1.1, dns: [9.9.9.9]}
updates: {auto: true, security: true}
fleet: {role: hub+agent}  # agent | hub | hub+agent | none
apps: [jellyfin, adguardhome]
after_install: reboot     # reboot | poweroff | none
```

Check a file first: `python3 -m heapfleet.answers FILE` (or `heap-answers FILE --json` on the medium).

## Fleet
One server is the hub (`role: hub` or `hub+agent`): dashboard on port 8470, sign in with the password in
`/var/lib/heap-secrets/hub-password`. Add a server in the dashboard to get a one-time token, then on each new
HeapOS server: `sudo heap-fleet enroll --hub http://HUB:8470 --token TOKEN` (without `--hub` it finds a hub on the LAN).
Agents only make outbound requests to the hub, so nothing is opened on them. Across different networks the hub
itself must be reachable (LAN, VPN such as Tailscale, or a public address). Enrolment works for HeapOS servers only.

## Apps and updates
`heap-app list|install|remove|update ID` (podman containers, 23 apps) and the usual HeapOS updaters
(`heap update`, `heap upgrade`) work the same on both editions.
