"""heap-fleet: the command that starts the hub or the agent, and joins a server to a fleet."""
import argparse
import os
import sys

from . import VERSION


def main(argv=None):
    ap = argparse.ArgumentParser(prog="heap-fleet", description="HeapOS fleet management (version %s)." % VERSION)
    sub = ap.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("hub", help="run the hub and its dashboard")
    h.add_argument("--state", default=os.environ.get("HEAP_FLEET_HUB_STATE", "/var/lib/heap-fleet-hub"))
    h.add_argument("--host", default="0.0.0.0")
    h.add_argument("--port", type=int, default=8470)
    h.add_argument("--public-url", default=os.environ.get("HEAP_FLEET_PUBLIC_URL", ""), help="the address agents and people use, for example https://fleet.example.com")
    sub.add_parser("agent", help="run the agent that reports to the hub")
    e = sub.add_parser("enroll", help="join this server to a fleet")
    e.add_argument("--hub", help="the hub's address; left out, it is looked for on the local network")
    e.add_argument("--token", required=True)
    e.add_argument("--name")
    sub.add_parser("password", help="print where the dashboard password is saved")
    sub.add_parser("status", help="show whether this server has joined a fleet")
    a = ap.parse_args(argv)
    if a.cmd == "hub":
        from . import hub
        hub.serve(a.state, a.host, a.port, a.public_url)
        return 0
    from . import agent
    if a.cmd == "agent":
        return agent.run_forever()
    if a.cmd == "enroll":
        if os.geteuid() != 0:
            print("Run this as root: sudo heap-fleet enroll ...", file=sys.stderr)
            return 1
        hub_url = a.hub
        if not hub_url:
            from . import discovery
            hub_url = discovery.find()
            if not hub_url:
                print("ERROR No hub answered on this network. Give its address: --hub http://ADDRESS:8470", file=sys.stderr)
                return 1
            print("Found the hub at %s" % hub_url)
        try:
            sid = agent.enroll(hub_url, a.token, a.name)
        except RuntimeError as err:
            print("ERROR %s" % err, file=sys.stderr)
            return 1
        print("Joined the fleet as %s. The agent starts reporting within ten seconds." % sid)
        os.system("systemctl restart --no-block heap-fleet-agent >/dev/null 2>&1 || true")
        return 0
    if a.cmd == "password":
        p = os.path.join(os.environ.get("HEAP_FLEET_HUB_STATE", "/var/lib/heap-fleet-hub"), "admin-password")
        print(p if os.path.exists(p) else "The password was set by you; it is not saved anywhere.")
        return 0
    if a.cmd == "status":
        c = agent.load()
        print("Joined %s as %s." % (c["hub"], c["id"]) if c else "Not part of a fleet.")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
