"""Единый формат адреса — Account.get_full_address()."""
from django.test import TestCase

from .factories import make_account


class AddressFormatTests(TestCase):
    def test_full_address_matches_reference_format(self):
        """Эталон из технического задания и дизайн-макета."""
        account = make_account(
            street="проспект Ленина", house_num="65", house_lit="а", flat_num="10"
        )
        self.assertEqual(account.get_full_address(), "проспект Ленина, д.65 к.а, кв.10")

    def test_house_without_letter(self):
        account = make_account(
            street="улица Кирова", house_num="12", house_lit="", flat_num="88"
        )
        self.assertEqual(account.get_full_address(), "улица Кирова, д.12, кв.88")

    def test_flat_letter_appended_without_space(self):
        account = make_account(
            street="улица Садовая", house_num="3", house_lit="в", flat_num="2", flat_lit="а"
        )
        self.assertEqual(account.get_full_address(), "улица Садовая, д.3 к.в, кв.2а")

    def test_private_house_without_flat(self):
        """Частный дом: компонент квартиры отсутствует, а не пустует."""
        account = make_account(
            street="переулок Тихий", house_num="4", house_lit="", flat_num="", flat_lit=""
        )
        self.assertEqual(account.get_full_address(), "переулок Тихий, д.4")

    def test_property_alias_matches_method(self):
        """Шаблоны используют {{ account.full_address }} — тот же результат."""
        account = make_account()
        self.assertEqual(account.full_address, account.get_full_address())

    def test_empty_address_is_dash(self):
        account = make_account(street="", house_num="", flat_num="")
        self.assertEqual(account.get_full_address(), "—")
