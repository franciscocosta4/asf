"""Ferramentas dos agentes da Agentic Software Factory (ASF).

Cada função é uma tool. ``call_tool`` verifica a matriz de permissões, executa
e deixa o registo no audit. ``exec_terminal`` e ``create_patch`` pedem
aprovação humana antes de mexer no repositório.
"""

from __future__ import annotations

import inspect
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from asf.core.state import ASFState

#: Repositório-alvo do protótipo.
REPO_ROOT = Path(__file__).resolve().parents[2] / "mock_repo"

TIMEOUT = 30
MAX_OUTPUT = 4000
MAX_ENTRIES = 300
MAX_FILE_BYTES = 50_000

SKIP_DIRS = {".git", ".venv", "__pycache__", "node_modules", ".pytest_cache"}

#: Metacaracteres que não entram num comando.
META_CHARS = (";", "&&", "||", "|", ">", "<", "`", "$(")


class ToolRejected(Exception):
    """Pedido recusado pela validação da tool."""


def _root(root: str | Path | None) -> Path:
    path = Path(root) if root else REPO_ROOT
    path = path.resolve()
    if not path.is_dir():
        raise ToolRejected(f"repositório não encontrado: {path}")
    return path


def _approve(ui: Any, pergunta: str) -> bool:
    if ui is None:
        raise ToolRejected("é precisa aprovação humana, mas não há UI ligada")
    fn = ui if callable(ui) else getattr(ui, "approve", None)
    if fn is None:
        raise ToolRejected("a UI não tem approve()")
    return bool(fn(pergunta))


def _truncate(text: str, limit: int = MAX_OUTPUT) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 20].rstrip() + "\n… (saída truncada)"


def _tokens(comando: str) -> list[str]:
    """Divide o comando e recusa encadeamentos, caminhos absolutos e ``..``."""
    comando = (comando or "").strip()
    if not comando:
        raise ToolRejected("comando vazio")
    for meta in META_CHARS:
        if meta in comando:
            raise ToolRejected(f"comando com encadeamento/redirecionamento: {meta}")

    tokens = shlex.split(comando, posix=False)
    tokens = [
        token[1:-1]
        if len(token) >= 2 and token[0] == token[-1] and token[0] in "\"'"
        else token
        for token in tokens
    ]
    for token in tokens:
        if token == ".." or token.startswith(("../", "..\\")):
            raise ToolRejected(f"caminho fora do repositório: {token}")
        if Path(token).is_absolute():
            raise ToolRejected(f"caminho absoluto não permitido: {token}")
    return tokens


def _is_destructive(tokens: list[str], comando: str) -> bool:
    head = tokens[0].lower()
    if head in {"rm", "rmdir", "rd", "del"}:
        return True
    if head == "git" and len(tokens) > 1 and tokens[1].lower() == "reset":
        return True
    return "drop table" in comando.lower()


def _resolve(tokens: list[str]) -> list[str]:
    """Usa o Python do venv em vez do que estiver no PATH."""
    head = tokens[0].lower()
    if head == "python":
        return [sys.executable, *tokens[1:]]
    if head == "pytest":
        return [sys.executable, "-m", "pytest", *tokens[1:]]
    return tokens


def _run(tokens: list[str], root: Path, timeout: int) -> tuple[int, str]:
    resolved = _resolve(tokens)
    if shutil.which(resolved[0]) is None:
        raise ToolRejected(f"executável não encontrado: {resolved[0]}")
    try:
        proc = subprocess.run(
            resolved,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=timeout,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ToolRejected(f"comando excedeu {timeout}s") from exc
    except OSError as exc:
        raise ToolRejected(f"falha ao executar: {exc}") from exc
    output = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, _truncate(output)


def _check_diff_paths(diff: str) -> None:
    for line in diff.splitlines():
        if not line.startswith(("+++ ", "--- ")):
            continue
        path = line[4:].split("\t")[0].strip()
        if path == "/dev/null":
            continue
        if path.startswith(("a/", "b/")):
            path = path[2:]
        if Path(path).is_absolute() or ".." in Path(path).parts:
            raise ToolRejected(f"caminho fora do repositório no diff: {path}")


def _read_file(path: Path) -> str:
    """Lê um ficheiro de texto, com limite e sem binários."""
    with path.open("rb") as handle:
        data = handle.read(MAX_FILE_BYTES + 1)
    if b"\x00" in data:
        raise ToolRejected(f"ficheiro binário: {path.name}")
    truncated = len(data) > MAX_FILE_BYTES
    text = data[:MAX_FILE_BYTES].decode("utf-8", errors="replace")
    if truncated:
        text = text.rstrip() + "\n… (conteúdo truncado)"
    return text


def _git_apply(root: Path, patch_file: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Corre ``git apply`` sem descobrir repositórios acima de ``root``.

    Sem o ceiling, um ``root`` dentro de outra work tree faz o git interpretar
    os caminhos a partir dessa raiz e ignorar (com sucesso) os ficheiros de
    fora do subdiretório.
    """
    env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(root.parent)}
    return subprocess.run(
        ["git", "apply", *args, str(patch_file)],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
        env=env,
    )


def read_repo(root: str | Path | None = None, path: str | None = None) -> str:
    """Árvore do repositório ou conteúdo de um ficheiro.

    Sem ``path`` devolve a árvore; se ``path`` for um ficheiro, devolve o
    conteúdo, limitado para não encher o prompt.
    """
    root = _root(root)
    target = root
    if path:
        target = (root / path).resolve()
        if not target.is_relative_to(root):
            raise ToolRejected(f"caminho fora do repositório: {path}")
        if not target.exists():
            raise ToolRejected(f"caminho não encontrado: {path}")
    if target.is_file():
        return _read_file(target)

    lines: list[str] = []
    for current, dirs, files in os.walk(target):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        rel_dir = Path(current).relative_to(root)
        prefix = "" if rel_dir == Path(".") else rel_dir.as_posix() + "/"
        for name in sorted(files):
            lines.append(prefix + name)
            if len(lines) >= MAX_ENTRIES:
                lines.append("… (lista truncada)")
                return "\n".join(lines)
        for name in dirs:
            lines.append(prefix + name + "/")
            if len(lines) >= MAX_ENTRIES:
                lines.append("… (lista truncada)")
                return "\n".join(lines)
    return "\n".join(lines) if lines else "Repositório vazio."


def create_patch(
    state: ASFState,
    diff: str,
    ui: Any = None,
    root: str | Path | None = None,
) -> str:
    """Aplica ao repositório o diff que o Developer produziu, após aprovação."""
    root = _root(root)
    diff = (diff or "").strip()
    if not diff:
        raise ToolRejected("ChangeSet vazio")
    _check_diff_paths(diff)

    state.log("patch_proposed", agent="Developer", lines=len(diff.splitlines()))
    if not _approve(ui, "Aplicar o ChangeSet ao repositório?"):
        state.log("approval_rejected", agent="Developer", action="create_patch")
        state.approval = {"action": "create_patch", "approved": False}
        return "ChangeSet não aplicado: rejeitado pelo utilizador."
    state.log("approval_granted", agent="Developer", action="create_patch")
    state.approval = {"action": "create_patch", "approved": True}

    patch_file: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", suffix=".patch", delete=False, encoding="utf-8"
        ) as handle:
            handle.write(diff + "\n")
            patch_file = Path(handle.name)

        check = _git_apply(root, patch_file, "--check")
        detail = check.stderr + check.stdout
        if "Skipped patch" in detail:
            reason = _truncate(detail)
            state.log("failed", agent="Developer", action="create_patch", reason=reason)
            raise ToolRejected(f"git apply ignorou o patch: {reason}")
        if check.returncode != 0:
            reason = _truncate(detail)
            state.log("failed", agent="Developer", action="create_patch", reason=reason)
            raise ToolRejected(f"git apply --check falhou: {reason}")

        apply = _git_apply(root, patch_file)
        detail = apply.stderr + apply.stdout
        if "Skipped patch" in detail:
            reason = _truncate(detail)
            state.log("failed", agent="Developer", action="create_patch", reason=reason)
            raise ToolRejected(f"git apply ignorou o patch: {reason}")
        if apply.returncode != 0:
            reason = _truncate(detail)
            state.log("failed", agent="Developer", action="create_patch", reason=reason)
            raise ToolRejected(f"git apply falhou: {reason}")
    finally:
        if patch_file is not None:
            patch_file.unlink(missing_ok=True)

    state.change_set = diff
    state.log("executed", agent="Developer", action="create_patch")
    return "ChangeSet aplicado ao repositório."


def exec_terminal(
    state: ASFState,
    comando: str,
    ui: Any = None,
    root: str | Path | None = None,
    agent: str = "Developer",
) -> str:
    """Corre um comando arbitrário, sempre com aprovação humana.

    Sem allowlist: a decisão passa para o utilizador. O bloqueio de
    destrutivos e a validação de forma continuam a evitar os casos óbvios.
    """
    root = _root(root)
    tokens = _tokens(comando)
    if _is_destructive(tokens, comando):
        raise ToolRejected(f"comando destrutivo bloqueado: {comando}")

    if not _approve(ui, f"Executar `{comando}` em {root.name}?"):
        state.log("approval_rejected", agent=agent, command=comando)
        state.approval = {"command": comando, "approved": False}
        return "Comando não aprovado pelo utilizador."
    state.log("approval_granted", agent=agent, command=comando)
    state.approval = {"command": comando, "approved": True}

    code, output = _run(tokens, root, TIMEOUT)
    state.command_log.append(
        {
            "agent": agent,
            "command": comando,
            "exit_code": code,
            "ok": code == 0,
            "output": output,
        }
    )
    state.log(
        "executed" if code == 0 else "failed",
        agent=agent,
        command=comando,
        exit_code=code,
        output=output,
    )
    status = "OK" if code == 0 else f"FALHOU (código {code})"
    return f"{status}: `{comando}`\n{output}".strip()


TOOLS: dict[str, Callable[..., str]] = {
    "read_repo": read_repo,
    "create_patch": create_patch,
    "exec_terminal": exec_terminal,
}

AGENT_TOOLS: dict[str, set[str]] = {
    "Orchestrator": set(),
    "Requirements and review": set(),
    "Architecture": {"read_repo", "exec_terminal"},
    "Developer": {"read_repo", "create_patch", "exec_terminal"},
    "Testing": {"read_repo", "exec_terminal"},
    "Security": {"read_repo"},
}


def _log_args(kwargs: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for key, value in kwargs.items():
        if key in {"ui", "state", "agent"}:
            continue
        if isinstance(value, str):
            clean[key] = _truncate(value, 200)
        elif isinstance(value, (int, float, bool)) or value is None:
            clean[key] = value
        else:
            clean[key] = str(value)
    return clean


def call_tool(
    state: ASFState,
    agent: str,
    name: str,
    ui: Any = None,
    root: str | Path | None = None,
    **kwargs: Any,
) -> str:
    """Valida a permissão, executa a tool e devolve texto para o prompt."""
    if agent not in AGENT_TOOLS:
        raise ValueError(f"agente desconhecido: {agent}")
    if name not in TOOLS:
        raise ValueError(f"tool desconhecida: {name}")
    if name not in AGENT_TOOLS[agent]:
        state.log("tool_denied", agent=agent, tool=name)
        raise PermissionError(f"{agent} não tem permissão para {name}")

    fn = TOOLS[name]
    params = inspect.signature(fn).parameters
    call_kwargs = dict(kwargs)
    if "state" in params:
        call_kwargs.setdefault("state", state)
    if "root" in params:
        call_kwargs.setdefault("root", root if root is not None else REPO_ROOT)
    if "ui" in params:
        call_kwargs.setdefault("ui", ui)
    if "agent" in params:
        call_kwargs["agent"] = agent

    start = time.perf_counter()
    try:
        result = fn(**call_kwargs)
    except ToolRejected as exc:
        duration = (time.perf_counter() - start) * 1000
        state.log(
            "tool_call",
            agent=agent,
            tool=name,
            args=_log_args(call_kwargs),
            duration_ms=round(duration, 1),
            ok=False,
            error=str(exc),
        )
        state.log("tool_rejected", agent=agent, tool=name, reason=str(exc))
        return f"REJEITADO: {exc}"
    except Exception as exc:
        duration = (time.perf_counter() - start) * 1000
        state.log(
            "tool_call",
            agent=agent,
            tool=name,
            args=_log_args(call_kwargs),
            duration_ms=round(duration, 1),
            ok=False,
            error=f"{type(exc).__name__}: {exc}",
        )
        raise

    duration = (time.perf_counter() - start) * 1000
    state.log(
        "tool_call",
        agent=agent,
        tool=name,
        args=_log_args(call_kwargs),
        duration_ms=round(duration, 1),
        ok=True,
    )
    return result
