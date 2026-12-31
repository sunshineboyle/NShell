"""纯中文格式化与异常提示转换工具。"""

from __future__ import annotations

import errno
import re
import socket
import stat
from typing import Tuple

import paramiko
from paramiko.ssh_exception import NoValidConnectionsError


def format_size_cn(num_bytes: int | float) -> str:
    """将字节数格式化为简洁清晰的通用容量单位（B / KB / MB / GB / TB）。"""
    size = max(0.0, float(num_bytes))
    units = ("B", "KB", "MB", "GB", "TB")
    idx = 0
    while size >= 1024.0 and idx < len(units) - 1:
        size /= 1024.0
        idx += 1
    if idx == 0:
        return f"{int(size)} {units[0]}"
    return f"{size:.2f} {units[idx]}"


def format_speed_cn(bytes_per_sec: float) -> str:
    """将传输速率格式化为简洁的通用速率单位。"""
    if bytes_per_sec <= 0:
        return "0 B/s"
    return f"{format_size_cn(bytes_per_sec)}/s"


def format_mode_cn(mode: int) -> Tuple[str, str]:
    """将文件权限位转换为八进制数字及纯中文说明。"""
    perm = stat.S_IMODE(mode)
    octal = f"{perm:03o}"

    def _part(shift: int) -> str:
        r = (perm >> (shift + 2)) & 1
        w = (perm >> (shift + 1)) & 1
        x = (perm >> shift) & 1
        segs = []
        if r:
            segs.append("读")
        if w:
            segs.append("写")
        if x:
            segs.append("执行")
        return "".join(segs) if segs else "无"

    desc = f"所有者{_part(6)} · 同组{_part(3)} · 其他{_part(0)}"
    return octal, desc


def format_duration_cn(seconds: float) -> str:
    """将秒数格式化为中文时长。"""
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}小时{minutes:02d}分{secs:02d}秒"
    return f"{minutes:02d}分{secs:02d}秒"


def is_pure_chinese_message(text: str) -> bool:
    """判断提示文案是否已经是纯中文（不含英文字母）。"""
    if not text:
        return False
    has_han = any("\u4e00" <= ch <= "\u9fff" for ch in text)
    has_ascii_alpha = bool(re.search(r"[A-Za-z]", text))
    return has_han and not has_ascii_alpha


def translate_error(err: BaseException | str) -> str:
    """将底层异常对象或异常消息统一转换为纯中文用户可读提示。"""
    if isinstance(err, str):
        raw_msg = err.strip()
        if is_pure_chinese_message(raw_msg):
            return raw_msg
        lower = raw_msg.lower()
    else:
        raw_msg = str(err).strip()
        if is_pure_chinese_message(raw_msg):
            return raw_msg

        if isinstance(err, paramiko.AuthenticationException):
            return "身份验证失败，请检查用户名、密码或私钥及保护口令是否正确"
        if isinstance(err, paramiko.BadHostKeyException):
            return "远程服务器主机指纹校验未通过，为保障安全已中止连接"
        if isinstance(err, paramiko.PasswordRequiredException):
            return "所选私钥文件已加密，请输入正确的私钥保护口令"
        if isinstance(err, NoValidConnectionsError):
            return "无法连接到目标服务器，请确认服务器地址、端口号正确且服务已启动"
        if isinstance(err, (TimeoutError, socket.timeout)):
            return "连接或操作超时，请检查网络连通性、端口配置及防火墙规则"
        if isinstance(err, socket.gaierror):
            return "无法解析服务器地址，请检查主机名称或网络设置"
        if isinstance(err, ConnectionRefusedError):
            return "连接被远程服务器拒绝，请确认远程服务已启动且端口号无误"
        if isinstance(err, ConnectionResetError):
            return "远程连接已被服务器重置，请重新建立连接"
        if isinstance(err, FileNotFoundError):
            return "指定的文件或目录不存在"
        if isinstance(err, PermissionError):
            return "当前账号权限不足，无法执行该操作"
        if isinstance(err, FileExistsError):
            return "目标文件或目录已存在，请更换名称或调整覆盖策略"
        if isinstance(err, IsADirectoryError):
            return "目标对象是文件夹，无法按普通文件执行该操作"
        if isinstance(err, OSError):
            if err.errno == errno.ENOENT:
                return "目标文件或目录不存在"
            if err.errno in (errno.EACCES, errno.EPERM):
                return "当前账号权限不足，远程服务器拒绝访问"
            if err.errno == errno.EEXIST:
                return "目标文件或目录已存在"
            if err.errno == errno.ENOSPC:
                return "目标磁盘空间不足，操作未能完成"
            if err.errno == errno.ENOTEMPTY:
                return "目标目录非空，无法直接删除"

        lower = raw_msg.lower()

    mapping = (
        (("authentication", "auth failed", "bad authentication"), "身份验证失败，请检查用户名、密码或私钥是否正确"),
        (("private key", "not a valid", "invalid key", "cannot decode", "keyfile"), "私钥格式无效或不受支持，请检查私钥内容或文件路径"),
        (("passphrase", "encrypted", "incorrect password"), "私钥保护口令错误，请重新输入正确的保护口令"),
        (("timed out", "timeout"), "连接或传输超时，请检查网络状况后重试"),
        (("refused", "actively refused"), "连接被服务器拒绝，请确认端口正确且远程服务正在运行"),
        (("getaddrinfo", "name or service not known", "no such host"), "无法解析服务器地址，请检查地址拼写与网络连接"),
        (("unreachable", "no route"), "网络不可达，无法访问目标服务器"),
        (("permission denied", "access denied", "not permitted"), "权限不足，远程服务器拒绝了该操作"),
        (("no such file", "does not exist", "not found"), "远程文件或目录不存在，请刷新目录列表后重试"),
        (("already exists", "file exists"), "目标名称已存在，请更换名称后重试"),
        (("no space left", "disk full"), "磁盘空间不足，无法继续写入文件"),
        (("channel closed", "session not active", "socket is closed", "eof", "connection closed", "broken pipe", "transport"), "远程连接已断开，请重新连接后再试"),
        (("subsystem",), "远程服务器未启用文件传输子服务，无法进行文件浏览与传输"),
        (("banner", "protocol", "handshake", "incompatible"), "安全通信握手失败，请确认目标端口提供远程终端服务"),
    )
    for keywords, cn_text in mapping:
        if any(k in lower for k in keywords):
            return cn_text
    return "操作未能完成，请检查网络连接、登录凭据或操作权限后重试"
