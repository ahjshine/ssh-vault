"""Connection and session management for the integrated client.

One `Connection` (authenticated transport) per server; terminal tabs, SFTP and tunnels share it.
All network work runs in worker threads; results arrive as Qt signals on the UI thread.
"""
from __future__ import annotations

import threading
import time
from typing import Callable

import paramiko
from PySide6.QtCore import QObject, QTimer, Qt, Signal

from ..core.context import AppContext
from ..core.models import Server, Tunnel
from ..ssh import client as sshc
from ..ssh.tunnels import ActiveTunnel, TunnelError


def session_limit(settings, target) -> int:
    """A jump host can shorten the shared connection lifetime, never extend it."""
    limits = [settings.max_session_minutes]
    while target is not None:
        limits.append(target.server.options.session_minutes)
        target = target.jump
    return min((n for n in limits if n), default=0)


class Connection(QObject):
    state_changed = Signal(str)          # connecting | connected | disconnected | failed

    def __init__(self, server: Server):
        super().__init__()
        self.server = server
        self.transport: paramiko.Transport | None = None
        self.state = "disconnected"
        self.error = ""
        self.started = 0.0
        self.deadline: float | None = None
        self.generation = 0
        self.tunnels: dict[int, ActiveTunnel] = {}
        self.env: dict[str, str] = {}
        self.post_login = ""
        self._waiters: list[Callable] = []
        self._lock = threading.RLock()

    @property
    def expired(self) -> bool:
        return self.deadline is not None and time.monotonic() >= self.deadline

    @property
    def active(self) -> bool:
        t = self.transport
        return t is not None and t.is_active() and not self.expired

    def set_state(self, st: str, err: str = ""):
        self.state, self.error = st, err
        self.state_changed.emit(st)


class TerminalSession(QObject):
    data = Signal(bytes)
    ended = Signal(str)               # reason
    opened = Signal()
    failed = Signal(str)

    def __init__(self, conn: Connection, cols: int = 80, rows: int = 24):
        super().__init__()
        self.conn = conn
        self.chan: paramiko.Channel | None = None
        self.size = (cols, rows)
        self.alive = False
        self.started = time.time()

    @property
    def server(self) -> Server:
        return self.conn.server

    def open(self):
        """Called in a worker thread once the connection is up."""
        try:
            transport = self.conn.transport
            ch = transport.open_session(timeout=15)
            for k, v in self.conn.env.copy().items():
                try:
                    ch.set_environment_variable(k, v)
                except Exception:
                    pass
            ch.get_pty("xterm-256color", self.size[0], self.size[1])
            ch.invoke_shell()
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"Could not open a shell: {e}")
            return
        with self.conn._lock:
            if transport is not self.conn.transport or not self.conn.active:
                ch.close()
                self.failed.emit("Connection closed.")
                return
            self.chan = ch
            self.alive = True
        self.started = time.time()
        self.opened.emit()
        steps = []
        if self.server.options.remote_dir:
            steps.append("cd " + _shq(self.server.options.remote_dir))
        steps += [l for l in self.conn.post_login.splitlines() if l.strip()]
        if steps:
            try:
                ch.sendall(("\n".join(steps) + "\n").encode())
            except Exception:
                pass
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        ch = self.chan
        try:
            while True:
                d = ch.recv(65536)
                if not d:
                    break
                self.data.emit(d)
        except Exception:
            pass
        self.alive = False
        status = ch.exit_status if ch.exit_status_ready() else None
        self.ended.emit("Session ended" + (f" (exit code {status})" if status not in (None, -1) else
                                           " — connection lost" if not self.conn.active else ""))

    def write(self, b: bytes):
        if self.chan and self.alive and self.conn.active:
            try:
                self.chan.sendall(b)
            except Exception:
                pass

    def resize(self, cols: int, rows: int):
        self.size = (cols, rows)
        if self.chan and self.alive and self.conn.active:
            try:
                self.chan.resize_pty(cols, rows)
            except Exception:
                pass

    def close(self):
        self.alive = False
        if self.chan:
            try:
                self.chan.close()
            except Exception:
                pass


def _shq(s: str) -> str:
    return "'" + s.replace("'", "'\\''") + "'"


class SessionManager(QObject):
    changed = Signal()                       # connections / sessions / tunnels changed
    message = Signal(str, str)               # text, kind
    policy_ended = Signal(int)
    session_created = Signal(object)         # TerminalSession

    def __init__(self, ctx: AppContext, prompter, unlock_fn: Callable[[], bool]):
        super().__init__()
        self.ctx = ctx
        self.prompter = prompter
        self.unlock_fn = unlock_fn           # UI: ensure vault unlocked (may show a dialog); returns bool
        self.connections: dict[int, Connection] = {}
        self.sessions: list[TerminalSession] = []
        # Liveness check for silently dropped connections; runs only while at least one connection is up.
        self._watch = QTimer(self, interval=5000, timeout=self._check_alive)
        self._expiry = QTimer(self, singleShot=True, timeout=self._expire_due)
        self._expiry.setTimerType(Qt.TimerType.PreciseTimer)
        self.changed.connect(self._update_watch)    # queued to the UI thread when emitted by a worker

    def _update_watch(self):
        deadlines = [c.deadline for c in self.connections.values() if c.deadline is not None]
        if deadlines:
            self._expiry.start(max(1, int((min(deadlines) - time.monotonic()) * 1000) + 1))
        else:
            self._expiry.stop()
        up = any(c.state == "connected" for c in self.connections.values())
        if up and not self._watch.isActive():
            self._watch.start()
        elif not up and self._watch.isActive():
            self._watch.stop()

    def _expire_due(self):
        for sid, conn in list(self.connections.items()):
            if conn.expired:
                self.disconnect(sid, event="session_expired")
                self.message.emit(f"Session time limit reached for {conn.server.name}.", "warning")
        self._update_watch()    # Qt can wake a little early

    # ------------------------------------------------------------ connect
    def connection(self, server: Server) -> Connection:
        c = self.connections.get(server.id)
        if c is None:
            c = Connection(server)
            c.state_changed.connect(lambda *_: self.changed.emit())
            self.connections[server.id] = c
        else:
            c.server = server
        return c

    def ensure_connected(self, server: Server, then: Callable[[Connection], None] | None = None,
                         on_fail: Callable[[str], None] | None = None) -> Connection | None:
        """Connect in the background (if needed), then call `then(conn)` in the worker thread."""
        if not self.ctx.vault.is_unlocked and not self.unlock_fn():
            return None
        self._expire_due()
        conn = self.connection(server)
        with conn._lock:
            if conn.active:
                if then:
                    threading.Thread(target=then, args=(conn,), daemon=True).start()
                return conn
            if then:
                conn._waiters.append(then)
            if conn.state == "connecting":
                return conn
            try:
                # Reconnecting an old tab must use the latest saved policy and jump chain.
                current = self.ctx.vault.get_by_id(server.id)
                if current is None:
                    raise ValueError("This server has been removed.")
                conn.server = current
                tgt = self.ctx.target_for(current)
            except Exception as e:  # noqa: BLE001
                conn._waiters.clear()
                self.message.emit(str(e), "error")
                return None
            conn.generation += 1
            generation = conn.generation
            minutes = session_limit(self.ctx.settings, tgt)
            hop = tgt
            while hop is not None:
                hop.cancelled = lambda: generation != conn.generation
                hop = hop.jump
            conn.set_state("connecting")
        threading.Thread(target=self._connect_worker, args=(conn, tgt, on_fail, generation, minutes), daemon=True).start()
        return conn

    def _connect_worker(self, conn: Connection, tgt, on_fail, generation, minutes):
        s = tgt.server
        try:
            t = sshc.open_transport(tgt, self.ctx.hostkeys, self.prompter)
        except sshc.SSHVaultError as e:
            del tgt
            with conn._lock:
                if generation != conn.generation:
                    return
                conn._waiters.clear()
                conn.set_state("failed", str(e))
            ev = "hostkey_mismatch" if isinstance(e, sshc.HostKeyRejected) and "changed" in str(e) else "connect_failed"
            self.ctx.log.add(ev, s.alias, str(e)[:200], "warning")
            self.message.emit(str(e), "error")
            if on_fail:
                on_fail(str(e))
            return
        with conn._lock:
            if generation != conn.generation:
                # Lock/disconnect won the race while the network or a prompt was pending.
                sshc.close_transport(t)
                return
            if tgt.extra.get("hostkey_trusted"):
                self.ctx.log.add("hostkey_trusted", s.alias, tgt.extra["hostkey_trusted"])
            conn.transport = t
            conn.env = dict(tgt.secrets.env)
            conn.post_login = tgt.secrets.post_login
            del tgt
            conn.started = time.time()
            conn.deadline = time.monotonic() + minutes * 60 if minutes else None
            waiters, conn._waiters = conn._waiters, []
            conn.set_state("connected")
        self.ctx.vault.record_connection(s.id)
        self.ctx.log.add("connect", s.alias, "integrated")
        if self.ctx.settings.auto_start_tunnels:
            for tun in self.ctx.vault.list_tunnels(s.id):
                if tun.auto_start and generation == conn.generation:
                    self._start_tunnel_on(conn, tun)
        for w in waiters:
            if conn.generation != generation or not conn.active:
                return
            try:
                w(conn)
            except Exception as e:  # noqa: BLE001
                self.message.emit(str(e), "error")
        self.changed.emit()

    # ----------------------------------------------------------- terminals
    def open_terminal(self, server: Server, cols: int = 100, rows: int = 30) -> TerminalSession | None:
        conn = self.connection(server)
        sess = TerminalSession(conn, cols, rows)
        sess.ended.connect(lambda *_: self.changed.emit())
        self.sessions.append(sess)
        self.session_created.emit(sess)
        if self.ensure_connected(server, then=lambda c: sess.open(), on_fail=lambda e: sess.failed.emit(e)) is None:
            sess.failed.emit("Cancelled: the vault is locked.")
        return sess

    def reconnect(self, sess: TerminalSession):
        sess.close()
        conn = sess.conn
        if not conn.active:
            self.disconnect(conn.server.id, log=False)
        self.ensure_connected(conn.server, then=lambda c: sess.open(), on_fail=lambda e: sess.failed.emit(e))

    def close_session(self, sess: TerminalSession):
        sess.close()
        if sess in self.sessions:
            self.sessions.remove(sess)
        conn = sess.conn
        if (self.ctx.settings.close_idle_connections and not self.sessions_for(conn) and not conn.tunnels
                and not getattr(conn, "sftp_users", 0)):
            self.disconnect(conn.server.id)
        self.changed.emit()

    def sessions_for(self, conn: Connection) -> list[TerminalSession]:
        return [s for s in self.sessions if s.conn is conn]

    def disconnect(self, server_id: int, log: bool = True, event: str = "disconnect"):
        conn = self.connections.get(server_id)
        if not conn:
            return
        with conn._lock:
            was = conn.state in ("connected", "connecting")
            conn.generation += 1
            conn._waiters.clear()
            conn.env.clear()
            conn.post_login = ""
            conn.deadline = None
            transport, conn.transport = conn.transport, None
        # Close the shared transport before remote tunnel cleanup can wait on the network.
        sshc.close_transport(transport)
        for t in list(conn.tunnels.values()):
            t.stop()
        conn.tunnels.clear()
        for s in self.sessions_for(conn):
            s.close()
        conn.set_state("disconnected")
        if not self.sessions_for(conn):
            self.connections.pop(server_id, None)    # release the connection object with its last user
        if was and log:
            self.ctx.log.add(event, conn.server.alias)
        if event != "disconnect":
            self.policy_ended.emit(server_id)
        self.changed.emit()

    def disconnect_all(self, event: str = "disconnect"):
        for sid in list(self.connections):
            self.disconnect(sid, event=event)

    def active_connections(self) -> list[Connection]:
        return [c for c in self.connections.values() if c.state in ("connected", "connecting")]

    def _check_alive(self):
        self._expire_due()
        for c in list(self.connections.values()):
            if c.state == "connected" and not c.active:
                c.deadline = None
                c.env.clear()
                c.post_login = ""
                for t in c.tunnels.values():
                    t.stop()
                c.tunnels.clear()
                c.set_state("disconnected", "Connection lost")
                self.ctx.log.add("disconnect", c.server.alias, "connection lost", "warning")
                self.message.emit(f"Connection to {c.server.name} was lost.", "warning")

    # -------------------------------------------------------------- tunnels
    def _start_tunnel_on(self, conn: Connection, spec: Tunnel) -> str | None:
        with conn._lock:
            if not conn.active:
                return "Connection closed."
            if spec.id in conn.tunnels and conn.tunnels[spec.id].running:
                return None
            transport = conn.transport
        at = ActiveTunnel(spec, transport, on_error=lambda m: self.message.emit(m, "warning"))
        try:
            at.start()
        except TunnelError as e:
            self.message.emit(str(e), "error")
            return str(e)
        with conn._lock:
            keep = transport is conn.transport and conn.active and spec.id not in conn.tunnels
            if keep:
                conn.tunnels[spec.id] = at
        if not keep:
            at.stop()
            return "Connection closed or tunnel already started."
        self.ctx.log.add("tunnel", conn.server.alias, f"started {spec.describe()}")
        self.changed.emit()
        return None

    def start_tunnel(self, spec: Tunnel):
        server = self.ctx.vault.get_by_id(spec.server_id)
        if server is None:
            return
        self.ensure_connected(server, then=lambda c: self._start_tunnel_on(c, spec))

    def stop_tunnel(self, spec: Tunnel):
        conn = self.connections.get(spec.server_id)
        if conn and spec.id in conn.tunnels:
            conn.tunnels.pop(spec.id).stop()
            self.ctx.log.add("tunnel", conn.server.alias, f"stopped {spec.describe()}")
            if self.ctx.settings.close_idle_connections and not self.sessions_for(conn) and not conn.tunnels \
                    and not getattr(conn, "sftp_users", 0):
                self.disconnect(conn.server.id)
        self.changed.emit()

    def tunnel_state(self, spec: Tunnel) -> str:
        conn = self.connections.get(spec.server_id)
        if conn is None:
            return "stopped"
        at = conn.tunnels.get(spec.id)
        if at and at.running:
            return "running"
        if conn.state == "connecting":
            return "starting"
        return "stopped"
