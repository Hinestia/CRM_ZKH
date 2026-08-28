"""Проба работоспособности для Docker и балансировщика.

Отвечает 200, только если приложение поднялось и база отвечает на запрос.
Аутентификации не требует: эндпоинт не отдаёт никаких данных, а без него
healthcheck пришлось бы вешать на страницу входа.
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
