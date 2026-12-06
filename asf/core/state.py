"""Estado partilhado da Agentic Software Factory (ASF).

Guarda o estado de uma execução (``ASFState``) e persiste-o em
``.asf_state.json``, no formato ``{"executions": {...}, "audit": {...}}``
que a TUI já lê.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

#: Ficheiro de estado na raiz do projeto (gitignored).
STATE_FILE = Path(__file__).resolve().parents[2] / ".asf_state.json"

#: Limite por campo no ``brief()``: o prompt não deve levar o estado inteiro.
BRIEF_LIMIT = 800


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read_store(path: Path) -> dict[str, Any]:
    """Lê o ficheiro de estado; se ainda não existir, devolve a estrutura vazia."""
    if not path.exists():
        return {"executions": {}, "audit": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def load_store(path: Path = STATE_FILE) -> dict[str, Any]:
    """Lê o ficheiro completo: execuções e audit."""
    return _read_store(Path(path))


def _write_store(store: dict[str, Any], path: Path) -> None:
    path.write_text(
        json.dumps(store, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )


def _format(value: Any) -> str:
    """Passa um valor do estado a texto de uma linha para o prompt."""
    if value is None or value == "" or value == {} or value == []:
        return ""
    if isinstance(value, str):
        text = value.strip()
    else:
        text = json.dumps(value, ensure_ascii=False, default=str)
    text = " ".join(text.split())
    if len(text) > BRIEF_LIMIT:
        text = text[: BRIEF_LIMIT - 1].rstrip() + "…"
    return text


@dataclass
class ASFState:
    execution_id: str
    issue: str
    status: str
    thread_id: str
    current_agent: str
    requirements: str = ""
    plan: dict = field(default_factory=dict)
    change_set: str = ""
    command_log: list[dict] = field(default_factory=list)
    test_results: dict = field(default_factory=dict)
    security_results: dict = field(default_factory=dict)
    coverage: dict = field(default_factory=dict)
    approval: dict = field(default_factory=dict)
    retry_count: int = 0
    audit: list[dict] = field(default_factory=list)
    failure_reason: str | None = None

    def log(self, event: str, **campos: Any) -> dict[str, Any]:
        """Regista um evento no audit e devolve o registo criado.

        O timestamp entra aqui, para nenhum evento ficar sem hora.
        """
        entry = {"ts": _utc_now(), "event": event, **campos}
        self.audit.append(entry)
        return entry

    def save(self, path: Path = STATE_FILE) -> None:
        """Grava esta execução no ficheiro, sem tocar nas outras.

        O audit fica à parte, na chave ``audit``, que é onde a TUI o procura.
        """
        path = Path(path)
        store = _read_store(path)
        data = asdict(self)
        audit = data.pop("audit")
        store.setdefault("executions", {})[self.execution_id] = data
        store.setdefault("audit", {})[self.execution_id] = audit
        _write_store(store, path)

    @classmethod
    def load(cls, execution_id: str, path: Path = STATE_FILE) -> ASFState:
        """Reconstrói uma execução a partir do ficheiro.

        Lança ``KeyError`` se a execução não existir.
        """
        store = _read_store(Path(path))
        data = dict(store.get("executions", {})[execution_id])
        data["execution_id"] = execution_id
        data["audit"] = store.get("audit", {}).get(execution_id, [])
        # Execuções antigas podem não ter estes campos.
        data.setdefault("status", "received")
        data.setdefault("thread_id", "")
        data.setdefault("current_agent", "Orchestrator")
        known = {f.name for f in fields(cls)}
        return cls(**{key: value for key, value in data.items() if key in known})

    def brief(self) -> str:
        """Resumo do estado para os prompts dos agentes.

        Os campos longos são cortados; o agente não precisa de receber o
        estado todo.
        """
        lines = [
            f"Execução: {self.execution_id}",
            f"Issue: {_format(self.issue)}",
            (
                f"Estado: {self.status} | Agente: {self.current_agent} "
                f"| Retry: {self.retry_count}"
            ),
        ]
        for label, value in (
            ("Rota", self.plan.get("route")),
            ("Design", self.plan.get("design")),
            ("Requisitos", self.requirements),
            ("ChangeSet", self.change_set),
            ("Testes", self.test_results),
            ("Segurança", self.security_results),
            ("Cobertura", self.coverage),
            ("Falha", self.failure_reason),
        ):
            text = _format(value)
            if text:
                lines.append(f"{label}: {text}")
        return "\n".join(lines)
