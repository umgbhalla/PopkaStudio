"""Speech to text for the Notes app (firmware/PopkaWatch/notes.h): the recognizer on this computer (tools/stt: popka-stt,
TinyASR's 32 MB English model), started when something needs it.

The watch connects to it by itself over the home network (its address and the token go into a Load's wifi_net.h). The
editor's page has no sockets of its own: it sends its microphone here in pieces (POST /api/stt) and gets the words back
with the answer to each piece.

  .venv/bin/python studio/stt.py            # the recognizer in the foreground (for the watch, without the studio)
"""
import os
import secrets
import socket
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8467
BIN = os.path.join(ROOT, "tools", "stt", "target", "release", "popka-stt")
MODEL = os.path.join(ROOT, "tools", "stt", "models", "en-ru-uk.tzf")
TOKEN = os.path.join(ROOT, "studio", "secrets", "stt_token")
LOG = os.path.join(ROOT, "build", "popka-stt.log")
_lock = threading.Lock()


def token():
    """Who may dictate: a word kept beside the Wi-Fi password (never in git)."""
    try:
        with open(TOKEN, encoding="utf-8") as f:
            t = f.read().strip()
            if t:
                return t
    except OSError:
        pass
    os.makedirs(os.path.dirname(TOKEN), exist_ok=True)
    t = secrets.token_hex(12)
    with open(os.open(TOKEN, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(t + "\n")
    return t


def lan_ip():
    """This computer's address on the home network (nothing is sent: a UDP socket only picks its way out)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()


def up():
    try:
        socket.create_connection(("127.0.0.1", PORT), 0.3).close()
        return True
    except OSError:
        return False


def args():
    return [BIN, "--port", str(PORT), "--token", token(), "--model", MODEL]


def start():
    """The recognizer running: None, or why it can't be."""
    with _lock:
        if up():
            return None
        if not os.path.exists(BIN) or not os.path.exists(MODEL):
            return "Speech is not set up: run tools/stt/setup.sh"
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "ab") as log:  # (its own session: it stays for the watch when the studio is closed)
            subprocess.Popen(args(), stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)
        for _ in range(60):
            if up():
                return None
            time.sleep(0.05)
        return "The recognizer did not start (build/popka-stt.log)"


class Link:
    """One dictation of the page's: pieces of sound in, lines of words out."""
    links = {}

    def __init__(self, rate):
        self.s = socket.create_connection(("127.0.0.1", PORT), 3)
        self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.s.sendall(f"STT1 {int(rate)} {token()}\n".encode())
        self.s.settimeout(30)
        self.lines, self.done, self.at = [], threading.Event(), time.time()
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        try:
            for line in self.s.makefile("r", encoding="utf-8", newline="\n"):
                self.lines.append(line.rstrip("\n"))
                if line[:1] in "EX":
                    break
        except (OSError, ValueError):
            pass
        self.done.set()

    def push(self, pcm):
        self.at = time.time()
        for i in range(0, len(pcm), 32000):
            part = pcm[i:i + 32000]
            self.s.sendall(len(part).to_bytes(2, "little") + part)

    def take(self):
        out, self.lines = self.lines, []
        return out

    @classmethod
    def piece(cls, sid, rate, pcm, end):
        """One POST: (code, answer)."""
        for k, l in list(cls.links.items()):  # (a page that went away)
            if time.time() - l.at > 60:
                cls.links.pop(k, None)
                l.s.close()
        l = cls.links.get(sid)
        if l is None:
            why = start()
            if why:
                return 503, {"error": why}
            l = cls.links[sid] = cls(rate)
        try:
            if pcm:
                l.push(pcm)
            if end:
                l.s.sendall(b"\0\0")
                l.done.wait(10)
        except OSError:
            end = True
        if end:
            cls.links.pop(sid, None)
            l.s.close()
        return 200, {"lines": l.take(), "done": bool(end)}


if __name__ == "__main__":
    if not os.path.exists(BIN) or not os.path.exists(MODEL):
        sys.exit("run tools/stt/setup.sh first")
    print(f"speech for the watch: {lan_ip()}:{PORT}", flush=True)
    os.execv(BIN, args())
