"""The ledger as a Telegram Mini App: /app/ is open to whoever Telegram vouches for.

Pangolin lets /app/* through without the PIN; this file is the gate instead.

- A signed cookie (path /app/) remembers who came in. It is not the Django
  session on purpose: that cookie also carries the admin login, and its
  lifetime and flags are the admin's business.
- No valid cookie: an entry page that hands Telegram's signed launch data to
  POST /app/entrar. Opened outside Telegram, it says where to open it from.
- The allowlist is read on every request, so taking an id out locks it out at once.
"""
import time
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, HttpResponseForbidden, HttpResponseRedirect, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .models import Animal
from .telegram_app import destino, validar_init_data

COOKIE = "tiao_app"
SAL = "tiao-app"
VALIDADE = 30 * 86400
RECUSA = "Este caderno é só do Seu Jader."
# Telegram's Mini App script (https://telegram.org/js/telegram-web-app.js), vendored.
# Served under /app/ because Pangolin lets only /app/* past the PIN, and public
# because the entry page needs it before anyone has a cookie.
SCRIPT = Path(__file__).resolve().parent / "vendor" / "telegram-web-app.js"
_LIVRES = ("/app/entrar", "/app/telegram-web-app.js")


def caminho_de(start_param):
    """The path a deep link opens. An animal that is not in the ledger opens the herd."""
    nome, kwargs = destino(start_param)
    if nome == "app:animal" and not Animal.objects.filter(brinco=kwargs["brinco"]).exists():
        nome, kwargs = "app:rebanho", {}
    if nome == "app:animal_por_id" and not Animal.objects.filter(pk=kwargs["pk"]).exists():
        nome, kwargs = "app:rebanho", {}
    return reverse(nome, kwargs=kwargs)


def quem_entrou(request):
    """The allowlisted Telegram id behind this request's cookie, or None."""
    valor = request.get_signed_cookie(COOKIE, default=None, salt=SAL, max_age=VALIDADE)
    try:
        user_id = int(valor)
    except (TypeError, ValueError):
        return None
    return user_id if user_id in settings.TIAO_APP_USUARIOS else None


@never_cache
def _entrada(request):
    return render(request, "gado/entrada_app.html")


class MiniAppMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path.startswith("/app/") or request.path in _LIVRES:
            return self.get_response(request)
        if quem_entrou(request) is None:
            return _entrada(request)
        start_param = request.GET.get("tgWebAppStartParam")
        if start_param is not None:
            return HttpResponseRedirect(caminho_de(start_param))
        return self.get_response(request)


@require_POST
def entrar(request):
    lancamento = validar_init_data(request.POST.get("initData", ""),
                                   settings.TELEGRAM_BOT_TOKEN, int(time.time()))
    if lancamento is None or lancamento["user_id"] not in settings.TIAO_APP_USUARIOS:
        return HttpResponseForbidden(RECUSA, content_type="text/plain; charset=utf-8")
    resposta = JsonResponse({"ir": caminho_de(lancamento["start_param"])})
    resposta.set_signed_cookie(COOKIE, str(lancamento["user_id"]), salt=SAL,
                               max_age=VALIDADE, path="/app/", secure=True,
                               httponly=True, samesite="Lax")
    return resposta


def script_telegram(request):
    resposta = FileResponse(SCRIPT.open("rb"), content_type="text/javascript; charset=utf-8")
    resposta["Cache-Control"] = "public, max-age=86400"
    return resposta
