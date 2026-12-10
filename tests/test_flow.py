"""Testes do fluxo (sem TUI e sem LLM reais)."""

from __future__ import annotations

import pathlib

import pytest

from asf.agents.flow import MAX_RETRIES, run_flow
from asf.core.state import ASFState
from asf.llm.client import LLMError

TEMPLATE = """# Memória do projeto

## repo_fact

## failed_approach

## docs

## generated_file

## convention
"""

PATCH = """```diff
--- a/app/service.py
+++ b/app/service.py
@@ -1 +1 @@
-{old}
+{new}
```"""

FAILING_TEST = """```bash
python -c 1/0
```"""

OK_TEST = """```bash
python -c print(1)
```"""


class FakeClient:
    """Devolve respostas guionadas; uma exceção é levantada tal como está."""

    def __init__(self, responses: list[object]) -> None:
        self.responses = list(responses)
        self.prompts: list[str] = []

    def stream(self, message: str, thread_id: str | None = None):
        self.prompts.append(message)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        yield {"type": "token", "content": response}
        yield {"type": "done", "content": "run"}


class FakeUI:
    """UI guionada: sem TUI, aprovações dadas por uma lista."""

    def __init__(self, answers: list[bool] | None = None) -> None:
        self.answers = list(answers or [])
        self.said: list[str] = []
        self.questions: list[str] = []

    def say(self, text: str = "", style: str = "") -> None:
        self.said.append(text)

    def stream(self, delta: str) -> None:
        pass

    def approve(self, question: str) -> bool:
        self.questions.append(question)
        return self.answers.pop(0) if self.answers else True


@pytest.fixture
def repo(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> pathlib.Path:
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "service.py").write_text("valor = 1\n", encoding="utf-8")
    (tmp_path / "README.md").write_text(
        "# Projeto mock\n\n## Secção real\nconteudo real do README\n", encoding="utf-8"
    )
    (tmp_path / "memory.md").write_text(TEMPLATE, encoding="utf-8")
    monkeypatch.setattr(ASFState, "save", lambda self, path=None: None)
    return tmp_path


def _state() -> ASFState:
    return ASFState(
        execution_id="exec-0001",
        issue="corrigir o cálculo",
        status="running",
        thread_id="sb-test",
        current_agent="Orchestrator",
    )


def _happy_responses() -> list[str]:
    return [
        "Rota: bug, com política de retry.",
        "1. Corrigir o cálculo.\nAmbiguidade: nenhuma.",
        "Plano: editar app/service.py.",
        PATCH.format(old="valor = 1", new="valor = 2"),
        OK_TEST + "\nCobre o cálculo.",
        "VEREDICTO: OK\nSem achados.",
        "COBERTURA: OK\nMEMORIA: repo_fact: usa PostgreSQL, não MySQL.",
    ]


def test_happy_path_grava_estado_patch_e_memoria(repo: pathlib.Path) -> None:
    client = FakeClient(_happy_responses())
    ui = FakeUI()
    state = run_flow(_state(), client, ui, root=repo)

    assert state.status == "done"
    assert (repo / "app" / "service.py").read_text(encoding="utf-8") == "valor = 2\n"
    assert "usa PostgreSQL" in (repo / "memory.md").read_text(encoding="utf-8")
    assert len(client.prompts) == 7

    events = [entry["event"] for entry in state.audit]
    for event in (
        "route_defined",
        "requirements_ready",
        "plan_ready",
        "patch_proposed",
        "tests_ok",
        "security_ok",
        "coverage_ok",
        "memory_updated",
        "execution_completed",
    ):
        assert event in events, event
    assert state.test_results["ok"] is True
    assert state.security_results["findings"] is False
    assert len(ui.questions) == 4  # patch, comando, memória, aprovação final


def test_retry_local_repete_o_passo(repo: pathlib.Path) -> None:
    responses = [LLMError("timeout"), *_happy_responses()]
    state = run_flow(_state(), FakeClient(responses), FakeUI(), root=repo)

    assert state.status == "done"
    retries = [e for e in state.audit if e["event"] == "retry"]
    assert len(retries) == 1 and retries[0]["attempt"] == 1


def test_replan_volta_ao_developer(repo: pathlib.Path) -> None:
    responses = [
        *_happy_responses()[:4],
        FAILING_TEST,
        "VEREDICTO: OK\nSem achados.",
        "COBERTURA: OK",
        PATCH.format(old="valor = 2", new="valor = 3"),
        OK_TEST,
        "VEREDICTO: OK\nSem achados.",
        "COBERTURA: OK",
    ]
    state = run_flow(_state(), FakeClient(responses), FakeUI(), root=repo)

    assert state.status == "done"
    assert state.retry_count == 1
    assert (repo / "app" / "service.py").read_text(encoding="utf-8") == "valor = 3\n"
    events = [entry["event"] for entry in state.audit]
    assert "tests_failed" in events and "replan" in events


def test_escalation_permite_uma_volta_extra(repo: pathlib.Path) -> None:
    responses = [*_happy_responses()[:3]]
    for ciclo in range(MAX_RETRIES + 1):
        responses += [
            PATCH.format(old=f"valor = {ciclo + 1}", new=f"valor = {ciclo + 2}"),
            FAILING_TEST,
            "VEREDICTO: OK",
            "COBERTURA: OK",
        ]
    state = run_flow(_state(), FakeClient(responses), FakeUI(), root=repo)

    assert state.retry_count == MAX_RETRIES + 1
    assert state.status == "escalated"
    events = [entry["event"] for entry in state.audit]
    assert events.count("escalated") == 2


def test_aprovacao_final_rejeitada_aborta(repo: pathlib.Path) -> None:
    ui = FakeUI([True, True, True, False])  # patch, comando, memória, aprovação final
    state = run_flow(_state(), FakeClient(_happy_responses()), ui, root=repo)

    assert state.status == "aborted"
    assert state.approval == {"action": "finish", "approved": False}


def test_patch_invalido_volta_ao_developer(repo: pathlib.Path) -> None:
    diff = """```diff
--- a/nao_existe.py
+++ b/nao_existe.py
@@ -1 +1 @@
-x
+y
```"""
    responses = [
        *_happy_responses()[:3],
        diff,
        PATCH.format(old="valor = 1", new="valor = 2"),
        OK_TEST,
        "VEREDICTO: OK",
        "COBERTURA: OK",
    ]
    state = run_flow(_state(), FakeClient(responses), FakeUI(), root=repo)

    assert state.status == "done"
    assert state.retry_count == 1
    assert (repo / "app" / "service.py").read_text(encoding="utf-8") == "valor = 2\n"
    replans = [e for e in state.audit if e["event"] == "replan"]
    assert replans and replans[0]["reasons"] == ["patch rejeitado"]
    assert "tool_rejected" in [e["event"] for e in state.audit]
    assert "execution_failed" not in [e["event"] for e in state.audit]


def test_prompt_do_developer_inclui_conteudo_real(repo: pathlib.Path) -> None:
    responses = [
        "Rota: docs.",
        "1. Atualizar a documentação.",
        "Plano: atualizar README.md.",
        PATCH.format(old="valor = 1", new="valor = 2"),
        OK_TEST,
        "VEREDICTO: OK",
        "COBERTURA: OK",
    ]
    client = FakeClient(responses)
    run_flow(_state(), client, FakeUI(), root=repo)

    assert "conteudo real do README" in client.prompts[3]
    assert "Ficheiro README.md" in client.prompts[3]


def test_command_ignora_comentarios() -> None:
    from asf.agents.flow import _command

    texto = "```bash\n# Comando para executar os testes\npytest tests/\n```"
    assert _command(texto) == "pytest tests/"
    assert _command("```bash\n# só comentário\n```") is None
