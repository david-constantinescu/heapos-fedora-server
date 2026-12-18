"""The login screen's display-free parts. Run: python3 -m unittest discover -s tests -p 'greeter_test.py'"""
import datetime
import json
import os
import socket
import struct
import sys
import threading
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "apps", "greeter"))

import greetd  # noqa: E402
import users  # noqa: E402

PASSWD = """root:x:0:0:root:/root:/bin/bash
nobody:x:65534:65534:Nobody:/:/usr/sbin/nologin
greeter:x:998:996::/var/empty:/bin/false
david:x:1000:100:David C,,,:/home/david:/run/current-system/sw/bin/bash
ana:x:1001:100::/home/ana:/bin/bash
svc:x:1002:100:Service:/home/svc:/usr/sbin/nologin
"""


class FakeGreetd:
    """Answers like greetd, with one account (user "david", password "right")."""

    def __init__(self, secret="right", extra_prompt=False):
        self.client, self.server = socket.socketpair()
        self.seen = []
        self.secret, self.extra_prompt = secret, extra_prompt
        threading.Thread(target=self.run, daemon=True).start()

    def read(self):
        header = b""
        while len(header) < 4:
            piece = self.server.recv(4 - len(header))
            if not piece:
                return None
            header += piece
        (length,) = struct.unpack("=I", header)
        body = b""
        while len(body) < length:
            body += self.server.recv(length - len(body))
        return json.loads(body)

    def send(self, message):
        data = json.dumps(message).encode()
        self.server.sendall(struct.pack("=I", len(data)) + data)

    def run(self):
        while (message := self.read()) is not None:
            self.seen.append(message)
            kind = message["type"]
            if kind == "create_session":
                if message["username"] != "david":
                    self.send({"type": "error", "error_type": "error", "description": "no such user"})
                else:
                    self.send({"type": "auth_message", "auth_message_type": "secret", "auth_message": "Password: "})
            elif kind == "post_auth_message_response":
                if message.get("response") == self.secret:
                    self.send({"type": "success"})
                else:
                    self.send({"type": "error", "error_type": "auth_error", "description": "Authentication failed"})
            elif kind == "start_session":
                self.send({"type": "success"})
            elif kind == "cancel_session":
                self.send({"type": "success"})


class Protocol(unittest.TestCase):
    def test_a_good_password_starts_the_session(self):
        fake = FakeGreetd()
        greetd.Client(connection=fake.client).log_in("david", "right", ["uwsm", "start"], ["A=b"])
        self.assertEqual([m["type"] for m in fake.seen], ["create_session", "post_auth_message_response", "start_session"])
        self.assertEqual(fake.seen[-1]["cmd"], ["uwsm", "start"])
        self.assertEqual(fake.seen[-1]["env"], ["A=b"])

    def test_a_wrong_password_is_said_so_and_the_attempt_is_cancelled(self):
        fake = FakeGreetd()
        with self.assertRaises(greetd.LoginError) as caught:
            greetd.Client(connection=fake.client).log_in("david", "wrong", ["x"])
        self.assertTrue(caught.exception.wrong_password)
        self.assertNotIn("start_session", [m["type"] for m in fake.seen])
        self.assertEqual(fake.seen[-1]["type"], "cancel_session")

    def test_an_unknown_user_is_not_a_wrong_password(self):
        fake = FakeGreetd()
        with self.assertRaises(greetd.LoginError) as caught:
            greetd.Client(connection=fake.client).log_in("eve", "x", ["x"])
        self.assertFalse(caught.exception.wrong_password)

    def test_a_closed_connection_is_an_error_not_a_hang(self):
        a, b = socket.socketpair()
        b.close()
        with self.assertRaises((greetd.LoginError, OSError)):
            greetd.Client(connection=a).log_in("david", "x", ["x"])


class Words(unittest.TestCase):
    def test_login_users(self):
        self.assertEqual(users.login_users(PASSWD), [("david", "David C"), ("ana", "ana")])

    def test_clock(self):
        when = datetime.datetime(2026, 12, 18, 14, 5)
        self.assertEqual(users.clock_words(when), ("2:05", "Friday, December 18"))
        self.assertEqual(users.clock_words(when, True)[0], "14:05")
        self.assertEqual(users.clock_words(datetime.datetime(2026, 12, 18, 0, 9))[0], "12:09")

    def test_initial(self):
        self.assertEqual(users.initial("david c"), "D")
        self.assertEqual(users.initial("  "), "?")


if __name__ == "__main__":
    unittest.main()
