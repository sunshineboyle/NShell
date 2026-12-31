"""差异化王牌核心模块：免安装实时服务器体检、危险命令安全护盾、多机并发群发巡检与智能日志高亮规则。"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from app.core.i18n_utils import format_size_cn, translate_error
from app.core.ssh_engine import RemoteSession


@dataclass
class ServerHealthSnapshot:
    """服务器实时轻量体检快照（通过免安装单条命令采集）。"""

    cpu_percent: float = 0.0
    mem_used_bytes: int = 0
    mem_total_bytes: int = 0
    mem_percent: float = 0.0
    disk_used_text: str = ""
    disk_total_text: str = ""
    disk_percent: float = 0.0
    load_avg: str = "0.00"
    uptime_text: str = ""
    available: bool = False
    collected_at: float = 0.0


# 单条极速零依赖 Linux 体检命令（df -Pk / 仅探测根分区且使用安全 $2/$3/$5 避免 sh 误解析 $(...)）
_HEALTH_PROBE_CMD = (
    "sh -c '"
    "awk \"NR==1{print \\\"CPU:\\\" \\$2,\\$3,\\$4,\\$5,\\$6,\\$7,\\$8}\" /proc/stat 2>/dev/null; "
    "awk \"/MemTotal/{t=\\$2} /MemAvailable/{a=\\$2} /MemFree/{f=\\$2} END{if(t>0){av=(a>0?a:f); print \\\"MEM:\\\" (t-av) \\\" \\\" t}}\" /proc/meminfo 2>/dev/null; "
    "df -Pk / 2>/dev/null | awk \"NR==2{print \\\"DISK:\\\" \\$3 \\\" \\\" \\$2 \\\" \\\" \\$5}\"; "
    "awk \"{print \\\"LOAD:\\\" \\$1,\\$2,\\$3}\" /proc/loadavg 2>/dev/null; "
    "awk \"{print \\\"UP:\\\" int(\\$1)}\" /proc/uptime 2>/dev/null"
    "'"
)


def parse_health_output(output: str, prev_cpu: Optional[Tuple[int, int]] = None) -> Tuple[ServerHealthSnapshot, Optional[Tuple[int, int]]]:
    """解析体检命令输出，返回结构化健康快照与本轮处理器采样累计值。"""
    snap = ServerHealthSnapshot(collected_at=time.time())
    new_cpu_sample = prev_cpu

    for raw_line in (output or "").splitlines():
        line = raw_line.strip()
        if line.startswith("CPU:"):
            parts = line[4:].strip().split()
            nums = [int(x) for x in parts if x.isdigit()]
            if len(nums) >= 4:
                idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
                total = sum(nums)
                new_cpu_sample = (idle, total)
                if prev_cpu is not None:
                    d_idle = idle - prev_cpu[0]
                    d_total = total - prev_cpu[1]
                    if d_total > 0:
                        snap.cpu_percent = max(0.0, min(100.0, (1.0 - d_idle / d_total) * 100.0))
                snap.available = True
        elif line.startswith("MEM:"):
            parts = line[4:].strip().split()
            if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                used_kb = int(parts[0])
                total_kb = int(parts[1])
                if total_kb > 0:
                    snap.mem_used_bytes = used_kb * 1024
                    snap.mem_total_bytes = total_kb * 1024
                    snap.mem_percent = max(0.0, min(100.0, used_kb * 100.0 / total_kb))
                    snap.available = True
        elif line.startswith("DISK:"):
            parts = line[5:].strip().split()
            if len(parts) >= 3 and parts[0].isdigit() and parts[1].isdigit():
                used_b = int(parts[0]) * 1024
                total_b = int(parts[1]) * 1024
                snap.disk_used_text = format_size_cn(used_b)
                snap.disk_total_text = format_size_cn(total_b)
                pct_str = parts[2].rstrip("%")
                if pct_str.isdigit():
                    snap.disk_percent = float(pct_str)
                elif total_b > 0:
                    snap.disk_percent = used_b * 100.0 / total_b
                snap.available = True
        elif line.startswith("LOAD:"):
            parts = line[5:].strip().split()
            if parts:
                snap.load_avg = parts[0]
                snap.available = True
        elif line.startswith("UP:"):
            sec_str = line[3:].strip()
            if sec_str.isdigit():
                secs = int(sec_str)
                days, rem = divmod(secs, 86400)
                hours, rem2 = divmod(rem, 3600)
                mins = rem2 // 60
                if days > 0:
                    snap.uptime_text = f"运行 {days}天{hours}小时"
                elif hours > 0:
                    snap.uptime_text = f"运行 {hours}小时{mins}分"
                else:
                    snap.uptime_text = f"运行 {mins}分钟"
                snap.available = True

    return snap, new_cpu_sample


def collect_server_health(
    session: RemoteSession,
    prev_cpu: Optional[Tuple[int, int]] = None,
    timeout: float = 4.0,
) -> Tuple[ServerHealthSnapshot, Optional[Tuple[int, int]]]:
    """在已连接会话上低开销采集服务器实时资源占用。"""
    if not session.is_connected or session._client is None:
        return ServerHealthSnapshot(available=False), prev_cpu
    try:
        _stdin, stdout, _stderr = session._client.exec_command(_HEALTH_PROBE_CMD, timeout=timeout)
        out = stdout.read(8192).decode("utf-8", errors="replace")
        return parse_health_output(out, prev_cpu)
    except Exception:
        return ServerHealthSnapshot(available=False), prev_cpu


def run_single_command(session: RemoteSession, command: str, timeout: float = 15.0) -> Tuple[bool, str, int]:
    """在单个会话上并发执行一条巡检命令并返回 (是否成功, 输出内容, 耗时毫秒)。"""
    if not session.is_connected or session._client is None:
        return False, "当前主机未处于已连接状态", 0
    t0 = time.perf_counter()
    try:
        _stdin, stdout, stderr = session._client.exec_command(command, timeout=timeout)
        out = stdout.read(256 * 1024).decode("utf-8", errors="replace").strip()
        err = stderr.read(64 * 1024).decode("utf-8", errors="replace").strip()
        exit_code = stdout.channel.recv_exit_status()
        ms = int((time.perf_counter() - t0) * 1000)
        merged = out
        if err:
            merged = f"{out}\n{err}".strip() if out else err
        if not merged:
            merged = "命令已执行完成（无标准输出）" if exit_code == 0 else f"命令执行返回非零退出码：{exit_code}"
        return exit_code == 0, merged, ms
    except Exception as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        return False, translate_error(exc), ms


# ---------- 智能指令模板参数解析（支持 {{参数名}} 与 {{参数名:默认值}}） ----------

_PARAM_PATTERN = re.compile(r"\{\{\s*([^}:]+?)(?::([^}]*))?\s*\}\}")


def extract_template_params(command: str) -> List[Tuple[str, str]]:
    """提取命令模板中的参数名与默认值（去重保序）。"""
    seen = set()
    params: List[Tuple[str, str]] = []
    for m in _PARAM_PATTERN.finditer(command or ""):
        name = m.group(1).strip()
        default = (m.group(2) or "").strip()
        if name and name not in seen:
            seen.add(name)
            params.append((name, default))
    return params


def render_template_command(command: str, values: Dict[str, str]) -> str:
    """将用户填写的参数值替换进命令模板。"""
    def _repl(m: re.Match) -> str:
        name = m.group(1).strip()
        default = (m.group(2) or "").strip()
        val = values.get(name, default)
        return val if val != "" else default

    return _PARAM_PATTERN.sub(_repl, command or "")


# ---------- 智能危险命令安全护盾 ----------

@dataclass
class DangerRule:
    pattern: re.Pattern
    level: str  # 极高风险 | 高风险
    title: str
    reason: str


_DANGER_RULES: Tuple[DangerRule, ...] = (
    DangerRule(
        re.compile(r"(^|[;&|\s])rm\s+-[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*\s+(/($|\s)|/\*|\*|\.\.)|rm\s+-[a-zA-Z]*f[a-zA-Z]*r[a-zA-Z]*\s+(/($|\s)|/\*|\*|\.\.)", re.IGNORECASE),
        "极高风险",
        "强制递归删除关键路径",
        "该指令将强制递归删除根目录、上级目录或当前目录全部内容，一旦执行极难恢复！",
    ),
    DangerRule(
        re.compile(r"(^|[;&|\s])rm\s+-[a-zA-Z]*r[a-zA-Z]*f", re.IGNORECASE),
        "高风险",
        "强制递归删除文件或目录",
        "检测到强制递归删除操作，请仔细核对目标路径，避免误删重要业务数据。",
    ),
    DangerRule(
        re.compile(r"(^|[;&|\s])(mkfs(\.\w+)?|fdisk|parted|wipefs)\b", re.IGNORECASE),
        "极高风险",
        "磁盘格式化或分区修改",
        "该指令可能破坏服务器磁盘分区或清空文件系统数据，请务必二次确认。",
    ),
    DangerRule(
        re.compile(r"(^|[;&|\s])dd\s+.*\bof=/dev/", re.IGNORECASE),
        "极高风险",
        "底层磁盘直接覆写",
        "检测到向块设备直接写入数据的操作，可能导致系统盘或数据盘瞬间损毁。",
    ),
    DangerRule(
        re.compile(r"(^|[;&|\s])(shutdown|reboot|poweroff|halt|init\s+[06])\b", re.IGNORECASE),
        "高风险",
        "服务器关机或重启操作",
        "该指令将导致目标服务器立即重启或关机，可能造成在线业务中断。",
    ),
    DangerRule(
        re.compile(r"(^|[;&|\s])chmod\s+-[a-zA-Z]*R[a-zA-Z]*\s+777\s+/($|\s)", re.IGNORECASE),
        "极高风险",
        "递归放开根目录全部权限",
        "将根目录递归修改为全部可读写执行会严重破坏系统安全与登录服务。",
    ),
    DangerRule(
        re.compile(r"\b(drop\s+database|drop\s+table|truncate\s+table)\b", re.IGNORECASE),
        "极高风险",
        "数据库删库或清空表操作",
        "检测到高危数据库删除或清空语句，执行前请确认已完成数据备份。",
    ),
    DangerRule(
        re.compile(r"(^|[;&|\s])(kill\s+-9\s+1($|\s)|killall\s+-9|pkill\s+-9)\b", re.IGNORECASE),
        "高风险",
        "批量强制终止进程",
        "该指令将强制结束匹配进程，可能导致关键服务异常退出。",
    ),
    DangerRule(
        re.compile(r"(^|[;&|\s])kubectl\s+delete\s+(ns|namespace|all|--all)", re.IGNORECASE),
        "高风险",
        "集群资源批量删除操作",
        "检测到容器集群命名空间或批量资源删除指令，请确认当前集群与命名空间无误。",
    ),
)


@dataclass
class DangerMatch:
    command: str
    level: str
    title: str
    reason: str


def detect_dangerous_command(command: str) -> Optional[DangerMatch]:
    """检测即将执行的命令是否触发高危操作安全护盾。"""
    cleaned = (command or "").strip()
    if not cleaned:
        return None
    for rule in _DANGER_RULES:
        if rule.pattern.search(cleaned):
            return DangerMatch(
                command=cleaned,
                level=rule.level,
                title=rule.title,
                reason=rule.reason,
            )
    return None


# ---------- 专业级终端语法与日志智能着色引擎（对标 WindTerm 层次感） ----------

# 常见提示符识别（用于识别命令行行尾提示符、命令词与参数着色）
_PROMPT_CMD_RE = re.compile(r"^([^\n]{0,60}?[#$>])\s+([A-Za-z0-9_.\-/]+)(.*)$")
_PIPE_CMD_RE = re.compile(r"(\|\||&&|\||;)\s*([A-Za-z0-9_.\-/]+)")
_FLAG_RE = re.compile(r"(?:^|\s)(--?[A-Za-z0-9][A-Za-z0-9_\-=]*)")
_QUOTED_RE = re.compile(r'"[^"\n]{1,120}"|\'[^\'\n]{1,120}\'')
_ANGLE_RE = re.compile(r"<[A-Za-z0-9_\-]{1,24}>")
_IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?\b")
_TIME_RE = re.compile(r"\b\d{1,4}:\d{2}(?::\d{2})?(?:\.\d{1,3})?\b")
_RATIO_RE = re.compile(r"(?<!\S)\d+/\d+(?!\S)")
_SIZE_OR_DUR_RE = re.compile(r"(?<!\S)\d+(?:\.\d+)?(?:[KMGTP]i?B?|[kmg]|ms|[wdhms](?:\+\d+[wdhms])?)(?!\S)")
_NUMBER_RE = re.compile(r"(?<!\S)\d+(?:\.\d+)?%?(?!\S)")

_STATUS_PATTERNS: Tuple[Tuple[re.Pattern, str], ...] = (
    # 严重错误 / 异常（珊瑚红）
    (
        re.compile(r"\b(ERROR|FATAL|CRITICAL|FAILED|FAILURE|CrashLoopBackOff|ImagePullBackOff|ErrImagePull|OOMKilled|Exception|Traceback|Denied|Refused|Panic|Evicted)\b", re.IGNORECASE),
        "#F87171",
    ),
    # 警告 / 终止中 / 等待中（琥珀黄）
    (
        re.compile(r"\b(WARN|WARNING|Terminating|Pending|ContainerCreating|Init:|Timeout|Retrying|Unknown)\b", re.IGNORECASE),
        "#FBBF24",
    ),
    # 正常 / 运行中 / 成功（翡翠绿）
    (
        re.compile(r"\b(Running|READY|SUCCESS|SUCCEEDED|ACTIVE|OK|Connected|Healthy|Completed|PASS)\b", re.IGNORECASE),
        "#34D399",
    ),
)


def is_prompt_command_line(line_text: str) -> bool:
    """判断该行是否为命令行提示符输入行（如 [root@node-3 ~]# ...）。"""
    return bool(_PROMPT_CMD_RE.match(line_text or ""))


def compute_line_highlights(line_text: str, custom_rules: Optional[List] = None) -> Dict[int, str]:
    """对一行纯文本计算专业级语法、日志与用户自定义关键词着色映射（列索引 -> 十六进制前景色）。"""
    if not line_text or not line_text.strip():
        return {}

    col_colors: Dict[int, str] = {}

    def _paint(start: int, end: int, color_hex: str, overwrite: bool = False) -> None:
        for idx in range(start, end):
            if overwrite or idx not in col_colors:
                col_colors[idx] = color_hex

    # 0. 用户自定义高亮关键词规则（最高优先级，随时在系统设置中增删并即时生效）
    if custom_rules:
        for rule in custom_rules:
            if not getattr(rule, "enabled", True):
                continue
            raw_pat = (getattr(rule, "pattern", "") or "").strip()
            color = (getattr(rule, "color", "") or "").strip()
            if not raw_pat or not color:
                continue
            flags = 0 if getattr(rule, "case_sensitive", False) else re.IGNORECASE
            try:
                expr = raw_pat if getattr(rule, "is_regex", False) else re.escape(raw_pat)
                for m in re.finditer(expr, line_text, flags=flags):
                    if m.end() > m.start():
                        _paint(m.start(), m.end(), color, overwrite=True)
            except re.error:
                continue

    # 1. 内置状态关键词
    for pat, color_hex in _STATUS_PATTERNS:
        for m in pat.finditer(line_text):
            _paint(m.start(), m.end(), color_hex)

    # 2. IP 地址（鲜明翠绿/青绿）
    for m in _IP_RE.finditer(line_text):
        _paint(m.start(), m.end(), "#4ADE80")

    # 3. 尖括号占位符（如 <none>）
    for m in _ANGLE_RE.finditer(line_text):
        _paint(m.start(), m.end(), "#FB7185")

    # 4. 命令行提示符行专项语法高亮（提示符#粉红 + 主命令亮青 + 管道命令亮青 + 选项参数金黄 + 字符串暖金）
    pm = _PROMPT_CMD_RE.match(line_text)
    if pm:
        # 提示符末尾的 # / $ / >
        prompt_end = pm.end(1)
        _paint(prompt_end - 1, prompt_end, "#F43F5E")
        # 主命令词
        _paint(pm.start(2), pm.end(2), "#38BDF8")
        rest_start = pm.start(3)
        rest_text = pm.group(3)
        # 管道符与管道后紧跟命令
        for pipe_m in _PIPE_CMD_RE.finditer(rest_text):
            _paint(rest_start + pipe_m.start(1), rest_start + pipe_m.end(1), "#FB923C")
            _paint(rest_start + pipe_m.start(2), rest_start + pipe_m.end(2), "#38BDF8")
        # 命令选项参数（-n, -owide, --tail=100）
        for fl_m in _FLAG_RE.finditer(rest_text):
            _paint(rest_start + fl_m.start(1), rest_start + fl_m.end(1), "#FBBF24")
        # 引号字符串
        for q_m in _QUOTED_RE.finditer(rest_text):
            _paint(rest_start + q_m.start(), rest_start + q_m.end(), "#D4B16A")
    else:
        # 非命令行：引号字符串暖金高亮
        for q_m in _QUOTED_RE.finditer(line_text):
            _paint(q_m.start(), q_m.end(), "#D4B16A")

    # 5. 时间戳（如 195:10.44 / 0:00.21，柔和草绿）
    for m in _TIME_RE.finditer(line_text):
        _paint(m.start(), m.end(), "#84CC16")

    # 6. 比例值（如 2/2, 1/1，柔和薰衣草紫）
    for m in _RATIO_RE.finditer(line_text):
        _paint(m.start(), m.end(), "#A78BFA")

    # 7. 带单位容量/时长（如 311.4g, 7m39s, 6d+12h，柔和亮银蓝）
    for m in _SIZE_OR_DUR_RE.finditer(line_text):
        _paint(m.start(), m.end(), "#93C5FD")

    # 8. 纯数字 / PID / 百分比（如 135316, 45.8, 37%，柔和蓝紫）
    for m in _NUMBER_RE.finditer(line_text):
        _paint(m.start(), m.end(), "#818CF8")

    return col_colors


def compute_ip_spans(line_text: str) -> List[Tuple[int, int]]:
    """返回该行中 IP 地址的起止列区间，用于在终端绘制精致下划线。"""
    if not line_text:
        return []
    return [(m.start(), m.end()) for m in _IP_RE.finditer(line_text)]

