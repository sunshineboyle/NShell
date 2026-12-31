# NShell

一款专为运维与研发人员打造的 **全中文轻量级原生 SSH + SFTP 工作台**，同时提供 **Windows 桌面旗舰版（MSI 安装包 / 绿色便携 EXE）** 与 **纯离线局域网 Web 版（免 Python 单文件服务端）**。

---

## 核心特性

- **极简旗舰视觉与 6 套内置皮肤**：内置 **深空黑曜 (Linear × Termius)**、**钛金纯白 (Vercel × macOS)**、**午夜琥珀 (Warp × 暗金极客)** 以及深海靛蓝 / 暗夜紫曜 / 石墨松绿；离线内嵌 `JetBrains Mono` 等宽字体，界面字体深度适配 Windows 清晰度。
- **低内存极致优化**：按需懒加载重型模块、终端稀疏压缩缓冲与空闲冷页自动回收，冷启动私有内存约 `56 MB`，单终端输出 1,000 行日志增量仅约 `1.3 MB`。
- **完整 SSH 终端体验**：支持 Tab 补全、划选自动复制、右键智能复制/粘贴、双/三击选词、**竖线（默认）/ 方块**可配置光标、同页双终端分屏（`Ctrl+\`）、`Ctrl+F` 全量历史检索、会话日志自动归档与断线自动重连。
- **直观 SFTP 双向文件管理**：支持面包屑路径导航、左右分屏 / 上下分屏（上方终端、下方文件）、直接拖拽文件或文件夹到终端框或文件栏上传、文件夹递归下载、在线文本编辑与可视化九宫格权限修改。
- **运维安全与效率增强**：
  - **免安装服务器实时体检条**：无需在远程装 Agent，直连展示 CPU / 内存 / 磁盘微进度指标；
  - **高危命令安全护盾**：拦截 `rm -rf /`、格式化磁盘、删库、误关机等高危指令并提前弹窗确认；
  - **多机同步输入与并发巡检**：实时广播指令或一条命令并发巡检全部在线主机同屏对比；
  - **ProxyJump 跳板机 & SSH 端口隧道**：一键导入 `~/.ssh/config`，支持本地端口转发映射；
  - **本机对称加密凭据 + `.nshell` 加密备份**：密码/私钥绝不明文落盘，支持独立口令跨机导入导出。
- **GitHub Releases 自动更新**：后台静默检查新版本、展示更新日志、自动校验 `SHA256SUMS.txt`；MSI 安装版自动覆盖升级，便携 EXE 版原地替换自动重启。

---

## 下载与安装

前往本仓库 **Releases** 页面下载对应版本：

| 发行包 | 适用场景 | 配置数据存储路径 |
| :--- | :--- | :--- |
| **`NShell-vX.Y.Z-win64.msi`** | 标准 Windows 安装版（含桌面/开始菜单图标、控制面板卸载、MSI 覆盖升级） | `%APPDATA%\NShell\配置数据` |
| **`NShell-vX.Y.Z-win64.exe`** | 绿色便携单文件版（双击即用、免安装、U 盘随身携带） | 与 `.exe` 同级的 `配置数据` 目录 |
| **`NShell-Web-vX.Y.Z-win64.exe`** | 纯离线本机/内网 Web 服务端（免 Python，浏览器打开与桌面版样式一致） | 与 `.exe` 同级的 `配置数据` 目录 |

---

## 常用快捷键

- `Ctrl+K`：打开全局秒搜指令板（搜主机 / 搜指令 / 直接输入 `root@10.0.0.1` 回车秒连）
- `Ctrl+F`：搜索当前终端完整历史输出
- `Ctrl+B`：展开 / 收起 SFTP 文件管理栏
- `Ctrl+\`：开启 / 关闭同页双终端分屏
- `Ctrl+W` / 鼠标中键：关闭当前会话标签页
- `Ctrl+1` ~ `Ctrl+9`：快速切换顶部标签页

---

## 源码运行与打包

```powershell
# 1. 创建虚拟环境并安装依赖
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt pyinstaller

# 2. 运行桌面版 / Web 版
.\.venv\Scripts\python.exe app\main.py
.\.venv\Scripts\python.exe start_web.py

# 3. 运行全套自动化测试（桌面端 + Web 端纯离线审计）
.\.venv\Scripts\python.exe -m unittest tests.test_full_suite tests.test_web_suite -v

# 4. 本地打包（可选安装 WiX v5 生成 MSI：dotnet tool install --global wix）
.\.venv\Scripts\python.exe build_exe.py
.\.venv\Scripts\python.exe build_web_exe.py
.\.venv\Scripts\python.exe installer\build_msi.py
```

## 自动发版流水线（GitHub Actions）

本仓库内置 `.github/workflows/release.yml`：每次推送 `v*` 标签（如 `git tag v1.0.0 && git push origin v1.0.0`），GitHub Actions 会自动在 Windows 环境中运行全套测试，注入当前版本号与仓库地址（用于应用内自动更新），自动构建 **桌面 EXE + 标准 MSI + 离线 Web EXE + `SHA256SUMS.txt`** 并发布到 GitHub Releases。

---

## License

[MIT](./LICENSE)
