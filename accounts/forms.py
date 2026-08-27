from django import forms

from .models import Account, Contract, Resident

TEXT = {"class": "input"}
DATE = {"class": "input", "type": "date"}


class AccountForm(forms.ModelForm):
    class Meta:
        model = Account
        fields = (
            "account_number",
            "street",
            "house_num",
            "house_lit",
            "flat_num",
            "flat_lit",
            "total_s",
            "living_s",
            "resident_count",
            "status",
            "manager",
        )
        widgets = {
            "account_number": forms.NumberInput(attrs=TEXT),
            "street": forms.TextInput(attrs=TEXT),
            "house_num": forms.TextInput(attrs=TEXT),
            "house_lit": forms.TextInput(attrs=TEXT),
            "flat_num": forms.TextInput(attrs=TEXT),
            "flat_lit": forms.TextInput(attrs=TEXT),
            "total_s": forms.NumberInput(attrs={**TEXT, "step": "0.01"}),
            "living_s": forms.NumberInput(attrs={**TEXT, "step": "0.01"}),
            "resident_count": forms.NumberInput(attrs=TEXT),
            "manager": forms.Select(attrs=TEXT),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Когда карточки жильцов заведены, количество проживающих ведут
        # они: ручной ввод тут же будет перекрыт пересчётом, поэтому
        # поле показывается только для чтения.
        managed = self.instance.pk and self.instance.residents.exists()
        if managed:
            field = self.fields["resident_count"]
            field.disabled = True
            field.widget.attrs["readonly"] = True
            field.help_text = (
                "Считается по карточкам проживающих с флагом "
                "«Учитывать в начислении»."
            )

    def clean(self):
        cleaned = super().clean()
        total = cleaned.get("total_s")
        living = cleaned.get("living_s")
        if total is not None and living is not None and living > total:
            self.add_error("living_s", "Жилая площадь не может превышать общую.")
        return cleaned


class ResidentForm(forms.ModelForm):
    class Meta:
        model = Resident
        fields = (
            "last_name",
            "first_name",
            "third_name",
            "birth_date",
            "birth_place",
            "snils",
            "passport_series",
            "passport_number",
            "passport_issue_date",
            "passport_issued_by",
            "phone",
            "email",
            "relation",
            "registered_from",
            "counted_in_accrual",
            "is_main",
        )
        widgets = {
            "last_name": forms.TextInput(attrs={**TEXT, "placeholder": "Соколова"}),
            "first_name": forms.TextInput(attrs={**TEXT, "placeholder": "Мария"}),
            "third_name": forms.TextInput(attrs={**TEXT, "placeholder": "Игоревна"}),
            "birth_date": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "birth_place": forms.TextInput(attrs={**TEXT, "placeholder": "г. Новосибирск"}),
            "snils": forms.TextInput(attrs={**TEXT, "placeholder": "142-885-310 06"}),
            "passport_series": forms.TextInput(attrs={**TEXT, "placeholder": "40 12"}),
            "passport_number": forms.TextInput(attrs={**TEXT, "placeholder": "552310"}),
            "passport_issue_date": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "passport_issued_by": forms.TextInput(
                attrs={**TEXT, "placeholder": "ОУФМС России по г. Новосибирску"}
            ),
            "phone": forms.TextInput(attrs={**TEXT, "placeholder": "+7 913 220-14-08"}),
            "email": forms.EmailInput(attrs={**TEXT, "placeholder": "sokolova@mail.ru"}),
            "relation": forms.Select(attrs=TEXT),
            "registered_from": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
        }

    def __init__(self, *args, account=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.account = account or getattr(self.instance, "account", None)
        for name in ("birth_date", "passport_issue_date", "registered_from"):
            self.fields[name].widget.format = "%Y-%m-%d"
            self.fields[name].input_formats = ["%Y-%m-%d", "%d.%m.%Y"]

    def clean_is_main(self):
        is_main = self.cleaned_data.get("is_main")
        if not is_main or self.account is None:
            return is_main
        existing = Resident.objects.filter(account=self.account, is_main=True)
        if self.instance.pk:
            existing = existing.exclude(pk=self.instance.pk)
        if existing.exists():
            raise forms.ValidationError(
                "У лицевого счёта уже есть наниматель. "
                "Сначала снимите флаг с текущего нанимателя."
            )
        return is_main

    def save(self, commit=True):
        resident = super().save(commit=False)
        if self.account is not None:
            resident.account = self.account
        if commit:
            resident.save()
        return resident


class ContractForm(forms.ModelForm):
    close_previous = forms.BooleanField(
        label="Закрыть действующий договор",
        required=False,
        initial=True,
        help_text="Текущий договор будет закрыт датой, предшествующей началу нового.",
    )

    class Meta:
        model = Contract
        fields = ("contract_number", "date_from", "date_to")
        widgets = {
            "contract_number": forms.TextInput(attrs={**TEXT, "placeholder": "15-А/2026"}),
            "date_from": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "date_to": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
        }

    def __init__(self, *args, account=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.account = account or getattr(self.instance, "account", None)
        for name in ("date_from", "date_to"):
            self.fields[name].widget.format = "%Y-%m-%d"
            self.fields[name].input_formats = ["%Y-%m-%d", "%d.%m.%Y"]

    def clean(self):
        cleaned = super().clean()
        date_from, date_to = cleaned.get("date_from"), cleaned.get("date_to")
        if date_from and date_to and date_to < date_from:
            self.add_error("date_to", "Дата окончания не может быть раньше даты начала.")
        number = cleaned.get("contract_number")
        if number and self.account is not None:
            clash = Contract.objects.filter(account=self.account, contract_number=number)
            if self.instance.pk:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                self.add_error("contract_number", "Договор с таким номером по счёту уже есть.")
        return cleaned
