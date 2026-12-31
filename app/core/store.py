"""本地配置管理与凭据对称加密持久化。"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shlex
import sys
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from cryptography.fernet import Fernet, InvalidToken

from app.core.version import is_installed_mode


def get_default_data_dir() -> Path:
    """获取配置数据目录：
    - MSI/Program Files 标准安装版自动落盘至 %APPDATA%\\NShell\\配置数据（避免无写权限且升级不丢配置）；
    - 绿色便携单文件版放在程序同级 配置数据 目录，方便随身携带。
    """
    env_dir = os.environ.get("REMOTE_CLIENT_DATA_DIR", "").strip()
    if env_dir:
        data_dir = Path(env_dir)
    elif getattr(sys, "frozen", False):
        if is_installed_mode():
            appdata = os.environ.get("APPDATA", "").strip()
            base = Path(appdata) / "NShell" if appdata else (Path.home() / ".nshell")
        else:
            base = Path(sys.executable).resolve().parent
        data_dir = base / "配置数据"
    else:
        base = Path(__file__).resolve().parents[2]
        data_dir = base / "配置数据"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class ConnectionProfile:
    id: str = ""
    name: str = ""
    group: str = "默认分组"
    host: str = ""
    port: int = 22
    username: str = ""
    auth_type: str = "password"  # password | private_key
    password: str = ""
    private_key: str = ""
    private_key_path: str = ""
    passphrase: str = ""
    default_dir: str = ""
    terminal_theme: str = ""  # 空字符串表示跟随全局终端配色
    jump_host_id: str = ""  # 跳板机/堡垒机主机 ID（留空表示直连）
    timeout_seconds: int = 15
    keepalive_seconds: int = 30
    pinned: bool = False
    remark: str = ""
    last_connected_at: str = ""
    created_at: str = ""
    updated_at: str = ""


@dataclass
class CommandSnippet:
    id: str = ""
    name: str = ""
    group: str = "系统巡检"
    command: str = ""
    auto_run: bool = True
    remark: str = ""
    created_at: str = ""
    updated_at: str = ""


@dataclass
class AppSettings:
    ui_theme: str = "dark"  # dark | light
    default_term_theme: str = "night"  # night | forest | warm | ocean
    terminal_font_size: int = 13
    default_layout: str = "split_h"  # split_h | split_v | terminal_only | files_only
    upload_conflict_mode: str = "overwrite"  # overwrite | skip
    show_hidden_files: bool = False
    auto_trust_host_key: bool = True
    default_download_dir: str = ""
    enable_health_bar: bool = True
    enable_safety_shield: bool = True
    enable_smart_highlight: bool = True
    auto_copy_on_select: bool = True
    right_click_mode: str = "smart"  # menu | copy | smart
    auto_archive_logs: bool = False
    log_archive_dir: str = ""
    auto_reconnect: bool = True
    cursor_style: str = "bar"  # bar(竖线默认) | block(方块)
    auto_check_updates: bool = True
    update_repo: str = ""  # 可选自定义 GitHub 仓库（owner/repo），留空使用构建内置仓库


@dataclass
class TunnelRule:
    id: str = ""
    profile_id: str = ""
    name: str = ""
    local_host: str = "127.0.0.1"
    local_port: int = 13306
    remote_host: str = "127.0.0.1"
    remote_port: int = 3306


@dataclass
class TrustedHost:
    address: str = ""
    key_type: str = ""
    fingerprint: str = ""
    trusted_at: str = ""


@dataclass
class HighlightRule:
    """用户自定义终端高亮关键词/正则规则。"""

    id: str = ""
    pattern: str = ""
    color: str = "#F43F5E"
    is_regex: bool = False
    case_sensitive: bool = False
    enabled: bool = True


def _preset_snippets() -> List[CommandSnippet]:
    now = _now_str()
    return [
        CommandSnippet(
            id="preset-disk",
            name="查看磁盘空间",
            group="系统巡检",
            command="df -h",
            auto_run=True,
            remark="查看各分区已用空间与可用容量",
            created_at=now,
            updated_at=now,
        ),
        CommandSnippet(
            id="preset-mem",
            name="查看内存占用",
            group="系统巡检",
            command="free -h",
            auto_run=True,
            remark="查看物理内存与交换分区使用情况",
            created_at=now,
            updated_at=now,
        ),
        CommandSnippet(
            id="preset-load",
            name="查看系统负载",
            group="系统巡检",
            command="uptime",
            auto_run=True,
            remark="查看服务器运行时长与平均负载",
            created_at=now,
            updated_at=now,
        ),
        CommandSnippet(
            id="preset-net",
            name="查看监听端口",
            group="网络排查",
            command="ss -tulnp",
            auto_run=True,
            remark="查看当前服务器对外监听的端口列表",
            created_at=now,
            updated_at=now,
        ),
        CommandSnippet(
            id="preset-proc",
            name="查看高内存进程",
            group="进程管理",
            command="ps aux --sort=-%mem | head -n 15",
            auto_run=True,
            remark="按内存占用从高到低展示前十五个进程",
            created_at=now,
            updated_at=now,
        ),
        CommandSnippet(
            id="preset-pwd",
            name="查看当前目录文件",
            group="目录浏览",
            command="pwd && ls -la",
            auto_run=True,
            remark="输出当前所在路径并列出详细文件列表",
            created_at=now,
            updated_at=now,
        ),
        CommandSnippet(
            id="preset-k8s-logs",
            name="查看容器实时日志（带参数）",
            group="容器运维",
            command="kubectl logs --tail={{行数:100}} -f {{容器名}} -n {{命名空间:default}}",
            auto_run=True,
            remark="填写容器名称与命名空间后立即实时跟踪日志",
            created_at=now,
            updated_at=now,
        ),
        CommandSnippet(
            id="preset-grep",
            name="目录关键词检索（带参数）",
            group="目录浏览",
            command='grep -rn "{{关键词}}" {{目录:.}}',
            auto_run=True,
            remark="递归查找指定目录中包含目标关键词的文件行",
            created_at=now,
            updated_at=now,
        ),
    ]


class ConfigStore:
    """线程安全的本地加密配置管理器。"""

    def __init__(self, data_dir: Optional[Path] = None) -> None:
        self._lock = threading.RLock()
        self.data_dir = Path(data_dir) if data_dir is not None else get_default_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._config_path = self.data_dir / "config.json"
        self._key_path = self.data_dir / ".secret.key"
        self._fernet = self._init_fernet()

        self._connections: List[ConnectionProfile] = []
        self._snippets: List[CommandSnippet] = []
        self._settings: AppSettings = AppSettings()
        self._trusted_hosts: List[TrustedHost] = []
        self._bookmarks: Dict[str, List[str]] = {}
        self._tunnels: List[TunnelRule] = []
        self._highlight_rules: List[HighlightRule] = []
        self._load()

    def _init_fernet(self) -> Fernet:
        if self._key_path.exists():
            key = self._key_path.read_bytes().strip()
            if key:
                try:
                    return Fernet(key)
                except Exception:
                    pass
        key = Fernet.generate_key()
        self._key_path.write_bytes(key)
        return Fernet(key)

    def _encrypt(self, plain: str) -> str:
        if not plain:
            return ""
        if plain.startswith("enc:"):
            return plain
        token = self._fernet.encrypt(plain.encode("utf-8")).decode("ascii")
        return f"enc:{token}"

    def _decrypt(self, cipher_text: str) -> str:
        if not cipher_text:
            return ""
        if not cipher_text.startswith("enc:"):
            return cipher_text
        raw = cipher_text[4:].encode("ascii")
        try:
            return self._fernet.decrypt(raw).decode("utf-8")
        except InvalidToken:
            return ""

    def _load(self) -> None:
        with self._lock:
            if not self._config_path.exists():
                self._connections = []
                self._snippets = _preset_snippets()
                self._settings = AppSettings()
                self._trusted_hosts = []
                self._save_locked()
                return
            try:
                raw = json.loads(self._config_path.read_text(encoding="utf-8"))
            except Exception:
                self._connections = []
                self._snippets = _preset_snippets()
                self._settings = AppSettings()
                self._trusted_hosts = []
                self._save_locked()
                return

            self._connections = []
            for item in raw.get("connections", []):
                valid = {k: v for k, v in item.items() if k in ConnectionProfile.__dataclass_fields__}
                self._connections.append(ConnectionProfile(**valid))

            self._snippets = []
            raw_snippets = raw.get("snippets")
            if raw_snippets is None:
                self._snippets = _preset_snippets()
            else:
                for item in raw_snippets:
                    valid = {k: v for k, v in item.items() if k in CommandSnippet.__dataclass_fields__}
                    self._snippets.append(CommandSnippet(**valid))

            raw_settings = raw.get("settings", {})
            valid_settings = {k: v for k, v in raw_settings.items() if k in AppSettings.__dataclass_fields__}
            self._settings = AppSettings(**valid_settings)

            self._trusted_hosts = []
            for item in raw.get("trusted_hosts", []):
                valid = {k: v for k, v in item.items() if k in TrustedHost.__dataclass_fields__}
                self._trusted_hosts.append(TrustedHost(**valid))

            raw_bm = raw.get("bookmarks", {})
            self._bookmarks = {str(k): list(v) for k, v in raw_bm.items() if isinstance(v, list)} if isinstance(raw_bm, dict) else {}

            self._tunnels = []
            for item in raw.get("tunnels", []):
                valid = {k: v for k, v in item.items() if k in TunnelRule.__dataclass_fields__}
                self._tunnels.append(TunnelRule(**valid))

            self._highlight_rules = []
            for item in raw.get("highlight_rules", []):
                valid = {k: v for k, v in item.items() if k in HighlightRule.__dataclass_fields__}
                self._highlight_rules.append(HighlightRule(**valid))

    def _save_locked(self) -> None:
        payload = {
            "connections": [asdict(c) for c in self._connections],
            "snippets": [asdict(s) for s in self._snippets],
            "settings": asdict(self._settings),
            "trusted_hosts": [asdict(h) for h in self._trusted_hosts],
            "bookmarks": self._bookmarks,
            "tunnels": [asdict(t) for t in self._tunnels],
            "highlight_rules": [asdict(r) for r in self._highlight_rules],
        }
        tmp_path = self._config_path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_path, self._config_path)

    # ---------- 连接管理 ----------

    def list_connections(self) -> List[ConnectionProfile]:
        """返回排序后的连接列表（凭据为解密后的可用副本）。"""
        with self._lock:
            result = [self._decrypt_profile(c) for c in self._connections]
            result.sort(key=lambda c: (not c.pinned, c.group, c.name))
            return result

    def get_connection(self, profile_id: str) -> Optional[ConnectionProfile]:
        with self._lock:
            for c in self._connections:
                if c.id == profile_id:
                    return self._decrypt_profile(c)
            return None

    def _decrypt_profile(self, prof: ConnectionProfile) -> ConnectionProfile:
        data = asdict(prof)
        data["password"] = self._decrypt(prof.password)
        data["private_key"] = self._decrypt(prof.private_key)
        data["passphrase"] = self._decrypt(prof.passphrase)
        return ConnectionProfile(**data)

    def save_connection(self, profile: ConnectionProfile) -> ConnectionProfile:
        name = profile.name.strip()
        host = profile.host.strip()
        username = profile.username.strip()
        group = profile.group.strip() or "默认分组"
        if not name:
            raise ValueError("请填写连接名称")
        if not host:
            raise ValueError("请填写服务器地址")
        if not username:
            raise ValueError("请填写登录用户名")
        port = profile.port if 1 <= int(profile.port) <= 65535 else 22
        timeout_sec = max(3, min(120, int(profile.timeout_seconds or 15)))
        keepalive_sec = max(5, min(600, int(profile.keepalive_seconds or 30)))

        now = _now_str()
        with self._lock:
            stored = ConnectionProfile(
                id=profile.id or str(uuid.uuid4()),
                name=name,
                group=group,
                host=host,
                port=port,
                username=username,
                auth_type="private_key" if profile.auth_type == "private_key" else "password",
                password=self._encrypt(profile.password),
                private_key=self._encrypt(profile.private_key),
                private_key_path=profile.private_key_path.strip(),
                passphrase=self._encrypt(profile.passphrase),
                default_dir=profile.default_dir.strip(),
                terminal_theme=profile.terminal_theme.strip(),
                jump_host_id=(profile.jump_host_id or "").strip(),
                timeout_seconds=timeout_sec,
                keepalive_seconds=keepalive_sec,
                pinned=bool(profile.pinned),
                remark=profile.remark.strip(),
                last_connected_at=profile.last_connected_at,
                created_at=profile.created_at or now,
                updated_at=now,
            )

            replaced = False
            for idx, existing in enumerate(self._connections):
                if existing.id == stored.id:
                    stored.created_at = existing.created_at or now
                    if not stored.last_connected_at:
                        stored.last_connected_at = existing.last_connected_at
                    self._connections[idx] = stored
                    replaced = True
                    break
            if not replaced:
                self._connections.append(stored)
            self._save_locked()
            return self._decrypt_profile(stored)

    def delete_connection(self, profile_id: str) -> bool:
        with self._lock:
            for idx, existing in enumerate(self._connections):
                if existing.id == profile_id:
                    self._connections.pop(idx)
                    # 清理引用了该跳板机的其他主机配置，防止残留无效引用
                    for other in self._connections:
                        if other.jump_host_id == profile_id:
                            other.jump_host_id = ""
                    self._save_locked()
                    return True
            return False

    def touch_last_connected(self, profile_id: str) -> None:
        if not profile_id:
            return
        with self._lock:
            for item in self._connections:
                if item.id == profile_id:
                    item.last_connected_at = _now_str()
                    self._save_locked()
                    return

    # ---------- 快捷指令 ----------

    def list_snippets(self) -> List[CommandSnippet]:
        with self._lock:
            return [CommandSnippet(**asdict(s)) for s in self._snippets]

    def save_snippet(self, snippet: CommandSnippet) -> CommandSnippet:
        name = snippet.name.strip()
        cmd = snippet.command.strip()
        group = snippet.group.strip() or "常用指令"
        if not name:
            raise ValueError("请填写指令名称")
        if not cmd:
            raise ValueError("请填写指令内容")
        now = _now_str()
        with self._lock:
            item = CommandSnippet(
                id=snippet.id or str(uuid.uuid4()),
                name=name,
                group=group,
                command=cmd,
                auto_run=bool(snippet.auto_run),
                remark=snippet.remark.strip(),
                created_at=snippet.created_at or now,
                updated_at=now,
            )
            replaced = False
            for idx, existing in enumerate(self._snippets):
                if existing.id == item.id:
                    item.created_at = existing.created_at or now
                    self._snippets[idx] = item
                    replaced = True
                    break
            if not replaced:
                self._snippets.append(item)
            self._save_locked()
            return CommandSnippet(**asdict(item))

    def delete_snippet(self, snippet_id: str) -> bool:
        with self._lock:
            for idx, existing in enumerate(self._snippets):
                if existing.id == snippet_id:
                    self._snippets.pop(idx)
                    self._save_locked()
                    return True
            return False

    # ---------- 系统设置 ----------

    def get_settings(self) -> AppSettings:
        with self._lock:
            return AppSettings(**asdict(self._settings))

    def save_settings(self, settings: AppSettings) -> AppSettings:
        valid_ui_themes = ("dark", "light", "amber", "midnight", "purple", "emerald", "forest_ui", "warm_light")
        with self._lock:
            self._settings = AppSettings(
                ui_theme=settings.ui_theme if settings.ui_theme in valid_ui_themes else "dark",
                default_term_theme=settings.default_term_theme or "night",
                terminal_font_size=max(10, min(26, int(settings.terminal_font_size or 13))),
                default_layout=settings.default_layout or "split_h",
                upload_conflict_mode="skip" if settings.upload_conflict_mode == "skip" else "overwrite",
                show_hidden_files=bool(settings.show_hidden_files),
                auto_trust_host_key=bool(settings.auto_trust_host_key),
                default_download_dir=settings.default_download_dir.strip(),
                enable_health_bar=bool(settings.enable_health_bar),
                enable_safety_shield=bool(settings.enable_safety_shield),
                enable_smart_highlight=bool(settings.enable_smart_highlight),
                auto_copy_on_select=bool(settings.auto_copy_on_select),
                right_click_mode=settings.right_click_mode if settings.right_click_mode in ("menu", "copy", "smart") else "smart",
                auto_archive_logs=bool(settings.auto_archive_logs),
                log_archive_dir=settings.log_archive_dir.strip(),
                auto_reconnect=bool(settings.auto_reconnect),
                cursor_style="block" if settings.cursor_style == "block" else "bar",
                auto_check_updates=bool(settings.auto_check_updates),
                update_repo=(settings.update_repo or "").strip(),
            )
            self._save_locked()
            return AppSettings(**asdict(self._settings))

    def get_effective_log_dir(self) -> Path:
        """获取当前生效的会话日志归档目录（留空时默认位于配置数据/会话日志）。"""
        with self._lock:
            custom = (self._settings.log_archive_dir or "").strip()
        target = Path(custom) if custom else (self.data_dir / "会话日志")
        target.mkdir(parents=True, exist_ok=True)
        return target

    # ---------- 目录书签 ----------

    def list_bookmarks(self, scope_key: str) -> List[str]:
        with self._lock:
            return list(self._bookmarks.get(scope_key, []))

    def add_bookmark(self, scope_key: str, remote_path: str) -> List[str]:
        with self._lock:
            items = list(self._bookmarks.get(scope_key, []))
            if remote_path not in items:
                items.append(remote_path)
                self._bookmarks[scope_key] = items
                self._save_locked()
            return list(items)

    def remove_bookmark(self, scope_key: str, remote_path: str) -> List[str]:
        with self._lock:
            items = [p for p in self._bookmarks.get(scope_key, []) if p != remote_path]
            self._bookmarks[scope_key] = items
            self._save_locked()
            return list(items)

    # ---------- 端口转发隧道规则 ----------

    def list_tunnels(self, profile_id: str = "") -> List[TunnelRule]:
        with self._lock:
            res = [TunnelRule(**asdict(t)) for t in self._tunnels if not profile_id or t.profile_id == profile_id]
            return res

    def save_tunnel(self, rule: TunnelRule) -> TunnelRule:
        name = rule.name.strip() or f"{rule.local_port} → {rule.remote_host}:{rule.remote_port}"
        local_port = int(rule.local_port)
        remote_port = int(rule.remote_port)
        if not (1 <= local_port <= 65535 and 1 <= remote_port <= 65535):
            raise ValueError("端口号必须在 1 到 65535 之间")
        with self._lock:
            item = TunnelRule(
                id=rule.id or str(uuid.uuid4()),
                profile_id=rule.profile_id,
                name=name,
                local_host=rule.local_host.strip() or "127.0.0.1",
                local_port=local_port,
                remote_host=rule.remote_host.strip() or "127.0.0.1",
                remote_port=remote_port,
            )
            replaced = False
            for idx, existing in enumerate(self._tunnels):
                if existing.id == item.id:
                    self._tunnels[idx] = item
                    replaced = True
                    break
            if not replaced:
                self._tunnels.append(item)
            self._save_locked()
            return TunnelRule(**asdict(item))

    def delete_tunnel(self, rule_id: str) -> bool:
        with self._lock:
            for idx, existing in enumerate(self._tunnels):
                if existing.id == rule_id:
                    self._tunnels.pop(idx)
                    self._save_locked()
                    return True
            return False

    # ---------- 主机指纹 ----------

    def list_trusted_hosts(self) -> List[TrustedHost]:
        with self._lock:
            return [TrustedHost(**asdict(h)) for h in self._trusted_hosts]

    def verify_or_record_host(self, address: str, key_type: str, fingerprint: str) -> None:
        with self._lock:
            for h in self._trusted_hosts:
                if h.address == address:
                    if h.fingerprint == fingerprint:
                        return
                    if self._settings.auto_trust_host_key:
                        h.key_type = key_type
                        h.fingerprint = fingerprint
                        h.trusted_at = _now_str()
                        self._save_locked()
                        return
                    raise ValueError("远程服务器指纹发生变化，已中止连接；如确认服务器已更换，请在系统设置中清除旧指纹后重试")
            self._trusted_hosts.append(
                TrustedHost(
                    address=address,
                    key_type=key_type,
                    fingerprint=fingerprint,
                    trusted_at=_now_str(),
                )
            )
            self._save_locked()

    def delete_trusted_host(self, address: str) -> bool:
        with self._lock:
            for idx, h in enumerate(self._trusted_hosts):
                if h.address == address:
                    self._trusted_hosts.pop(idx)
                    self._save_locked()
                    return True
            return False

    # ---------- 自定义终端高亮关键词规则 ----------

    def list_highlight_rules(self) -> List[HighlightRule]:
        with self._lock:
            return [HighlightRule(**asdict(r)) for r in self._highlight_rules]

    def save_highlight_rules(self, rules: List[HighlightRule]) -> List[HighlightRule]:
        cleaned: List[HighlightRule] = []
        for r in rules:
            pat = (r.pattern or "").strip()
            if not pat:
                continue
            color = (r.color or "#F43F5E").strip()
            if not re.match(r"^#[0-9A-Fa-f]{6}$", color):
                color = "#F43F5E"
            cleaned.append(
                HighlightRule(
                    id=r.id or str(uuid.uuid4()),
                    pattern=pat,
                    color=color,
                    is_regex=bool(r.is_regex),
                    case_sensitive=bool(r.case_sensitive),
                    enabled=bool(r.enabled),
                )
            )
        with self._lock:
            self._highlight_rules = cleaned
            self._save_locked()
            return [HighlightRule(**asdict(r)) for r in self._highlight_rules]

    # ---------- 加密备份导出 / 导入 与 SSH Config 一键导入 ----------

    @staticmethod
    def _derive_bundle_fernet(passphrase: str, salt: bytes) -> Fernet:
        dk = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, 200_000, dklen=32)
        return Fernet(base64.urlsafe_b64encode(dk))

    def export_encrypted_bundle(
        self,
        passphrase: str,
        include_connections: bool = True,
        include_snippets: bool = True,
        include_highlights: bool = True,
    ) -> dict:
        """使用用户口令派生独立密钥，将主机、指令与高亮规则加密打包，方便跨机迁移与团队共享。"""
        pwd = (passphrase or "").strip()
        if len(pwd) < 4:
            raise ValueError("加密导出口令至少需要 4 个字符")
        with self._lock:
            plain_payload = {
                "exported_at": _now_str(),
                "connections": [asdict(self._decrypt_profile(c)) for c in self._connections] if include_connections else [],
                "snippets": [asdict(s) for s in self._snippets] if include_snippets else [],
                "highlight_rules": [asdict(r) for r in self._highlight_rules] if include_highlights else [],
            }
        salt = os.urandom(16)
        fernet = self._derive_bundle_fernet(pwd, salt)
        raw_bytes = json.dumps(plain_payload, ensure_ascii=False).encode("utf-8")
        token = fernet.encrypt(raw_bytes).decode("ascii")
        return {
            "format": "nshell-encrypted-backup",
            "version": 1,
            "salt": base64.b64encode(salt).decode("ascii"),
            "payload": token,
        }

    def import_encrypted_bundle(self, bundle: dict, passphrase: str) -> Tuple[int, int, int]:
        """解密并合并导入 NShell 加密备份包，返回 (导入主机数, 导入指令数, 导入高亮规则数)。"""
        if not isinstance(bundle, dict) or bundle.get("format") != "nshell-encrypted-backup":
            raise ValueError("文件格式无效，请选择由 NShell 导出的加密备份文件")
        pwd = (passphrase or "").strip()
        if not pwd:
            raise ValueError("请输入备份文件的解密口令")
        try:
            salt = base64.b64decode(str(bundle.get("salt", "")))
            token = str(bundle.get("payload", "")).encode("ascii")
            fernet = self._derive_bundle_fernet(pwd, salt)
            plain_bytes = fernet.decrypt(token)
            data = json.loads(plain_bytes.decode("utf-8"))
        except InvalidToken as exc:
            raise ValueError("解密口令错误或备份文件已损坏") from exc
        except Exception as exc:
            raise ValueError("解析加密备份文件失败，请确认文件完整") from exc

        added_hosts = 0
        added_snippets = 0
        added_rules = 0

        with self._lock:
            # 1. 合并主机（按 名称+地址+端口+用户名 去重，并自动维护跳板机 ID 映射）
            existing_keys = {(c.name, c.host, c.port, c.username): c.id for c in self._connections}
            id_map: Dict[str, str] = {}
            newly_added: List[ConnectionProfile] = []
            now = _now_str()

            for item in data.get("connections", []):
                valid = {k: v for k, v in item.items() if k in ConnectionProfile.__dataclass_fields__}
                prof = ConnectionProfile(**valid)
                if not prof.host.strip() or not prof.username.strip():
                    continue
                old_id = prof.id
                dedup_key = (prof.name.strip() or prof.host.strip(), prof.host.strip(), int(prof.port or 22), prof.username.strip())
                if dedup_key in existing_keys:
                    if old_id:
                        id_map[old_id] = existing_keys[dedup_key]
                    continue
                new_id = str(uuid.uuid4())
                if old_id:
                    id_map[old_id] = new_id
                stored = ConnectionProfile(
                    id=new_id,
                    name=dedup_key[0],
                    group=(prof.group or "导入主机").strip(),
                    host=dedup_key[1],
                    port=dedup_key[2],
                    username=dedup_key[3],
                    auth_type="private_key" if prof.auth_type == "private_key" else "password",
                    password=self._encrypt(prof.password),
                    private_key=self._encrypt(prof.private_key),
                    private_key_path=(prof.private_key_path or "").strip(),
                    passphrase=self._encrypt(prof.passphrase),
                    default_dir=(prof.default_dir or "").strip(),
                    terminal_theme=(prof.terminal_theme or "").strip(),
                    jump_host_id=(prof.jump_host_id or "").strip(),
                    timeout_seconds=max(3, min(120, int(prof.timeout_seconds or 15))),
                    keepalive_seconds=max(5, min(600, int(prof.keepalive_seconds or 30))),
                    pinned=bool(prof.pinned),
                    remark=(prof.remark or "").strip(),
                    created_at=now,
                    updated_at=now,
                )
                self._connections.append(stored)
                newly_added.append(stored)
                existing_keys[dedup_key] = new_id
                added_hosts += 1

            # 重映射跳板机引用 ID
            valid_ids = {c.id for c in self._connections}
            for c in newly_added:
                if c.jump_host_id:
                    mapped = id_map.get(c.jump_host_id, c.jump_host_id)
                    c.jump_host_id = mapped if (mapped in valid_ids and mapped != c.id) else ""

            # 2. 合并常用指令（按 名称+命令 去重）
            existing_snips = {(s.name, s.command) for s in self._snippets}
            for item in data.get("snippets", []):
                valid = {k: v for k, v in item.items() if k in CommandSnippet.__dataclass_fields__}
                snip = CommandSnippet(**valid)
                if not snip.name.strip() or not snip.command.strip():
                    continue
                if (snip.name.strip(), snip.command.strip()) in existing_snips:
                    continue
                snip.id = str(uuid.uuid4())
                snip.created_at = now
                snip.updated_at = now
                self._snippets.append(snip)
                existing_snips.add((snip.name.strip(), snip.command.strip()))
                added_snippets += 1

            # 3. 合并自定义高亮规则（按 pattern 去重）
            existing_pats = {r.pattern for r in self._highlight_rules}
            for item in data.get("highlight_rules", []):
                valid = {k: v for k, v in item.items() if k in HighlightRule.__dataclass_fields__}
                rule = HighlightRule(**valid)
                if not rule.pattern.strip() or rule.pattern.strip() in existing_pats:
                    continue
                rule.id = str(uuid.uuid4())
                self._highlight_rules.append(rule)
                existing_pats.add(rule.pattern.strip())
                added_rules += 1

            self._save_locked()
        return added_hosts, added_snippets, added_rules

    def import_ssh_config_file(self, config_path: Path) -> Tuple[int, int]:
        """解析标准 OpenSSH ~/.ssh/config 并一键导入主机（自动识别私钥与 ProxyJump 跳板机）。"""
        path = Path(config_path)
        if not path.exists():
            raise ValueError("未找到指定的 SSH 配置文件")
        text = path.read_text(encoding="utf-8", errors="replace")

        entries: List[Dict[str, str]] = []
        current_aliases: List[str] = []
        current_opts: Dict[str, str] = {}

        def _flush() -> None:
            for alias in current_aliases:
                if not alias or any(ch in alias for ch in ("*", "?", "!")):
                    continue
                item = dict(current_opts)
                item["_alias"] = alias
                entries.append(item)

        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            # 支持 "Key Value" 与 "Key=Value" 两种写法
            if "=" in line and (line.find("=") < line.find(" ") or " " not in line):
                key, val = line.split("=", 1)
                key, val = key.strip().lower(), val.strip().strip('"')
            else:
                try:
                    parts = shlex.split(line)
                except ValueError:
                    parts = line.split()
                if len(parts) < 2:
                    continue
                key = parts[0].lower()
                val = " ".join(parts[1:])

            if key == "host":
                _flush()
                current_aliases = [a for a in val.split() if a]
                current_opts = {}
            elif current_aliases:
                if key not in current_opts:
                    current_opts[key] = val
        _flush()

        imported = 0
        skipped = 0
        alias_to_id: Dict[str, str] = {}
        pending_jumps: List[Tuple[ConnectionProfile, str]] = []
        now = _now_str()

        with self._lock:
            existing_by_name = {c.name: c.id for c in self._connections}
            existing_keys = {(c.host, c.port, c.username) for c in self._connections}

            for ent in entries:
                alias = ent["_alias"]
                host = ent.get("hostname", alias).strip()
                user = ent.get("user", "root").strip() or "root"
                try:
                    port = int(ent.get("port", "22"))
                    if not (1 <= port <= 65535):
                        port = 22
                except ValueError:
                    port = 22

                if (host, port, user) in existing_keys:
                    if alias in existing_by_name:
                        alias_to_id[alias] = existing_by_name[alias]
                    skipped += 1
                    continue

                id_file = ent.get("identityfile", "").strip()
                if id_file:
                    id_file = str(Path(os.path.expanduser(id_file)))
                auth_type = "private_key" if id_file else "password"

                prof = ConnectionProfile(
                    id=str(uuid.uuid4()),
                    name=alias,
                    group="SSH导入",
                    host=host,
                    port=port,
                    username=user,
                    auth_type=auth_type,
                    private_key_path=id_file,
                    remark="从 SSH Config 自动导入",
                    created_at=now,
                    updated_at=now,
                )
                self._connections.append(prof)
                alias_to_id[alias] = prof.id
                existing_by_name[alias] = prof.id
                existing_keys.add((host, port, user))
                imported += 1

                pj = ent.get("proxyjump", "").strip()
                if pj and pj.lower() != "none":
                    # 取最后一个跳板机别名（多跳逗号分隔时优先连最近一跳）
                    jump_alias = pj.split(",")[-1].strip()
                    if "@" in jump_alias:
                        jump_alias = jump_alias.split("@", 1)[1]
                    if ":" in jump_alias:
                        jump_alias = jump_alias.split(":", 1)[0]
                    pending_jumps.append((prof, jump_alias))

            for prof, jump_alias in pending_jumps:
                jid = alias_to_id.get(jump_alias) or existing_by_name.get(jump_alias)
                if jid and jid != prof.id:
                    prof.jump_host_id = jid

            if imported > 0:
                self._save_locked()

        return imported, skipped
