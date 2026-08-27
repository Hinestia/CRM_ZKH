"""Общие утилиты DRF."""
from rest_framework.views import exception_handler as drf_exception_handler


def exception_handler(exc, context):
    """Добавляет к ответу человекочитаемое сообщение в поле ``detail``."""
    response = drf_exception_handler(exc, context)
    if response is not None and isinstance(response.data, dict):
        response.data.setdefault("status_code", response.status_code)
    return response
