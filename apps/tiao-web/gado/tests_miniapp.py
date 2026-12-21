"""The ledger inside Telegram: the same pages, served again under /app/.

Under /app/ every link must stay under /app/ -- a link back to / lands on the
Pangolin PIN, which is exactly the screen the Mini App exists to spare him.
"""
from .tests import BaseGado


class PaginasNoApp(BaseGado):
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
