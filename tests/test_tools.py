"""Testes das tools, sem LLM."""

from __future__ import annotations

import pathlib
import subprocess

import pytest

from asf.core.state import ASFState
from asf.core.tools import ToolRejected, create_patch, exec_terminal, read_repo

NOVO_FICHEIRO = """diff --git a/login.html b/login.html
new file mode 100644
index 0000000..1f9a7a1
--- /dev/null
+++ b/login.html
@@ -0,0 +1,2 @@
+<html>
+</html>
"""


def _state() -> ASFState:
    return ASFState(
        execution_id="exec-0001",
        issue="criar login.html",
        status="running",
        thread_id="sb-test",
        current_agent="Developer",
    )


@pytest.fixture
def repo_dentro_de_git(tmp_path: pathlib.Path) -> pathlib.Path:
    """``root`` aninhado numa work tree, como o ``mock_repo`` no repositório ASF."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    root = tmp_path / "mock"
    root.mkdir()
    (root / "app.py").write_text("valor = 1\n", encoding="utf-8")
    return root


def test_create_patch_cria_ficheiro_dentro_de_work_tree(
    repo_dentro_de_git: pathlib.Path,
) -> None:
    root = repo_dentro_de_git
    resultado = create_patch(_state(), NOVO_FICHEIRO, ui=lambda _: True, root=root)

    assert (root / "login.html").is_file()
    assert "aplicado" in resultado


def test_create_patch_recusa_patch_invalido(repo_dentro_de_git: pathlib.Path) -> None:
    diff = """--- a/nao_existe.py
+++ b/nao_existe.py
@@ -1 +1 @@
-x
+y
"""
    with pytest.raises(ToolRejected):
        create_patch(_state(), diff, ui=lambda _: True, root=repo_dentro_de_git)


def test_exec_terminal_bloqueia_destrutivo(tmp_path: pathlib.Path) -> None:
    with pytest.raises(ToolRejected):
        exec_terminal(_state(), "rm -rf .", ui=lambda _: True, root=tmp_path)


def test_exec_terminal_recusa_encadeamento_e_paths_absolutos(
    tmp_path: pathlib.Path,
) -> None:
    for comando in ("pytest && rm -rf .", "pytest; rm -rf .", "pytest > out.txt", "cat /etc/passwd"):
        with pytest.raises(ToolRejected):
            exec_terminal(_state(), comando, ui=lambda _: True, root=tmp_path)


def test_create_patch_recusa_path_fora_do_repo(tmp_path: pathlib.Path) -> None:
    diff = "--- a/../fora.txt\n+++ b/../fora.txt\n@@ -1 +1 @@\n-x\n+y\n"
    with pytest.raises(ToolRejected):
        create_patch(_state(), diff, ui=lambda _: True, root=tmp_path)


def test_read_repo_recusa_path_fora_do_repo(tmp_path: pathlib.Path) -> None:
    for caminho in ("../etc/passwd", "/etc/passwd"):
        with pytest.raises(ToolRejected):
            read_repo(tmp_path, caminho)
