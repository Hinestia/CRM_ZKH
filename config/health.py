"""Проба работоспособности для Docker и балансировщика.

Отвечает 200, только если приложение поднялось и база отвечает на запрос.
Аутентификации не требует: эндпоинт не отдаёт никаких данных, а без него
healthcheck пришлось бы вешать на страницу входа.

``HealthCheckMiddleware`` обрабатывает пробу раньше проверки
``ALLOWED_HOSTS``. Docker обращается к контейнеру по его сетевому имени,
которое в списке разрешённых хостов не значится и значиться не обязано:
иначе контейнер оказывается нездоровым из-за настройки, к его
работоспособности отношения не имеющей.
"""
from django.db import connection
from django.http import JsonResponse
from django.views.decorators.cache import never_cache


@never_cache
def healthz(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception as exc:  # noqa: BLE001 — наружу отдаём только факт сбоя
        return JsonResponse({"status": "error", "database": str(exc)}, status=503)
    return JsonResponse({"status": "ok"})


HEALTH_PATH = "/healthz"


class HealthCheckMiddleware:
    """Отдаёт пробу до всех остальных обработчиков.

    Стоит первой в ``MIDDLEWARE`` и сверяет только ``request.path`` —
    он доступен без ``request.get_host()``, а именно ``get_host()``
    и возбуждает ``DisallowedHost`` при чужом заголовке ``Host``.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == HEALTH_PATH:
            return healthz(request)
        return self.get_response(request)
