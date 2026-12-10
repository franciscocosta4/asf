# Mock Repo — projeto-alvo do protótipo

Repositório de demonstração da Agentic Software Factory (ASF). É este o
repositório que as tools leem, alteram e testam; o código da ASF não é tocado.

## Conteúdo

- `app/service.py` — funções de preço usadas nos testes.
- `tests/test_service.py` — testes com `pytest`.
- `memory.md` — memória do projeto, editável à mão.
- `static/welcome.html` — página de boas-vindas em HTML puro para o blog do António.

## Testes

A partir desta pasta:

```bash
python -m pytest -q
```

## Git

O `create_patch` aplica diffs com `git apply`, que funciona nesta pasta mesmo
sem repositório Git. Para `git status` e `git diff` funcionarem, corre uma vez:

```bash
git init
git add .
git commit -m "estado inicial do mock_repo"
```
