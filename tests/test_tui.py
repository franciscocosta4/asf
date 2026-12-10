"""Testes da TUI sem terminal."""

from __future__ import annotations

import asyncio

from asf.tui import ASFApp, APPROVAL_TIMEOUT


def test_wait_approval_expira_sem_resposta() -> None:
    async def run():
        app = ASFApp()
        async with app.run_test():
            approved = app.wait_approval(timeout=0.01)
            return approved, app.approval_timed_out

    approved, timed_out = asyncio.run(run())
    assert approved is False
    assert timed_out is True


def test_timeout_de_aprovacao_e_300s() -> None:
    assert APPROVAL_TIMEOUT == 300.0
