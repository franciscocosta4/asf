# Avaliação Experimental — Caso Normal

> Parte da secção 8 (Avaliação Experimental) do relatório; tabelas em
> Markdown, para converter no Word.

A avaliação usa a vertical funcional do protótipo com o LLM real (`gpt-5.5`
via `chat.iaedu.pt`) sobre o repositório-alvo `mock_repo`. O caso normal foi
executado duas vezes: na TUI e numa repetição controlada com o mesmo
`run_flow()` e UI de aprovação automática, sobre uma cópia do repositório no
estado inicial. Tudo fica no `.asf_state.json`, com audit por execução.

## Desenho

| ID | Entrada | Resultado esperado | Registo |
|---|---|---|---|
| T1 | Issue: criar página *welcome* em HTML puro para o blog do António, em `mock_repo` | ChangeSet com o ficheiro, testes executados, memória gravada, `done` | `exec-0004` |
| T1b | mesma Issue, repositório reposto no estado inicial | mesmo comportamento, com variação observável | `eval-t1b` |

## Resultados

**T1 — `exec-0004`**

| Campo | Resultado |
|---|---|
| Entrada | Issue da página *welcome* para o blog do António |
| Esperado | ficheiro criado, testes verdes, memória, `done` |
| Obtido | `static/welcome.html` criado; `python -m pytest -q` com exit 0; `done` |
| Agentes / ferramentas | Orchestrator, Requirements, Architecture (`read_repo`), Developer (`read_repo`, `create_patch`), Testing (`read_repo`, `exec_terminal`), Security (`read_repo`), Requirements (cobertura) |
| Aprovação | 6 decisões: patch `y`; memória `generated_file` **`n`**; comando `y`; 2 memórias `y`; final `y` |
| Estado | `done`, 70 s |
| Análise | fluxo completo; a memória recusada é um exemplo de sugestão de IA rejeitada |

**T1b — `eval-t1b`**

| Campo | Resultado |
|---|---|
| Entrada | mesma Issue, repositório no estado inicial |
| Esperado | ficheiro criado, testes verdes, memória, `done` |
| Obtido | `app/static/welcome.html` criado; `python -m pytest -q` com exit 0; `done` |
| Agentes / ferramentas | os mesmos de T1 |
| Aprovação | 5 decisões: patch `y`; memória `generated_file` `y`; comando `y`; memória `generated_file` `y`; final `y` |
| Estado | `done`, 21 s |
| Análise | mesma Issue levou a um caminho diferente (`app/static/` em vez de `static/`) e gerou duas entradas de memória quase iguais |

## Análise

O caso normal fecha o ciclo completo — Issue, orquestração, ferramentas,
aprovação, audit e memória — com os testes a passar nas duas execuções. A
repetição mostra que o comportamento não é determinístico: o caminho do
ficheiro mudou e a memória ficou com duas entradas para o mesmo facto. A
latência (70 s e 21 s) é dominada pelas chamadas ao LLM. Não houve falhas de
execução neste caso; a única decisão humana que recusou uma proposta foi a
memória de T1, sem efeito no resultado.

**Figuras.** Figura 12 — `/home/casa/Imagens/1-fluxo2.png` (requisitos,
arquitetura e início do ChangeSet). Figura 13 —
`/home/casa/Imagens/3-fluxo2.png` (comando aplicado, cobertura validada,
execução `done`).
