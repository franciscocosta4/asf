# Avaliação Experimental — Falha ou Exceção

> Parte da secção 8 (Avaliação Experimental) do relatório; tabelas em
> Markdown, para converter no Word.

A avaliação usa a vertical funcional do protótipo com o LLM real (`gpt-5.5`
via `chat.iaedu.pt`) sobre o repositório-alvo `mock_repo`. Os casos de falha
foram executados antes e depois das correções descritas abaixo; tudo fica no
`.asf_state.json`, com audit por execução (exceto `exec-0016`, cujo audit se
perdeu quando o ficheiro de estado foi reiniciado — resta o print).

## Desenho

| ID | Entrada | Resultado esperado | Registo |
|---|---|---|---|
| T2 | Issue válida cujo ChangeSet é gerado com contexto errado | `tool_rejected` e recuperação (replan) | `exec-0003` (antes da correção) |
| T7 | execução válida com a aprovação final recusada | `aborted`, sem `execution_completed` | `exec-0016` (Figura 11) |

## Resultados

**T2 — `exec-0003`**

| Campo | Resultado |
|---|---|
| Entrada | Issue para criar `login.html` em `mock_repo` |
| Esperado | ficheiro criado, testes, `done` |
| Obtido | diff para `README.md` com contexto inventado (`index e69de29..`, hunk `@@ -0,0 +1,4 @@`, quando o README tem 29 linhas); `git apply --check` recusou (`README.md: patch does not apply`) e a execução terminou `failed` |
| Agentes / ferramentas | Orchestrator, Requirements, Architecture, Developer (`read_repo`, `create_patch`), Testing (`read_repo`, `exec_terminal`), Security, Requirements (cobertura) |
| Aprovação | patch e comando expiraram aos 60 s (`duration_ms ≈ 60002`); na volta seguinte o patch foi aprovado e rejeitado pelo git |
| Estado | `failed`, sem efeitos no repositório |
| Análise | o Developer não recebia o conteúdo dos ficheiros e inventou o contexto; as aprovações expiradas geraram `tests_failed` e `coverage_gap` sem o código ter sido tocado |

**T7 — `exec-0016`**

| Campo | Resultado |
|---|---|
| Entrada | Issue da página *welcome* (fluxo 1) |
| Esperado | `done` após aprovação final |
| Obtido | patch aplicado, `pytest` aprovado, `VEREDICTO: OK`, `COBERTURA: OK`; a pergunta «Concluir a execução e manter as alterações?» não foi aprovada e o estado ficou `aborted` |
| Agentes / ferramentas | todos os do fluxo, com `read_repo`, `create_patch` e `exec_terminal` |
| Aprovação | patch `y`; comando `y`; memórias propostas; aprovação final não dada |
| Estado | `aborted`, sem `execution_completed` |
| Análise | o fecho do fluxo ficou dependente da aprovação final, como previsto; o utilizador recusou a conclusão |

## Falhas Observadas

| # | Falha | Causa | Correção |
|---|---|---|---|
| F1 | `README.md: patch does not apply` | o prompt do Developer só levava a árvore de ficheiros; o LLM inventou o conteúdo | conteúdo dos ficheiros mencionados no estado entra no prompt (máx. 5 ficheiros / 12 000 caracteres) |
| F2 | `git apply` devolvia sucesso sem escrever nada (`Skipped patch`) | `mock_repo` está dentro da *work tree* do repositório ASF; o git interpretava os caminhos a partir da raiz | `GIT_CEILING_DIRECTORIES` e deteção explícita de `Skipped patch` |
| F3 | Aprovações interpretadas como recusa após 60 s | timeout curto para ler um diff | timeout de 300 s e aviso no chat quando expira |
| F4 | Comando extraído com comentário (`# Comando...\npytest`) | bloco `bash` com comentário na primeira linha | `_command` ignora comentários e usa só a primeira linha de comando |
| F5 | Memória com ficheiros inexistentes | não há expiração nem validação contra o repositório | correção manual (por decisão de âmbito) |

## Análise

O caso de falha foi o que motivou as correções F1–F4. Depois delas, um diff
inválido deixa de terminar em `failed`: o `tool_rejected` passa a alimentar um
`replan` e o Developer recebe o erro do git no prompt; o teste
`test_patch_invalido_volta_ao_developer` cobre esse caminho (a suíte tem 16
testes a passar). O caso T7 mostra que a recusa no fecho é tratada como
`aborted`, sem efeitos colaterais. As falhas F1–F4 foram silenciosas na altura
em que ocorreram — só o audit as tornou visíveis —, o que reforça o papel do
registo por execução.

**Figuras.** Figura 10 — `/home/casa/Imagens/1-fluxo.png` (falha de rede no
arranque e repetição do passo). Figura 11 —
`/home/casa/Imagens/7-fluxo.png` (aprovação final e `exec-0016` `aborted`).
