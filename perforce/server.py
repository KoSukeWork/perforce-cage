import io
import json
import marshal
import ntpath
import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from typing import Annotated

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field


server = FastMCP("Perforce", log_level="WARNING")
project: Path
ChangeNumber = Annotated[int, Field(gt=0, le=2_147_483_647)]
ResultLimit = Annotated[int, Field(ge=1, le=100)]
MAX_DIFF_CHARS = 48_000
DIFF_SETTINGS = ("P4DIFF", "P4DIFFUNICODE", "DIFF", "SHELL")


def project_directory(argv: list[str]) -> Path:
    hint = "Perforce requires an existing absolute project directory without links or reparse points."
    if len(argv) != 2 or not argv[1] or argv[1] == "${PROJECT_DIR}":
        raise SystemExit(hint)
    directory = Path(argv[1])
    if not directory.is_absolute() or ".." in directory.parts:
        raise SystemExit(hint)
    try:
        for component in (directory, *directory.parents):
            metadata = component.lstat()
            reparse = getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            if not stat.S_ISDIR(metadata.st_mode) or reparse:
                raise SystemExit(hint)
        return directory.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        raise SystemExit(hint) from None


def p4_executable() -> Path:
    # An explicit executable path avoids Windows' implicit working-directory search.
    ignored = {Path.cwd().resolve(), project}
    for entry in os.get_exec_path():
        directory = Path(entry.strip('"'))
        if not directory.is_absolute():
            continue
        try:
            directory = directory.resolve()
            if directory not in ignored and (directory / "p4.exe").is_file():
                return directory / "p4.exe"
        except (OSError, RuntimeError, ValueError):
            continue
    raise ToolError("Perforce CLI (p4.exe) was not found in an absolute PATH directory.")


def p4_process(*args: str, data: bytes = b"", timeout: int = 35) -> subprocess.CompletedProcess:
    executable = p4_executable()
    env = os.environ.copy()
    env.pop("DIFF", None)
    env.pop("SHELL", None)
    try:
        return subprocess.run(
            [str(executable), "--aliases=off", "-L", "en", "-d", str(project), *args],
            cwd=project,
            env=env,
            input=data,
            capture_output=True,
            timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired as error:
        raise ToolError("Perforce timed out. Check the result before retrying.") from error
    except OSError as error:
        raise ToolError("Could not start p4. Check the project directory and Perforce CLI.") from error


def run_p4(*args: str, client: str | None = None, form: dict[str, str] | None = None) -> list[dict]:
    # JSON is output-only. The CLI's marshalled mode can receive a form on stdin.
    flags = ["-G"] if form is not None else ["-Mj", "-ztag"]
    if client:
        flags.extend(("-c", client))
    data = b""
    if form is not None:
        data = marshal.dumps({key.encode(): value.encode() for key, value in form.items()}, 0)
    result = p4_process(*flags, *args, data=data)
    try:
        if form is None:
            rows = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        else:
            stream = io.BytesIO(result.stdout)
            rows = []
            while stream.tell() < len(result.stdout):
                record = marshal.load(stream, allow_code=False)
                if not isinstance(record, dict):
                    raise ValueError("Expected a Perforce record")
                rows.append({
                    key.decode("utf-8", errors="replace"): (
                        value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value
                    )
                    for key, value in record.items()
                })
        if not all(isinstance(row, dict) for row in rows):
            raise ValueError("Expected Perforce records")
        errors = [str(row.get("data") or "") for row in rows if (row.get("severity") or 0) >= 3]
    except (UnicodeDecodeError, ValueError, EOFError, TypeError) as error:
        raise ToolError(f"p4 {args[0]} returned an unexpected response.") from error
    if result.returncode or errors:
        if any("not logged in" in message.lower() or "password" in message.lower() for message in errors):
            raise ToolError("Perforce login is required. Run p4 login in your own terminal.")
        if args[0] == "where":
            raise ToolError("The selected path is not mapped in the active Perforce client.")
        raise ToolError(f"p4 {args[0]} failed. Check local Perforce login, workspace mapping, and permissions.")
    return rows


def file_spec(path: Path) -> str:
    path_text = str(path)
    if "..." in path_text or any(ord(char) < 32 for char in path_text):
        raise ToolError("The path contains characters that cannot be used in a Perforce filespec.")
    # Pass literal local filenames through Perforce's filespec parser.
    for literal, escaped in (("%", "%25"), ("@", "%40"), ("#", "%23"), ("*", "%2A")):
        path_text = path_text.replace(literal, escaped)
    return path_text


def has_project_mapping(mappings: list[dict]) -> bool:
    # A later exclusion cancels an earlier mapping it fully covers. An excluded
    # child does not cancel the rest of a mapped directory, and a later add-back
    # can map part of an otherwise excluded directory.
    exclusions = set()
    excluded_subtrees = []
    for row in reversed(mappings):
        path = row.get("path")
        if not isinstance(path, str) or not path:
            continue
        path = ntpath.normcase(ntpath.normpath(path))
        if "unmap" in row:
            exclusions.add(path)
            if path.endswith("\\..."):
                excluded_subtrees.append(path[:-3])
        elif path not in exclusions and not any(path.startswith(prefix) for prefix in excluded_subtrees):
            return True
    return False


def workspace() -> tuple[str, str, str]:
    if not project.is_dir():
        raise ToolError("Open a local directory mapped to a Perforce workspace.")
    info = next((row for row in run_p4("info") if row.get("clientName")), {})
    client, root, user = (info.get(key, "") for key in ("clientName", "clientRoot", "userName"))
    if not client or client == "*unknown*" or not root or not user:
        raise ToolError("The local Perforce configuration does not select a valid workspace.")
    if not project.is_relative_to(Path(root).resolve()):
        raise ToolError("Open a directory inside the Perforce workspace selected by the local configuration.")
    scope = file_spec(project).rstrip("\\/") + os.sep + "..."
    mappings = run_p4("where", scope, client=client)
    if not has_project_mapping(mappings):
        raise ToolError("The open project directory has no files mapped by the active Perforce client.")
    return client, user, scope


def local_file(path: str, client: str, needs_file: bool = True) -> str:
    relative = Path(path)
    if (
        not relative.parts or relative.anchor or ".." in relative.parts
        or any(char in path for char in ':*?"<>|')
        or any(ord(char) < 32 for char in path)
    ):
        raise ToolError("Use a file path relative to the open project directory.")
    try:
        absolute = (project / relative).resolve()
    except (OSError, RuntimeError) as error:
        raise ToolError("Could not resolve the file path.") from error
    if absolute == project or not absolute.is_relative_to(project):
        raise ToolError("The file must be inside the open project directory.")
    if absolute.is_dir() or (needs_file and not absolute.is_file()):
        raise ToolError("Specify an existing local file." if needs_file else "Specify a file, not a directory.")
    spec = file_spec(absolute)
    mappings = run_p4("where", spec, client=client)
    if not mappings or not mappings[-1].get("path") or "unmap" in mappings[-1]:
        raise ToolError("The file is not mapped in the active Perforce client.")
    return spec


def require_pending(change: int, client: str, user: str) -> None:
    form = next((row for row in run_p4("change", "-o", str(change), client=client) if row.get("Change")), {})
    if (form.get("Status"), form.get("Client"), form.get("User")) != ("pending", client, user):
        raise ToolError("Select a pending changelist owned by the current Perforce user and client.")


def opened_record(spec: str, client: str) -> dict:
    rows = run_p4("opened", "-m", "1", spec, client=client)
    return next((row for row in rows if row.get("depotFile") and row.get("action")), {})


@server.tool()
def p4_opened(change: ChangeNumber | None = None, limit: ResultLimit = 50) -> dict:
    """List files opened for change under the current project directory."""
    client, user, scope = workspace()
    args = ["opened", "-m", str(limit)]
    if change is not None:
        require_pending(change, client, user)
        args.extend(("-c", str(change)))
    rows = run_p4(*args, scope, client=client)
    files = [
        {key: row[key] for key in ("depotFile", "action", "change", "type") if key in row}
        for row in rows
        if "depotFile" in row and "action" in row
    ]
    return {"files": files, "limit": limit}


@server.tool()
def p4_pending_changes(limit: ResultLimit = 25) -> dict:
    """List pending changelists owned by the active Perforce user and client."""
    client, user, _ = workspace()
    rows = run_p4("changes", "-s", "pending", "-c", client, "-u", user, "-m", str(limit), client=client)
    changes = [
        {key: row[key] for key in ("change", "desc", "time") if key in row}
        for row in rows
        if "change" in row
    ]
    return {"changes": changes, "limit": limit}


def require_builtin_diff() -> None:
    setting = p4_process("set", "-q", *DIFF_SETTINGS, timeout=5)
    if setting.returncode or setting.stderr:
        raise ToolError("Could not verify the Perforce built-in diff settings.")
    for line in setting.stdout.splitlines():
        name, separator, value = line.partition(b"=")
        key = name.decode("ascii", errors="replace").upper()
        if not separator or key not in DIFF_SETTINGS:
            raise ToolError("Could not verify the Perforce built-in diff settings.")
        # Windows can select an external diff when a fallback variable is present.
        if value or key in ("DIFF", "SHELL"):
            raise ToolError(f"{key} selects an external diff program. Remove that setting to use the built-in diff.")


@server.tool()
def p4_diff(path: Annotated[str, Field(description="File path relative to the open project directory.")]) -> dict:
    """Compare one local file with its last synced Perforce revision."""
    client, _, _ = workspace()
    spec = local_file(path, client)
    require_builtin_diff()
    rows = run_p4("diff", "-f", "-du", spec, client=client)
    parts = []
    warned = False
    for row in rows:
        if row.get("code") == "error" or (row.get("severity") or 0) > 0:
            warned = True
            continue
        if row.get("data"):
            parts.append(row["data"].rstrip("\r\n"))
        elif row.get("depotFile"):
            parts.append(f"==== {row['depotFile']} ====")
    diff = "\n".join(parts)
    result = {"diff": diff[:MAX_DIFF_CHARS], "truncated": len(diff) > MAX_DIFF_CHARS}
    if warned:
        result["warning"] = "Perforce reported a diff warning. Check that the file has a synced revision."
    return result


@server.tool()
def p4_edit(
    path: Annotated[str, Field(description="File path relative to the open project directory.")],
    change: ChangeNumber | None = None,
) -> dict:
    """Open one existing file for edit in a pending changelist."""
    client, user, _ = workspace()
    spec = local_file(path, client)
    args = ["edit"]
    if change is not None:
        require_pending(change, client, user)
        args.extend(("-c", str(change)))
    run_p4(*args, spec, client=client)
    record = opened_record(spec, client)
    if record.get("action") != "edit":
        raise ToolError("Perforce did not confirm the file was opened for edit. Inspect the opened files.")
    opened_change = record.get("change")
    if not isinstance(opened_change, str) or not opened_change:
        raise ToolError("Perforce did not confirm the changelist. Inspect the opened files before retrying.")
    if change is not None and opened_change != str(change):
        raise ToolError("The file is opened in a different changelist. Use p4_move_to_change to move it explicitly.")
    return {"path": path, "change": opened_change, "opened": True}


@server.tool()
def p4_create_change(description: Annotated[str, Field(min_length=1, max_length=1000)]) -> dict:
    """Create an empty pending changelist for the current Perforce workspace."""
    client, user, _ = workspace()
    text = description.strip()
    if not text or any(ord(char) < 32 and char not in "\t\n\r" for char in text):
        raise ToolError("Provide a nonempty changelist description using plain text.")
    form = {
        "Change": "new",
        "Client": client,
        "User": user,
        "Description": text,
        "Files": "",
    }
    rows = run_p4("change", "-i", client=client, form=form)
    for row in rows:
        match = re.search(r"\bChange (\d+) created\b", row.get("data") or "")
        if match:
            return {"change": int(match.group(1))}
    raise ToolError("Perforce did not return the new changelist number. List pending changelists before retrying.")


@server.tool()
def p4_move_to_change(
    path: Annotated[str, Field(description="Opened file path relative to the open project directory.")],
    change: ChangeNumber,
) -> dict:
    """Move one opened file to a pending changelist in the current workspace."""
    client, user, _ = workspace()
    spec = local_file(path, client, needs_file=False)
    require_pending(change, client, user)
    run_p4("reopen", "-c", str(change), spec, client=client)
    if opened_record(spec, client).get("change") != str(change):
        raise ToolError("Perforce did not confirm the move. Inspect the opened files.")
    return {"path": path, "change": change, "moved": True}


if __name__ == "__main__":
    project = project_directory(sys.argv)
    server.run(transport="stdio")
