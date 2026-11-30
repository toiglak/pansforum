"""Testy jednostkowe modułu M2 z użyciem atrap (bez modeli użytkowników z M1)."""

from unittest.mock import Mock

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import ProtectedError
from django.test import SimpleTestCase, TestCase

from apps.categories.models import Category
from apps.categories.services import (
    CategoryInUseError,
    create_category,
    delete_category,
    is_admin,
    list_categories,
    update_category,
)
from core.contracts import ContentRef, PostRef, RoleName
from tests.fakes import FakeCategoryCatalog

ROLE_LEVEL = {"user": 0, "moderator": 1, "admin": 2}


class FakeAccessChecker:
    """Atrapa kontraktu AccessChecker przechowująca role użytkowników w słowniku w pamięci."""

    def __init__(self, roles: dict[int, RoleName]) -> None:
        self._roles = roles

    def is_author(self, user_id: int | None, target: PostRef | ContentRef) -> bool:
        return user_id is not None and target.author_id == user_id

    def has_role(self, user_id: int | None, role: RoleName) -> bool:
        current = self._roles.get(user_id) if user_id is not None else None
        return current is not None and ROLE_LEVEL[current] >= ROLE_LEVEL[role]


CHECKER = FakeAccessChecker({1: "admin", 2: "moderator", 3: "user"})
ADMIN_ID = 1
MODERATOR_ID = 2
USER_ID = 3


class FakeCategoryCatalogUnitTests(SimpleTestCase):
    """Testy jednostkowe kontraktu CategoryCatalog na atrapie w pamięci (bez bazy danych)."""

    def test_returns_true_for_existing_category_id(self) -> None:
        catalog = FakeCategoryCatalog(existing_ids=[1, 5])
        self.assertTrue(catalog.category_exists(5))

    def test_returns_false_for_missing_category_id(self) -> None:
        catalog = FakeCategoryCatalog(existing_ids=[1])
        self.assertFalse(catalog.category_exists(99))


class CategoryServicesUnitTests(TestCase):
    """Testy jednostkowe 4 usług kategorii z atrapą FakeAccessChecker zamiast modułu M1."""

    # --- Usługa 1: lista kategorii i sprawdzanie flagi admina (2 testy) ---

    def test_list_returns_categories_sorted_alphabetically(self) -> None:
        Category.objects.create(name="Sesja", slug="sesja")
        Category.objects.create(name="Akademik", slug="akademik")
        names = [cat.name for cat in list_categories()]
        self.assertEqual(names, ["Akademik", "Sesja"])
        self.assertTrue(is_admin(ADMIN_ID, CHECKER))

    def test_list_is_empty_when_no_categories_exist(self) -> None:
        self.assertEqual(list(list_categories()), [])
        self.assertFalse(is_admin(USER_ID, CHECKER))

    # --- Usługa 2: tworzenie kategorii (2 testy) ---

    def test_admin_creates_category_with_polish_slug(self) -> None:
        category = create_category(ADMIN_ID, "  Koła naukowe  ", description=" Projekty ", access_checker=CHECKER)
        self.assertEqual(category.name, "Koła naukowe")
        self.assertEqual(category.slug, "kola-naukowe")
        self.assertEqual(category.description, "Projekty")

    def test_create_denies_non_admin_and_rejects_invalid_data(self) -> None:
        with self.assertRaises(PermissionDenied):
            create_category(USER_ID, "Nowa", access_checker=CHECKER)

        create_category(ADMIN_ID, "Matematyka", access_checker=CHECKER)
        # Duplikat inną wielkością liter oraz zarezerwowany adres "wszystkie" kończą się błędem walidacji.
        with self.assertRaises(ValidationError):
            create_category(ADMIN_ID, "matematyka", access_checker=CHECKER)
        with self.assertRaises(ValidationError):
            create_category(ADMIN_ID, "Wszystkie", access_checker=CHECKER)

    # --- Usługa 3: edycja kategorii (2 testy) ---

    def test_admin_updates_category(self) -> None:
        category = create_category(ADMIN_ID, "Stara nazwa", access_checker=CHECKER)
        update_category(ADMIN_ID, category, "Nowa nazwa", slug="nowa-nazwa", description="Opis", access_checker=CHECKER)
        category.refresh_from_db()
        self.assertEqual(category.name, "Nowa nazwa")
        self.assertEqual(category.slug, "nowa-nazwa")

    def test_non_admin_cannot_update_category(self) -> None:
        category = create_category(ADMIN_ID, "Przedmioty", access_checker=CHECKER)
        with self.assertRaises(PermissionDenied):
            update_category(MODERATOR_ID, category, "Zmiana", access_checker=CHECKER)

    # --- Usługa 4: usuwanie kategorii (2 testy) ---

    def test_admin_deletes_empty_category(self) -> None:
        category = create_category(ADMIN_ID, "Tymczasowa", access_checker=CHECKER)
        delete_category(ADMIN_ID, category, access_checker=CHECKER)
        self.assertFalse(Category.objects.filter(pk=category.pk).exists())

    def test_non_admin_and_category_in_use_cannot_be_deleted(self) -> None:
        fake_category = Mock(spec=Category)
        fake_category.name = "Ogłoszenia"
        with self.assertRaises(PermissionDenied):
            delete_category(USER_ID, fake_category, access_checker=CHECKER)

        # Symulacja blokady klucza obcego (PROTECT), gdy do kategorii są przypisane posty.
        fake_category.delete.side_effect = ProtectedError("chronione", set())
        with self.assertRaises(CategoryInUseError):
            delete_category(ADMIN_ID, fake_category, access_checker=CHECKER)
