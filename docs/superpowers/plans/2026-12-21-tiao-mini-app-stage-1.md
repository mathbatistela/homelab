# Tião Mini App, stage 1 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Serve tiao-web's existing read-only pages at `/app/` as a Telegram Mini App, authenticated by Telegram's signed launch data instead of the Pangolin PIN.

**Architecture:** The `gado` URLconf is mounted a second time at `/app/` (instance namespace `app`). A middleware gates `/app/`: a signed identity cookie (path `/app/`) for an allowlisted Telegram user id, otherwise an entry page that posts Telegram's `initData` to `POST /app/entrar` for HMAC validation. Pangolin gets an `allow` rule for `/app/*`; Tião's skill sends `t.me/tiao_mhb_bot/caderno?startapp=...` links.

**Tech Stack:** Django ≥6.1 (server-rendered templates, no JS build), WhiteNoise, Pangolin fragments, Ansible role `tiao_web`, Hermes skill markdown.

**Spec:** `docs/superpowers/specs/2026-12-21-tiao-mini-app-stage-1-design.md` (homelab repo). Read it first; this plan argues from it.

## Global Constraints

- Nothing under `/app/` writes herd data. The only POST is `/app/entrar` (identity).
- The PIN site at `/` and `/admin/` behave exactly as before; existing tests, including query-count locks, stay green.
- Signature: `secret = HMAC_SHA256(key=b"WebAppData", msg=bot_token)`; `hash = hex(HMAC_SHA256(key=secret, msg=data_check_string))`; `data_check_string` = URL-decoded `key=value` pairs except `hash`, sorted by key, joined with `\n`. Compare with `hmac.compare_digest`.
- `auth_date` older than 86400 s is rejected; more than 300 s in the future is rejected.
- Identity cookie: name `tiao_app`, `set_signed_cookie(..., salt="tiao-app")`, `path="/app/"`, `max_age=30*86400`, `secure=True`, `httponly=True`, `samesite="Lax"`. The Django session settings are not touched.
- Allowlist is re-read on every request from `settings.TIAO_APP_USUARIOS` (set of int).
- Settings from env: `TELEGRAM_BOT_TOKEN` (secret, vault only), `TIAO_APP_USUARIOS` (comma-separated ids). Missing token → `/app/entrar` refuses everyone; it never raises.
- `X_FRAME_OPTIONS` stays `DENY` (Telegram Web unsupported by design).
- No third-party script at render time: `telegram-web-app.js` is vendored into `gado/static/gado/` and loaded only on `/app/` pages.
- Copy is pt-BR in Jader's register. Refusal sentence (exact): `Este caderno é só do Seu Jader.` Outside-Telegram sentence (exact): `Abra o caderno pelo botão "Caderno" na conversa com o Tião, no Telegram.`
- `start_param` mapping is fixed: empty/unknown → `app:rebanho`; `animal-<brinco>` → `app:animal`; `bicho-<pk>` → `app:animal_por_id`; `cotacao` → `app:cotacao`; `negocios` → `app:negocios`. An animal that does not exist maps to `app:rebanho` (never a 404 inside Telegram).
- Tests run with `cd apps/tiao-web && uv run python manage.py test gado` (SQLite in memory when `test` is in argv). House rule: assert the text or number a person reads, not only status codes.
- Deploy is production (Jader uses it daily): build via the `apps.yml` workflow (`workflow_dispatch`), pin the image in `ansible/roles/tiao_web/defaults/main.yml`, run the role. **Task 6 runs only after Matheus says go.**

## Review Focus

1. **A name with accents in `initData`** (Jader's profile can carry "ç"/"ã"): the check string must use URL-decoded values, or every real launch fails. → test in Task 1.
2. **A deep link to an ear tag that no longer exists** (sold, retyped): Jader must land on the herd, not a "Not Found" page. → test in Task 3.
3. **Cookie expired while the Mini App is open** (30 days, or id removed): the next tap must re-authenticate silently through the entry page, not show herd data or an error. → test in Task 3 (entry page, no herd data) and the vendored script keeps `initData` across navigations (Task 4).
4. **Clock skew / replay**: an old `initData` (copied link, shared screenshot of a URL) must not open the ledger; a phone clock a few minutes ahead must still work. → tests in Task 1.
5. **Junk POSTs to `/app/entrar`** (empty body, huge body, missing `hash`, `user` not JSON): plain refusal, no 500. → tests in Task 1 and Task 3.

---

### Task 1: Telegram launch-data validation and the `start_param` mapping

**Files:**
- Create: `apps/tiao-web/gado/telegram_app.py`
- Test: `apps/tiao-web/gado/tests_telegram_app.py`

**Interfaces:**
- Produces:
  - `validar_init_data(init_data: str, bot_token: str, agora: int) -> dict | None` — returns `{"user_id": int, "start_param": str}` (`start_param` `""` when absent) or `None` on any failure (bad/missing hash, empty token, expired/future `auth_date`, missing or non-JSON `user`, `len(init_data) > 4096`).
  - `destino(start_param: str) -> tuple[str, dict]` — `(url_name, kwargs)` per the fixed mapping, without DB access; `animal-<brinco>` returns `("app:animal", {"brinco": brinco})`, `bicho-<pk>` returns `("app:animal_por_id", {"pk": int})`; anything else (including `bicho-x`, characters outside `[A-Za-z0-9_-]`, length > 64) returns `("app:rebanho", {})`.

- [ ] **Step 1: Write the failing tests** in `tests_telegram_app.py` (`SimpleTestCase`). A helper `assinar(campos: dict, token: str) -> str` builds a valid `initData` with the Global Constraints algorithm (urlencode values, `user` as JSON). Tests:
  - `test_valido_devolve_usuario_e_start_param`: signed `{"auth_date": agora, "user": {"id": 8881696324, "first_name": "Jader"}, "start_param": "animal-634"}` → `{"user_id": 8881696324, "start_param": "animal-634"}`.
  - `test_nome_com_acento_valida`: `first_name` `"João Conceição"` → not `None`.
  - `test_campo_adulterado`, `test_token_errado`, `test_sem_hash`, `test_token_vazio`, `test_user_nao_json`, `test_corpo_gigante` (4097 chars) → `None`.
  - `test_expirado`: `auth_date = agora - 86401` → `None`; `test_relogio_adiantado_pouco`: `agora + 200` → valid; `test_futuro_demais`: `agora + 301` → `None`.
  - `test_destino_*`: `""`→rebanho, `"animal-634"`, `"bicho-12"`, `"cotacao"`, `"negocios"`, `"bicho-x"`→rebanho, `"animal-6/34"`→rebanho, `"x"*65`→rebanho.

- [ ] **Step 2: Run and see them fail**

Run: `cd apps/tiao-web && uv run python manage.py test gado.tests_telegram_app`
Expected: FAIL / ImportError (`telegram_app` missing).

- [ ] **Step 3: Implement both functions** in `gado/telegram_app.py` with `urllib.parse.parse_qsl(init_data, keep_blank_values=True)`, `hmac`, `hashlib.sha256`, `json`; stdlib only.

- [ ] **Step 4: Run and see them pass** (same command). Expected: OK.

- [ ] **Step 5: Commit**

```bash
git add apps/tiao-web/gado/telegram_app.py apps/tiao-web/gado/tests_telegram_app.py
git commit -m "tiao-web: validate Telegram Mini App launch data, map start_param to pages"
```

### Task 2: Mount the pages at `/app/`

**Files:**
- Modify: `apps/tiao-web/config/urls.py`
- Test: `apps/tiao-web/gado/tests_miniapp.py` (create)

**Interfaces:**
- Produces: URL names `app:rebanho`, `app:animal`, `app:animal_por_id`, `app:cotacao`, `app:negocios` (instance namespace `app` of application `gado`). Root names `gado:*` unchanged.

- [ ] **Step 1: Write the failing test** `test_links_dentro_do_app_ficam_no_app`: with one animal `brinco="634"`, GET `/app/` (gate not built yet, so it is open in this task) → the response contains `href="/app/animal/634/"` and no `href="/animal/634/"`; GET `/` still contains `href="/animal/634/"`. Also `test_admin_nao_existe_no_app`: GET `/app/admin/` → 404.

- [ ] **Step 2: Run, see it fail** — `uv run python manage.py test gado.tests_miniapp` → 404 on `/app/`.

- [ ] **Step 3: Add** `path("app/", include("gado.urls", namespace="app"))` before the root include in `config/urls.py` (the `{% url %}` tag resolves the instance namespace from `request.resolver_match`; no `current_app` code). If the test shows root links pointing to `/app/`, pass `namespace="gado"` explicitly on the root include.

- [ ] **Step 4: Run** `gado.tests_miniapp` and the full `gado` suite → all OK (query-count locks included).

- [ ] **Step 5: Commit** — `git commit -m "tiao-web: serve the ledger pages again under /app/"`

### Task 3: The identity gate (middleware, `/app/entrar`, entry page)

**Files:**
- Create: `apps/tiao-web/gado/miniapp.py` (middleware + `entrar` view), `apps/tiao-web/gado/templates/gado/entrada_app.html`
- Modify: `apps/tiao-web/config/settings.py` (append `gado.miniapp.MiniAppMiddleware` after `CsrfViewMiddleware`; add `TELEGRAM_BOT_TOKEN = _env("TELEGRAM_BOT_TOKEN")`, `TIAO_APP_USUARIOS = {int(x) for x in _env("TIAO_APP_USUARIOS").split(",") if x.strip()}`), `apps/tiao-web/config/urls.py` (`path("app/entrar", miniapp.entrar, name="app_entrar")` before the `/app/` include)
- Test: `apps/tiao-web/gado/tests_miniapp.py`

**Interfaces:**
- Consumes: `validar_init_data`, `destino` (Task 1); `app:*` names (Task 2).
- Produces: `MiniAppMiddleware` (gates paths starting `/app/`, lets `/app/entrar` through); `entrar(request) -> JsonResponse` returning `{"ir": "<path>"}` with the cookie set, or HTTP 403 with the refusal sentence as `text/plain`; template `gado/entrada_app.html` (extends nothing heavy; carries `{% csrf_token %}` and the inline script described in the spec, which loads the vendored script from Task 4 via `{% static %}` once it exists).

- [ ] **Step 1: Write the failing tests** (use `@override_settings(TELEGRAM_BOT_TOKEN="123:abc", TIAO_APP_USUARIOS={8881696324})` and the `assinar` helper from Task 1's tests):
  - `test_sem_cookie_mostra_entrada_sem_dados`: GET `/app/` → 200, contains `Abra o caderno pelo botão`, does **not** contain the animal's `634`.
  - `test_entrar_valido`: POST `/app/entrar` with valid `initData` for 8881696324 and `start_param="animal-634"` → JSON `{"ir": "/app/animal/634/"}`, cookie `tiao_app` set with path `/app/`; then GET `/app/` with that cookie shows `634`.
  - `test_entrar_fora_da_lista`: user 1 → 403, body `Este caderno é só do Seu Jader.`, no `tiao_app` cookie.
  - `test_entrar_lixo`: empty body, `initData=abc`, missing field → 403, never 500.
  - `test_cookie_adulterado` and `test_id_tirado_da_lista` (valid cookie, then `TIAO_APP_USUARIOS=set()`) → entry page, no `634`.
  - `test_start_param_com_cookie_redireciona`: cookie set, GET `/app/?tgWebAppStartParam=animal-634` → 302 to `/app/animal/634/`.
  - `test_start_param_bicho_que_nao_existe`: `animal-9999` → 302 to `/app/` (Review Focus 2; the middleware checks existence before redirecting to an animal).
  - `test_site_do_pin_intacto`: GET `/` without cookie → 200 with herd data (gate does not touch `/`); GET `/admin/` → redirect to admin login as before.

- [ ] **Step 2: Run, see them fail** — `uv run python manage.py test gado.tests_miniapp`.

- [ ] **Step 3: Implement** middleware, view, template and settings per Interfaces and Global Constraints. The entry page's script: read `Telegram.WebApp.initData` if present, else `tgWebAppData` from `new URLSearchParams(location.hash.slice(1))`; if neither, show the outside-Telegram sentence; else `fetch("/app/entrar", {method: "POST", body: new URLSearchParams({initData}), headers: {"X-CSRFToken": token}})` and `location.replace(json.ir)`; on 403 show the response text.

- [ ] **Step 4: Run** `gado.tests_miniapp` and the full `gado` suite → OK.

- [ ] **Step 5: Commit** — `git commit -m "tiao-web: Telegram identity gate for /app/ (signed cookie, allowlist)"`

### Task 4: Telegram script on `/app/` pages and "ações prontas" inside Telegram

**Files:**
- Create: `apps/tiao-web/gado/static/gado/telegram-web-app.js` (download from `https://telegram.org/js/telegram-web-app.js`, commit as is, note the date in the commit message)
- Modify: `apps/tiao-web/gado/templates/gado/base.html` (before `</body>`, only when `request.resolver_match.namespace == "app"`: `<script src="{% static 'gado/telegram-web-app.js' %}">` plus an inline script that calls `Telegram.WebApp.ready()` and `expand()`, and intercepts clicks on `a[href^="https://t.me/"]` to call `Telegram.WebApp.openTelegramLink(href)`), `apps/tiao-web/gado/templates/gado/entrada_app.html` (load the same script first)
- Test: `apps/tiao-web/gado/tests_miniapp.py`

**Interfaces:**
- Consumes: gate from Task 3. Tests log in through the real door: a helper `entrar_como(client, user_id)` in `tests_miniapp.py` POSTs a signed `initData` (Task 1's `assinar`) to `/app/entrar`, so the cookie is whatever `set_signed_cookie` produces. Task 3's tests use the same helper.

- [ ] **Step 1: Write the failing tests**: `test_app_carrega_script_do_telegram` (logged-in GET `/app/` contains `gado/telegram-web-app.js` and `openTelegramLink`); `test_site_do_pin_sem_script_do_telegram` (GET `/` contains neither); `test_entrada_carrega_script` (entry page contains `gado/telegram-web-app.js`).

- [ ] **Step 2: Run, see them fail.**

- [ ] **Step 3: Implement** the template changes and add the vendored file. Run `uv run python manage.py collectstatic --noinput --dry-run` to confirm the file is picked up.

- [ ] **Step 4: Run** the full `gado` suite → OK.

- [ ] **Step 5: Commit** — `git commit -m "tiao-web: vendored Telegram Mini App script on /app/; Tião buttons open the chat"`

### Task 5: Infrastructure config (no deploy yet)

**Files:**
- Modify: `config/fragments/pangolin/tiao.yml` (add `rules: [{action: allow, match: path, value: /app/*, priority: 1}]` to the `tiao` resource, same shape as `portainer.yml`)
- Modify: `ansible/roles/tiao_web/defaults/main.yml` (add `tiao_web_app_usuarios: "8881696324,6731436138"` with a comment: Seu Jader, Matheus)
- Modify: `ansible/roles/tiao_web/templates/env.j2` (add `TELEGRAM_BOT_TOKEN={{ vault.tiao_web.telegram_bot_token }}` and `TIAO_APP_USUARIOS={{ tiao_web_app_usuarios }}`, each with a one-line comment)
- Modify: `ansible/inventories/local/group_vars/all/vault.yml` via `ansible-vault edit` — **Matheus does this** (the token is Tião's bot token from the hermes VM profile `.env`, `TELEGRAM_BOT_TOKEN`); the executor must not read or print the token.

- [ ] **Step 1:** Make the three non-vault edits.
- [ ] **Step 2:** Verify templates render: `cd ansible && ansible-playbook playbooks/vms/hermes.yml --tags tiao_web --check --diff` (after Matheus added the vault key). Expected: the `.env` diff shows the two new lines (token masked by `no_log` or shown only to Matheus), no other change. Verify the Pangolin fragment with whatever the repo's fragment check is (`make` target or the pangolin playbook in `--check`).
- [ ] **Step 3: Commit** (vault edit committed by Matheus, or together after he confirms) — `git commit -m "tiao-web: env for the Mini App; Pangolin lets /app/* through to Django's Telegram gate"`

### Task 6: Deploy, BotFather, device check (only after Matheus says go)

- [ ] **Step 1:** Push the branch; run the `apps.yml` workflow via `workflow_dispatch` for `tiao-web`; take the `sha-…` tag it publishes.
- [ ] **Step 2:** Pin `tiao_web_image` to that tag; commit; run `ansible-playbook playbooks/vms/hermes.yml --tags tiao_web`, then the Pangolin playbook/step that applies fragments.
- [ ] **Step 3:** Check from outside: `curl -s -o /dev/null -w '%{http_code}' https://tiao.batistela.tech/app/` → 200 and the body has `Abra o caderno pelo botão` (no PIN page); `https://tiao.batistela.tech/` still shows the PIN page; `/saude` OK. Also: `curl -s https://tiao.batistela.tech/app/telegram-web-app.js | head -c 100` returns JavaScript (not the PIN page); `curl --path-as-is` to `/app/../animal/2031/` and `/app/%2e%2e/animal/2031/` returns the PIN or the entry page, never herd data (Pangolin path normalisation is unverified).
- [ ] **Step 4: Matheus in BotFather:** `/newapp` for `@tiao_mhb_bot`, URL `https://tiao.batistela.tech/app/`, short name `caderno`; Bot Settings → Menu Button → URL `https://tiao.batistela.tech/app/`, title `Caderno`.
- [ ] **Step 5: Matheus on his phone** (his id is allowlisted): tap "Caderno" → herd, no PIN; open `https://t.me/tiao_mhb_bot/caderno?startapp=animal-634` → animal 634; tap an "ações prontas" button → chat with text typed. Then from a non-allowlisted account (if available) → refusal sentence.

### Task 7: Tião sends Mini App links (hermes repo, after Task 6 works)

**Files:**
- Modify: `hermes/bots/tiao/skills/tiao-gado/SKILL.md` (line ~42, where it says the site is `https://tiao.batistela.tech`)

- [ ] **Step 1:** `tools/pull.sh tiao` in the hermes repo; capture anything the bot wrote.
- [ ] **Step 2:** Replace the site paragraph: links for Jader are `https://t.me/tiao_mhb_bot/caderno?startapp=<alvo>` with the mapping table (`animal-<brinco>`, `bicho-<id>` for animals without an ear tag, `cotacao`, `negocios`, nothing → rebanho); when he asks about one animal, end with its link; "manda o link do site" → the bare link; the old URL still works in a browser but asks a PIN.
- [ ] **Step 3:** Commit, `git push`, `tools/push.sh tiao --yes`. Verify the deployed skill contains `caderno?startapp=` on the VM.
- [ ] **Step 4:** Read-only check in Tião's chat from Matheus's account: "manda o link do 634" → link opens the card.
