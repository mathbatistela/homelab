# Tião Mini App — stage 1: the ledger inside Telegram, without the PIN (2026-12-21)

## Intent

Seu Jader (seventies, cattle rancher, uses Telegram every day by voice and photo) reads his
ledger at `https://tiao.batistela.tech`, behind a Pangolin PIN. Stage 1 lets him open the
**same pages inside Telegram**, as a Telegram Mini App, with Telegram vouching for who he is:
no PIN, nothing to install, one tap.

This stage is the foundation of a three-stage plan agreed with Matheus on 2026-12-21:

1. **This doc:** existing read-only pages open inside Telegram, authenticated by Telegram.
2. Confirming a weighing read from a photo on a screen, which becomes the only way a photo
   weighing is written (the chat let the bot write 14 unconfirmed rows dated 2021 on
   2026-12-20).
3. Forms for purchases, sales and expenses (the chat lets required fields be skipped).

Stage 1 writes nothing. Its job is to make the Mini App door exist, be safe, and be
something Jader actually opens, so stages 2 and 3 only add screens.

## Goals

- `https://tiao.batistela.tech/app/...` serves the existing Jader pages (herd, animal card,
  prices, deals) with the same look, reachable only from inside Telegram by allowlisted
  Telegram users.
- Opening it from Telegram never shows a PIN, a login form or an error page to Jader.
- A persistent **menu button** in Tião's chat opens the herd page.
- **Direct links** (`https://t.me/tiao_mhb_bot/<app>?startapp=<target>`) open the Mini App on
  a specific page, so Tião can answer "o 634 tá aqui 👉 <link>".
- Tião's skills send those links in Jader's chat instead of plain site links.

## Non-goals

- No writes, no new screens, no redesign. Same views, same templates.
- No PWA install, no push notifications.
- The PIN site at `/` stays exactly as it is, for any browser outside Telegram.
- No change to the Hermes Telegram adapter (it cannot send `web_app` buttons; it does not
  need to: links and the menu button are enough).

## Anti-goals (a failure even if it technically works)

- Anyone outside the allowlist reading the herd through `/app/`.
- Jader ever seeing a technical screen (login, 403 text, stack trace) inside Telegram.
  A refusal must be a plain pt-BR sentence.
- Breaking or weakening the PIN gate on `/`.
- A page that depends on a third-party script to render (the ranch has poor connectivity;
  the 2026-08-29 design rules out CDNs).

## Constraints

- **Pangolin PIN covers the whole domain today** (`config/fragments/pangolin/tiao.yml`).
  Pangolin supports per-path `allow` rules (precedent: `portainer.yml` allows `/api/*`).
- **The app has no login of its own** and no per-user model; the PIN lives in Pangolin.
- **Templates link with named URLs** (`{% url 'gado:...' %}`, 6 uses) and views do not call
  `reverse()`/`redirect()`, so the same URLconf can be mounted twice.
- Container `tiao-web` runs on the hermes VM (256M, 0.25 CPU), port 8790, LAN-only, TLS at
  Pangolin. Deploy is image pin in `ansible/roles/tiao_web/defaults/main.yml`, built by
  `.github/workflows/apps.yml`.
- Telegram launch data: a Mini App receives `tgWebAppData` (the signed `initData`) in the
  URL **fragment** at launch, and the optional `start_param` inside it. `start_param` allows
  `[A-Za-z0-9_-]`, up to 64 chars.
- Telegram signature: `secret = HMAC_SHA256(key="WebAppData", msg=bot_token)`;
  `hash = HMAC_SHA256(key=secret, msg=data_check_string)` where `data_check_string` is the
  `key=value` pairs except `hash`, sorted by key, joined with `\n`. Validating needs the
  **bot token** server-side.
- Jader uses a phone. On Android/iOS the Mini App is a top-level webview, so a first-party
  cookie works. Telegram Desktop uses its own native webview (expected to work, not a
  target). Telegram **Web** embeds it in an iframe; the app keeps Django's
  `X_FRAME_OPTIONS = "DENY"`, so Telegram Web is unsupported (call: no framing exemption).
- Production: Jader uses the site daily. Deploy via `workflow_dispatch` + ansible, verify
  with Matheus's account first.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (picked)** | Mount the existing `gado` URLconf a second time at `/app/` under instance namespace `app`; a middleware on `/app/` validates Telegram identity and keeps it in a Django session. | Zero duplicated views/templates; links resolve to `/app/...` by setting `request.current_app`. Needs a Pangolin path rule and the bot token in the app. |
| B | Separate Mini App service/app. | Duplicates the pages or proxies them; two things to deploy for no gain at this stage. |
| C | Drop the PIN, put Telegram Login Widget on the whole site. | Changes the browser path Jader already knows; the widget is a login screen, which is an anti-goal. |

Matheus picked "inside tiao-web, same pattern" (A) on 2026-12-21.

## Design

### Routing

- `config/urls.py` adds `path("app/", include(("gado.urls", "gado"), namespace="app"))`
  next to the existing root include (whose instance namespace stays `gado`).
- Under `/app/`, `request.resolver_match.namespace` is `app`, and `{% url %}` already falls
  back to it, so every `{% url 'gado:...' %}` in the shared templates resolves to `/app/...`
  and navigation stays inside the Mini App. Root pages are unchanged. (`gado/urls.py`
  already declares `app_name = "gado"`.)
- `/admin/` is never reachable under `/app/`.

### Identity

1. **Pangolin:** add to the `tiao` resource a rule `action: allow, match: path,
   value: /app/*, priority: 1`. Everything else keeps the PIN.
2. **Middleware** (only for paths under `/app/`):
   - Valid identity cookie (below) for an allowlisted id → serve the page. If the request
     carries `tgWebAppStartParam` (Telegram appends it to the launch URL of a direct link),
     redirect to the page it maps to first (see deep links). Unsigned is fine here: the
     mapping is fixed and the cookie already proved who it is.
   - No valid cookie → respond with a tiny **entry page** (pt-BR, same base look): it reads
     the signed `initData` (from `Telegram.WebApp.initData`, falling back to
     `tgWebAppData` in `location.hash`), POSTs it with the CSRF token to `/app/entrar`, then
     navigates to the path the server answers.
   - Opened outside Telegram (no launch data): the entry page says, in plain words, to open
     it from Tião's chat in Telegram.
3. **`POST /app/entrar`** validates the signature with the bot token, rejects `auth_date`
   older than 24 h, requires `user.id` in the allowlist, then sets the identity cookie. It
   answers with the target path mapped from the signed `start_param`. Not allowlisted →
   the plain "este caderno é só do Seu Jader" sentence, no detail.
4. **Identity cookie, not the Django session** (call): a signed cookie
   (`set_signed_cookie`, salt specific to the app) holding the Telegram user id, `path=/app/`,
   30 days, `Secure`, `HttpOnly`, `SameSite=Lax`. Django has one session cookie for the
   whole site; changing its lifetime or `Secure` flag would also change `/admin/` logins.
   The allowlist is re-checked on every request, so removing an id revokes access at once.
5. **Telegram's Mini App script, vendored** (call): `telegram-web-app.js` is copied into the
   app's static files (served by WhiteNoise, no CDN) and loaded only on `/app/` pages. It
   gives `initData`, `ready()`/`expand()`, and `openTelegramLink` (below).
6. **Config** (env, secrets through ansible vault, never committed):
   `TELEGRAM_BOT_TOKEN` (the same token Tião's Hermes profile uses), `TIAO_APP_USUARIOS`
   (comma-separated Telegram user ids).

### Deep links (`start_param` → page)

A fixed mapping, nothing else accepted (no open redirect):

| `start_param` | page |
|---|---|
| empty / unknown | herd (`app:rebanho`) |
| `animal-<brinco>` | `app:animal` |
| `bicho-<pk>` | `app:animal_por_id` (animals without an ear tag) |
| `cotacao` | `app:cotacao` |
| `negocios` | `app:negocios` |

Ear tags with characters outside `[A-Za-z0-9_-]` use `bicho-<pk>`.

### Telegram setup (one-time, Matheus in BotFather)

- `/newapp` for `@tiao_mhb_bot`, URL `https://tiao.batistela.tech/app/`, short name
  `caderno` → links are `https://t.me/tiao_mhb_bot/caderno?startapp=<target>`.
- Menu button for the bot: label "Caderno", URL `https://tiao.batistela.tech/app/`.
  Checked on the VM: the Hermes Telegram adapter calls only `set_my_commands`, never
  `setChatMenuButton`, so a gateway restart does not reset it.

### Tião (hermes repo)

- Only `bots/tiao/skills/tiao-gado/SKILL.md` names the site today ("o site é
  `https://tiao.batistela.tech`"). It changes to the `t.me/tiao_mhb_bot/caderno?startapp=...`
  form, with the mapping above, and says when to send a link (an animal he asks about → its
  card; "manda o link do site" → the herd). `tiao-banco` and `tiao-cotacao` stay as they are
  in stage 1 (call; `tiao-cotacao` forbids naming a site to Jader on purpose).
- The "ações prontas" buttons on the pages link `t.me/tiao_mhb_bot?text=...` with
  `target="_blank"`. On `/app/` pages they go through `Telegram.WebApp.openTelegramLink`, so
  they land in the chat with the text typed (verify on Android and iOS).

### Tests (Django `TestCase`, house rule: assert what a person reads)

- Signature: valid, tampered field, wrong token, expired `auth_date`, missing `hash`.
- Allowlist: allowed id gets a session; other id gets the refusal sentence and no session.
- Middleware: `/app/` without the cookie returns the entry page, never a page with herd
  data; with it returns the herd; a tampered cookie or an id removed from the allowlist is
  refused; `/` and `/admin/` behaviour and the query-count locks unchanged.
- With a valid cookie, `?tgWebAppStartParam=animal-634` redirects to the animal card.
- Links on `/app/` pages point to `/app/...`; links on `/` pages still point to `/...`.
- `start_param` mapping, including unknown values and characters outside the allowed set.

## Success

Jader taps "Caderno" in Tião's chat and sees his herd with no PIN; a link Tião sends opens
the right animal; nobody else gets in.

## Calls made without asking (check these)

- Allowlist: Seu Jader and Matheus only.
- Identity in its own signed cookie on `/app/`, not the Django session.
- Telegram's script vendored into static files, loaded only on `/app/`.
- Android/iOS are the target; Telegram Web unsupported; Desktop untested.
- Only `tiao-gado` sends Mini App links in stage 1.
- Deep links on an existing cookie use the unsigned `tgWebAppStartParam` through the fixed
  mapping.

## Left to the builder

- Exact middleware/decorator shape, entry-page markup, session settings plumbing.
- Whether `/app/saude` is excluded or harmless.
- How the ansible role passes the two new env vars (vault variable names).
- Wording of the pt-BR sentences (short, in Jader's register, like the rest of the site).
