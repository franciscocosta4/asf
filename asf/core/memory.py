"""Memória durável de um repositório (``memory.md``).

A memória vive na raiz do repositório-alvo, em texto simples e versionado.
O agente lê-a no arranque do fluxo; a escrita é sempre uma linha por entrada.
"""

from __future__ import annotations

from pathlib import Path

#: Ficheiro de memória na raiz do repositório.
MEMORY_FILE = "memory.md"

#: Categorias fixas, pela ordem em que aparecem no ficheiro.
CATEGORIES = ("repo_fact", "failed_approach", "docs", "generated_file", "convention")

#: Conteúdo inicial de um ``memory.md`` que ainda não exista.
TEMPLATE = """# Memória do projeto

## repo_fact

## failed_approach

## docs

## generated_file

## convention
"""


def _path(root: str | Path) -> Path:
    return Path(root) / MEMORY_FILE


def _clean(text: str) -> str:
    """Normaliza uma entrada para uma única linha."""
    return " ".join((text or "").split())


def load(root: str | Path) -> dict[str, list[str]]:
    """Lê as entradas por categoria; devolve sempre todas as categorias."""
    memory: dict[str, list[str]] = {category: [] for category in CATEGORIES}
    path = _path(root)
    if not path.exists():
        return memory

    current: str | None = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("## "):
            name = line[3:].strip()
            current = name if name in memory else None
            continue
        if current and line.startswith("- "):
            text = _clean(line[2:])
            if text:
                memory[current].append(text)
    return memory


def render(memory: dict[str, list[str]], limit: int = 5) -> str:
    """Texto para o prompt: até ``limit`` entradas por categoria.

    Como o ficheiro é append-only, as entradas mais recentes são as últimas.
    Categorias vazias não entram.
    """
    blocks: list[str] = []
    for category in CATEGORIES:
        entries = memory.get(category, [])[-limit:] if limit > 0 else []
        entries = [text for text in (_clean(entry) for entry in entries) if text]
        if entries:
            blocks.append("\n".join([f"## {category}", *(f"- {text}" for text in entries)]))
    return "\n\n".join(blocks)


def add(root: str | Path, category: str, text: str) -> None:
    """Acrescenta uma entrada à secção certa, preservando o resto do ficheiro.

    Cria o ``memory.md`` a partir do template se ainda não existir. Duplicados
    case-insensitive são ignorados. Categoria ou texto inválidos dão
    ``ValueError``.
    """
    if category not in CATEGORIES:
        raise ValueError(f"categoria desconhecida: {category}")
    text = _clean(text)
    if not text:
        raise ValueError("entrada vazia")

    memory = load(root)
    if text.lower() in {entry.lower() for entry in memory[category]}:
        return

    path = _path(root)
    if not path.exists():
        path.write_text(TEMPLATE, encoding="utf-8")

    lines = path.read_text(encoding="utf-8").splitlines()
    header = f"## {category}"
    start = next(
        (index for index, line in enumerate(lines) if line.strip() == header), None
    )
    if start is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend([header, f"- {text}", ""])
    else:
        end = start + 1
        while end < len(lines) and not lines[end].strip().startswith("## "):
            end += 1
        insert_at = start + 1
        for index in range(start + 1, end):
            if lines[index].strip().startswith("- "):
                insert_at = index + 1
        lines.insert(insert_at, f"- {text}")

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
