"""测试专用的本地真实远程协议与文件传输服务器（基于 Paramiko ServerInterface）。"""

from __future__ import annotations

import os
import posixpath
import socket
import stat
import threading
from pathlib import Path
from typing import Optional

import paramiko


class _TestSFTPHandle(paramiko.SFTPHandle):
    def stat(self):
        try:
            return paramiko.SFTPAttributes.from_stat(os.fstat(self.readfile.fileno()))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

    def chattr(self, attr):
        return paramiko.SFTP_OK


class _TestSFTPServer(paramiko.SFTPServerInterface):
    def __init__(self, server, root_dir: Path, *args, **kwargs):
        super().__init__(server, *args, **kwargs)
        self._root = root_dir.resolve()

    def _realpath(self, path: str) -> Path:
        norm = posixpath.normpath("/" + (path or "").replace("\\", "/"))
        rel = norm.lstrip("/")
        target = (self._root / rel).resolve()
        if not str(target).startswith(str(self._root)):
            return self._root
        return target

    def canonicalize(self, path: str) -> str:
        if path in (".", "", "~"):
            return "/"
        norm = posixpath.normpath("/" + path.replace("\\", "/"))
        return norm

    def list_folder(self, path: str):
        real = self._realpath(path)
        try:
            out = []
            for name in os.listdir(real):
                full = real / name
                attr = paramiko.SFTPAttributes.from_stat(os.lstat(full))
                attr.filename = name
                out.append(attr)
            return out
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

    def stat(self, path: str):
        real = self._realpath(path)
        try:
            return paramiko.SFTPAttributes.from_stat(os.stat(real))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

    def lstat(self, path: str):
        real = self._realpath(path)
        try:
            return paramiko.SFTPAttributes.from_stat(os.lstat(real))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

    def open(self, path: str, flags: int, attr):
        real = self._realpath(path)
        try:
            binary_flag = getattr(os, "O_BINARY", 0)
            flags |= binary_flag
            fd = os.open(str(real), flags, 0o666)
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

        if (flags & os.O_CREAT) and attr is not None and attr.st_mode is not None:
            try:
                os.chmod(str(real), stat.S_IMODE(attr.st_mode))
            except OSError:
                pass

        if flags & os.O_WRONLY:
            mode = "ab" if (flags & os.O_APPEND) else "wb"
        elif flags & os.O_RDWR:
            mode = "a+b" if (flags & os.O_APPEND) else "r+b"
        else:
            mode = "rb"

        try:
            fobj = os.fdopen(fd, mode)
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

        handle = _TestSFTPHandle(flags)
        handle.filename = str(real)
        handle.readfile = fobj
        handle.writefile = fobj
        return handle

    def remove(self, path: str):
        try:
            os.remove(self._realpath(path))
            return paramiko.SFTP_OK
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

    def rename(self, oldpath: str, newpath: str):
        try:
            os.rename(self._realpath(oldpath), self._realpath(newpath))
            return paramiko.SFTP_OK
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

    def mkdir(self, path: str, attr):
        try:
            os.mkdir(self._realpath(path))
            return paramiko.SFTP_OK
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

    def rmdir(self, path: str):
        try:
            os.rmdir(self._realpath(path))
            return paramiko.SFTP_OK
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

    def chattr(self, path: str, attr):
        try:
            if attr.st_mode is not None:
                os.chmod(self._realpath(path), stat.S_IMODE(attr.st_mode))
            return paramiko.SFTP_OK
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)


class _TestSSHServerInterface(paramiko.ServerInterface):
    def __init__(self, username: str, password: str, allowed_pkey: Optional[paramiko.PKey] = None) -> None:
        self._username = username
        self._password = password
        self._allowed_pkey = allowed_pkey
        self._lock = threading.Lock()
        self.shell_events: dict[int, threading.Event] = {}
        self.exec_commands: dict[int, str] = {}
        self.exec_events: dict[int, threading.Event] = {}
        self.forward_targets: dict[int, tuple[str, int]] = {}

    def get_shell_event(self, chanid: int) -> threading.Event:
        with self._lock:
            ev = self.shell_events.get(chanid)
            if ev is None:
                ev = threading.Event()
                self.shell_events[chanid] = ev
            return ev

    def get_exec_event(self, chanid: int) -> threading.Event:
        with self._lock:
            ev = self.exec_events.get(chanid)
            if ev is None:
                ev = threading.Event()
                self.exec_events[chanid] = ev
            return ev

    def check_channel_request(self, kind: str, chanid: int) -> int:
        if kind == "session":
            return paramiko.OPEN_SUCCEEDED
        return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_direct_tcpip_request(self, chanid: int, origin, destination) -> int:
        with self._lock:
            self.forward_targets[chanid] = (str(destination[0]), int(destination[1]))
        return paramiko.OPEN_SUCCEEDED

    def check_auth_password(self, username: str, password: str) -> int:
        if username == self._username and password == self._password:
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def check_auth_publickey(self, username: str, key: paramiko.PKey) -> int:
        if username == self._username and self._allowed_pkey is not None:
            if key.asbytes() == self._allowed_pkey.asbytes():
                return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def get_allowed_auths(self, username: str) -> str:
        return "password,publickey"

    def check_channel_pty_request(self, channel, term, width, height, pixelwidth, pixelheight, modes) -> bool:
        return True

    def check_channel_window_change_request(self, channel, width, height, pixelwidth, pixelheight) -> bool:
        return True

    def check_channel_shell_request(self, channel) -> bool:
        self.get_shell_event(channel.get_id()).set()
        return True

    def check_channel_exec_request(self, channel, command: bytes) -> bool:
        cid = channel.get_id()
        with self._lock:
            self.exec_commands[cid] = command.decode("utf-8", errors="replace")
        self.get_exec_event(cid).set()
        return True


class LocalTestSSHServer:
    """在本地随机端口启动真实远程协议与文件传输服务，用于自动化全链路测试。"""

    def __init__(self, root_dir: Path, username: str = "tester", password: str = "pass1234", allowed_pkey: Optional[paramiko.PKey] = None) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.username = username
        self.password = password
        self.allowed_pkey = allowed_pkey
        self.host_key = paramiko.RSAKey.generate(2048)

        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self.port = self._sock.getsockname()[1]
        self._sock.listen(16)
        self._sock.settimeout(0.2)

        self._stop = threading.Event()
        self._transports = []
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        try:
            self._sock.close()
        except OSError:
            pass
        for t in list(self._transports):
            try:
                t.close()
            except Exception:
                pass
        self._thread.join(timeout=2)

    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            try:
                client_sock, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle_client, args=(client_sock,), daemon=True).start()

    def _handle_client(self, client_sock: socket.socket) -> None:
        transport = paramiko.Transport(client_sock)
        transport.add_server_key(self.host_key)
        root_dir = self.root_dir

        class BoundSFTP(_TestSFTPServer):
            def __init__(self, server, *a, **kw):
                super().__init__(server, root_dir, *a, **kw)

        transport.set_subsystem_handler("sftp", paramiko.SFTPServer, BoundSFTP)
        server_iface = _TestSSHServerInterface(self.username, self.password, self.allowed_pkey)
        self._transports.append(transport)

        try:
            transport.start_server(server=server_iface)
        except Exception:
            transport.close()
            return

        while not self._stop.is_set() and transport.is_active():
            chan = transport.accept(0.3)
            if chan is None:
                continue
            dest = server_iface.forward_targets.get(chan.get_id())
            if dest is not None:
                threading.Thread(target=self._handle_forward, args=(chan, dest), daemon=True).start()
            else:
                threading.Thread(target=self._handle_shell, args=(chan, server_iface), daemon=True).start()

    def _handle_forward(self, chan: paramiko.Channel, dest: tuple[str, int]) -> None:
        """为测试环境提供真实 direct-tcpip 端口转发中继（验证多跳 ProxyJump）。"""
        try:
            remote_sock = socket.create_connection(dest, timeout=5)
        except Exception:
            try:
                chan.close()
            except Exception:
                pass
            return

        def _pump(src, dst):
            try:
                while not self._stop.is_set():
                    data = src.recv(4096)
                    if not data:
                        break
                    dst.sendall(data)
            except Exception:
                pass
            finally:
                for obj in (src, dst):
                    try:
                        obj.close()
                    except Exception:
                        pass

        t1 = threading.Thread(target=_pump, args=(chan, remote_sock), daemon=True)
        t2 = threading.Thread(target=_pump, args=(remote_sock, chan), daemon=True)
        t1.start()
        t2.start()

    def _handle_shell(self, chan: paramiko.Channel, server_iface: _TestSSHServerInterface) -> None:
        cid = chan.get_id()
        shell_ev = server_iface.get_shell_event(cid)
        exec_ev = server_iface.get_exec_event(cid)

        # 区分 exec 单条命令通道与交互式 shell 通道
        deadline = 1.5
        step = 0.05
        waited = 0.0
        while waited < deadline:
            if exec_ev.is_set():
                cmd = server_iface.exec_commands.get(cid, "")
                if "CPU:" in cmd and "/proc/stat" in cmd:
                    sample = (
                        "CPU: 1200 10 400 8400 20 0 10\n"
                        "MEM: 7340032 16777216\n"
                        "DISK: 41943040 104857600 40%\n"
                        "LOAD: 0.42 0.38 0.35\n"
                        "UP: 1052000\n"
                    )
                    chan.sendall(sample.encode("utf-8"))
                else:
                    chan.sendall(f"巡检执行完成：{cmd}\n节点状态：Running 10.47.61.10\n".encode("utf-8"))
                chan.send_exit_status(0)
                chan.close()
                return
            if shell_ev.is_set():
                break
            if chan.closed:
                return
            import time
            time.sleep(step)
            waited += step
        if not shell_ev.is_set():
            return
        cur_dir = "/"
        chan.sendall(
            "\x1b[32m欢迎登录远程测试主机！\x1b[0m\r\n"
            "当前工作目录：/\r\n"
            "[测试主机 /]# ".encode("utf-8")
        )
        buf = ""
        chan.settimeout(0.2)
        while not self._stop.is_set() and not chan.closed:
            try:
                data = chan.recv(1024)
            except socket.timeout:
                continue
            except OSError:
                break
            if not data:
                break
            text = data.decode("utf-8", errors="replace")
            for ch in text:
                if ch in ("\r", "\n"):
                    cmd = buf.strip()
                    buf = ""
                    chan.sendall(b"\r\n")
                    if cmd == "pwd":
                        chan.sendall(f"{cur_dir}\r\n".encode("utf-8"))
                    elif cmd.startswith("cd "):
                        target = cmd[3:].strip().strip("'\"")
                        cur_dir = posixpath.normpath(posixpath.join(cur_dir, target)) if not target.startswith("/") else posixpath.normpath(target)
                        chan.sendall(f"已切换到目录：{cur_dir}\r\n".encode("utf-8"))
                    elif cmd == "ls":
                        real = (self.root_dir / cur_dir.lstrip("/")).resolve()
                        names = sorted(os.listdir(real)) if real.exists() else []
                        chan.sendall(("  ".join(names) + "\r\n").encode("utf-8"))
                    elif cmd.startswith("echo "):
                        chan.sendall((cmd[5:] + "\r\n").encode("utf-8"))
                    elif cmd == "exit":
                        chan.sendall("再见！\r\n".encode("utf-8"))
                        chan.close()
                        return
                    elif cmd:
                        chan.sendall(f"已执行命令：{cmd}\r\n".encode("utf-8"))
                    chan.sendall(f"[测试主机 {cur_dir}]# ".encode("utf-8"))
                elif ch == "\t":
                    # 模拟真实 bash Tab 命令补全
                    if buf == "kub":
                        buf = "kubectl "
                        chan.sendall(b"ectl ")
                elif ch == "\x7f":
                    if buf:
                        buf = buf[:-1]
                        chan.sendall(b"\b \b")
                else:
                    buf += ch
                    chan.sendall(ch.encode("utf-8"))
        chan.close()
