"""Logika biznesowa kategorii (M2), sprawdzanie roli administratora i kontrakt dla modułu postów (M3)."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError, QuerySet
from django.utils.text import slugify

from apps.accounts.services import DjangoAccessChecker
from core.contracts import AccessChecker

from .models import Category

NAME_MAX_LENGTH = 100
SLUG_MAX_LENGTH = 120
# Tablica na stronie głównej rezerwuje parametr ?category=wszystkie dla widoku wszystkich postów,
# więc żadna pojedyncza kategoria nie może zająć tego adresu.
RESERVED_SLUG = "wszystkie"


class CategoryInUseError(Exception):
    """Wyjątek oznaczający próbę usunięcia kategorii, do której są przypisane posty."""


class DjangoCategoryCatalog:
    """Realizacja kontraktu CategoryCatalog z core/contracts.py dla modułu M3 (posty).

    Pozwala modułowi postów sprawdzić jednym zapytaniem istnienie kategorii
    bez bezpośredniego importowania modelu Category.
    """

    def category_exists(self, category_id: int) -> bool:
        return Category.objects.filter(pk=category_id).exists()


def is_admin(actor_id: int | None, access_checker: AccessChecker | None = None) -> bool:
    """Sprawdza przez kontrakt AccessChecker, czy użytkownik posiada rolę administratora forum.

    Domyślnie korzysta z DjangoAccessChecker z modułu M1, natomiast w testach jednostkowych
    przyjmuje lekką atrapę działającą w pamięci bez dostępu do tabel użytkowników.
    """
    checker = access_checker or DjangoAccessChecker()
    return checker.has_role(actor_id, "admin")


def ensure_admin(actor_id: int | None, access_checker: AccessChecker | None = None) -> None:
    """Przerywa operację wyjątkiem 403 Forbidden, gdy użytkownik nie ma roli administratora."""
    if not is_admin(actor_id, access_checker):
        raise PermissionDenied("Operacja wymaga roli administratora.")


def build_category_slug(name: str, raw_slug: str = "") -> str:
    """Tworzy uproszczony adres URL (slug) z podanego tekstu lub z nazwy kategorii."""
    # Funkcja slugify() zamienia ą, ć, ę, ń, ó, ś, ź, ż, ale pomija polskie litery ł oraz Ł,
    # dlatego ich zamiana odbywa się przed wywołaniem slugify().
    source = (raw_slug.strip() or name).replace("ł", "l").replace("Ł", "L")
    slug = slugify(source)
    if not slug:
        raise ValidationError({"slug": "Nie można utworzyć adresu z podanej nazwy. Użyj liter lub cyfr."})
    return slug


def validate_category_fields(
    name: str, raw_slug: str = "", exclude_id: int | None = None
) -> tuple[str, str]:
    """Wspólna walidacja nazwy i adresu wywoływana przez formularz HTML oraz funkcje zapisu.

    Zwraca oczyszczoną parę (nazwa, slug) albo rzuca ValidationError ze słownikiem błędów pól.
    """
    name = name.strip()
    if not name:
        raise ValidationError({"name": "Podaj nazwę kategorii."})
    if len(name) > NAME_MAX_LENGTH:
        raise ValidationError({"name": f"Nazwa może mieć najwyżej {NAME_MAX_LENGTH} znaków."})

    slug = build_category_slug(name, raw_slug)
    if len(slug) > SLUG_MAX_LENGTH:
        raise ValidationError({"slug": f"Adres może mieć najwyżej {SLUG_MAX_LENGTH} znaków."})
    if slug == RESERVED_SLUG:
        raise ValidationError({"slug": "Ten adres jest zarezerwowany. Wybierz inny."})

    # Przy edycji aktualny rekord jest pomijany, żeby nie zgłaszał kolizji sam ze sobą.
    others = Category.objects.all()
    if exclude_id is not None:
        others = others.exclude(pk=exclude_id)

    # PostgreSQL przy zwykłym unique=True rozróżnia wielkość liter, stąd porównanie przez operator iexact.
    errors: dict[str, str] = {}
    if others.filter(name__iexact=name).exists():
        errors["name"] = "Kategoria o takiej nazwie już istnieje."
    if others.filter(slug__iexact=slug).exists():
        errors["slug"] = "Kategoria o takim adresie już istnieje."
    if errors:
        raise ValidationError(errors)
    return name, slug


def list_categories() -> QuerySet[Category]:
    """Zwraca wszystkie kategorie posortowane alfabetycznie zgodnie z ustawieniem ordering w modelu."""
    return Category.objects.all()


def _save(category: Category) -> None:
    """Zapisuje kategorię w punkcie przywracania, zamieniając równoczesny konflikt zapisu na błąd walidacji."""
    try:
        with transaction.atomic():
            category.save()
    except IntegrityError as exc:
        raise ValidationError("Kategoria o takiej nazwie lub adresie już istnieje.") from exc


def create_category(
    actor_id: int | None,
    name: str,
    slug: str = "",
    description: str = "",
    access_checker: AccessChecker | None = None,
) -> Category:
    """Tworzy nową kategorię po weryfikacji roli administratora i poprawności pól."""
    ensure_admin(actor_id, access_checker)
    clean_name, clean_slug = validate_category_fields(name, slug)
    category = Category(name=clean_name, slug=clean_slug, description=description.strip())
    _save(category)
    return category


def update_category(
    actor_id: int | None,
    category: Category,
    name: str,
    slug: str = "",
    description: str = "",
    access_checker: AccessChecker | None = None,
) -> Category:
    """Aktualizuje istniejącą kategorię po weryfikacji roli administratora i unikalności pól."""
    ensure_admin(actor_id, access_checker)
    category.name, category.slug = validate_category_fields(name, slug, exclude_id=category.pk)
    category.description = description.strip()
    _save(category)
    return category


def delete_category(
    actor_id: int | None, category: Category, access_checker: AccessChecker | None = None
) -> None:
    """Usuwa kategorię, jeśli użytkownik ma rolę administratora i kategoria nie zawiera postów."""
    ensure_admin(actor_id, access_checker)
    try:
        category.delete()
    except ProtectedError as exc:
        # Przechwycenie standardowego wyjątku Django (z klucza obcego PROTECT w Post.category)
        # pozwala obsłużyć blokadę bazy bez importowania modelu Post z modułu M3.
        raise CategoryInUseError(category.name) from exc
