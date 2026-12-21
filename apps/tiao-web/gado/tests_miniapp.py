"""The ledger inside Telegram: the same pages, served again under /app/.

Under /app/ every link must stay under /app/ -- a link back to / lands on the
Pangolin PIN, which is exactly the screen the Mini App exists to spare him.
And only people on the list get in: Telegram vouches for who opened it.
"""
import time

from django.test import override_settings

from .tests import BaseGado
from .tests_telegram_app import JADER, TOKEN, assinar, lancamento

FORA_DO_TELEGRAM = 'Abra o caderno pelo botão "Caderno" na conversa com o Tião, no Telegram.'
RECUSA = "Este caderno é só do Seu Jader."


def entrar_como(client, user_id=JADER, start_param=None):
    """Log in through the real door, so the cookie is whatever the app really sets."""
    dados = assinar(lancamento(int(time.time()), user_id=user_id, start_param=start_param))
    return client.post("/app/entrar", {"initData": dados})


@override_settings(TELEGRAM_BOT_TOKEN=TOKEN, TIAO_APP_USUARIOS={JADER})
class PaginasNoApp(BaseGado):
    def setUp(self):
        entrar_como(self.client)

    def test_links_dentro_do_app_ficam_no_app(self):
        html = self.client.get("/app/").content.decode()
        self.assertIn('href="/app/animal/2031/"', html)
        self.assertIn('href="/app/cotacao/"', html)
        self.assertNotIn('href="/animal/2031/"', html)
        self.assertNotIn('href="/cotacao/"', html)

    def test_site_do_pin_continua_com_links_na_raiz(self):
        html = self.client.get("/").content.decode()
        self.assertIn('href="/animal/2031/"', html)
        self.assertNotIn('href="/app/', html)

    def test_ficha_no_app_volta_pra_boiada_do_app(self):
        html = self.client.get("/app/animal/2031/").content.decode()
        self.assertIn("2031", html)
        self.assertIn('href="/app/"', html)

    def test_admin_nao_existe_no_app(self):
        self.assertEqual(self.client.get("/app/admin/").status_code, 404)


@override_settings(TELEGRAM_BOT_TOKEN=TOKEN, TIAO_APP_USUARIOS={JADER})
class PortaDeEntrada(BaseGado):
    def test_sem_cookie_mostra_entrada_sem_dados(self):
        r = self.client.get("/app/")
        html = r.content.decode()
        self.assertEqual(r.status_code, 200)
        self.assertIn(FORA_DO_TELEGRAM, html)
        self.assertIn("csrfmiddlewaretoken", html)
        self.assertNotIn("2031", html)

    def test_entrada_so_mostra_texto_puro_da_recusa(self):
        # A CSRF failure, a 500 or a proxy error comes back as HTML; Jader must get
        # a plain sentence, never markup. Only the plain-text refusal is shown as is.
        html = self.client.get("/app/").content.decode()
        self.assertIn('r.status === 403 && tipo.indexOf("text/plain") === 0', html)
        self.assertIn("Não consegui abrir o caderno agora. Feche e abra de novo.", html)

    def test_sem_cookie_ficha_tambem_nao_aparece(self):
        html = self.client.get("/app/animal/2031/").content.decode()
        self.assertIn(FORA_DO_TELEGRAM, html)
        self.assertNotIn("387", html)

    def test_entrar_valido(self):
        r = entrar_como(self.client, start_param="animal-2031")
        self.assertEqual(r.json(), {"ir": "/app/animal/2031/"})
        cookie = r.cookies["tiao_app"]
        self.assertEqual(cookie["path"], "/app/")
        self.assertTrue(cookie["httponly"])
        self.assertTrue(cookie["secure"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertIn("2031", self.client.get("/app/").content.decode())

    def test_entrar_sem_start_param_vai_pra_boiada(self):
        self.assertEqual(entrar_como(self.client).json(), {"ir": "/app/"})

    def test_entrar_fora_da_lista(self):
        r = entrar_como(self.client, user_id=1)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.content.decode(), RECUSA)
        self.assertNotIn("tiao_app", r.cookies)

    def test_entrar_lixo(self):
        for corpo in ({}, {"initData": ""}, {"initData": "abc"}, {"initData": "x" * 5000}):
            r = self.client.post("/app/entrar", corpo)
            self.assertEqual(r.status_code, 403, corpo)
            self.assertEqual(r.content.decode(), RECUSA)

    @override_settings(TELEGRAM_BOT_TOKEN="")
    def test_sem_token_ninguem_entra(self):
        self.assertEqual(entrar_como(self.client).status_code, 403)

    def test_entrar_so_por_post(self):
        self.assertNotEqual(self.client.get("/app/entrar").status_code, 200)

    def test_cookie_adulterado(self):
        entrar_como(self.client)
        self.client.cookies["tiao_app"] = "8881696324:forjado"
        self.assertIn(FORA_DO_TELEGRAM, self.client.get("/app/").content.decode())

    def test_id_tirado_da_lista(self):
        entrar_como(self.client)
        with self.settings(TIAO_APP_USUARIOS=set()):
            html = self.client.get("/app/").content.decode()
        self.assertIn(FORA_DO_TELEGRAM, html)
        self.assertNotIn("2031", html)

    def test_start_param_com_cookie_redireciona(self):
        entrar_como(self.client)
        r = self.client.get("/app/?tgWebAppStartParam=animal-2031")
        self.assertRedirects(r, "/app/animal/2031/")

    def test_start_param_bicho_que_nao_existe(self):
        entrar_como(self.client)
        r = self.client.get("/app/?tgWebAppStartParam=animal-9999")
        self.assertRedirects(r, "/app/")

    def test_entrar_bicho_que_nao_existe_vai_pra_boiada(self):
        self.assertEqual(entrar_como(self.client, start_param="animal-9999").json(), {"ir": "/app/"})

    def test_site_do_pin_intacto(self):
        self.assertIn("2031", self.client.get("/").content.decode())
        r = self.client.get("/admin/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/admin/login/", r["Location"])


@override_settings(TELEGRAM_BOT_TOKEN=TOKEN, TIAO_APP_USUARIOS={JADER})
class ScriptDoTelegram(BaseGado):
    """Inside Telegram the page needs Telegram's script: it keeps the launch data
    across taps, and opens the chat when he taps a ready-made sentence for Tião."""

    def test_app_carrega_script_do_telegram(self):
        entrar_como(self.client)
        html = self.client.get("/app/").content.decode()
        self.assertIn("/app/telegram-web-app.js", html)
        self.assertIn("openTelegramLink", html)

    def test_site_do_pin_sem_script_do_telegram(self):
        html = self.client.get("/").content.decode()
        self.assertNotIn("telegram-web-app.js", html)
        self.assertNotIn("openTelegramLink", html)

    def test_entrada_carrega_script(self):
        html = self.client.get("/app/").content.decode()
        self.assertIn("/app/telegram-web-app.js", html)

    def test_script_servido_sem_cookie_dentro_do_app(self):
        # Pangolin only lets /app/* past the PIN: the script must live there, and
        # the entry page needs it before anyone has a cookie.
        r = self.client.get("/app/telegram-web-app.js")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r["Content-Type"].startswith("text/javascript"))
        self.assertIn(b"openTelegramLink", b"".join(r.streaming_content))
