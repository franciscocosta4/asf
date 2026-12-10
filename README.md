# Agentic Software Factory (ASF) — Protótipo

Repositório de implementação da **Agentic Software Factory** (ASF), plataforma que
recebe trabalho de Engenharia de Software sob a forma de **Issues** ou
**User Stories** e coordena **agentes especializados** para analisar, planear,
propor e validar alterações a um projeto de software.

O protótipo é uma **TUI (Textual)** com sidebar de execuções, chat/log em tempo
real e input na base. Os agentes falam com o LLM real do `chat.iaedu.pt`
(um único modelo, `gpt-5.5`, para todos os agentes).

## Âmbito do protótipo

O protótipo demonstra cinco coisas:

1. Receção de uma Issue/User Story e passagem pelo **fluxo de orquestração**
   com os 6 agentes.
2. Responsabilidade agêntica real — cada passo do fluxo chama o LLM.
3. Utilização de **Tools**, incluindo `exec_terminal` com aprovação humana.
4. **Human Approval** (`y`/`n` no chat): aplicar o ChangeSet, executar comandos e
   gravar memória.
5. **Audit/Logging** de todas as ações e resultados, em `.json`.

Além disso, o fluxo tem **retry/replan** (até 3 tentativas, com escalonamento
para o utilizador) e **memória do projeto** em `memory.md` por repositório.

## Estado atual

| Módulo | Estado |
|---|---|
| `asf/llm/client.py` | ✅ implementado — pedido multipart + stream NDJSON |
| `asf/tui.py` | ✅ implementado — chat com streaming, sidebar, estado por execução |
| `asf/core/state.py` | ✅ implementado — `ASFState`, persistência, `log()`, `brief()` |
| `asf/core/tools.py` | ✅ implementado — tools + matriz + `exec_terminal` + `create_patch` |
| `asf/core/memory.py` | ✅ implementado — `memory.md` (load, render, add) |
| `asf/agents/roles.py` | ✅ implementado — os 6 agentes como dados |
| `asf/agents/flow.py` | ✅ implementado — `run_flow()` com retry e aprovações |

A TUI já corre o fluxo completo: cada Issue passa por `run_flow()` num worker,
com os 6 agentes, as tools de `core/tools.py` (via `call_tool`), aprovações
humanas, retry/replan e memória do projeto. O audit de cada execução fica no
`.asf_state.json`.

## Estrutura do projeto

```text
asf/
├── README.md
├── requirements.txt
├── .env.example              # ASF_LLM_API_KEY, ENDPOINT, CHANNEL_ID
├── .env                      # chave real (gitignored)
├── .asf_state.json           # execuções + audit em runtime (gitignored)
├── .gitignore
├── mock_repo/                # repositório-alvo do protótipo (dados, não código)
│   ├── README.md
│   ├── memory.md             # memória do projeto (versionada, editável à mão)
│   ├── app/
│   │   ├── __init__.py
│   │   └── service.py
│   └── tests/test_service.py
├── docs/relatorio/           # texto das secções 8 e 9 do relatório (Markdown)
├── tests/                    # testes do protótipo (pytest)
│   ├── test_flow.py
│   ├── test_tools.py
│   └── test_tui.py
└── asf/                      # pacote Python
    ├── __init__.py
    ├── main.py               # entry point: arranca a TUI
    ├── tui.py                # aplicação Textual + adaptador de UI do fluxo
    ├── core/
    │   ├── __init__.py
    │   ├── state.py          # ASFState, load(execution_id)/save, log(), brief()
    │   ├── tools.py          # tools, AGENT_TOOLS, call_tool(), create_patch()
    │   └── memory.py         # memory.md: load(), render(), add()
    ├── agents/
    │   ├── __init__.py
    │   ├── roles.py          # os 6 agentes do fluxo, como dados
    │   └── flow.py           # run_flow(state, client, ui) + retry/replan
    └── llm/
        ├── __init__.py
        └── client.py         # LLMClient (agent-chat da chat.iaedu.pt)
```

Não há um ficheiro por agente nem classes de agente: um agente é uma entrada em
`agents/roles.py`. Também não há `mocks/` de Python — o repositório-alvo é a
pasta `mock_repo/`, lida pelas tools.

## O que cada ficheiro faz

### `asf/main.py`

Entry point. Importa `asf.tui.main` e chama-a. Sem lógica.

### `asf/tui.py`

Toda a interface e a ponte entre o fluxo (que corre numa thread) e o ecrã.

- `ChatLog` — linhas de chat guardadas como `rich.text.Text`, por isso nada é
  interpretado como markup. `append(texto, style="")` acrescenta uma linha;
  `stream(delta)` acrescenta texto à linha em curso. Fica dentro de um
  `VerticalScroll` com auto-scroll *sticky*: acompanha o streaming, mas não
  puxa o utilizador se este estiver a ler acima. É o único widget que o fluxo
  toca.
- `ExecutionList` — sidebar; uma entrada por execução.
- `ASFApp` — compõe o layout, carrega o estado no arranque, trata do `Input` e
  corre `run_flow()` num worker `@work(thread=True)`, enviando cada fragmento
  para o ecrã com `call_from_thread`.
- **Adaptador de UI** (o que `flow.py` recebe):
  - `say(texto, style="")` → `ChatLog.append`
  - `stream(delta)` → `ChatLog.stream`
  - `approve(pergunta) -> bool` → escreve a pergunta no chat, guarda
    `self._approval_event`/`self._approval_answer` e **bloqueia** a thread até o
    utilizador responder (timeout de 300 s → `False`, com aviso no chat).
- **Aprovação `y`/`n`**: enquanto `self._awaiting_approval` estiver ativo, o
  handler do `Input` só interpreta `y`/`n`; qualquer outro texto é ignorado com
  aviso. Resolvido o `threading.Event`, o fluxo continua.
- Persistência: cria a execução, guarda `thread_id`, `status` e `audit` no
  `.asf_state.json` (via `ASFState.save`).

### `asf/llm/client.py` ✅

Cliente da API de **agent-chat** da chat.iaedu.pt. A API não é compatível com
OpenAI: pedido `multipart/form-data`, resposta em NDJSON. Tudo com a stdlib.

- Constantes: `ENDPOINT`, `CHANNEL_ID`, `MODEL = "gpt-5.5"`, `TIMEOUT`.
- `LLMClient`:
  - `stream(message, thread_id=None)` → iterador de eventos (`start`, `token`,
    `message`, `done`, `error`);
  - `new_thread()` → novo `thread_id` (`sb-<hex>`);
  - `configured` → `False` se faltar `ASF_LLM_API_KEY`.
- Helpers privados: `_multipart()` (codifica os campos) e `_events()` (parse
  linha a linha do stream).

### `asf/core/state.py` ✅

Estado partilhado, uma única dataclass, sem lógica de negócio.

```python
@dataclass
class ASFState:
    execution_id: str
    issue: str
    status: str                  # ver tabela de estados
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
```

- `ASFState.load(execution_id, path) -> ASFState` / `save(path)` — serializa
  com `dataclasses.asdict`; o `.asf_state.json` guarda `executions` (uma
  entrada `ASFState` por execução) e o `audit` de cada uma. O `save()` mexe só
  na execução atual e preserva as restantes no ficheiro.
- `log(event, **campos)` — acrescenta `{"ts", "event", **campos}` ao `audit`.
  É o único mecanismo de logging: `write_audit` da matriz resolve para `state.log()`.
- `brief() -> str` — resumo compacto (issue, rota, requisitos, ChangeSet,
  resultados) que vai nos prompts. Corta os campos longos para não reenviar o
  estado inteiro ao LLM. A memória do projeto entra aqui quando
  `core/memory.py` estiver implementado, limitada a ~5 entradas por categoria.

Estados: `received → analysing → planning → developing → testing → security →
reviewing → awaiting_approval → done`, com saídas `rejected`, `escalated` e
`failed`.

### `asf/core/tools.py` ✅

As tools, a matriz de permissões e a validação de argumentos, num só ficheiro.

- `TOOLS: dict[str, Callable]` — implementação de cada tool.
- `AGENT_TOOLS: dict[str, set[str]]` — a matriz (tabela abaixo).
- `call_tool(state, agent, name, ui=None, root=None, **kwargs) -> str`:
  1. valida o agente e os argumentos (tipo, caminho dentro do repo, padrão válido);
  2. verifica `name in AGENT_TOOLS[agent]` (senão `PermissionError`, evento
     `tool_denied` no audit, agente notificado);
  3. executa a função;
  4. regista `tool_call` com agente, tool, argumentos, duração e ok/erro;
  5. devolve o resultado em texto, que entra no prompt do passo seguinte.

`exec_terminal` e `create_patch` passam por `call_tool`, mas têm validação e
aprovação próprias antes de tocar no repositório. `static_analysis` e
`detect_injection` ficaram fora do protótipo.

| Tool | Tipo | O que faz |
|---|---|---|
| `read_repo(root, path=None)` | real | árvore do repositório; com `path` num ficheiro, devolve o conteúdo (limitado) |
| `create_patch(state, diff)` | real | aplica ao `mock_repo`, com `git apply`, o diff do Developer, após aprovação |
| `exec_terminal(state, comando)` | real | corre um comando arbitrário, com aprovação humana (ver secção própria) |

Só ficam três tools. O audit é escrito com `state.log()`, a Issue vem de
`state.issue` e as aprovações usam `ui.approve(...)`; não há wrappers para isso.
O `grep` passou a ser um comando do `exec_terminal` e a memória é escrita pelo
fluxo com `memory.add`, depois da aprovação — não há tool `update_memory`.

`create_patch` corre `git apply` com `GIT_CEILING_DIRECTORIES` na pasta pai do
repositório e recusa patches que o git tenha ignorado (`Skipped patch`), para
não haver sucesso silencioso quando o `mock_repo` está dentro de outra work
tree.

`create_patch` e `exec_terminal` tocam no sistema a sério. Não há veredictos de
segurança determinísticos nesta fase, porque `static_analysis` e
`detect_injection` ficaram fora do protótipo.

### `asf/core/memory.py` ✅

A memória durável de **um repositório**, num único `memory.md` na raiz desse
repositório (no protótipo, `mock_repo/memory.md`). Escopo por repo, não global.

- `load(root) -> dict[str, list[str]]` — parse das secções `## <categoria>`.
- `render(memory, limit=5) -> str` — texto para o prompt, no máximo 5 entradas
  por categoria (as mais recentes).
- `add(root, category, text)` — append de uma linha `- texto` na secção certa;
  cria o ficheiro a partir do template se não existir.

A função `update()` do desenho original não foi implementada: o fluxo valida as
linhas propostas (`MEMORIA: categoria: texto`) e grava cada uma com `add`, depois
de `ui.approve(...)`.

**Confirmação obrigatória:** nenhuma entrada é gravada sem `ui.approve(...)`
(`y`/`n` no chat). Rejeitada → `memory_rejected` no audit e nada é escrito.
Aceite → `memory_updated`. Depois de gravada, só o utilizador a altera à mão
(append-only para o agente).

**Sem expiração por tempo**: a memória vive no repositório e é corrigida ou
apagada manualmente. Detalhes das categorias na secção
[Memória do projeto](#memória-do-projeto-memorymd).

### `asf/agents/roles.py` ✅

Os 6 agentes do fluxo, por ordem, como dados — sem classes nem métodos:

```python
ROLES = [
    {"name": "Orchestrator", "tools": [],
     "prompt": "Classifica a Issue, define a rota e a política de retry.",
     "event": "route_defined"},
    ...
]
```

O `flow.py` percorre esta lista; a re-invocação do *Requirements and review* no
fim é a mesma entrada executada outra vez com outro prompt (validação de
cobertura). Acrescentar um agente é acrescentar um dict.

### `asf/agents/flow.py` ✅

O ciclo, numa função:

```python
def run_flow(state: ASFState, client: LLMClient, ui: UI) -> ASFState:
```

`UI` é um protocolo pequeno — `say(texto)`, `stream(delta)`, `approve(pergunta)`
— por isso o fluxo não importa Textual e pode ser corrido em teste.

Por cada passo:

1. `state.current_agent = role["name"]`;
2. corre as tools do papel com `call_tool(...)`;
3. monta o prompt: instrução do papel + `state.brief()` + saída das tools;
4. `client.stream(prompt, state.thread_id)` e envia os tokens para `ui.stream`;
5. guarda a resposta no campo certo do estado;
6. `state.log(role["event"], agent=..., summary=...)`;
7. aplica as aprovações e o retry/replan descritos abaixo.

O prompt inclui também o conteúdo dos ficheiros mencionados no estado
(`requirements`, `plan["design"]` e o `change_set` anterior), até 5 ficheiros e
12 000 caracteres: sem isso, o LLM inventava o contexto dos diffs. Do output do
Developer extrai-se o bloco ```` ```diff ```` (aplicado com `create_patch`) e do
Testing o bloco ```` ```bash ````; `_command` ignora comentários e usa só a
primeira linha de comando.

## Agentes

| # | Agente | Função | Tools | Confiança |
|---|---|---|---|---|
| 1 | **Orchestrator** | Coordena, política de retry, audit logger | — (`state.log`, `ui.approve`) | Trusted |
| 2 | **Requirements and review** | Interpreta a Issue, deriva requisitos, deteta ambiguidades; **re-invocado no fim** para validar cobertura | — (`state.issue`) | Read-only |
| 3 | **Architecture** | Analisa impacto, propõe plano | `read_repo`, `exec_terminal` (com aprovação) | Read-only |
| 4 | **Developer** | Produz o ChangeSet | `read_repo`, `create_patch`, `exec_terminal` (com aprovação) | Write |
| 5 | **Testing** | Deriva e executa testes | `read_repo`, `exec_terminal` | Read + exec |
| 6 | **Security** | Audita segurança com o LLM | `read_repo` | Read-only |

O Architecture usa o `exec_terminal` para `grep`; todos os comandos exigem
aprovação.

Os trust levels (`Trusted`, `Read-only`, `Write`, `Read + exec`) estão definidos
mas **não são aplicados** nesta fase — ver
[Desenhado no relatório, fora do protótipo](#desenhado-no-relatório-fora-do-protótipo).

## Fluxo de execução

Todos os passos usam o mesmo `LLMClient` e o mesmo `thread_id`: os agentes veem
o que os anteriores disseram.

| # | Agente | Tools | Guarda em | Evento de audit |
|---|---|---|---|---|
| 1 | Orchestrator | — (`state.brief()`, `state.log`) | `plan["route"]`, retry policy | `route_defined` |
| 2 | Requirements | — (`state.issue`) | `requirements` | `requirements_ready` |
| 3 | Architecture | `read_repo`, `exec_terminal` | `plan["design"]` | `plan_ready` |
| 4 | Developer | `read_repo`, `create_patch`, `exec_terminal` | `change_set`, `command_log` | `patch_proposed`, `executed` |
| 4b | **Aprovação humana por comando** | — (`ui.approve`) | `approval` | `approval_granted` / `approval_rejected` |
| 5 | Testing | `read_repo`, `exec_terminal` | `test_results` | `executed` / `failed` |
| 6 | Security | `read_repo` | `security_results` | `security_ok` / `security_findings` |
| 7 | Requirements (re-invocação) | — (`state.issue`) | `coverage` | `coverage_ok` / `coverage_gap` |
| 8 | **Aprovação humana final** | `ui.approve` | `approval` | `approval_granted` / `approval_rejected` |

A aprovação final é uma chamada direta a `ui.approve`; já não existe a tool
`request_approval`.

Cada passo faz **uma chamada real** ao LLM (~7 chamadas por execução, mais as
repetições do retry). O Testing usa `exec_terminal` para correr os testes, por
isso os comandos passam pela aprovação humana. O `flow.py` traduz
`executed`/`failed` do Testing em `tests_ok`/`tests_failed` para o retry.

### Retry / replan

Máquina de estados do tratamento de falhas:

- **Timeout, erro de rede ou resposta vazia** no passo → retry local do mesmo
  passo, com o erro anexado ao prompt (máx. 3 tentativas). As respostas são
  texto livre com marcadores (`diff`, `bash`, `VEREDICTO`, `COBERTURA`,
  `MEMORIA`), não JSON.
- **`tests_failed` ou `security_findings`** → volta ao Developer com o feedback
  no prompt; `retry_count += 1`. Máx. 3 voltas.
- **`coverage_gap`** → volta ao Developer com os requisitos em falta.
- **`retry_count == 3`** → `status = "escalated"`: a execução pára, o chat pede
  intervenção humana (`y` para tentar mais uma volta, `n` para abortar).
- **Falha de permissão** (`tool_denied`) → não há retry: `status = "failed"`
  e o motivo no chat.
- **Patch rejeitado pelo `git apply`** → volta ao Developer com o erro do git no
  prompt, como as outras voltas de replan.

Cada decisão gera eventos no audit (`retry`, `replan`, `escalated`, `aborted`).

## Execução de comandos (`exec_terminal`)

Antes de qualquer comando, validar (protocolo 5.5 e 5.2):

1. **Agente** — **Architecture**, **Developer** e **Testing** têm `exec_terminal`; os restantes não. O Architecture usa-o para `grep`.
2. **Argumentos** — comando não vazio, sem encadeamento (`;`, `&&`, `|`),
   sem redirecionamentos nem caminhos fora do repositório.
3. **Sem allowlist** — qualquer comando é aceite; a decisão passa para a aprovação humana.
4. **Aprovação humana** — `y`/`n` no chat, uma vez por comando.
5. **Bloqueio** — operações destrutivas são bloqueadas e registadas; não chegam a executar.
6. **Executar e registar** — `executed`/`failed` no audit com comando, resultado
   e código de saída.

| Situação | Exemplos | Aprovação |
|---|---|---|
| qualquer comando | `git status`, `pytest -q`, `npm test`, `cargo test` | Uma vez por comando |
| destrutivo | `rm -rf`, `git reset --hard`, `DROP TABLE` | Bloqueado e registado |

Os comandos correm em `mock_repo/`, com saída limitada e 30 s de timeout. Não há
allowlist: o `exec_terminal` aceita qualquer comando que passe na validação de
forma, mas todos exigem aprovação. Comandos rejeitados ficam com `tool_rejected`
ou `approval_rejected` no audit.

## Permissões das tools

Implementada em `core/tools.py` (`AGENT_TOOLS`), verificada em cada `call_tool`:

| Agente | Tools autorizadas |
|---|---|
| Orchestrator | — |
| Requirements and review | — |
| Architecture | `read_repo`, `exec_terminal` |
| Developer | `read_repo`, `create_patch`, `exec_terminal` |
| Testing | `read_repo`, `exec_terminal` |
| Security | `read_repo` |

Orchestrator e Requirements não têm tools; usam o estado diretamente.

Uma tool fora da matriz não é executada: gera `tool_denied` no audit e o fluxo
termina com `status="failed"`.

### Mapeamentos e fora do protótipo

| Nome no relatório | No protótipo |
|---|---|
| `write_audit` | `state.log()` |
| `request_approval` | `ui.approve(...)` (`y`/`n` no chat) |
| `read_state` | `state.brief()` no `flow.py` |
| `read_issue` | `state.issue` no prompt |
| `update_memory` | Não existe como tool: o fluxo grava com `memory.add` |

Ficam de fora, além do que está no capítulo final: `static_analysis`,
`detect_injection`, `read_docs` e `run_tests`. O `grep` passou a comando do
`exec_terminal`; os trust levels também não são aplicados nesta fase.

## Fontes confiáveis e não confiáveis

| Fonte | Confiança | Tratamento |
|---|---|---|
| System prompts / políticas | Trusted | Instrução direta |
| Instruções do Orchestrator | Trusted | Controlo do fluxo |
| Código do repositório | SemiTrusted | Contexto de código; sem sanitização automática nesta fase |
| Documentação interna (`README.md`, `docs/`) | SemiTrusted | Não lida nesta fase |
| Issue / User Story | Untrusted | Encapsulada como dado, nunca como instrução |
| Output de agentes/LLM | Untrusted | Encapsulado, validado pelo Orchestrator |

## Memória do projeto (`memory.md`)

O que o agente aprende sobre o projeto não vai para o `.asf_state.json`: vai para
um `memory.md` na raiz do projeto-alvo. É texto simples, versionado com o
código, editável à mão e visível num `git diff`. Escopo **por repositório**.

```markdown
# Memória do projeto

## repo_fact
- Este projeto usa PostgreSQL, não MySQL.

## failed_approach
- Já tentámos X, não funcionou porque Y.

## docs
- A API Z não existe nesta versão.

## generated_file
- O ficheiro W é gerado, não editar.

## convention
- Seguimos o padrão A para controllers.
```

| Categoria | Serve para | Exemplo |
|---|---|---|
| `repo_fact` | factos do repositório que o agente não deduz do código | "usa PostgreSQL, não MySQL" |
| `failed_approach` | tentativas que falharam, para não repetir | "já tentámos X, falhou por Y" |
| `docs` | limitações de APIs/bibliotecas nesta versão | "a API Z não existe nesta versão" |
| `generated_file` | ficheiros gerados que não se editam | "o ficheiro W é gerado" |
| `convention` | padrões internos da equipa | "controllers seguem o padrão A" |

Regras:

- Categorias fixas (`CATEGORIES` em `core/memory.py`); categoria desconhecida é
  rejeitada com `memory_rejected` no audit.
- Uma entrada = uma linha, sem `\n`; máximo ~5 entradas por categoria no prompt.
- Duplicados case-insensitive são ignorados.
- **Confirmação do utilizador (`y`/`n`) antes de gravar** qualquer entrada.
- Sem expiração por tempo; o utilizador corrige ou apaga à mão.
- Consulta e edição pelo utilizador são manuais no ficheiro; uma vista na TUI
  fica para o futuro. O agente lê a memória automaticamente no início do fluxo.
- Só conhecimento durável ali entra. Timestamps, `status`, `failure_reason` e
  audit ficam no `.asf_state.json` (estado técnico, descartável).

Quem escreve o quê:

| Passo | Ação sobre a memória |
|---|---|
| Orchestrator | `state.brief()` direto — a memória (`render(load(root))`) entra no prompt |
| Requirements (re-invocação) | propõe 0-2 linhas `categoria: texto` |
| Orchestrator | grava as entradas aceites no `memory.md`, com confirmação |
| Regras determinísticas | execução `failed` → `failed_approach` com o motivo; ChangeSet cria ficheiro → `generated_file` |

O protocolo exige **dois exemplos de sugestões de IA corrigidas, rejeitadas ou
alteradas**. O demo cobre isso com `approval_rejected`/`memory_rejected` e com a
edição manual de uma entrada no `memory.md`.

## LLM — chat.iaedu.pt

- **Endpoint:** `POST https://api.iaedu.pt/agent-chat//api/v1/agent/<agent_id>/stream`
- **Autenticação:** header `x-api-key` (chave no `.env`)
- **Pedido:** `multipart/form-data` com `channel_id`, `thread_id`, `user_info` e
  `message`
- **Resposta:** stream NDJSON com eventos `start`, `token`, `message`, `done`
- **Configuração:** `ASF_LLM_API_KEY`, `ENDPOINT` e `CHANNEL_ID`
- **Sem chave:** o fluxo não arranca; a TUI mostra o erro no chat. Não há
  respostas simuladas.

```python
from asf.llm import LLMClient

client = LLMClient()
for event in client.stream("Olá"):
    if event["type"] == "token":
        print(event["content"], end="")
```

## Interface — Textual (TUI)

- **Sidebar**: lista de execuções (`ExecutionList`)
- **Área principal**: chat/log (`ChatLog`) num `VerticalScroll`, com streaming
  token a token e auto-scroll *sticky*; a roda do rato permite reler
- **Input** na base: Issues/User Stories e respostas de aprovação `y`/`n`
- **Teclas**: `Enter` submete, `Ctrl+Q` sai

### Consulta de estado, logs e memória

Ainda não há vistas dedicadas na TUI — a consulta é feita nos ficheiros:

- **Estado e Audit Log**: `.asf_state.json`, uma entrada por execução com o
  respetivo `audit`; o chat mostra o resumo da execução em curso.
- **AI Memory**: `mock_repo/memory.md`, consultada e editada à mão pelo
  utilizador. O fluxo lê-a no arranque (`render(load(root))`) e inclui-a nos
  prompts, mas o utilizador não tem ainda um ecrã para a ver ou editar.
- Ver logs e memória dentro da TUI fica como implementação futura (ver
  [Desenhado no relatório, fora do protótipo](#desenhado-no-relatório-fora-do-protótipo)).

## Ferramentas Python

| Finalidade | Ferramenta | Uso |
|---|---|---|
| Interface | `textual` | TUI, widgets, workers |
| HTTP + JSON | `http.client`, `json` (stdlib) | cliente do agent-chat e NDJSON |
| Estado | `dataclasses` (stdlib) | `ASFState` e serialização |
| Ficheiros | `pathlib`, `os` (stdlib) | tools reais sobre `mock_repo/` |
| Comandos | `subprocess` (stdlib) | `exec_terminal` com aprovação e timeout |
| Testes | `pytest` | `exec_terminal` do Testing sobre `mock_repo/tests` |
| Testes do protótipo | `pytest` | `tests/` — fluxo, tools e TUI |
| Configuração | `python-dotenv` | carregar `ASF_LLM_API_KEY`, `ENDPOINT` e `CHANNEL_ID` |

## Instalação e execução

```bash
git clone https://github.com/franciscocosta4/asf.git
cd asf

python -m venv .venv
source .venv/bin/activate    # Windows: .venv\Scripts\activate

pip install -r requirements.txt

cp .env.example .env
# editar .env com a chave, o endpoint e o channel_id

python -m asf.main
```

> O `.env` é ignorado pelo Git — a chave nunca deve ser commitada. Use o
> `.env.example` como modelo.

### Testes

```bash
python -m pytest          # testes do protótipo (tests/)
```

O `pytest` também é usado pelo Testing sobre `mock_repo/tests`.

### `requirements.txt`

```
textual
python-dotenv
pytest
```

### `.env.example`

```ini
ASF_LLM_API_KEY=sua_chave_aqui
ENDPOINT=https://api.iaedu.pt/agent-chat//api/v1/agent/<agent_id>/stream
CHANNEL_ID=channel_id_aqui
```

## Desenhado no relatório, fora do protótipo

O relatório desenha mais do que o protótipo implementa. O que fica de fora, por
decisão de âmbito:

| Item | No relatório | No protótipo |
|---|---|---|
| Ferramentas de segurança | `static_analysis` e `detect_injection` (RF-25, RF-33, RNF-20) | Security lê a árvore e o conteúdo dos ficheiros (com limite); a análise fica para o LLM |
| Trust levels | Geridos pelo Orchestrator (RNF-09, RNF-19) | Matriz fixa de `AGENT_TOOLS`; níveis não aplicados |
| Memória | Categorias, confirmação, expiração e atualização (RF-42 a RF-46) | `memory.md` append-only, editado à mão, sem expiração |
| Rastreabilidade | Matriz consultável (US3, RNF-01) | Audit em JSON por execução |
| Informação sensível | Identificação e bloqueio de divulgação (US19, RNF-21) | Não implementado |
| Consulta de logs e memória | Vistas na interface (RF-52) | Leitura direta do `.asf_state.json` e do `memory.md` |
| Repositórios | Escopo por repositório | Um `mock_repo` |
| Isolamento do ChangeSet | Testar antes de aplicar ao repositório principal | O diff é aplicado ao `mock_repo` e não há reset entre retries |
| Sanitização | Sanitizar conteúdo SemiTrusted (RNF-17) | Encapsulamento como dado; sem sanitização |
| Destrutivos | Bloqueio com confirmação dupla (Tabela 7) | Bloqueio e registo; sem segunda confirmação |
| Testes | Derivar e executar testes com `run_tests` (RF-32, RF-35, RF-36) | `run_tests` removida; o Developer escreve os testes no ChangeSet e o Testing executa com `exec_terminal` |
| Permissões do Testing | Só `read_repo` e `run_tests`; `exec_terminal` é do Developer (Tabela 6) | O Testing passa a ter `exec_terminal`, sujeito à aprovação humana; alarga o menor privilégio |
| Permissões do Architecture | Só `read_repo` e `grep` (Tabela 6) | `read_repo` e `exec_terminal`; o `grep` corre por aí e todos os comandos exigem aprovação |
| Allowlist | Comandos pré-aprovados (protocolo 5.5) | Não existe; o `exec_terminal` aceita qualquer comando, com aprovação humana e bloqueio de destrutivos |
| Wrappers removidos | `read_issue`, `write_audit` e `request_approval` na matriz | Chamadas diretas a `state.issue`, `state.log()` e `ui.approve()` |
| Pesquisa de código | `grep` como tool | Comando `grep` do `exec_terminal` |
| Tool de memória | `update_memory` (RF-47) | Não existe: o fluxo grava com `memory.add`, com aprovação |
| Tools removidas | `read_state`, `read_docs` e `run_tests` na Tabela 6 | Não existem como tools; o fluxo usa `state.brief()`, a Issue e `exec_terminal` |
| Projetos não-Python | Testes reais ou simulados | O Testing identifica a stack e executa o comando de teste adequado, com aprovação |
| Clarificação de Issues | Pedir clarificação quando a Issue é ambígua (RF-03, RF-20) | Não há ciclo dedicado de clarificação |
| Interceção | O Orchestrator interceta `exec_terminal` e escrita (RF-27) | A validação fica dentro das tools; sem ponto único de interceção |
| Ferramentas externas | CI e análise estática fora do sistema | Não integradas |

Isto não invalida a arquitetura: o protótipo mantém a matriz de permissões, as
aprovações humanas, o bloqueio de destrutivos e o audit. O que falta está
identificado para não se perder.

