# Perforce for Cage

Windows 主机插件，通过 `computer` 查询 Perforce 工作区、查看文件差异、打开文件编辑并整理待提交 changelist。需要 Cage 0.2.5 或更高版本、uv 和本机可运行的 `p4.exe`。 [uv 安装指南](https://docs.astral.sh/uv/getting-started/installation/)

Cage 启用插件时自动启动 MCP 进程，经标准输入输出通信。插件在当前打开的本机项目目录运行 P4，沿用 `P4CONFIG`、本机环境、Perforce 设置和现有登录。切换项目时 Cage 会重新启动插件。项目目录需要在当前 P4 client 的映射内。

## 安装与验证

1. 从插件源码目录运行下面的 PowerShell 命令。

   ```powershell
   $dest = Join-Path $env:USERPROFILE '.claude-cage\plugins\perforce'
   New-Item -ItemType Directory -Path $dest -Force | Out-Null
   Copy-Item -Path 'perforce/*' -Destination $dest -Force
   ```

2. 在 Cage 打开 Perforce 工作区内的本机项目目录，然后在「插件」页点击「重新加载插件」，确认 Perforce 正在运行。
3. 在 Claude Code 中让它调用 `computer` 下的 `p4_opened`，例如「请用 `p4_opened` 查看这个项目待提交的文件，最多返回 10 项」。没有打开文件时会返回空列表。
4. 有写入工具调用时，在 Cage 的授权提示中核对文件和 changelist。若需保留逐次审批，使用单次允许。

工具、权限、依赖和数据流向见 [插件说明](perforce/README.md)。

回归测试可以从源码目录运行这条命令。

```powershell
uv run --no-project --python '>=3.13' --with 'mcp==1.25.0' --exclude-newer '2025-12-21T00:00:00Z' -- python -B -m unittest discover -s tests -v
```
