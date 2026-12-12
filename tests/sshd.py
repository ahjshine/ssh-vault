"""In-process SSH server for tests (127.0.0.1 only, synthetic credentials).

Supports: password, public key, keyboard-interactive; exec; shell with PTY (a tiny line echo shell that
reports the PTY size); SFTP rooted at a temp folder; direct-tcpip (local forwards / SOCKS) and
tcpip-forward (remote forwards).
"""
from __future__ import annotations

import os
import socket
import threading
from pathlib import Path

import paramiko
from paramiko import SFTPAttributes, SFTPHandle, SFTPServer, SFTPServerInterface
from paramiko.sftp import SFTP_FAILURE, SFTP_NO_SUCH_FILE, SFTP_OK, SFTP_PERMISSION_DENIED

USER = "tester"
PASSWORD = "S3cret!pw"


def _err(e: OSError) -> int:
    return SFTPServer.convert_errno(e.errno)


class _Handle(SFTPHandle):
    def stat(self):
        try:
            return SFTPAttributes.from_stat(os.fstat(self.readfile.fileno() if self.readfile else self.writefile.fileno()))
        except OSError as e:
            return _err(e)

    def chattr(self, attr):
        return SFTP_OK


class LocalSFTP(SFTPServerInterface):
    ROOT = "."

    def _p(self, path):
        p = Path(self.ROOT) / self.canonicalize(path).lstrip("/")
        return str(p)

    def canonicalize(self, path):
        parts = []
        for seg in str(path).replace("\\", "/").split("/"):
            if seg in ("", "."):
                continue
            if seg == "..":
                if parts:
                    parts.pop()
            else:
                parts.append(seg)
        return "/" + "/".join(parts)

    def list_folder(self, path):
        try:
            out = []
            for n in os.listdir(self._p(path)):
                a = SFTPAttributes.from_stat(os.stat(os.path.join(self._p(path), n)))
                a.filename = n
                out.append(a)
            return out
        except OSError as e:
            return _err(e)

    def stat(self, path):
        try:
            return SFTPAttributes.from_stat(os.stat(self._p(path)))
        except OSError as e:
            return _err(e)

    lstat = stat

    def open(self, path, flags, attr):
        p = self._p(path)
        try:
            fd = os.open(p, flags | getattr(os, "O_BINARY", 0), 0o644)
        except OSError as e:
            return _err(e)
        if flags & os.O_WRONLY:
            mode = "ab" if flags & os.O_APPEND else "wb"
        elif flags & os.O_RDWR:
            mode = "r+b"
        else:
            mode = "rb"
        try:
            f = os.fdopen(fd, mode)
        except OSError as e:
            return _err(e)
        h = _Handle(flags)
        h.filename = p
        h.readfile = f
        h.writefile = f
        return h

    def remove(self, path):
        try:
            os.remove(self._p(path))
            return SFTP_OK
        except OSError as e:
            return _err(e)

    def rename(self, old, new):
        try:
            os.rename(self._p(old), self._p(new))
            return SFTP_OK
        except OSError as e:
            return _err(e)

    posix_rename = rename

    def mkdir(self, path, attr):
        try:
            os.mkdir(self._p(path))
            return SFTP_OK
        except OSError as e:
            return _err(e)

    def rmdir(self, path):
        try:
            os.rmdir(self._p(path))
            return SFTP_OK
        except OSError as e:
            return _err(e)

    def chattr(self, path, attr):
        if not os.path.exists(self._p(path)):
            return SFTP_NO_SUCH_FILE
        self.server.chmods = getattr(self.server, "chmods", []) + [(path, attr.st_mode)]
        return SFTP_OK


class _Iface(paramiko.ServerInterface):
    def __init__(self, srv: "TestSSHServer"):
        self.srv = srv
        self.method = None
        self.cmd = None
        self.pty = (80, 24)
        self.shell_evt = threading.Event()
        self.exec_evt = threading.Event()

    def get_allowed_auths(self, username):
        return "password,publickey,keyboard-interactive"

    def check_auth_password(self, username, password):
        if username == USER and password == PASSWORD:
            self.method = "password"
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def check_auth_publickey(self, username, key):
        if username == USER and any(key.asbytes() == k.asbytes() for k in self.srv.keys):
            self.method = "publickey"
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def check_auth_interactive(self, username, submethods):
        if username != USER:
            return paramiko.AUTH_FAILED
        q = paramiko.InteractiveQuery("verify", "", ("Password: ", False))
        return q

    def check_auth_interactive_response(self, responses):
        if list(responses) == [PASSWORD]:
            self.method = "keyboard-interactive"
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_direct_tcpip_request(self, chanid, origin, destination):
        self.srv.direct.append(destination)
        self.srv.pending_direct[chanid] = destination
        return paramiko.OPEN_SUCCEEDED

    def check_port_forward_request(self, address, port):
        ls = socket.socket()
        ls.bind(("127.0.0.1", 0))
        ls.listen(5)
        real = ls.getsockname()[1]
        self.srv.remote_forwards.append((address, port, real))
        t = self.transport

        def loop():
            while True:
                try:
                    c, peer = ls.accept()
                except OSError:
                    return
                ch = t.open_forwarded_tcpip_channel(peer, (address, port))
                _bridge(c, ch)
        threading.Thread(target=loop, daemon=True).start()
        return port or real

    def cancel_port_forward_request(self, address, port):
        pass

    def check_channel_pty_request(self, channel, term, width, height, pw, ph, modes):
        self.pty = (width, height)
        return True

    def check_channel_window_change_request(self, channel, width, height, pw, ph):
        self.pty = (width, height)
        self.srv.resizes.append((width, height))
        return True

    def check_channel_shell_request(self, channel):
        self.shell_evt.set()
        return True

    def check_channel_exec_request(self, channel, command):
        self.cmd = command.decode()
        self.exec_evt.set()
        return True

    def check_channel_env_request(self, channel, name, value):
        self.srv.env[name.decode() if isinstance(name, bytes) else name] = value.decode() if isinstance(value, bytes) else value
        return True

    def check_channel_subsystem_request(self, channel, name):
        return super().check_channel_subsystem_request(channel, name)


def _bridge(sock, chan):
    def pump(a, b):
        try:
            while True:
                d = a.recv(32768)
                if not d:
                    break
                b.sendall(d)
        except Exception:
            pass
        finally:
            for x in (a, b):
                try:
                    x.close()
                except Exception:
                    pass
    threading.Thread(target=pump, args=(sock, chan), daemon=True).start()
    threading.Thread(target=pump, args=(chan, sock), daemon=True).start()


class TestSSHServer:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.host_key = paramiko.RSAKey.generate(2048)
        self.keys: list[paramiko.PKey] = []
        self.direct: list = []
        self.remote_forwards: list = []
        self.resizes: list = []
        self.env: dict = {}
        self.pending_direct: dict = {}
        self.transports: list[paramiko.Transport] = []
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(20)
        self.port = self.sock.getsockname()[1]
        self._stop = False
        threading.Thread(target=self._accept, daemon=True).start()

    def rotate_host_key(self):
        self.host_key = paramiko.RSAKey.generate(2048)

    def stop(self):
        self._stop = True
        self.sock.close()
        for t in self.transports:
            t.close()

    def _accept(self):
        while not self._stop:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, client):
        t = paramiko.Transport(client)
        self.transports.append(t)
        t.add_server_key(self.host_key)
        opts = t.get_security_options()
        for name in ("ciphers", "digests"):           # tests may restrict the server to legacy algorithms
            if getattr(self, "only_" + name, None):
                setattr(opts, name, getattr(self, "only_" + name))
        LocalSFTP.ROOT = str(self.root)
        t.set_subsystem_handler("sftp", SFTPServer, LocalSFTP)
        iface = _Iface(self)
        iface.transport = t
        try:
            t.start_server(server=iface)
        except Exception:
            return
        while t.is_active():
            chan = t.accept(1)
            if chan is None:
                continue
            dest = self.pending_direct.pop(chan.get_id(), None)
            if dest is not None:
                try:
                    _bridge(socket.create_connection(dest, timeout=5), chan)
                except OSError:
                    chan.close()
                continue
            threading.Thread(target=self._session, args=(chan, iface), daemon=True).start()

    def _session(self, chan, iface: _Iface):
        # Wait for exec or shell
        for _ in range(100):
            if iface.exec_evt.is_set() or iface.shell_evt.is_set() or chan.closed:
                break
            threading.Event().wait(0.05)
        if iface.exec_evt.is_set():
            iface.exec_evt.clear()
            chan.sendall(f"OK user={USER} auth={iface.method} cmd={iface.cmd}\n".encode())
            chan.send_exit_status(0)
            chan.close()
            return
        if not iface.shell_evt.is_set():
            return   # sftp subsystem etc. handled by paramiko
        iface.shell_evt.clear()
        chan.sendall(b"\x1b[1;32mwelcome\x1b[0m \xe2\x9c\x93\r\n$ ")
        buf = b""
        try:
            while True:
                data = chan.recv(1024)
                if not data:
                    break
                for ch in data:
                    b = bytes([ch])
                    if b == b"\x03":
                        chan.sendall(b"^C\r\n$ ")
                        buf = b""
                    elif b in (b"\r", b"\n"):
                        line = buf.decode(errors="replace")
                        buf = b""
                        if line == "exit":
                            chan.sendall(b"\r\nbye\r\n")
                            chan.send_exit_status(0)
                            chan.close()
                            return
                        if line == "size":
                            out = f"{iface.pty[0]}x{iface.pty[1]}"
                        elif line.startswith("echo "):
                            out = line[5:]
                        elif line.startswith("seq ") and line[4:].isdigit():
                            # bulk output for scrollback/memory tests: N numbered, coloured 100-column lines
                            n = int(line[4:])
                            for start in range(1, n + 1, 500):
                                chunk = "".join(f"\x1b[3{i % 7 + 1}m{i:>8}\x1b[0m " + "x" * 90 + "\r\n"
                                                for i in range(start, min(n, start + 499) + 1))
                                chan.sendall(chunk.encode())
                            out = "done"
                        elif line == "env":
                            out = ",".join(f"{k}={v}" for k, v in sorted(self.env.items()))
                        else:
                            out = f"ran:{line}"
                        chan.sendall(f"\r\n{out}\r\n$ ".encode())
                    else:
                        buf += b
                        chan.sendall(b)
        except Exception:
            pass
