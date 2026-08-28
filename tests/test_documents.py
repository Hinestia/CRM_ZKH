"""Генерация печатных форм: договор .docx и PDF-квитанции/отчёты."""
import datetime as dt
import io
import re
import shutil
import tempfile
import zipfile
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from documents.utils import THIN_SPACE, amount_in_words, date_long_ru, money, period_ru
from users.models import Role

from .factories import (
    make_account,
    make_accrual,
    make_contract,
    make_employee,
    make_payment,
    make_resident,
    make_service,
    make_tariff,
)

PERIOD = dt.date(2026, 8, 1)
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class FormattingTests(TestCase):
    def test_money_uses_russian_separators(self):
        # Разряды разделяет неразрывный пробел — сумма не переносится.
        self.assertEqual(money(Decimal("4682.70")), f"4{THIN_SPACE}682,70")
        self.assertEqual(money(Decimal("-15902.10")), f"−15{THIN_SPACE}902,10")
        self.assertEqual(money(Decimal("123.45")), "123,45")
        self.assertEqual(money(Decimal("0")), "0,00")
        self.assertEqual(money(None), "0,00")

    def test_amount_in_words_declines_correctly(self):
        self.assertEqual(
            amount_in_words(Decimal("4682.70")),
            "четыре тысячи шестьсот восемьдесят два рубля 70 коп.",
        )
        self.assertEqual(
            amount_in_words(Decimal("1201.00")), "одна тысяча двести один рубль 00 коп."
        )
        self.assertEqual(amount_in_words(Decimal("0")), "ноль рублей 00 коп.")

    def test_dates_and_periods(self):
        self.assertEqual(date_long_ru(dt.date(2026, 8, 27)), "27 августа 2026 г.")
        self.assertEqual(period_ru(dt.date(2026, 8, 1)), "Август 2026")


class TempDocxTemplateMixin:
    """Генерирует шаблон договора во временный каталог.

    Без этого прогон тестов переписывает
    ``documents/templates_docx/contract.docx`` прямо в рабочем дереве:
    содержимое остаётся тем же, но метки времени внутри zip-архива
    меняются, и git после каждого запуска показывает изменённый файл.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._docx_dir = tempfile.mkdtemp(prefix="zkh-docx-")
        cls.enterClassContext(
            override_settings(DOCX_TEMPLATE_DIR=Path(cls._docx_dir))
        )
        call_command("make_contract_template", "--force", stdout=StringIO())

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._docx_dir, ignore_errors=True)
        super().tearDownClass()


class DocumentDownloadTests(TempDocxTemplateMixin, TestCase):

    def setUp(self):
        self.account = make_account()
        self.resident = make_resident(self.account)
        self.contract = make_contract(self.account)
        self.service = make_service()
        make_tariff(self.account, self.service, "22.90", dt.date(2026, 1, 1))
        make_accrual(self.account, self.service, PERIOD, "1241.18")
        make_payment(self.account, "500.00")
        self.client.force_login(make_employee("clerk", Role.STAFF))

    def docx_text(self, content: bytes) -> str:
        archive = zipfile.ZipFile(io.BytesIO(content))
        return re.sub(r"<[^>]+>", "", archive.read("word/document.xml").decode("utf-8"))

    def test_contract_docx_downloads_with_correct_mime(self):
        response = self.client.get(
            reverse("documents:contract_docx", args=[self.account.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], DOCX_MIME)
        self.assertIn("attachment", response["Content-Disposition"])

    def test_contract_contains_rendered_values_not_placeholders(self):
        response = self.client.get(
            reverse("documents:contract_docx", args=[self.account.pk])
        )
        text = self.docx_text(response.content)
        self.assertNotIn("{{", text)
        self.assertNotIn("{%", text)

    def test_contract_uses_the_single_address_format(self):
        response = self.client.get(
            reverse("documents:contract_docx", args=[self.account.pk])
        )
        text = self.docx_text(response.content)
        self.assertIn(self.account.get_full_address(), text)
        self.assertIn(self.resident.full_name, text)
        self.assertIn(self.contract.contract_number, text)

    def test_receipt_pdf_downloads(self):
        response = self.client.get(
            reverse("documents:receipt_pdf", args=[self.account.pk]) + "?period=2026-08"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))

    def test_receipt_batch_generates_single_pdf(self):
        make_account()
        response = self.client.post(
            reverse("documents:receipt_batch"), {"period": "2026-08"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b"%PDF"))

    def test_all_reports_generate(self):
        for key in ("accruals", "payments", "debtors", "turnover", "contracts"):
            with self.subTest(report=key):
                response = self.client.get(
                    reverse("documents:report_pdf", args=[key]) + "?period=2026-08"
                )
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.content.startswith(b"%PDF"))

    def test_unknown_report_redirects(self):
        response = self.client.get(reverse("documents:report_pdf", args=["unknown"]))
        self.assertEqual(response.status_code, 302)

    def test_documents_require_authentication(self):
        self.client.logout()
        response = self.client.get(
            reverse("documents:receipt_pdf", args=[self.account.pk])
        )
        self.assertEqual(response.status_code, 302)


class ReceiptContentTests(TestCase):
    """Сальдо в квитанции сходится с движением по счёту."""

    def setUp(self):
        self.account = make_account()
        make_resident(self.account)
        self.service = make_service()
        make_accrual(self.account, self.service, PERIOD, "1000.00")
        make_payment(self.account, "400.00", dt.date(2026, 8, 15))

    def test_receipt_saldo_arithmetic(self):
        from documents.generators import receipt_context

        context = receipt_context(self.account, PERIOD)
        self.assertEqual(context["charged"], f"1{THIN_SPACE}000,00")
        self.assertEqual(context["paid"], "400,00")
        self.assertEqual(context["opening"], "0,00")
        self.assertEqual(context["closing"], "−600,00")
        self.assertEqual(context["to_pay"], "600,00")

    def test_receipt_address_comes_from_single_source(self):
        from documents.generators import receipt_context

        context = receipt_context(self.account, PERIOD)
        self.assertEqual(context["address"], self.account.get_full_address())


class NumberFormattingInTemplatesTests(TestCase):
    """Разделитель разрядов включён для сумм, но не для номера счёта."""

    def setUp(self):
        self.account = make_account(account_number=4200310)
        make_resident(self.account)
        self.service = make_service()
        make_accrual(self.account, self.service, PERIOD, "4682.70")
        self.client.force_login(make_employee("clerk", Role.STAFF))

    def test_account_number_printed_without_group_separator(self):
        """Номер счёта — идентификатор: «4200310», а не «4 200 310»."""
        body = self.client.get(self.account.get_absolute_url()).content.decode()
        self.assertIn("4200310", body)
        self.assertNotIn(f"4{THIN_SPACE}200{THIN_SPACE}310", body)
        self.assertNotIn("4 200 310", body)

    def test_account_number_in_list_without_group_separator(self):
        body = self.client.get(reverse("accounts:account_list")).content.decode()
        self.assertIn("4200310", body)
        self.assertNotIn("4 200 310", body)

    def test_receipt_prints_plain_account_number(self):
        from django.template.loader import render_to_string

        from documents.generators import receipt_context

        html = render_to_string(
            "documents/pdf/_receipt_body.html", receipt_context(self.account, PERIOD)
        )
        self.assertIn(">4200310<", html.replace("</b>", "<"))

    def test_money_amounts_keep_group_separator_in_ui(self):
        """Суммы, наоборот, разделяются неразрывным пробелом: «4 682,70»."""
        body = self.client.get(self.account.get_absolute_url()).content.decode()
        self.assertIn(f"4{THIN_SPACE}682,70", body)


class ContractResidentFiguresTests(TempDocxTemplateMixin, TestCase):
    """В договоре число проживающих не должно расходиться со списком."""

    def setUp(self):
        self.account = make_account(resident_count=0)
        make_resident(self.account, is_main=True)
        make_resident(
            self.account,
            last_name="Соколов",
            first_name="Карим",
            is_main=False,
            relation="child",
            counted_in_accrual=False,
        )
        make_contract(self.account)
        self.client.force_login(make_employee("clerk", Role.STAFF))

    def contract_text(self) -> str:
        response = self.client.get(
            reverse("documents:contract_docx", args=[self.account.pk])
        )
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        return re.sub(r"<[^>]+>", "", archive.read("word/document.xml").decode("utf-8"))

    def test_contract_states_both_figures(self):
        text = self.contract_text()
        # Всего проживающих 2, в начислении участвует 1.
        self.assertIn("Количество проживающих — 2", text)
        self.assertIn("учитываются при начислении — 1", text)

    def test_contract_lists_every_resident(self):
        text = self.contract_text()
        for resident in self.account.residents.all():
            self.assertIn(resident.full_name, text)

    def test_areas_use_comma_in_docx(self):
        """docxtpl не знает о локали Django — форматируем сами."""
        text = self.contract_text()
        self.assertIn("54,20 кв. м", text)
        self.assertIn("38,60 кв. м", text)
        self.assertNotIn("54.20", text)


class HealthEndpointTests(TestCase):
    """Проба для healthcheck Docker: без неё nginx стартовал бы раньше web."""

    def test_healthz_open_without_authentication(self):
        response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

    def test_healthz_is_not_cached(self):
        response = self.client.get("/healthz")
        self.assertIn("no-cache", response.headers.get("Cache-Control", ""))


class HealthEndpointHostTests(TestCase):
    """Проба живучести не должна зависеть от ALLOWED_HOSTS.

    Docker обращается к контейнеру по сетевому имени, которого нет
    в списке разрешённых хостов. Пока проба шла обычным маршрутом,
    Django отвечал ей 400, контейнер оставался unhealthy, и nginx
    отказывался стартовать с «dependency failed to start».
    """

    @override_settings(ALLOWED_HOSTS=["192.168.10.199"])
    def test_healthz_answers_for_any_host(self):
        for host in ("web", "172.18.0.5", "192.168.10.199"):
            with self.subTest(host=host):
                response = self.client.get("/healthz", HTTP_HOST=host)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["status"], "ok")

    @override_settings(ALLOWED_HOSTS=["192.168.10.199"])
    def test_other_pages_still_guard_the_host(self):
        """Послабление касается только пробы, защита остальных цела."""
        self.assertEqual(
            self.client.get(reverse("users:login"), HTTP_HOST="web").status_code, 400
        )
        self.assertEqual(
            self.client.get(reverse("users:login"), HTTP_HOST="192.168.10.199").status_code,
            200,
        )

    def test_compose_probes_routable_address(self):
        """С localhost проба не заметила бы неверный bind gunicorn."""
        text = (Path(settings.BASE_DIR) / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertIn("http://web:8000/healthz", text)
        self.assertNotIn("http://localhost:8000/healthz", text)
