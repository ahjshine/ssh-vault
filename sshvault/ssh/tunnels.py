"""Port forwarding over an authenticated paramiko transport: local (-L), remote (-R), dynamic SOCKS5 (-D)."""
from __future__ import annotations

import ipaddress
import socket
import struct
import threading
from typing import Callable

import paramiko

from ..core.models import Tunnel


class TunnelError(Exception):
    pass


def port_available(host: str, port: int) -> bool:
    fam = socket.AF_INET6 if ":" in host else socket.AF_INET
    s = socket.socket(fam, socket.SOCK_STREAM)
    try:
        s.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _pump(a, b, stop: threading.Event):
    """Copy a -> b until EOF; then close both."""
    try:
        while not stop.is_set():
            data = a.recv(32768)
            if not data:
                break
            b.sendall(data)
    except (OSError, EOFError, paramiko.SSHException):
        pass
    finally:
        for x in (a, b):
            try:
                x.close()
            except Exception:
                pass


def _bridge(sock, chan, stop: threading.Event):
    threading.Thread(target=_pump, args=(sock, chan, stop), daemon=True).start()
    threading.Thread(target=_pump, args=(chan, sock, stop), daemon=True).start()


class ActiveTunnel:
    def __init__(self, spec: Tunnel, transport: paramiko.Transport, on_error: Callable[[str], None] | None = None):
        self.spec = spec
        self.t = transport
        self.stop_evt = threading.Event()
        self.on_error = on_error or (lambda msg: None)
        self.listener: socket.socket | None = None
        self.connections = 0
        self.error = ""

    @property
    def running(self) -> bool:
        return not self.stop_evt.is_set() and self.t.is_active()

    def start(self) -> None:
        sp = self.spec
        if sp.kind in ("L", "D"):
            fam = socket.AF_INET6 if ":" in sp.bind_host else socket.AF_INET
            ls = socket.socket(fam, socket.SOCK_STREAM)
            try:
                ls.bind((sp.bind_host, sp.bind_port))
            except OSError as e:
                ls.close()
                raise TunnelError(f"Cannot listen on {sp.bind_host}:{sp.bind_port} — the port is in use or not "
                                  f"allowed ({e.strerror or e}).") from None
            ls.listen(32)
            self.listener = ls
            threading.Thread(target=self._accept_loop, daemon=True, name=f"tunnel-{sp.bind_port}").start()
        else:
            try:
                self.t.request_port_forward(sp.bind_host, sp.bind_port, handler=self._remote_handler)
            except paramiko.SSHException as e:
                raise TunnelError(f"The server refused remote forwarding on {sp.bind_host}:{sp.bind_port} ({e}). "
                                  "The server may need 'AllowTcpForwarding yes' / 'GatewayPorts'.") from None

    def stop(self) -> None:
        if self.stop_evt.is_set():
            return
        self.stop_evt.set()
        if self.listener:
            try:
                self.listener.close()
            except OSError:
                pass
        if self.spec.kind == "R":
            try:
                self.t.cancel_port_forward(self.spec.bind_host, self.spec.bind_port)
            except Exception:
                pass

    # ---------------------------------------------------------------- local
    def _accept_loop(self):
        while not self.stop_evt.is_set():
            try:
                client, peer = self.listener.accept()
            except OSError:
                break
            handler = self._socks if self.spec.kind == "D" else self._local
            threading.Thread(target=handler, args=(client, peer), daemon=True).start()

    def _open(self, host: str, port: int, peer) -> paramiko.Channel:
        return self.t.open_channel("direct-tcpip", (host, port), (str(peer[0]), int(peer[1])), timeout=15)

    def _local(self, client: socket.socket, peer):
        try:
            chan = self._open(self.spec.dest_host, self.spec.dest_port, peer)
        except Exception as e:
            self.on_error(f"{self.spec.name}: server could not open {self.spec.dest_host}:{self.spec.dest_port} ({e})")
            client.close()
            return
        self.connections += 1
        _bridge(client, chan, self.stop_evt)

    # ---------------------------------------------------------------- SOCKS5
    def _socks(self, client: socket.socket, peer):
        def recv_exact(n):
            buf = b""
            while len(buf) < n:
                chunk = client.recv(n - len(buf))
                if not chunk:
                    raise EOFError
                buf += chunk
            return buf
        try:
            client.settimeout(20)
            ver, nmethods = recv_exact(2)
            if ver != 5:
                raise EOFError
            methods = recv_exact(nmethods)
            if 0 not in methods:
                client.sendall(b"\x05\xff")
                raise EOFError
            client.sendall(b"\x05\x00")
            ver, cmd, _, atyp = recv_exact(4)
            if atyp == 1:
                host = socket.inet_ntoa(recv_exact(4))
            elif atyp == 3:
                host = recv_exact(recv_exact(1)[0]).decode("idna")
            elif atyp == 4:
                host = str(ipaddress.IPv6Address(recv_exact(16)))
            else:
                raise EOFError
            (port,) = struct.unpack("!H", recv_exact(2))
            if cmd != 1:   # CONNECT only
                client.sendall(b"\x05\x07\x00\x01" + b"\x00" * 6)
                raise EOFError
            try:
                chan = self._open(host, port, peer)
            except Exception:
                client.sendall(b"\x05\x05\x00\x01" + b"\x00" * 6)
                raise EOFError
            client.sendall(b"\x05\x00\x00\x01" + b"\x00" * 6)
            client.settimeout(None)
            self.connections += 1
            _bridge(client, chan, self.stop_evt)
        except (EOFError, OSError, ValueError):
            try:
                client.close()
            except OSError:
                pass

    # ---------------------------------------------------------------- remote
    def _remote_handler(self, chan: paramiko.Channel, origin, server):
        try:
            sock = socket.create_connection((self.spec.dest_host, self.spec.dest_port), timeout=15)
            sock.settimeout(None)
        except OSError as e:
            self.on_error(f"{self.spec.name}: could not reach local {self.spec.dest_host}:{self.spec.dest_port} ({e})")
            chan.close()
            return
        self.connections += 1
        _bridge(sock, chan, self.stop_evt)
