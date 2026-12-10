"""TUI (Textual) da Agentic Software Factory (ASF).

Chat com o LLM do chat.iaedu.pt: cada Issue submetida cria uma execução na
sidebar, abre um ``thread_id`` novo e faz streaming da resposta para o chat.

Teclas: Enter submete, Ctrl+Q sai.
"""

from __future__ import annotations

import threading
from typing import Any

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Footer, Header, Input, Label, ListItem, ListView, Static

from asf.agents.flow import run_flow
from asf.core.state import ASFState, load_store
from asf.llm import LLMClient

#: Estilo Rich das respostas do LLM. Trocar para "grey70" para cinza.
REPLY_STYLE = "white"

#: Segundos à espera de um ``y``/``n`` antes de considerar recusado.
APPROVAL_TIMEOUT = 300.0


class ChatLog(Static):
    """Chat/log: linhas como texto literal e uma linha em streaming.

    O conteúdo é guardado em ``Text`` (Rich) para que nada seja interpretado
    como markup — as respostas do LLM podem conter ``[...]`` arbitrários.
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__("", **kwargs)
        self._lines: list[Text] = []
        self._streaming = False

    def append(self, text: str = "", style: str = "") -> None:
        self._lines.append(Text(text, style=style))
        self._streaming = False
        self._refresh()

    def stream(self, delta: str, style: str = REPLY_STYLE) -> None:
        """Acrescenta texto literal à linha em streaming."""
        if not self._streaming:
            self._lines.append(Text(style=style))
            self._streaming = True
        self._lines[-1].append(delta)
        self._refresh()

    def _refresh(self) -> None:
        scroll = self.parent
        at_bottom = isinstance(scroll, VerticalScroll) and scroll.is_vertical_scroll_end
        content = Text()
        for index, line in enumerate(self._lines):
            if index:
                content.append("\n")
            content.append_text(line)
        self.update(content)
        if at_bottom and isinstance(scroll, VerticalScroll):
            scroll.scroll_end(animate=False)


class ExecutionList(ListView):
    """Lista de execuções na sidebar."""

    def add_execution(self, execution_id: str, issue: str) -> None:
        label = Text(execution_id, style="bold")
        label.append("\n")
        label.append(issue[:40])
        self.append(ListItem(Label(label)))


class FlowUI:
    """Adaptador entre o fluxo (worker thread) e o chat da TUI."""

    def __init__(self, app: ASFApp, chat: ChatLog) -> None:
        self.app = app
        self.chat = chat

    def say(self, text: str = "", style: str = "") -> None:
        self.app.call_from_thread(self.chat.append, text, style)

    def stream(self, delta: str) -> None:
        self.app.call_from_thread(self.chat.stream, delta)

    def approve(self, question: str) -> bool:
        self.app.call_from_thread(self.chat.append, f"{question} (y/n)", "bold yellow")
        approved = self.app.wait_approval()
        if self.app.approval_timed_out:
            self.say(
                f"Sem resposta em {APPROVAL_TIMEOUT:.0f}s; aprovação considerada recusada.",
                "bold red",
            )
        return approved

    def finish(self, state: ASFState) -> None:
        self.chat.append()
        self.chat.append(
            f"execution_id: {state.execution_id} | estado: {state.status}", "dim"
        )
        self.chat.append()


class ASFApp(App):
    """Aplicação TUI da Agentic Software Factory."""

    TITLE = "ASF — Agentic Software Factory"
    SUB_TITLE = "Protótipo v0.1.0"

    CSS = """
    Screen { background: $surface; }
    #sidebar { width: 32; height: 100%; border: solid $primary; padding: 1; }
    #main { height: 1fr; padding: 1; }
    #chat-scroll {
        height: 1fr; padding: 0 1; background: $panel; color: $text;
        scrollbar-size-vertical: 1;
    }
    #chat { height: auto; }
    #chat-input { height: 3; margin-top: 1; border: solid $primary; }
    """

    BINDINGS = [Binding("ctrl+q", "quit", "Sair")]

    def __init__(self) -> None:
        super().__init__()
        self._approval_event = threading.Event()
        self._approval_answer = False
        self._awaiting_approval = False
        self._approval_timed_out = False

    @property
    def approval_timed_out(self) -> bool:
        return self._approval_timed_out

    def wait_approval(self, timeout: float = APPROVAL_TIMEOUT) -> bool:
        """Bloqueia a worker até o utilizador responder ``y``/``n``."""
        self._approval_answer = False
        self._approval_timed_out = False
        self._awaiting_approval = True
        self._approval_event.clear()
        answered = self._approval_event.wait(timeout)
        self._awaiting_approval = False
        self._approval_timed_out = not answered
        return answered and self._approval_answer

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal():
            with Vertical(id="sidebar"):
                yield Label("[b]EXECUÇÕES[/b]")
                yield ExecutionList()
            with Vertical(id="main"):
                yield VerticalScroll(ChatLog(id="chat"), id="chat-scroll")
                yield Input(placeholder="Submeta uma Issue ou User Story...", id="chat-input")
        yield Footer()

    def on_mount(self) -> None:
        chat = self.query_one("#chat", ChatLog)
        chat.append("Bem-vindo à Agentic Software Factory!", "bold")
        chat.append("Submeta uma Issue ou User Story para falar com o LLM.", "dim")
        chat.append()

        state = load_store()
        exec_list = self.query_one(ExecutionList)
        for execution_id, data in state.get("executions", {}).items():
            exec_list.add_execution(execution_id, data.get("issue", ""))

        self.query_one("#chat-input", Input).focus()

    @on(Input.Submitted, "#chat-input")
    def submit_issue(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        event.input.value = ""
        if not text:
            return

        chat = self.query_one("#chat", ChatLog)
        if self._awaiting_approval:
            answer = text.lower()
            if answer not in {"y", "n"}:
                chat.append("Responda y (sim) ou n (não).", "yellow")
                return
            self._approval_answer = answer == "y"
            self._awaiting_approval = False
            self._approval_event.set()
            return

        chat.append(f"> {text}", "bold yellow")
        chat.append()

        client = LLMClient()
        if not client.configured:
            chat.append("❌ ASF_LLM_API_KEY não definida no .env", "bold red")
            return

        state = load_store()
        execution_id = f"exec-{len(state.get('executions', {})) + 1:04d}"
        thread_id = client.new_thread()
        execution = ASFState(
            execution_id=execution_id,
            issue=text,
            status="running",
            thread_id=thread_id,
            current_agent="Orchestrator",
        )
        execution.log("issue_received", execution_id=execution_id, issue=text)
        execution.save()

        self.query_one(ExecutionList).add_execution(execution_id, text)
        self._run_flow(execution, client, FlowUI(self, chat))

    @work(thread=True)
    def _run_flow(self, execution: ASFState, client: LLMClient, ui: FlowUI) -> None:
        """Corre o fluxo numa thread; o chat é atualizado pelo adaptador."""
        try:
            run_flow(execution, client, ui)
        except Exception as exc:  # noqa: BLE001 - a TUI não pode rebentar
            self.call_from_thread(ui.say, f"❌ {type(exc).__name__}: {exc}", "bold red")
        self.call_from_thread(ui.finish, execution)


def main() -> None:
    ASFApp().run()


if __name__ == "__main__":
    main()
