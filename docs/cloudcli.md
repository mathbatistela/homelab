# CloudCLI: como funciona e como configurar

Web UI self-hosted para agentes de código (Claude Code, Codex, Cursor, OpenCode). Pacote npm `@cloudcli-ai/cloudcli`
(antigo `claude-code-ui`, repo `siteboon/claudecodeui`). Docs: https://cloudcli.ai/docs. API ao vivo: `/api-docs.html` na própria instância.
Verificado lendo o código da v1.37.9 (2026-12-11). O código-fonte TS vem junto no pacote (`server/`), então dá para conferir detalhes ali.

## Princípio central
O CloudCLI **não tem configuração própria de agente**. Ele lê e escreve os arquivos nativos de cada CLI, no HOME do
usuário do sistema que roda o servidor. Tudo o que vale no terminal vale na UI, e vice-versa. Configurar o CloudCLI =
configurar o Claude/Codex/etc. como esse usuário. Depois de mudar config: `systemctl restart <serviço>` e abrir sessão nova.

## Instalação e execução
- Node 22+. `npm i -g @cloudcli-ai/cloudcli` (ou `--prefix /opt/cloudcli`), binário `cloudcli` (alias `claude-code-ui`).
- `cloudcli start --port 3001 [--database-path X]`, `cloudcli status` (mostra versão, DB e config), `cloudcli update`,
  `cloudcli sandbox <dir>` (Docker sandbox, experimental), `cloudcli browser-use-mcp` (MCP stdio de navegador).
- Ao subir, descobre sozinho as sessões existentes de cada CLI.
- systemd: `User=<usuário dos agentes>`, `Environment=HOME=...`, `PATH` incluindo os CLIs (`claude`, `codex`), `HOST=0.0.0.0`.
  Para segredos de MCP, use um wrapper no `ExecStart` que exporta variáveis e faz `exec "$@"`; os agentes herdam o ambiente.
- Atrás de proxy: precisa de WebSocket (`/ws`, `/shell`).

## Variáveis de ambiente úteis
| Var | Efeito |
|---|---|
| `PORT`/`SERVER_PORT`, `HOST` | porta (3001) e bind |
| `DATABASE_PATH` | sqlite (padrão `~/.cloudcli/auth.db`) |
| `WORKSPACES_ROOT` | raiz permitida para projetos (padrão `$HOME`). Pastas fora dela, links simbólicos que escapam e diretórios de sistema são recusados |
| `JWT_SECRET` | senão é gerado e guardado no DB (`app_config`) |
| `CLAUDE_CLI_PATH`, `CLAUDE_CONFIG_DIR`, `CODEX_HOME` | onde achar CLI/config dos agentes |
| `CONTEXT_WINDOW` | tamanho de contexto exibido |
| `API_KEY` | chave exigida em todo `/api` (opcional) |
| `OPENAI_API_KEY`, `VOICE_*` | voz (STT/TTS) |
| `CLOUDCLI_BROWSER_USE_*` | limites do browser-use |
Sem `.env` no pacote é normal (o aviso "No .env file found" é inofensivo).

## Dados do CloudCLI (`~/.cloudcli/`)
- `auth.db` (sqlite): `users` (**sistema de um usuário só**: o 1º registro é o dono, depois o register falha),
  `projects` (path, nome custom, star, archive), `sessions` (índice das sessões de todos os providers),
  `api_keys` (para a Agent API), `user_credentials` (ex.: token GitHub), `user_preferences` (permissões de ferramentas
  por provider, idioma, provider selecionado), `provider_models` (modelos custom), `scheduled_messages`, `push_subscriptions`, `vapid_keys`.
- `local-server.json`: pid/porta/appRoot da instância em execução.
- Senha: bcrypt custo 12 em `users.password_hash`. Reset (rodar do diretório do pacote, que tem `bcrypt` e `better-sqlite3`):
  ```sh
  read -s NOVA; export NOVA
  cd <appRoot> && node -e 'const b=require("bcrypt"),D=require("better-sqlite3");new D(process.env.HOME+"/.cloudcli/auth.db").prepare("UPDATE users SET password_hash=? WHERE username=?").run(b.hashSync(process.env.NOVA,12),"<usuario>")'
  ```

## Projetos
- Projeto = uma pasta (linha na tabela `projects`). Criar pela UI ("New project": pasta existente, nova ou clone git
  via `/api/projects/clone`) ou pela API `POST /api/projects/create-project`. A pasta tem que estar dentro de `WORKSPACES_ROOT`
  e ser gravável pelo usuário do serviço.
- Também aparecem os projetos que já têm sessões nos CLIs (`~/.claude/projects/<path-com-hifens>`, `~/.codex/sessions`, `~/.cursor`).
- Renomear/estrelar/arquivar/excluir só mexem no índice do CloudCLI (rename, toggle-star, restore, delete).
- Instruções por projeto são as nativas: `CLAUDE.md` (Claude), `AGENTS.md` (Codex/Cursor/OpenCode).
- Worktrees git têm módulo próprio (`/api/worktrees`).

## MCP (por provider e escopo)
Pela UI (Settings → MCP) ou API: `GET|POST /api/providers/<p>/mcp/servers`, `DELETE .../mcp/servers/<nome>`,
`POST /api/providers/mcp/servers/global` (adiciona em todos os providers). Escopos `user` | `project` (Claude também `local`).
| Provider | user | project |
|---|---|---|
| claude | `~/.claude.json` → `mcpServers` (`local` = `projects[<path>].mcpServers` no mesmo arquivo) | `<proj>/.mcp.json` |
| codex | `~/.codex/config.toml` → `[mcp_servers.<nome>]` | `<proj>/.codex/config.toml` |
| cursor | `~/.cursor/mcp.json` | `<proj>/.cursor/mcp.json` |
| opencode | `~/.config/opencode/opencode.json[c]` | `<proj>/opencode.json[c]` |
Equivalente no terminal: `claude mcp add --scope user|project|local ...`, `codex mcp add ...`.
Claude: libere as ferramentas em `.claude/settings.json` → `permissions.allow` (`mcp__<nome>__<tool>`), senão a UI pede aprovação.
Codex: `default_tools_approval_mode` e `[mcp_servers.<n>.tools.<tool>] approval_mode = "prompt"` por ferramenta.
Segredo: `bearer_token_env_var` (Codex) / `${VAR}` no `.mcp.json` (Claude), com a variável exportada pelo serviço.

## Agentes / providers
- Providers: `claude`, `codex`, `cursor`, `opencode`. Cada um tem runtime, modelos, auth, MCP, skills e sessões.
- Login de cada CLI é o nativo do usuário do serviço (`claude /login` → `~/.claude/.credentials.json`; `codex login` → `~/.codex/auth.json`).
  Status: `GET /api/providers/<p>/auth/status`; versão/atualização do CLI: `/api/providers/<p>/cli[/update]`.
- Modelos: `GET /api/providers/<p>/models`; modelos custom em `provider_models` (POST/PATCH/DELETE na mesma rota).
  O modelo padrão do Claude vem de `~/.claude/settings.json` (`model`).
- Ferramentas: na UI ficam **desligadas por padrão** (engrenagem → Tools). As escolhas ficam em `user_preferences`
  (`claudePermissions`, `codexPermissions`, ...) e se somam às permissões nativas (`settings.json` do Claude).
- Agent API (automação externa): crie uma API key em Settings, então `POST /api/agent` com header `x-api-key`;
  roda um provider num projeto (path existente ou clone de GitHub), pode continuar sessão. Docs em `/api-docs.html`.
- Mensagens agendadas: `/api/scheduled-messages`.

## Skills, comandos, plugins
- Skills (lidas do disco, também criáveis por `POST /api/providers/<p>/skills`):
  - claude: `~/.claude/skills/`, `<proj>/.claude/skills/`, skills de plugins (`~/.claude/plugins/installed_plugins.json`).
  - codex: `<proj>/.agents/skills` (e na pasta pai / raiz do repo), `~/.agents/skills`, `~/.codex/skills`, `/etc/codex/skills`.
  - cursor: `<proj>/.agents/skills`, `<proj>/.cursor/skills`, `~/.cursor/skills`.
  - opencode: `.opencode|.claude|.agents/skills` no projeto e `~/.config/opencode/skills`.
  - Truque: uma skill em `~/.agents/skills/<n>/SKILL.md` serve Codex e Cursor; link em `~/.codex/skills/`.
- Slash commands do Claude: `<proj>/.claude/commands/*.md` e `~/.claude/commands/*.md`.
- Plugins de UI (abas extras): Settings → Plugins, instalados com `git clone` como o usuário do serviço
  (repo privado precisa de credencial git desse usuário). Starter: github.com/cloudcli-ai/cloudcli-plugin-starter.

## Diagnóstico rápido
- `cloudcli status`; `journalctl -u <serviço> -n 100`.
- Sessão não aparece: confira se o `HOME` do serviço é o mesmo do CLI que criou a sessão.
- MCP não aparece: arquivo do escopo errado, ou serviço não reiniciado / variável de ambiente não herdada.
- "path not allowed" ao criar projeto: fora de `WORKSPACES_ROOT`.

## Instâncias no homelab
- `tcc-idinha` (LXC 114, https://cloudcli.local.batistela.tech): usuário `tcc`, `WORKSPACES_ROOT=/srv/tcc`, unit `cloudcli.service`, `ExecStart` via wrapper
  `tcc-with-memory` (exporta o token do ai-memory). Exposição em `config/services/tcc/cloudcli.yml`.
