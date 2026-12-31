"""远程终端连接与安全文件传输核心引擎。"""

from __future__ import annotations

import base64
import hashlib
import io
import os
import posixpath
import stat
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional, Tuple

import paramiko

from app.core.i18n_utils import format_mode_cn, format_size_cn, translate_error
from app.core.store import ConfigStore, ConnectionProfile

CHUNK_SIZE = 64 * 1024  # 每次流式读写 64 千字节


@dataclass
class RemoteFileEntry:
    name: str
    full_path: str
    is_dir: bool
    is_symlink: bool
    size: int
    size_text: str
    mode_int: int
    mode_octal: str
    mode_text: str
    mod_time: str
    mod_ts: float
    link_target: str = ""


def normalize_remote_path(remote_path: str) -> str:
    raw = (remote_path or "").strip().replace("\\", "/")
    if not raw:
        return "/"
    cleaned = posixpath.normpath(raw)
    if not cleaned.startswith("/"):
        cleaned = "/" + cleaned
    return cleaned


def _load_private_key(profile: ConnectionProfile) -> paramiko.PKey:
    key_text = (profile.private_key or "").strip()
    key_path = (profile.private_key_path or "").strip()
    if not key_text and key_path:
        try:
            key_text = Path(key_path).read_text(encoding="utf-8").strip()
        except Exception as exc:
            raise ValueError("读取本地私钥文件失败，请确认文件路径正确且具有读取权限") from exc
    if not key_text:
        raise ValueError("请粘贴私钥内容或选择本地私钥文件")

    passphrase = profile.passphrase or None
    key_classes = []
    for cls_name in ("Ed25519Key", "RSAKey", "ECDSAKey", "DSSKey"):
        cls = getattr(paramiko, cls_name, None)
        if cls is not None:
            key_classes.append(cls)

    last_err: Optional[Exception] = None
    for key_cls in key_classes:
        try:
            return key_cls.from_private_key(io.StringIO(key_text), password=passphrase)
        except paramiko.PasswordRequiredException as exc:
            raise ValueError("私钥文件已加密，请填写正确的私钥保护口令") from exc
        except Exception as exc:
            last_err = exc
            continue
    raise ValueError(translate_error(last_err) if last_err else "无法解析私钥文件，请检查私钥格式")


class _StoreHostKeyPolicy(paramiko.MissingHostKeyPolicy):
    def __init__(self, store: Optional[ConfigStore], address: str) -> None:
        self._store = store
        self._address = address

    def missing_host_key(self, client: paramiko.SSHClient, hostname: str, key: paramiko.PKey) -> None:
        if self._store is None:
            return
        digest = hashlib.sha256(key.asbytes()).digest()
        fp = base64.b64encode(digest).decode("ascii").rstrip("=")
        self._store.verify_or_record_host(self._address, key.get_name(), fp)


def _create_single_client(
    profile: ConnectionProfile,
    store: Optional[ConfigStore],
    sock=None,
) -> paramiko.SSHClient:
    host = profile.host.strip()
    username = profile.username.strip()
    port = int(profile.port or 22)
    timeout = max(3, int(profile.timeout_seconds or 15))
    if not host:
        raise ValueError("请填写服务器地址")
    if not username:
        raise ValueError("请填写登录用户名")

    client = paramiko.SSHClient()
    addr = f"{host}:{port}"
    client.set_missing_host_key_policy(_StoreHostKeyPolicy(store, addr))

    connect_kwargs: dict = {
        "hostname": host,
        "port": port,
        "username": username,
        "timeout": timeout,
        "banner_timeout": timeout,
        "auth_timeout": timeout,
        "allow_agent": False,
        "look_for_keys": False,
    }
    if sock is not None:
        connect_kwargs["sock"] = sock

    if profile.auth_type == "private_key":
        connect_kwargs["pkey"] = _load_private_key(profile)
    else:
        if not profile.password:
            raise ValueError("请填写登录密码")
        connect_kwargs["password"] = profile.password

    try:
        client.connect(**connect_kwargs)
    except Exception as exc:
        try:
            client.close()
        except Exception:
            pass
        raise RuntimeError(translate_error(exc)) from exc

    transport = client.get_transport()
    if transport is not None:
        keepalive = max(5, int(profile.keepalive_seconds or 30))
        transport.set_keepalive(keepalive)

    return client


def _resolve_jump_chain(profile: ConnectionProfile, store: Optional[ConfigStore]) -> List[ConnectionProfile]:
    """解析跳板机多跳链路，返回 [第1跳, ..., 目标主机]；自动检测循环引用。"""
    chain: List[ConnectionProfile] = [profile]
    visited = set()
    if profile.id:
        visited.add(profile.id)

    cur = profile
    while (cur.jump_host_id or "").strip():
        jid = cur.jump_host_id.strip()
        if jid in visited or len(chain) >= 6:
            raise RuntimeError("检测到循环或过深的跳板机配置，请检查跳板机链路设置")
        if store is None:
            raise RuntimeError("无法读取跳板机配置，请重新选择跳板机")
        hop = store.get_connection(jid)
        if hop is None:
            raise RuntimeError("未找到指定的跳板机主机，请重新选择或改为直连")
        visited.add(jid)
        chain.append(hop)
        cur = hop

    chain.reverse()
    return chain


def _connect_with_jump_chain(
    profile: ConnectionProfile,
    store: Optional[ConfigStore],
) -> Tuple[paramiko.SSHClient, List[paramiko.SSHClient]]:
    """支持直连与多跳跳板机中转，返回 (目标客户端, 中转跳板机客户端列表)。"""
    chain = _resolve_jump_chain(profile, store)
    jump_clients: List[paramiko.SSHClient] = []
    prev_client: Optional[paramiko.SSHClient] = None

    try:
        for idx, hop in enumerate(chain):
            sock = None
            if prev_client is not None:
                transport = prev_client.get_transport()
                if transport is None or not transport.is_active():
                    raise RuntimeError(f"跳板机“{chain[idx - 1].name or chain[idx - 1].host}”连接已断开")
                try:
                    sock = transport.open_channel(
                        "direct-tcpip",
                        (hop.host.strip(), int(hop.port or 22)),
                        ("127.0.0.1", 0),
                        timeout=max(5, int(hop.timeout_seconds or 15)),
                    )
                except Exception as exc:
                    raise RuntimeError(
                        f"经由跳板机“{chain[idx - 1].name or chain[idx - 1].host}”转发至 {hop.host}:{hop.port} 失败：{translate_error(exc)}"
                    ) from exc

            try:
                client = _create_single_client(hop, store, sock=sock)
            except Exception as exc:
                if idx < len(chain) - 1:
                    raise RuntimeError(f"连接跳板机“{hop.name or hop.host}”失败：{exc}") from exc
                raise

            if idx < len(chain) - 1:
                jump_clients.append(client)
                prev_client = client
            else:
                return client, jump_clients
    except Exception:
        for jc in reversed(jump_clients):
            try:
                jc.close()
            except Exception:
                pass
        raise

    raise RuntimeError("建立连接失败")


def test_connection(profile: ConnectionProfile, store: Optional[ConfigStore] = None) -> float:
    """测试服务器连通性与登录认证（支持多跳跳板机），返回耗时（秒）。"""
    start = time.perf_counter()
    client, jump_clients = _connect_with_jump_chain(profile, store)
    try:
        return time.perf_counter() - start
    finally:
        try:
            client.close()
        except Exception:
            pass
        for jc in reversed(jump_clients):
            try:
                jc.close()
            except Exception:
                pass


class RemoteSession:
    """单个服务器连接会话，统一管理交互终端与文件传输通道（支持多跳跳板机）。"""

    def __init__(self, profile: ConnectionProfile, store: Optional[ConfigStore] = None) -> None:
        self.profile = profile
        self.store = store
        self._client: Optional[paramiko.SSHClient] = None
        self._jump_clients: List[paramiko.SSHClient] = []
        self._sftp: Optional[paramiko.SFTPClient] = None
        self._sftp_lock = threading.RLock()
        self.home_dir: str = "/"
        self.initial_dir: str = "/"
        self.sftp_enabled: bool = False
        self.connected_at: float = 0.0
        self._closed: bool = False

    @property
    def is_connected(self) -> bool:
        if self._closed or self._client is None:
            return False
        transport = self._client.get_transport()
        return transport is not None and transport.is_active()

    def connect(self, init_sftp: bool = True) -> None:
        self._client, self._jump_clients = _connect_with_jump_chain(self.profile, self.store)
        self.connected_at = time.time()
        self._closed = False

        if init_sftp:
            self.init_sftp_async()

        if self.store is not None and self.profile.id:
            self.store.touch_last_connected(self.profile.id)

    def init_sftp_async(self) -> bool:
        """初始化文件传输通道（可异步调用，避免阻塞终端秒开）。"""
        if not self.is_connected or self._client is None:
            return False
        with self._sftp_lock:
            if self._sftp is not None:
                self.sftp_enabled = True
                return True
            try:
                self._sftp = self._client.open_sftp()
                self.sftp_enabled = True
                try:
                    cwd = self._sftp.normalize(".")
                    self.home_dir = normalize_remote_path(cwd)
                except Exception:
                    self.home_dir = "/"
                self.initial_dir = self.home_dir
                if self.profile.default_dir.strip():
                    candidate = normalize_remote_path(self.profile.default_dir.strip())
                    try:
                        st = self._sftp.stat(candidate)
                        if stat.S_ISDIR(st.st_mode):
                            self.initial_dir = candidate
                    except Exception:
                        pass
                return True
            except Exception:
                self._sftp = None
                self.sftp_enabled = False
                return False

    def close(self) -> None:
        self._closed = True
        with self._sftp_lock:
            if self._sftp is not None:
                try:
                    self._sftp.close()
                except Exception:
                    pass
                self._sftp = None
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None
        for jc in reversed(self._jump_clients):
            try:
                jc.close()
            except Exception:
                pass
        self._jump_clients.clear()

    def open_shell(self, cols: int = 100, rows: int = 30) -> paramiko.Channel:
        if not self.is_connected or self._client is None:
            raise RuntimeError("当前未连接到服务器，请先建立连接")
        try:
            chan = self._client.invoke_shell(term="xterm-256color", width=max(20, cols), height=max(5, rows))
            chan.settimeout(0.1)
            return chan
        except Exception as exc:
            raise RuntimeError("启动远程交互终端失败：" + translate_error(exc)) from exc

    def open_dedicated_sftp(self) -> paramiko.SFTPClient:
        """为后台文件上传/下载任务创建独立的文件传输通道，避免阻塞界面浏览。"""
        if not self.is_connected or self._client is None:
            raise RuntimeError("远程连接已断开，无法传输文件")
        try:
            return self._client.open_sftp()
        except Exception as exc:
            raise RuntimeError(translate_error(exc)) from exc

    def _ensure_sftp(self) -> paramiko.SFTPClient:
        if not self.is_connected:
            raise RuntimeError("当前连接已断开，请重新连接服务器")
        if self._sftp is None:
            if self._client is not None:
                try:
                    self._sftp = self._client.open_sftp()
                    self.sftp_enabled = True
                except Exception as exc:
                    raise RuntimeError("当前服务器未启用文件传输功能：" + translate_error(exc)) from exc
            else:
                raise RuntimeError("当前服务器未启用文件传输功能")
        return self._sftp

    # ---------- 远程文件浏览与管理 ----------

    def list_dir(self, remote_dir: str, show_hidden: bool = False) -> Tuple[str, List[RemoteFileEntry]]:
        with self._sftp_lock:
            sftp = self._ensure_sftp()
            target = (remote_dir or "").strip()
            if not target or target == "~":
                target = self.home_dir
            target = normalize_remote_path(target)
            try:
                attrs = sftp.listdir_attr(target)
            except Exception as exc:
                raise RuntimeError(translate_error(exc)) from exc

            entries: List[RemoteFileEntry] = []
            for attr in attrs:
                name = attr.filename
                if not show_hidden and name.startswith("."):
                    continue
                full_path = posixpath.join(target, name)
                mode = attr.st_mode or 0
                is_symlink = stat.S_ISLNK(mode)
                is_dir = stat.S_ISDIR(mode)
                link_target = ""
                if is_symlink:
                    try:
                        link_target = sftp.readlink(full_path) or ""
                    except Exception:
                        pass
                    try:
                        target_st = sftp.stat(full_path)
                        if target_st.st_mode and stat.S_ISDIR(target_st.st_mode):
                            is_dir = True
                    except Exception:
                        pass
                size = int(attr.st_size or 0)
                octal, mode_cn = format_mode_cn(mode)
                mtime = float(attr.st_mtime or 0)
                mod_str = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S") if mtime > 0 else "-"
                entries.append(
                    RemoteFileEntry(
                        name=name,
                        full_path=full_path,
                        is_dir=is_dir,
                        is_symlink=is_symlink,
                        size=size,
                        size_text="—" if is_dir else format_size_cn(size),
                        mode_int=stat.S_IMODE(mode),
                        mode_octal=octal,
                        mode_text=mode_cn,
                        mod_time=mod_str,
                        mod_ts=mtime,
                        link_target=link_target,
                    )
                )

            entries.sort(key=lambda e: (not e.is_dir, e.name.lower()))
            return target, entries

    def make_dir(self, remote_dir: str) -> None:
        with self._sftp_lock:
            sftp = self._ensure_sftp()
            self._mkdir_p(sftp, normalize_remote_path(remote_dir))

    @staticmethod
    def _mkdir_p(sftp: paramiko.SFTPClient, remote_dir: str) -> None:
        target = normalize_remote_path(remote_dir)
        if target == "/":
            return
        parts = [p for p in target.split("/") if p]
        current = ""
        for part in parts:
            current += "/" + part
            try:
                st = sftp.stat(current)
                if st.st_mode and not stat.S_ISDIR(st.st_mode):
                    raise RuntimeError("路径中存在同名普通文件，无法创建文件夹")
            except FileNotFoundError:
                try:
                    sftp.mkdir(current)
                except Exception as exc:
                    raise RuntimeError(translate_error(exc)) from exc
            except OSError:
                try:
                    sftp.mkdir(current)
                except Exception as exc:
                    raise RuntimeError(translate_error(exc)) from exc

    def create_empty_file(self, remote_path: str) -> None:
        with self._sftp_lock:
            sftp = self._ensure_sftp()
            target = normalize_remote_path(remote_path)
            try:
                sftp.stat(target)
                raise RuntimeError("目标文件已存在，请更换其他文件名")
            except RuntimeError:
                raise
            except Exception:
                pass
            try:
                with sftp.open(target, "wb"):
                    pass
            except Exception as exc:
                raise RuntimeError(translate_error(exc)) from exc

    def rename_path(self, old_path: str, new_path: str) -> None:
        with self._sftp_lock:
            sftp = self._ensure_sftp()
            old_p = normalize_remote_path(old_path)
            new_p = normalize_remote_path(new_path)
            if old_p == "/":
                raise RuntimeError("不能重命名根目录")
            try:
                sftp.rename(old_p, new_p)
            except Exception as exc:
                raise RuntimeError(translate_error(exc)) from exc

    def chmod_path(self, remote_path: str, mode_int: int) -> None:
        with self._sftp_lock:
            sftp = self._ensure_sftp()
            target = normalize_remote_path(remote_path)
            try:
                sftp.chmod(target, mode_int & 0o777)
            except Exception as exc:
                raise RuntimeError(translate_error(exc)) from exc

    def delete_path(self, remote_path: str) -> None:
        with self._sftp_lock:
            sftp = self._ensure_sftp()
            target = normalize_remote_path(remote_path)
            if target == "/":
                raise RuntimeError("为保障服务器安全，禁止删除根目录")
            try:
                st = sftp.lstat(target)
            except Exception as exc:
                raise RuntimeError(translate_error(exc)) from exc
            mode = st.st_mode or 0
            if stat.S_ISDIR(mode) and not stat.S_ISLNK(mode):
                self._delete_recursive(sftp, target)
            else:
                try:
                    sftp.remove(target)
                except Exception as exc:
                    raise RuntimeError(translate_error(exc)) from exc

    def _delete_recursive(self, sftp: paramiko.SFTPClient, directory: str) -> None:
        try:
            items = sftp.listdir_attr(directory)
        except Exception as exc:
            raise RuntimeError(translate_error(exc)) from exc
        for item in items:
            child = posixpath.join(directory, item.filename)
            mode = item.st_mode or 0
            if stat.S_ISDIR(mode) and not stat.S_ISLNK(mode):
                self._delete_recursive(sftp, child)
            else:
                try:
                    sftp.remove(child)
                except Exception as exc:
                    raise RuntimeError(translate_error(exc)) from exc
        try:
            sftp.rmdir(directory)
        except Exception as exc:
            raise RuntimeError(translate_error(exc)) from exc

    def read_text_file(self, remote_path: str, max_bytes: int = 2 * 1024 * 1024) -> Tuple[str, str]:
        """读取远程文本文件，返回 (文本内容, 检测到的编码标识)。"""
        with self._sftp_lock:
            sftp = self._ensure_sftp()
            target = normalize_remote_path(remote_path)
            try:
                st = sftp.stat(target)
            except Exception as exc:
                raise RuntimeError(translate_error(exc)) from exc
            if st.st_mode and stat.S_ISDIR(st.st_mode):
                raise RuntimeError("所选对象为文件夹，无法以文本方式打开")
            if (st.st_size or 0) > max_bytes:
                raise RuntimeError("文件体积超过在线编辑上限，建议下载到本地后查看")
            try:
                with sftp.open(target, "rb") as fp:
                    data = fp.read(max_bytes + 1)
            except Exception as exc:
                raise RuntimeError(translate_error(exc)) from exc
            if len(data) > max_bytes:
                raise RuntimeError("文件体积超过在线编辑上限，建议下载到本地后查看")
            if b"\x00" in data:
                raise RuntimeError("检测到该文件为二进制文件，不支持在线文本编辑，请直接下载查看")
            for enc in ("utf-8", "gb18030"):
                try:
                    return data.decode(enc), enc
                except UnicodeDecodeError:
                    continue
            raise RuntimeError("文件编码不受支持，建议下载到本地后使用专用软件打开")

    def write_text_file(self, remote_path: str, content: str, encoding: str = "utf-8") -> None:
        with self._sftp_lock:
            sftp = self._ensure_sftp()
            target = normalize_remote_path(remote_path)
            try:
                raw = content.encode(encoding or "utf-8")
                with sftp.open(target, "wb") as fp:
                    fp.write(raw)
            except Exception as exc:
                raise RuntimeError(translate_error(exc)) from exc

    # ---------- 文件上传与下载核心方法（供后台线程使用独立通道调用） ----------

    @staticmethod
    def collect_local_upload_items(
        local_paths: List[str], remote_base_dir: str
    ) -> Tuple[List[str], List[Tuple[str, str, int]]]:
        """展开待上传的本地文件与文件夹，返回 (需创建的远程目录列表, [(本地文件, 远程文件, 大小)])。"""
        base_remote = normalize_remote_path(remote_base_dir)
        dirs_to_create: List[str] = []
        files_to_upload: List[Tuple[str, str, int]] = []

        for raw_path in local_paths:
            lp = Path(raw_path)
            if not lp.exists():
                continue
            if lp.is_file():
                r_path = posixpath.join(base_remote, lp.name)
                files_to_upload.append((str(lp), r_path, lp.stat().st_size))
            elif lp.is_dir():
                root_name = lp.name
                top_remote = posixpath.join(base_remote, root_name)
                dirs_to_create.append(top_remote)
                for cur_root, sub_dirs, sub_files in os.walk(lp):
                    rel = os.path.relpath(cur_root, lp)
                    if rel == ".":
                        cur_remote = top_remote
                    else:
                        rel_posix = rel.replace("\\", "/")
                        cur_remote = posixpath.join(top_remote, rel_posix)
                        dirs_to_create.append(cur_remote)
                    for fname in sub_files:
                        full_local = os.path.join(cur_root, fname)
                        full_remote = posixpath.join(cur_remote, fname)
                        try:
                            size = os.path.getsize(full_local)
                        except OSError:
                            size = 0
                        files_to_upload.append((full_local, full_remote, size))
        return dirs_to_create, files_to_upload

    @staticmethod
    def collect_remote_download_items(
        sftp: paramiko.SFTPClient, remote_paths: List[str], local_base_dir: str
    ) -> Tuple[List[str], List[Tuple[str, str, int]]]:
        """展开待下载的远程文件与目录，返回 (需创建的本地目录列表, [(远程文件, 本地文件, 大小)])。"""
        dirs_to_create: List[str] = []
        files_to_download: List[Tuple[str, str, int]] = []

        def _walk_remote(r_path: str, l_path: str) -> None:
            st = sftp.stat(r_path)
            if st.st_mode and stat.S_ISDIR(st.st_mode):
                dirs_to_create.append(l_path)
                for attr in sftp.listdir_attr(r_path):
                    child_r = posixpath.join(r_path, attr.filename)
                    child_l = os.path.join(l_path, attr.filename)
                    _walk_remote(child_r, child_l)
            else:
                files_to_download.append((r_path, l_path, int(st.st_size or 0)))

        for rp in remote_paths:
            norm_r = normalize_remote_path(rp)
            base_name = posixpath.basename(norm_r) or "根目录文件"
            target_l = os.path.join(local_base_dir, base_name)
            _walk_remote(norm_r, target_l)

        return dirs_to_create, files_to_download

    @classmethod
    def upload_single_file(
        cls,
        sftp: paramiko.SFTPClient,
        local_path: str,
        remote_path: str,
        conflict_mode: str = "overwrite",
        progress_cb: Optional[Callable[[int, int, float], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> str:
        """流式上传单个文件，返回完成说明文字。"""
        dest = normalize_remote_path(remote_path)
        parent = posixpath.dirname(dest)
        if parent and parent != "/":
            cls._mkdir_p(sftp, parent)

        if conflict_mode == "skip":
            try:
                sftp.stat(dest)
                size = os.path.getsize(local_path)
                if progress_cb:
                    progress_cb(size, size, 0.0)
                return "远程已存在同名文件，已按设置跳过"
            except Exception:
                pass

        total = os.path.getsize(local_path)
        done = 0
        last_ts = time.perf_counter()
        last_bytes = 0
        speed = 0.0

        with open(local_path, "rb") as src:
            with sftp.open(dest, "wb") as dst:
                dst.set_pipelined(True)
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise InterruptedError("上传任务已取消")
                    chunk = src.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    dst.write(chunk)
                    done += len(chunk)
                    now = time.perf_counter()
                    dt = now - last_ts
                    if dt >= 0.2 or done == total:
                        if dt > 0:
                            speed = (done - last_bytes) / dt
                        last_ts = now
                        last_bytes = done
                        if progress_cb:
                            progress_cb(done, total, speed)

        if total == 0 and progress_cb:
            progress_cb(0, 0, 0.0)
        return "上传完成"

    @staticmethod
    def download_single_file(
        sftp: paramiko.SFTPClient,
        remote_path: str,
        local_path: str,
        progress_cb: Optional[Callable[[int, int, float], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> str:
        """流式下载单个远程文件，支持实时进度与取消清理。"""
        src_path = normalize_remote_path(remote_path)
        st = sftp.stat(src_path)
        if st.st_mode and stat.S_ISDIR(st.st_mode):
            raise RuntimeError("所选对象是文件夹，请使用文件夹下载方式")
        total = int(st.st_size or 0)

        local_parent = os.path.dirname(local_path)
        if local_parent:
            os.makedirs(local_parent, exist_ok=True)

        done = 0
        last_ts = time.perf_counter()
        last_bytes = 0
        speed = 0.0

        try:
            with sftp.open(src_path, "rb") as src:
                src.prefetch(total)
                with open(local_path, "wb") as dst:
                    while True:
                        if cancel_event is not None and cancel_event.is_set():
                            raise InterruptedError("下载任务已取消")
                        chunk = src.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        dst.write(chunk)
                        done += len(chunk)
                        now = time.perf_counter()
                        dt = now - last_ts
                        if dt >= 0.2 or done == total:
                            if dt > 0:
                                speed = (done - last_bytes) / dt
                            last_ts = now
                            last_bytes = done
                            if progress_cb:
                                progress_cb(done, total, speed)
        except InterruptedError:
            try:
                if os.path.exists(local_path):
                    os.remove(local_path)
            except OSError:
                pass
            raise

        if total == 0 and progress_cb:
            progress_cb(0, 0, 0.0)
        return "下载完成"
