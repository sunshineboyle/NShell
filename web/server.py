"""NShell 纯离线 Web 端后端服务（FastAPI + WebSocket，完整复用 app/core 引擎）。"""

from __future__ import annotations

import asyncio
import codecs
import hashlib
import hmac
import io
import json
import os
import posixpath
import secrets
import socket
import stat
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.core.i18n_utils import format_size_cn, translate_error
from app.core.session_logger import SessionArchiveLogger
from app.core.smart_features import (
    collect_server_health,
    detect_dangerous_command,
    run_single_command,
)
from app.core.ssh_engine import RemoteSession, normalize_remote_path, test_connection
from app.core.store import (
    AppSettings,
    CommandSnippet,
    ConfigStore,
    ConnectionProfile,
    HighlightRule,
    TunnelRule,
    get_default_data_dir,
)
from app.core.tunnel import TunnelManager
from app.core.updater import check_for_updates
from app.core.version import APP_VERSION, get_effective_github_repo
from web.themes_data import TERMINAL_THEMES, UI_THEMES

WEB_DIR = Path(__file__).resolve().parent
if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    STATIC_DIR = Path(sys._MEIPASS) / "web" / "static"
else:
    STATIC_DIR = WEB_DIR / "static"
PROJECT_ROOT = WEB_DIR.parent


def resolve_web_data_dir() -> Path:
    """优先使用环境变量；打包为独立程序时直接使用程序同级 配置数据 目录，源码运行时自动复用桌面版配置数据。"""
    env_dir = os.environ.get("REMOTE_CLIENT_DATA_DIR", "").strip()
    if env_dir:
        p = Path(env_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p
    if getattr(sys, "frozen", False):
        p = Path(sys.executable).resolve().parent / "配置数据"
        p.mkdir(parents=True, exist_ok=True)
        return p
    desktop_data = PROJECT_ROOT / "发布程序" / "配置数据"
    if (desktop_data / "config.json").exists():
        return desktop_data
    return get_default_data_dir()


# ---------- Pydantic 请求模型 ----------


class ConnectionPayload(BaseModel):
    id: str = ""
    name: str = ""
    group: str = "默认分组"
    host: str
    port: int = 22
    username: str
    auth_type: str = "password"
    password: str = ""
    private_key: str = ""
    private_key_path: str = ""
    passphrase: str = ""
    default_dir: str = ""
    terminal_theme: str = ""
    jump_host_id: str = ""
    timeout_seconds: int = 15
    keepalive_seconds: int = 30
    pinned: bool = False
    remark: str = ""
    keep_existing_secret: bool = False


class SnippetPayload(BaseModel):
    id: str = ""
    name: str
    group: str = "常用指令"
    command: str
    auto_run: bool = True
    remark: str = ""


class OpenSessionPayload(BaseModel):
    profile_id: str = ""
    quick: Optional[ConnectionPayload] = None
    save_quick: bool = False


class PathPayload(BaseModel):
    path: str


class RenamePayload(BaseModel):
    old_path: str
    new_path: str


class ChmodPayload(BaseModel):
    path: str
    mode: int


class TextSavePayload(BaseModel):
    path: str
    content: str
    encoding: str = "utf-8"


class BatchExecPayload(BaseModel):
    session_ids: List[str]
    command: str


class SafetyCheckPayload(BaseModel):
    command: str


class PassphrasePayload(BaseModel):
    passphrase: str


class BackupImportPayload(BaseModel):
    passphrase: str
    bundle: Dict[str, Any]


class SSHConfigImportPayload(BaseModel):
    use_local: bool = True
    content: str = ""


class HighlightRulePayload(BaseModel):
    id: str = ""
    pattern: str
    color: str = "#F43F5E"
    is_regex: bool = False
    case_sensitive: bool = False
    enabled: bool = True


class TunnelPayload(BaseModel):
    id: str = ""
    profile_id: str
    name: str = ""
    local_host: str = "127.0.0.1"
    local_port: int
    remote_host: str = "127.0.0.1"
    remote_port: int


class LoginPayload(BaseModel):
    password: str


# ---------- 活跃会话池 ----------


class ActiveSessionRecord:
    def __init__(self, session_id: str, profile: ConnectionProfile, session: RemoteSession) -> None:
        self.id = session_id
        self.profile = profile
        self.session = session
        self.prev_cpu: Optional[Tuple[int, int]] = None
        self.archive_logger: Optional[SessionArchiveLogger] = None
        self.tunnel_mgr = TunnelManager()
        self.channels: Dict[str, Any] = {}
        self.lock = threading.RLock()

    def close(self) -> None:
        with self.lock:
            self.tunnel_mgr.stop_all()
            for ch in list(self.channels.values()):
                try:
                    ch.close()
                except Exception:
                    pass
            self.channels.clear()
            if self.archive_logger is not None:
                self.archive_logger.close()
                self.archive_logger = None
            try:
                self.session.close()
            except Exception:
                pass


def _sanitize_profile(p: ConnectionProfile) -> dict:
    """返回前端展示用的安全主机字典（不直接明文下发密码与私钥内容）。"""
    d = asdict(p)
    d["has_password"] = bool(p.password)
    d["has_private_key"] = bool(p.private_key)
    d["has_passphrase"] = bool(p.passphrase)
    d["password"] = ""
    d["private_key"] = ""
    d["passphrase"] = ""
    return d


def create_app(data_dir: Optional[Path] = None, access_password: Optional[str] = None) -> FastAPI:
    store = ConfigStore(data_dir or resolve_web_data_dir())
    web_password = (access_password if access_password is not None else os.environ.get("NSHELL_WEB_PASSWORD", "")).strip()
    cookie_secret = secrets.token_hex(32)
    sessions: Dict[str, ActiveSessionRecord] = {}
    sessions_lock = threading.RLock()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            with sessions_lock:
                for rec in list(sessions.values()):
                    rec.close()
                sessions.clear()

    app = FastAPI(title="NShell Web", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.store = store
    app.state.sessions = sessions

    def _make_auth_token() -> str:
        return hmac.new(cookie_secret.encode("ascii"), web_password.encode("utf-8"), hashlib.sha256).hexdigest()

    def _is_authed_cookie(cookie_val: Optional[str]) -> bool:
        if not web_password:
            return True
        if not cookie_val:
            return False
        return hmac.compare_digest(cookie_val, _make_auth_token())

    @app.middleware("http")
    async def auth_middleware(request: Request, call_next):
        path = request.url.path
        if web_password and path.startswith("/api/") and path not in ("/api/auth/status", "/api/auth/login"):
            if not _is_authed_cookie(request.cookies.get("nshell_auth")):
                return JSONResponse({"detail": "请先输入访问口令登录 NShell 网页版"}, status_code=401)
        return await call_next(request)

    def _get_rec(sid: str) -> ActiveSessionRecord:
        with sessions_lock:
            rec = sessions.get(sid)
        if rec is None:
            raise HTTPException(status_code=404, detail="会话不存在或已关闭")
        return rec

    def _start_archive_if_enabled(rec: ActiveSessionRecord) -> None:
        st = store.get_settings()
        if st.auto_archive_logs and rec.archive_logger is None:
            try:
                log_dir = store.get_effective_log_dir()
                addr = f"{rec.profile.username}@{rec.profile.host}:{rec.profile.port}"
                rec.archive_logger = SessionArchiveLogger(log_dir, rec.profile.name or rec.profile.host, addr)
            except Exception:
                rec.archive_logger = None

    def _build_profile_from_payload(payload: ConnectionPayload, existing_id: str = "") -> ConnectionProfile:
        existing = store.get_connection(existing_id or payload.id) if (existing_id or payload.id) else None
        pwd = payload.password
        pkey = payload.private_key
        pp = payload.passphrase
        if existing is not None and payload.keep_existing_secret:
            if not pwd:
                pwd = existing.password
            if not pkey:
                pkey = existing.private_key
            if not pp:
                pp = existing.passphrase
        name = payload.name.strip() or payload.host.strip()
        return ConnectionProfile(
            id=existing_id or payload.id,
            name=name,
            group=payload.group.strip() or "默认分组",
            host=payload.host.strip(),
            port=payload.port,
            username=payload.username.strip(),
            auth_type=payload.auth_type,
            password=pwd,
            private_key=pkey,
            private_key_path=payload.private_key_path.strip(),
            passphrase=pp,
            default_dir=payload.default_dir.strip(),
            terminal_theme=payload.terminal_theme.strip(),
            jump_host_id=payload.jump_host_id.strip(),
            timeout_seconds=payload.timeout_seconds,
            keepalive_seconds=payload.keepalive_seconds,
            pinned=payload.pinned,
            remark=payload.remark.strip(),
        )

    # ---------- 认证接口 ----------

    @app.get("/api/auth/status")
    def auth_status(request: Request):
        return {
            "auth_required": bool(web_password),
            "authenticated": _is_authed_cookie(request.cookies.get("nshell_auth")),
        }

    @app.post("/api/auth/login")
    def auth_login(payload: LoginPayload):
        if not web_password:
            return {"ok": True}
        if not hmac.compare_digest(payload.password.strip(), web_password):
            raise HTTPException(status_code=403, detail="访问口令错误，请重试")
        resp = JSONResponse({"ok": True})
        resp.set_cookie("nshell_auth", _make_auth_token(), httponly=True, samesite="lax")
        return resp

    # ---------- 引导初始化数据 ----------

    @app.get("/api/bootstrap")
    def api_bootstrap():
        with sessions_lock:
            active_list = [
                {
                    "session_id": rec.id,
                    "profile_id": rec.profile.id,
                    "name": rec.profile.name or rec.profile.host,
                    "host": rec.profile.host,
                    "port": rec.profile.port,
                    "username": rec.profile.username,
                    "terminal_theme": rec.profile.terminal_theme,
                    "connected": rec.session.is_connected,
                    "sftp_enabled": rec.session.sftp_enabled,
                    "initial_dir": rec.session.initial_dir,
                    "home_dir": rec.session.home_dir,
                    "connected_at": rec.session.connected_at,
                }
                for rec in sessions.values()
            ]
        return {
            "app_version": APP_VERSION,
            "default_update_repo": get_effective_github_repo(store.get_settings().update_repo),
            "settings": asdict(store.get_settings()),
            "connections": [_sanitize_profile(c) for c in store.list_connections()],
            "snippets": [asdict(s) for s in store.list_snippets()],
            "highlight_rules": [asdict(r) for r in store.list_highlight_rules()],
            "trusted_hosts": [asdict(h) for h in store.list_trusted_hosts()],
            "active_sessions": active_list,
            "ui_themes": UI_THEMES,
            "terminal_themes": TERMINAL_THEMES,
            "log_dir": str(store.get_effective_log_dir()),
        }

    @app.get("/api/updates/check")
    def api_check_updates(repo: str = ""):
        eff_repo = get_effective_github_repo(repo or store.get_settings().update_repo)
        if not eff_repo:
            return {"configured": False, "has_update": False, "current_version": APP_VERSION, "message": "尚未配置 GitHub 更新仓库"}
        try:
            info = check_for_updates(eff_repo, current_version=APP_VERSION, prefer_msi=False)
            if info is None:
                return {"configured": True, "has_update": False, "current_version": APP_VERSION, "repo": eff_repo}
            return {"configured": True, "has_update": True, "current_version": APP_VERSION, "repo": eff_repo, "release": asdict(info)}
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc))

    # ---------- 主机管理 ----------

    @app.post("/api/connections")
    def api_create_connection(payload: ConnectionPayload):
        try:
            prof = _build_profile_from_payload(payload)
            saved = store.save_connection(prof)
            return _sanitize_profile(saved)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.put("/api/connections/{profile_id}")
    def api_update_connection(profile_id: str, payload: ConnectionPayload):
        try:
            payload.keep_existing_secret = True
            prof = _build_profile_from_payload(payload, existing_id=profile_id)
            saved = store.save_connection(prof)
            return _sanitize_profile(saved)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.delete("/api/connections/{profile_id}")
    def api_delete_connection(profile_id: str):
        store.delete_connection(profile_id)
        return {"ok": True}

    @app.post("/api/connections/{profile_id}/pin")
    def api_pin_connection(profile_id: str):
        prof = store.get_connection(profile_id)
        if prof is None:
            raise HTTPException(status_code=404, detail="找不到该主机")
        prof.pinned = not prof.pinned
        saved = store.save_connection(prof)
        return _sanitize_profile(saved)

    @app.post("/api/connections/{profile_id}/duplicate")
    def api_duplicate_connection(profile_id: str):
        prof = store.get_connection(profile_id)
        if prof is None:
            raise HTTPException(status_code=404, detail="找不到该主机")
        prof.id = ""
        prof.name = f"{prof.name}（副本）"
        prof.last_connected_at = ""
        prof.created_at = ""
        prof.updated_at = ""
        saved = store.save_connection(prof)
        return _sanitize_profile(saved)

    @app.post("/api/connections/test")
    def api_test_connection(payload: ConnectionPayload):
        try:
            payload.keep_existing_secret = bool(payload.id)
            prof = _build_profile_from_payload(payload, existing_id=payload.id)
            elapsed = test_connection(prof, store)
            return {"ok": True, "elapsed_ms": int(elapsed * 1000), "message": f"连接测试成功（耗时 {int(elapsed * 1000)} ms）"}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=translate_error(exc))

    # ---------- 导入 / 导出 ----------

    @app.post("/api/import/ssh-config")
    def api_import_ssh_config(payload: SSHConfigImportPayload):
        try:
            if payload.use_local:
                cfg_path = Path.home() / ".ssh" / "config"
                if not cfg_path.exists():
                    raise ValueError(f"本机未找到 {cfg_path} 文件，您可以改为上传或粘贴配置文件内容")
                imported, skipped = store.import_ssh_config_file(cfg_path)
            else:
                if not payload.content.strip():
                    raise ValueError("请提供 SSH Config 文件内容")
                with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as tf:
                    tf.write(payload.content)
                    tmp_path = Path(tf.name)
                try:
                    imported, skipped = store.import_ssh_config_file(tmp_path)
                finally:
                    tmp_path.unlink(missing_ok=True)
            return {"imported": imported, "skipped": skipped}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/backup/export")
    def api_export_backup(payload: PassphrasePayload):
        try:
            bundle = store.export_encrypted_bundle(payload.passphrase)
            return bundle
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/backup/import")
    def api_import_backup(payload: BackupImportPayload):
        try:
            h_cnt, s_cnt, r_cnt = store.import_encrypted_bundle(payload.bundle, payload.passphrase)
            return {"hosts": h_cnt, "snippets": s_cnt, "rules": r_cnt}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    # ---------- 常用指令 ----------

    @app.post("/api/snippets")
    def api_create_snippet(payload: SnippetPayload):
        try:
            saved = store.save_snippet(CommandSnippet(**payload.model_dump()))
            return asdict(saved)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.put("/api/snippets/{snippet_id}")
    def api_update_snippet(snippet_id: str, payload: SnippetPayload):
        try:
            data = payload.model_dump()
            data["id"] = snippet_id
            saved = store.save_snippet(CommandSnippet(**data))
            return asdict(saved)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.delete("/api/snippets/{snippet_id}")
    def api_delete_snippet(snippet_id: str):
        store.delete_snippet(snippet_id)
        return {"ok": True}

    # ---------- 系统设置 / 自定义高亮 / 主机指纹 ----------

    @app.put("/api/settings")
    def api_save_settings(payload: Dict[str, Any]):
        cur = asdict(store.get_settings())
        for k in cur:
            if k in payload:
                cur[k] = payload[k]
        saved = store.save_settings(AppSettings(**cur))
        # 动态同步各活跃会话的自动归档开关
        with sessions_lock:
            for rec in sessions.values():
                if saved.auto_archive_logs:
                    _start_archive_if_enabled(rec)
                elif rec.archive_logger is not None:
                    rec.archive_logger.close()
                    rec.archive_logger = None
        return asdict(saved)

    @app.put("/api/highlight-rules")
    def api_save_highlight_rules(rules: List[HighlightRulePayload]):
        saved = store.save_highlight_rules([HighlightRule(**r.model_dump()) for r in rules])
        return [asdict(r) for r in saved]

    @app.delete("/api/trusted-hosts/{address:path}")
    def api_delete_trusted_host(address: str):
        store.delete_trusted_host(address)
        return {"ok": True}

    # ---------- 会话连接 / 重连 / 体检 / 安全护盾 / 多机巡检 ----------

    @app.post("/api/sessions/open")
    def api_open_session(payload: OpenSessionPayload):
        if payload.profile_id:
            prof = store.get_connection(payload.profile_id)
            if prof is None:
                raise HTTPException(status_code=404, detail="找不到指定主机配置")
        elif payload.quick is not None:
            prof = _build_profile_from_payload(payload.quick)
            if payload.save_quick:
                prof = store.save_connection(prof)
        else:
            raise HTTPException(status_code=400, detail="请指定要连接的主机")

        session = RemoteSession(prof, store)
        try:
            session.connect(init_sftp=True)
        except Exception as exc:
            session.close()
            raise HTTPException(status_code=400, detail=translate_error(exc))

        sid = str(uuid.uuid4())
        rec = ActiveSessionRecord(sid, prof, session)
        _start_archive_if_enabled(rec)
        with sessions_lock:
            sessions[sid] = rec

        return {
            "session_id": sid,
            "profile_id": prof.id,
            "name": prof.name or prof.host,
            "host": prof.host,
            "port": prof.port,
            "username": prof.username,
            "terminal_theme": prof.terminal_theme,
            "connected": True,
            "sftp_enabled": session.sftp_enabled,
            "initial_dir": session.initial_dir,
            "home_dir": session.home_dir,
            "connected_at": session.connected_at,
        }

    @app.post("/api/sessions/{sid}/reconnect")
    def api_reconnect_session(sid: str):
        rec = _get_rec(sid)
        fresh = store.get_connection(rec.profile.id) if rec.profile.id else rec.profile
        prof = fresh or rec.profile
        new_session = RemoteSession(prof, store)
        try:
            new_session.connect(init_sftp=True)
        except Exception as exc:
            new_session.close()
            raise HTTPException(status_code=400, detail=translate_error(exc))

        with rec.lock:
            old = rec.session
            for ch in list(rec.channels.values()):
                try:
                    ch.close()
                except Exception:
                    pass
            rec.channels.clear()
            rec.profile = prof
            rec.session = new_session
            rec.prev_cpu = None
            _start_archive_if_enabled(rec)
            try:
                old.close()
            except Exception:
                pass
        return {
            "ok": True,
            "connected": True,
            "sftp_enabled": new_session.sftp_enabled,
            "initial_dir": new_session.initial_dir,
            "home_dir": new_session.home_dir,
            "connected_at": new_session.connected_at,
        }

    @app.delete("/api/sessions/{sid}")
    def api_close_session(sid: str):
        with sessions_lock:
            rec = sessions.pop(sid, None)
        if rec is not None:
            rec.close()
        return {"ok": True}

    @app.get("/api/sessions/{sid}/health")
    def api_session_health(sid: str):
        rec = _get_rec(sid)
        if not rec.session.is_connected:
            return {"available": False, "connected": False}
        snap, next_cpu = collect_server_health(rec.session, rec.prev_cpu)
        rec.prev_cpu = next_cpu
        return {
            "connected": True,
            "available": snap.available,
            "cpu_percent": round(snap.cpu_percent, 1),
            "mem_percent": round(snap.mem_percent, 1),
            "mem_used_text": format_size_cn(snap.mem_used_bytes) if snap.mem_total_bytes else "--",
            "mem_total_text": format_size_cn(snap.mem_total_bytes) if snap.mem_total_bytes else "--",
            "disk_percent": round(snap.disk_percent, 1),
            "disk_used_text": snap.disk_used_text,
            "disk_total_text": snap.disk_total_text,
            "load_avg": snap.load_avg,
            "uptime_text": snap.uptime_text,
        }

    @app.post("/api/safety/check")
    def api_safety_check(payload: SafetyCheckPayload):
        m = detect_dangerous_command(payload.command)
        if m is None:
            return {"dangerous": False}
        return {
            "dangerous": True,
            "level": m.level,
            "title": m.title,
            "reason": m.reason,
            "command": m.command,
        }

    @app.post("/api/sessions/batch-exec")
    def api_batch_exec(payload: BatchExecPayload):
        cmd = payload.command.strip()
        if not cmd:
            raise HTTPException(status_code=400, detail="请填写要巡检的命令")
        targets: List[ActiveSessionRecord] = []
        with sessions_lock:
            for sid in payload.session_ids:
                r = sessions.get(sid)
                if r is not None and r.session.is_connected:
                    targets.append(r)
        if not targets:
            raise HTTPException(status_code=400, detail="没有可用的在线主机")

        results = []
        with ThreadPoolExecutor(max_workers=min(8, len(targets))) as pool:
            futs = {pool.submit(run_single_command, r.session, cmd): r for r in targets}
            for fut in as_completed(futs):
                rec = futs[fut]
                ok, out, ms = fut.result()
                results.append(
                    {
                        "session_id": rec.id,
                        "label": f"{rec.profile.name or rec.profile.host} ({rec.profile.host})",
                        "ok": ok,
                        "output": out,
                        "elapsed_ms": ms,
                    }
                )
        results.sort(key=lambda x: x["label"])
        return {"results": results}

    # ---------- SFTP 文件管理（浏览 / 拖拽上传 / 单文件及目录打包下载 / 在线编辑 / 权限 / 书签） ----------

    @app.get("/api/sessions/{sid}/files")
    def api_list_files(sid: str, path: str = "", show_hidden: bool = False):
        rec = _get_rec(sid)
        try:
            target = path.strip() or rec.session.initial_dir or "/"
            resolved, entries = rec.session.list_dir(target, show_hidden=show_hidden)
            return {
                "path": resolved,
                "home_dir": rec.session.home_dir,
                "entries": [asdict(e) for e in entries],
            }
        except Exception as exc:
            raise HTTPException(status_code=400, detail=translate_error(exc))

    @app.post("/api/sessions/{sid}/files/upload")
    async def api_upload_files(
        sid: str,
        remote_dir: str = Form("/"),
        conflict_mode: str = Form("overwrite"),
        files: List[UploadFile] = File(...),
        relative_paths: List[str] = Form(default=[]),
    ):
        rec = _get_rec(sid)
        base_dir = normalize_remote_path(remote_dir)
        sftp = rec.session.open_dedicated_sftp()
        uploaded = []
        try:
            for idx, uf in enumerate(files):
                rel = (relative_paths[idx] if idx < len(relative_paths) else "") or uf.filename or f"file_{idx}"
                rel_clean = rel.replace("\\", "/").lstrip("/")
                parts = [p for p in rel_clean.split("/") if p and p not in (".", "..")]
                if not parts:
                    continue
                remote_target = posixpath.join(base_dir, *parts)
                parent_dir = posixpath.dirname(remote_target)
                RemoteSession._mkdir_p(sftp, parent_dir)

                # 处理重名跳过
                if conflict_mode == "skip":
                    try:
                        sftp.stat(remote_target)
                        uploaded.append({"name": rel_clean, "status": "已跳过（同名存在）"})
                        continue
                    except OSError:
                        pass

                with sftp.open(remote_target, "wb") as rf:
                    total_written = 0
                    while True:
                        chunk = await uf.read(64 * 1024)
                        if not chunk:
                            break
                        rf.write(chunk)
                        total_written += len(chunk)
                uploaded.append({"name": rel_clean, "size": total_written, "status": "上传完成"})
        except Exception as exc:
            raise HTTPException(status_code=400, detail=translate_error(exc))
        finally:
            try:
                sftp.close()
            except Exception:
                pass
        return {"ok": True, "files": uploaded}

    @app.get("/api/sessions/{sid}/files/download")
    def api_download_file(sid: str, path: str):
        rec = _get_rec(sid)
        norm = normalize_remote_path(path)
        sftp = rec.session.open_dedicated_sftp()
        try:
            st = sftp.stat(norm)
            base_name = posixpath.basename(norm.rstrip("/")) or "download"
            if stat.S_ISDIR(st.st_mode):
                # 远程文件夹自动流式打包为 ZIP 下载
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    def _walk(rdir: str, rel_prefix: str) -> None:
                        for item in sftp.listdir_attr(rdir):
                            child = posixpath.join(rdir, item.filename)
                            arc = f"{rel_prefix}/{item.filename}" if rel_prefix else item.filename
                            if stat.S_ISDIR(item.st_mode):
                                _walk(child, arc)
                            else:
                                with sftp.open(child, "rb") as rf:
                                    zf.writestr(arc, rf.read())
                    _walk(norm, base_name)
                sftp.close()
                buf.seek(0)
                encoded = urllib.parse.quote(f"{base_name}.zip")
                return StreamingResponse(
                    buf,
                    media_type="application/zip",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
                )
            else:
                def _iter_file():
                    try:
                        with sftp.open(norm, "rb") as rf:
                            while True:
                                chunk = rf.read(64 * 1024)
                                if not chunk:
                                    break
                                yield chunk
                    finally:
                        try:
                            sftp.close()
                        except Exception:
                            pass

                encoded = urllib.parse.quote(base_name)
                return StreamingResponse(
                    _iter_file(),
                    media_type="application/octet-stream",
                    headers={
                        "Content-Disposition": f"attachment; filename*=UTF-8''{encoded}",
                        "Content-Length": str(int(st.st_size or 0)),
                    },
                )
        except Exception as exc:
            try:
                sftp.close()
            except Exception:
                pass
            raise HTTPException(status_code=400, detail=translate_error(exc))

    @app.get("/api/sessions/{sid}/files/text")
    def api_read_text(sid: str, path: str):
        rec = _get_rec(sid)
        try:
            content, enc = rec.session.read_text_file(path)
            return {"path": normalize_remote_path(path), "content": content, "encoding": enc}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=translate_error(exc))

    @app.put("/api/sessions/{sid}/files/text")
    def api_write_text(sid: str, payload: TextSavePayload):
        rec = _get_rec(sid)
        try:
            rec.session.write_text_file(payload.path, payload.content, payload.encoding)
            return {"ok": True}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=translate_error(exc))

    @app.post("/api/sessions/{sid}/files/mkdir")
    def api_mkdir(sid: str, payload: PathPayload):
        rec = _get_rec(sid)
        try:
            rec.session.make_dir(payload.path)
            return {"ok": True}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=translate_error(exc))

    @app.post("/api/sessions/{sid}/files/mkfile")
    def api_mkfile(sid: str, payload: PathPayload):
        rec = _get_rec(sid)
        try:
            rec.session.create_empty_file(payload.path)
            return {"ok": True}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=translate_error(exc))

    @app.post("/api/sessions/{sid}/files/rename")
    def api_rename(sid: str, payload: RenamePayload):
        rec = _get_rec(sid)
        try:
            rec.session.rename_path(payload.old_path, payload.new_path)
            return {"ok": True}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=translate_error(exc))

    @app.post("/api/sessions/{sid}/files/chmod")
    def api_chmod(sid: str, payload: ChmodPayload):
        rec = _get_rec(sid)
        try:
            rec.session.chmod_path(payload.path, payload.mode)
            return {"ok": True}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=translate_error(exc))

    @app.post("/api/sessions/{sid}/files/delete")
    def api_delete_file(sid: str, payload: PathPayload):
        rec = _get_rec(sid)
        try:
            rec.session.delete_path(payload.path)
            return {"ok": True}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=translate_error(exc))

    # ---------- 目录书签 ----------

    @app.get("/api/bookmarks/{scope}")
    def api_list_bookmarks(scope: str):
        return {"bookmarks": store.list_bookmarks(scope)}

    @app.post("/api/bookmarks/{scope}")
    def api_add_bookmark(scope: str, payload: PathPayload):
        return {"bookmarks": store.add_bookmark(scope, normalize_remote_path(payload.path))}

    @app.delete("/api/bookmarks/{scope}")
    def api_remove_bookmark(scope: str, path: str):
        return {"bookmarks": store.remove_bookmark(scope, normalize_remote_path(path))}

    # ---------- SSH 本地端口转发隧道 ----------

    @app.get("/api/sessions/{sid}/tunnels")
    def api_list_session_tunnels(sid: str):
        rec = _get_rec(sid)
        scope = rec.profile.id or f"{rec.profile.username}@{rec.profile.host}:{rec.profile.port}"
        rules = store.list_tunnels(scope)
        return {
            "scope": scope,
            "tunnels": [
                {**asdict(r), "running": rec.tunnel_mgr.is_running(r.id)}
                for r in rules
            ],
        }

    @app.post("/api/tunnels")
    def api_save_tunnel(payload: TunnelPayload):
        try:
            saved = store.save_tunnel(TunnelRule(**payload.model_dump()))
            return asdict(saved)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.delete("/api/tunnels/{rule_id}")
    def api_delete_tunnel(rule_id: str):
        with sessions_lock:
            for rec in sessions.values():
                rec.tunnel_mgr.stop_tunnel(rule_id)
        store.delete_tunnel(rule_id)
        return {"ok": True}

    @app.post("/api/sessions/{sid}/tunnels/{rule_id}/toggle")
    def api_toggle_tunnel(sid: str, rule_id: str):
        rec = _get_rec(sid)
        if rec.tunnel_mgr.is_running(rule_id):
            rec.tunnel_mgr.stop_tunnel(rule_id)
            return {"running": False}
        scope = rec.profile.id or f"{rec.profile.username}@{rec.profile.host}:{rec.profile.port}"
        rule = next((r for r in store.list_tunnels(scope) if r.id == rule_id), None)
        if rule is None:
            raise HTTPException(status_code=404, detail="找不到隧道规则")
        try:
            rec.tunnel_mgr.start_tunnel(rec.session, rule)
            return {"running": True}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    # ---------- WebSocket 实时终端 PTY 通道 ----------

    @app.websocket("/ws/terminal/{sid}/{pane_id}")
    async def ws_terminal(websocket: WebSocket, sid: str, pane_id: str):
        if web_password and not _is_authed_cookie(websocket.cookies.get("nshell_auth")):
            await websocket.close(code=4401)
            return
        await websocket.accept()
        try:
            rec = _get_rec(sid)
        except HTTPException:
            await websocket.send_json({"type": "closed", "reason": "会话已不存在"})
            await websocket.close()
            return

        if not rec.session.is_connected:
            await websocket.send_json({"type": "closed", "reason": "服务器连接已断开"})
            await websocket.close()
            return

        try:
            chan = rec.session.open_shell(cols=110, rows=30)
        except Exception as exc:
            await websocket.send_json({"type": "closed", "reason": translate_error(exc)})
            await websocket.close()
            return

        with rec.lock:
            old_ch = rec.channels.get(pane_id)
            if old_ch is not None:
                try:
                    old_ch.close()
                except Exception:
                    pass
            rec.channels[pane_id] = chan

        loop = asyncio.get_running_loop()
        stop_ev = threading.Event()
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")

        def _reader() -> None:
            while not stop_ev.is_set():
                if chan.closed or chan.eof_received:
                    break
                try:
                    chunk = chan.recv(4096)
                    if not chunk:
                        break
                    if rec.archive_logger is not None:
                        rec.archive_logger.write_bytes(chunk)
                    text = decoder.decode(chunk, final=False)
                    if text:
                        asyncio.run_coroutine_threadsafe(
                            websocket.send_json({"type": "output", "data": text}),
                            loop,
                        )
                except socket.timeout:
                    continue
                except OSError:
                    break
                except Exception:
                    break
            if not stop_ev.is_set():
                asyncio.run_coroutine_threadsafe(
                    websocket.send_json({"type": "closed", "reason": "远程终端会话已结束"}),
                    loop,
                )

        reader_thread = threading.Thread(target=_reader, daemon=True)
        reader_thread.start()

        try:
            while True:
                msg = await websocket.receive_json()
                mtype = msg.get("type")
                if mtype == "input":
                    data = str(msg.get("data", ""))
                    if data and not chan.closed:
                        chan.sendall(data.encode("utf-8"))
                elif mtype == "resize":
                    cols = max(20, int(msg.get("cols", 100)))
                    rows = max(5, int(msg.get("rows", 30)))
                    if not chan.closed:
                        try:
                            chan.resize_pty(width=cols, height=rows)
                        except Exception:
                            pass
                elif mtype == "audit_event":
                    if rec.archive_logger is not None:
                        rec.archive_logger.write_event(str(msg.get("tag", "系统")), str(msg.get("message", "")))
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            stop_ev.set()
            try:
                chan.close()
            except Exception:
                pass
            with rec.lock:
                if rec.channels.get(pane_id) is chan:
                    rec.channels.pop(pane_id, None)

    # ---------- 离线静态资源与首页 ----------

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", response_class=HTMLResponse)
    def index():
        return FileResponse(str(STATIC_DIR / "index.html"))

    return app
