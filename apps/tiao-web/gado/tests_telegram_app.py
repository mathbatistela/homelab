"""The Telegram Mini App's front door: who opened it, and which page they asked for.

Telegram signs the launch data with the bot token. A wrong check here either
locks Seu Jader out of his own ledger (every real launch fails) or lets anyone
who can forge a query string read it, so these tests build real signatures with
the algorithm Telegram documents, not mocks.
"""
import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

from django.test import SimpleTestCase

from .telegram_app import destino, validar_init_data

TOKEN = "123456:abc-def"
JADER = 8881696324


def assinar(campos, token=TOKEN):
    """initData exactly as Telegram builds it: signed decoded values, URL-encoded on the wire."""
    valores = {k: (json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else str(v))
               for k, v in campos.items()}
    texto = "\n".join(f"{k}={valores[k]}" for k in sorted(valores))
    segredo = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    valores["hash"] = hmac.new(segredo, texto.encode(), hashlib.sha256).hexdigest()
    return urlencode(valores)


def lancamento(agora, user_id=JADER, nome="Jader", start_param=None, **extra):
    campos = {"auth_date": agora, "user": {"id": user_id, "first_name": nome}, **extra}
    if start_param is not None:
        campos["start_param"] = start_param
    return campos


class ValidarInitData(SimpleTestCase):
    def setUp(self):
        self.agora = int(time.time())

    def test_valido_devolve_usuario_e_start_param(self):
        dados = assinar(lancamento(self.agora, start_param="animal-634"))
        self.assertEqual(validar_init_data(dados, TOKEN, self.agora),
                         {"user_id": JADER, "start_param": "animal-634"})

    def test_sem_start_param_vem_vazio(self):
        dados = assinar(lancamento(self.agora))
        self.assertEqual(validar_init_data(dados, TOKEN, self.agora)["start_param"], "")

    def test_nome_com_acento_valida(self):
        # The check string uses decoded values; checking the URL-encoded form fails
        # every real launch from a profile with "ã" or "ç".
        dados = assinar(lancamento(self.agora, nome="João Conceição"))
        self.assertIsNotNone(validar_init_data(dados, TOKEN, self.agora))

    def test_campo_adulterado(self):
        dados = assinar(lancamento(self.agora)).replace(str(JADER), "1")
        self.assertIsNone(validar_init_data(dados, TOKEN, self.agora))

    def test_token_errado(self):
        dados = assinar(lancamento(self.agora), token="999:outro")
        self.assertIsNone(validar_init_data(dados, TOKEN, self.agora))

    def test_sem_hash(self):
        dados = urlencode({"auth_date": self.agora, "user": json.dumps({"id": JADER})})
        self.assertIsNone(validar_init_data(dados, TOKEN, self.agora))

    def test_token_vazio(self):
        dados = assinar(lancamento(self.agora), token="")
        self.assertIsNone(validar_init_data(dados, "", self.agora))

    def test_user_nao_json(self):
        dados = assinar({"auth_date": self.agora, "user": "nao-e-json"})
        self.assertIsNone(validar_init_data(dados, TOKEN, self.agora))

    def test_corpo_gigante(self):
        self.assertIsNone(validar_init_data("a" * 4097, TOKEN, self.agora))

    def test_lixo(self):
        for lixo in ("", "abc", "hash=", "=&=&"):
            self.assertIsNone(validar_init_data(lixo, TOKEN, self.agora), lixo)

    def test_hash_com_acento_nao_explode(self):
        # compare_digest raises TypeError on non-ASCII str; a junk POST must be a refusal, not a 500.
        self.assertIsNone(validar_init_data("hash=%C3%A9", TOKEN, self.agora))
        self.assertIsNone(validar_init_data("auth_date=1&hash=%C3%A9%C3%A9", TOKEN, self.agora))

    def test_id_gigante_nao_explode(self):
        dados = assinar({"auth_date": self.agora, "user": {"id": 1e400}})
        self.assertIsNone(validar_init_data(dados.replace("inf", "1e400"), TOKEN, self.agora))

    def test_expirado(self):
        dados = assinar(lancamento(self.agora - 86401))
        self.assertIsNone(validar_init_data(dados, TOKEN, self.agora))

    def test_relogio_adiantado_pouco(self):
        dados = assinar(lancamento(self.agora + 200))
        self.assertIsNotNone(validar_init_data(dados, TOKEN, self.agora))

    def test_futuro_demais(self):
        dados = assinar(lancamento(self.agora + 301))
        self.assertIsNone(validar_init_data(dados, TOKEN, self.agora))


class Destino(SimpleTestCase):
    def test_vazio_vai_pro_rebanho(self):
        self.assertEqual(destino(""), ("app:rebanho", {}))

    def test_animal(self):
        self.assertEqual(destino("animal-634"), ("app:animal", {"brinco": "634"}))

    def test_bicho(self):
        self.assertEqual(destino("bicho-12"), ("app:animal_por_id", {"pk": 12}))

    def test_cotacao_e_negocios(self):
        self.assertEqual(destino("cotacao"), ("app:cotacao", {}))
        self.assertEqual(destino("negocios"), ("app:negocios", {}))

    def test_desconhecidos_vao_pro_rebanho(self):
        for ruim in ("bicho-x", "animal-", "animal-6/34", "x" * 65, "admin", "animal-6 34"):
            self.assertEqual(destino(ruim), ("app:rebanho", {}), ruim)
