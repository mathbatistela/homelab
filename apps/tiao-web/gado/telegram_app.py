"""Telegram Mini App launch data: who opened the ledger, and which page they asked for.

Telegram signs the launch data (``initData``) with the bot token:

    secret = HMAC_SHA256(key="WebAppData", msg=bot_token)
    hash   = hex(HMAC_SHA256(key=secret, msg=data_check_string))

where ``data_check_string`` is every decoded ``key=value`` pair except ``hash``,
sorted by key and joined with newlines. Nothing here touches the database.
"""
import hashlib
import hmac
import json
import re
from urllib.parse import parse_qsl

TAMANHO_MAXIMO = 4096
IDADE_MAXIMA = 86400        # a day: a copied launch URL stops opening the ledger
ADIANTADO_MAXIMO = 300      # a phone clock a few minutes ahead still works

_START_PARAM = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def validar_init_data(init_data, bot_token, agora):
    """``{"user_id": int, "start_param": str}`` if Telegram signed this, else ``None``.

    Never raises: anything malformed is simply not a valid launch.
    """
    if not bot_token or not init_data or len(init_data) > TAMANHO_MAXIMO:
        return None
    try:
        campos = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
    except ValueError:
        return None
    recebido = campos.pop("hash", "")
    if not recebido:
        return None

    texto = "\n".join(f"{k}={campos[k]}" for k in sorted(campos))
    segredo = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    esperado = hmac.new(segredo, texto.encode(), hashlib.sha256).hexdigest()
    # Bytes, not str: compare_digest raises on a non-ASCII str, and junk must be a refusal.
    if not hmac.compare_digest(esperado.encode(), recebido.encode()):
        return None

    try:
        quando = int(campos.get("auth_date", ""))
        user_id = int(json.loads(campos["user"])["id"])
    except (KeyError, ValueError, TypeError, OverflowError):
        return None
    if quando < agora - IDADE_MAXIMA or quando > agora + ADIANTADO_MAXIMO:
        return None
    return {"user_id": user_id, "start_param": campos.get("start_param", "")}


def destino(start_param):
    """``(url_name, kwargs)`` of the page a deep link asks for. Fixed table, no lookups.

    Anything it does not recognise opens the herd: a bad link must never show
    Seu Jader an error page.
    """
    if not start_param or not _START_PARAM.match(start_param):
        return ("app:rebanho", {})
    if start_param in ("cotacao", "negocios"):
        return (f"app:{start_param}", {})
    tipo, _, resto = start_param.partition("-")
    if tipo == "animal" and resto:
        return ("app:animal", {"brinco": resto})
    if tipo == "bicho" and resto.isdigit():
        return ("app:animal_por_id", {"pk": int(resto)})
    return ("app:rebanho", {})
