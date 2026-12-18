"""Finding the hub on the local network, so a new HeapOS server needs only a token, not an address.

The hub answers a UDP broadcast with its own address. The answer holds nothing secret."""
import json
import socket
import threading

PORT = 8471
MAGIC = b"HEAPFLEET?"


def answer_forever(http_port, stop, name="heap-hub"):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(("", PORT))
    except OSError:
        return
    s.settimeout(1.0)
    while not stop.is_set():
        try:
            data, addr = s.recvfrom(64)
        except socket.timeout:
            continue
        except OSError:
            break
        if data.strip() == MAGIC:
            s.sendto(json.dumps({"hub": "heapfleet", "port": http_port, "name": name}).encode(), addr)
    s.close()


def start(http_port, stop):
    t = threading.Thread(target=answer_forever, args=(http_port, stop), daemon=True)
    t.start()
    return t


def find(timeout=3.0, port=PORT, target="255.255.255.255"):
    """Returns the hub's http address like http://192.168.1.10:8470, or None."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(timeout)
    try:
        s.sendto(MAGIC, (target, port))
        data, addr = s.recvfrom(512)
        info = json.loads(data)
        if info.get("hub") == "heapfleet":
            return "http://%s:%d" % (addr[0], int(info["port"]))
    except (OSError, ValueError, KeyError):
        pass
    finally:
        s.close()
    return None
