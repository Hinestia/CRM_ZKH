"""Создаёт шаблон договора найма ``contract.docx`` для docxtpl.

Шаблон — обычный документ Word с полями Jinja2 вида ``{{ address }}``.
Юрист предприятия правит его в Word как любой другой документ; менять
код для этого не нужно. Команда создаёт стартовую версию, если файла нет.
"""
from django.conf import settings
from django.core.management.base import BaseCommand

TITLE = "ДОГОВОР НАЙМА ЖИЛОГО ПОМЕЩЕНИЯ № {{ contract_number }}"

PREAMBLE = (
    "{{ org_name }}, именуемое в дальнейшем «Наймодатель», в лице руководителя, "
    "действующего на основании Устава, с одной стороны, и гражданин(ка) "
    "{{ resident_name }}, {{ resident_birth_date }} года рождения, паспорт "
    "{{ resident_passport }}, выдан {{ resident_passport_issued_by }} "
    "{{ resident_passport_issue_date }}, СНИЛС {{ resident_snils }}, "
    "именуемый(ая) в дальнейшем «Наниматель», с другой стороны, заключили "
    "настоящий договор о нижеследующем."
)

SECTIONS = [
    (
        "1. Предмет договора",
        [
            "1.1. Наймодатель передаёт Нанимателю во владение и пользование жилое "
            "помещение по адресу: {{ address }}.",
            "1.2. Общая площадь помещения — {{ total_s_text }} кв. м, жилая площадь — "
            "{{ living_s_text }} кв. м. Количество проживающих — {{ residents_total }}, "
            "из них учитываются при начислении — {{ resident_count }}.",
            "1.3. Договор действует с {{ contract_date_from_long }} "
            "по {{ contract_date_to_long }}.",
        ],
    ),
    (
        "2. Права и обязанности Нанимателя",
        [
            "2.1. Наниматель обязуется использовать помещение по назначению, "
            "обеспечивать его сохранность и поддерживать в надлежащем состоянии.",
            "2.2. Наниматель обязуется вносить плату за жилое помещение и "
            "коммунальные услуги ежемесячно, не позднее десятого числа месяца, "
            "следующего за расчётным.",
            "2.3. Наниматель обязан сообщать Наймодателю об изменении состава "
            "проживающих в течение десяти дней.",
        ],
    ),
    (
        "3. Права и обязанности Наймодателя",
        [
            "3.1. Наймодатель обязуется передать Нанимателю помещение, пригодное "
            "для проживания, и обеспечивать предоставление коммунальных услуг.",
            "3.2. Наймодатель вправе требовать своевременного внесения платы "
            "и доступа в помещение для проверки его состояния в согласованное время.",
        ],
    ),
    (
        "4. Плата за помещение и коммунальные услуги",
        [
            "4.1. Размер платы определяется действующими тарифами, приведёнными "
            "в разделе 6 настоящего договора.",
            "4.2. Изменение тарифов не требует переоформления договора; новые "
            "тарифы применяются с даты их введения и на прошлые периоды "
            "не распространяются.",
        ],
    ),
    (
        "5. Лица, проживающие совместно с Нанимателем",
        [],
    ),
    (
        "6. Действующие тарифы на дату заключения договора",
        [],
    ),
    (
        "7. Заключительные положения",
        [
            "7.1. Договор составлен в двух экземплярах, имеющих равную "
            "юридическую силу, по одному для каждой из сторон.",
            "7.2. Во всём остальном, не предусмотренном настоящим договором, "
            "стороны руководствуются законодательством Российской Федерации.",
        ],
    ),
]


class Command(BaseCommand):
    help = "Создаёт стартовый шаблон договора documents/templates_docx/contract.docx."

    def add_arguments(self, parser):
        parser.add_argument(
            "--force",
            action="store_true",
            help="Перезаписать существующий шаблон.",
        )

    def handle(self, *args, **options):
        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Pt

        target_dir = settings.DOCX_TEMPLATE_DIR
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / "contract.docx"

        if target.exists() and not options["force"]:
            self.stdout.write(
                self.style.WARNING(f"Шаблон уже существует: {target}. Используйте --force.")
            )
            return

        document = Document()
        style = document.styles["Normal"]
        style.font.name = "Times New Roman"
        style.font.size = Pt(11)

        heading = document.add_paragraph()
        heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = heading.add_run(TITLE)
        run.bold = True
        run.font.size = Pt(13)

        meta = document.add_paragraph()
        meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
        meta.add_run("Лицевой счёт № {{ account_number }}")

        place = document.add_paragraph()
        place.add_run("{{ org_address }}").italic = True
        place.add_run("\t\t\t\t{{ today_long }}")

        document.add_paragraph(PREAMBLE)

        for title, points in SECTIONS:
            header = document.add_paragraph()
            header.add_run(title).bold = True
            for point in points:
                document.add_paragraph(point)

            if title.startswith("5."):
                table = document.add_table(rows=1, cols=4)
                table.style = "Table Grid"
                for index, caption in enumerate(
                    ["№", "ФИО", "Родство", "Дата рождения"]
                ):
                    table.rows[0].cells[index].text = caption
                # Цикл docxtpl по строкам таблицы: тег {%tr ...%} удаляет
                # собственную строку, поэтому открывающая и закрывающая
                # строки идут отдельно от строки с данными.
                table.add_row().cells[0].text = "{%tr for person in residents_table %}"
                data = table.add_row()
                data.cells[0].text = "{{ person.number }}"
                data.cells[1].text = "{{ person.name }}"
                data.cells[2].text = "{{ person.relation }}"
                data.cells[3].text = "{{ person.birth_date }}"
                table.add_row().cells[0].text = "{%tr endfor %}"

            if title.startswith("6."):
                table = document.add_table(rows=1, cols=3)
                table.style = "Table Grid"
                for index, caption in enumerate(["Услуга", "Тариф", "Единица"]):
                    table.rows[0].cells[index].text = caption
                table.add_row().cells[0].text = "{%tr for tariff in tariffs_table %}"
                data = table.add_row()
                data.cells[0].text = "{{ tariff.name }}"
                data.cells[1].text = "{{ tariff.price }}"
                data.cells[2].text = "{{ tariff.unit }}"
                table.add_row().cells[0].text = "{%tr endfor %}"

        document.add_paragraph()
        signatures = document.add_table(rows=2, cols=2)
        signatures.rows[0].cells[0].text = "Наймодатель"
        signatures.rows[0].cells[1].text = "Наниматель"
        signatures.rows[1].cells[0].text = "{{ org_name }}\n\n____________________ / ______________"
        signatures.rows[1].cells[1].text = "{{ resident_name }}\n\n____________________ / ______________"

        document.save(str(target))
        self.stdout.write(self.style.SUCCESS(f"Шаблон договора создан: {target}"))
