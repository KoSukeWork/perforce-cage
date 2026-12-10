# Perforce

在 Windows 上使用本机 Perforce 工作区查看打开的文件和差异、打开文件编辑并整理待提交 changelist。需要 uv 和可在 `PATH` 的绝对目录中找到的 `p4.exe`。

插件以当前项目目录为工作目录，沿用该目录下生效的 `P4CONFIG`、本机 Perforce 设置和现有登录。请打开位于当前 P4 client 映射内的普通目录，项目路径及其父目录需要避开符号链接和目录联接。首次启动需准备 Python 3.13 或更高版本以及 Python 依赖。依赖下载超出等待时间时，可在完成后重新加载插件。

## 工具

| 工具 | 操作 |
| --- | --- |
| `p4_opened` | 列出当前项目目录下已打开的文件，可按 changelist 编号过滤 |
| `p4_pending_changes` | 列出当前用户和 client 的待提交 changelist，包括空 changelist |
| `p4_diff` | 用 P4 内置 diff 对比单个文件和已同步版本 |
| `p4_edit` | 打开一个已有的本地文件进行编辑，可指定待提交 changelist |
| `p4_create_change` | 新建空的待提交 changelist |
| `p4_move_to_change` | 把一个已打开的文件移到指定的待提交 changelist |

文件工具接受相对于当前项目目录的单个文件路径，并核对路径范围和 P4 映射。diff 使用 P4 内置比较。插件在启动 `p4.exe` 时清除继承的 `DIFF` 和 `SHELL` 环境变量。若生效的 `P4DIFF`、`P4DIFFUNICODE`、`DIFF` 或 `SHELL` 会触发外部 diff，工具会提示移除相应设置。提交和撤销仍在 P4V 或终端中完成。

## 权限与数据流向

- `commands` 用于启动本机 `p4.exe`，执行插件提供的 P4 操作。
- `files` 用于读取工作区和文件差异，`p4 edit` 也可能修改工作区文件的读写属性。
- `network` 用于连接本机配置中的 Perforce 服务器。查询结果和文件差异通过 stdio 返回调用端。登录票据由 P4 CLI 使用。
- uv 默认通过 `pypi.org` 和 `files.pythonhosted.org` 获取 `mcp==1.25.0` 及其依赖，只解析 `2025-12-21T00:00:00Z` 前发布的版本。缺少适用的 Python 时，uv 默认从 GitHub 获取运行时。插件通过 stdio 通信，无需监听端口。

Perforce CLI 由用户安装，插件包只包含本项目代码和说明。MCP Python SDK 使用 MIT 许可。 [MCP Python SDK v1.25.0](https://github.com/modelcontextprotocol/python-sdk/tree/v1.25.0) · [SDK 许可](LICENSE-mcp-sdk)
