"""URL map.

Two audiences, two front doors:

    /        Jader's pages -- read-only, big type, built for a phone
    /admin/  the management side, for Matheus

Jader's pages sit at the ROOT on purpose. He types the bare domain and nothing
else; the previous viewer answered that with a 404 for weeks.
"""

from django.contrib import admin
from django.urls import include, path

from gado import miniapp

urlpatterns = [
    path("admin/", admin.site.urls),
    # The same pages inside Telegram (a Mini App). Instance namespace "app": the
    # {% url 'gado:...' %} tags resolve against the request's own namespace, so
    # links under /app/ stay under /app/ and never fall back on the PIN.
    path("app/entrar", miniapp.entrar, name="app_entrar"),
    path("app/telegram-web-app.js", miniapp.script_telegram, name="app_script"),
    path("app/", include("gado.urls", namespace="app")),
    path("", include("gado.urls", namespace="gado")),
]
