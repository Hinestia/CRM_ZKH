from rest_framework import serializers

from .models import Account, Contract, Resident


class ResidentSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)
    short_name = serializers.CharField(read_only=True)

    class Meta:
        model = Resident
        fields = (
            "id",
            "account",
            "last_name",
            "first_name",
            "third_name",
            "full_name",
            "short_name",
            "birth_date",
            "birth_place",
            "phone",
            "email",
            "snils",
            "passport_series",
            "passport_number",
            "passport_issue_date",
            "passport_issued_by",
            "relation",
            "registered_from",
            "counted_in_accrual",
            "is_main",
        )

    def validate(self, attrs):
        is_main = attrs.get("is_main", getattr(self.instance, "is_main", False))
        account = attrs.get("account", getattr(self.instance, "account", None))
        if is_main and account is not None:
            clash = Resident.objects.filter(account=account, is_main=True)
            if self.instance is not None:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                raise serializers.ValidationError(
                    {"is_main": "У лицевого счёта уже есть наниматель."}
                )
        return attrs


class ContractSerializer(serializers.ModelSerializer):
    state_label = serializers.CharField(read_only=True)

    class Meta:
        model = Contract
        fields = (
            "id",
            "account",
            "contract_number",
            "date_from",
            "date_to",
            "closed",
            "state_label",
        )

    def validate(self, attrs):
        date_from = attrs.get("date_from", getattr(self.instance, "date_from", None))
        date_to = attrs.get("date_to", getattr(self.instance, "date_to", None))
        if date_from and date_to and date_to < date_from:
            raise serializers.ValidationError(
                {"date_to": "Дата окончания не может быть раньше даты начала."}
            )
        return attrs


class AccountSerializer(serializers.ModelSerializer):
    full_address = serializers.CharField(source="get_full_address", read_only=True)
    balance = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    balance_state = serializers.CharField(read_only=True)
    main_resident_name = serializers.SerializerMethodField()

    class Meta:
        model = Account
        fields = (
            "id",
            "account_number",
            "street",
            "house_num",
            "house_lit",
            "flat_num",
            "flat_lit",
            "full_address",
            "total_s",
            "living_s",
            "resident_count",
            "balance",
            "balance_state",
            "status",
            "manager",
            "main_resident_name",
        )

    def get_main_resident_name(self, obj) -> str:
        resident = obj.main_resident
        return resident.short_name if resident else ""

    def validate(self, attrs):
        total = attrs.get("total_s", getattr(self.instance, "total_s", None))
        living = attrs.get("living_s", getattr(self.instance, "living_s", None))
        if total is not None and living is not None and living > total:
            raise serializers.ValidationError(
                {"living_s": "Жилая площадь не может превышать общую."}
            )
        return attrs


class AccountDetailSerializer(AccountSerializer):
    residents = ResidentSerializer(many=True, read_only=True)
    contracts = ContractSerializer(many=True, read_only=True)

    class Meta(AccountSerializer.Meta):
        fields = AccountSerializer.Meta.fields + ("residents", "contracts")
