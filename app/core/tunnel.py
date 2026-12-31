"""极简轻量级 SSH 本地端口转发（隧道）管理器。"""

from __future__ import annotations

import select
import socketserver
import threading
from dataclasses import dataclass
from typing import Dict, List, Optional

from app.core.i18n_utils import translate_error
from app.core.ssh_engine import RemoteSession
from app.core.store import TunnelRule


class _ForwardServer(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


@dataclass
class ActiveTunnelInfo:
    rule: TunnelRule
    active_conns: int = 0
    running: bool = True


class _RunningTunnel:
    def __init__(self, rule: TunnelRule, session: RemoteSession) -> None:
        self.rule = rule
        self.session = session
        self.active_conns = 0
        self._lock = threading.Lock()
        self._server: Optional[_ForwardServer] = None
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if not self.session.is_connected or self.session._client is None:
            raise RuntimeError("当前服务器尚未连接，无法启动端口转发")
        transport = self.session._client.get_transport()
        if transport is None or not transport.is_active():
            raise RuntimeError("底层安全连接未激活，无法启动端口转发")

        parent_ref = self
        remote_host = self.rule.remote_host
        remote_port = self.rule.remote_port

        class _Handler(socketserver.BaseRequestHandler):
            def handle(self) -> None:
                try:
                    chan = transport.open_channel(
                        "direct-tcpip",
                        (remote_host, remote_port),
                        self.request.getpeername(),
                    )
                except Exception:
                    return
                if chan is None:
                    return

                with parent_ref._lock:
                    parent_ref.active_conns += 1
                try:
                    while True:
                        r, _, _ = select.select([self.request, chan], [], [], 1.0)
                        if self.request in r:
                            data = self.request.recv(16384)
                            if not data:
                                break
                            chan.sendall(data)
                        if chan in r:
                            data = chan.recv(16384)
                            if not data:
                                break
                            self.request.sendall(data)
                except Exception:
                    pass
                finally:
                    try:
                        chan.close()
                    except Exception:
                        pass
                    try:
                        self.request.close()
                    except Exception:
                        pass
                    with parent_ref._lock:
                        parent_ref.active_conns = max(0, parent_ref.active_conns - 1)

        try:
            self._server = _ForwardServer((self.rule.local_host, self.rule.local_port), _Handler)
        except OSError as exc:
            raise RuntimeError(f"本地端口 {self.rule.local_port} 启动失败，可能已被其他程序占用") from exc

        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None


class TunnelManager:
    """管理单个会话关联的本地端口转发隧道集合。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._running: Dict[str, _RunningTunnel] = {}

    def start_tunnel(self, rule: TunnelRule, session: RemoteSession) -> None:
        with self._lock:
            if rule.id in self._running:
                return
            t = _RunningTunnel(rule, session)
            try:
                t.start()
            except Exception as exc:
                raise RuntimeError(translate_error(exc)) from exc
            self._running[rule.id] = t

    def stop_tunnel(self, rule_id: str) -> None:
        with self._lock:
            t = self._running.pop(rule_id, None)
        if t is not None:
            t.stop()

    def is_running(self, rule_id: str) -> bool:
        with self._lock:
            return rule_id in self._running

    def active_connections(self, rule_id: str) -> int:
        with self._lock:
            t = self._running.get(rule_id)
            return t.active_conns if t else 0

    def active_count(self) -> int:
        with self._lock:
            return len(self._running)

    def stop_all(self) -> None:
        with self._lock:
            items = list(self._running.values())
            self._running.clear()
        for t in items:
            t.stop()
