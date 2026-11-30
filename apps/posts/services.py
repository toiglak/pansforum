"""M3 (posts) — logika postów, wyszukiwanie, sortowanie i kontrakty dla innych modułów."""

from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q, QuerySet, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.accounts.services import DjangoAccessChecker
from apps.categories.models import Category
from core.contracts import (
    AccessChecker,
    CategoryCatalog,
    ContentKind,
    ContentRef,
    PostRef,
)

from .models import Post

TITLE_MAX_LENGTH = 200
SEARCH_MAX_LENGTH = 100
ALL_CATEGORIES_SLUG = "wszystkie"

# Okresy dla sortowania "Najwyżej oceniane" — takie same jak w ui_preview
TOP_PERIODS = [
    {"slug": "today", "label": "Dzisiaj", "days": 1},
    {"slug": "week", "label": "W tym tygodniu", "days": 7},
    {"slug": "month", "label": "W tym miesiącu", "days": 30},
    {"slug": "semester", "label": "W tym semestrze", "days": 150},
    {"slug": "all", "label": "Od początku", "days": None},
]
PERIOD_BY_SLUG = {item["slug"]: item for item in TOP_PERIODS}


# --- Kontrakty między modułami (core/contracts.py) ---

class LocalCategoryCatalog:
    """Tymczasowa implementacja CategoryCatalog (1 linijka do podmiany po merge M2)."""

    def category_exists(self, category_id: int) -> bool:
        return Category.objects.filter(pk=category_id).exists()


class DjangoPostReader:
    """Kontrakt PostReader dla M4 — zwraca tylko istniejący i publiczny post."""

    def get_post(self, post_id: int) -> PostRef | None:
        post = Post.objects.filter(pk=post_id, is_hidden=False).first()
        if post is None:
            return None
        return PostRef(
            id=post.pk,
            author_id=post.author_id,
            category_id=post.category_id,
            hidden=post.is_hidden,
        )


class DjangoPostContentLookup:
    """Kontrakt ContentLookup dla M5 i M6 — obsługuje cele typu 'post'."""

    def get_target(self, kind: ContentKind, id: int) -> ContentRef | None:
        if kind != "post":
            return None
        post = Post.objects.filter(pk=id).first()
        if post is None:
            return None
        return ContentRef(
            kind="post",
            id=post.pk,
            author_id=post.author_id,
            hidden=post.is_hidden,
        )


class DjangoPostModeration:
    """Kontrakt ContentModeration dla M6 — ukrywa post bez usuwania go z bazy."""

    def hide_content(self, kind: ContentKind, id: int) -> bool:
        if kind != "post":
            return False
        updated = Post.objects.filter(pk=id).update(is_hidden=True)
        return updated > 0


# --- Pomocniki wstrzykiwania zależności (ułatwiają podmianę na atrapy w testach) ---

def _get_access_checker(access_checker: AccessChecker | None) -> AccessChecker:
    return access_checker or DjangoAccessChecker()


def _get_category_catalog(category_catalog: CategoryCatalog | None) -> CategoryCatalog:
    # Po merge M2 można tu podmienić na DjangoCategoryCatalog z apps.categories.services
    return category_catalog or LocalCategoryCatalog()


def _to_post_ref(post: Post) -> PostRef:
    return PostRef(
        id=post.pk,
        author_id=post.author_id,
        category_id=post.category_id,
        hidden=post.is_hidden,
    )


# --- Uprawnienia ---

def can_edit_post(
    actor_id: int | None,
    post: Post,
    access_checker: AccessChecker | None = None,
) -> bool:
    # Edytować może tylko autor posta
    checker = _get_access_checker(access_checker)
    return checker.is_author(actor_id, _to_post_ref(post))


def can_delete_post(
    actor_id: int | None,
    post: Post,
    access_checker: AccessChecker | None = None,
) -> bool:
    # Usuwać może autor albo admin (moderator ma osobne ukrywanie)
    checker = _get_access_checker(access_checker)
    ref = _to_post_ref(post)
    return checker.is_author(actor_id, ref) or checker.has_role(actor_id, "admin")


# --- Walidacja i CRUD postów ---

def validate_post_fields(
    title: str,
    body: str,
    category_id: int | None,
    category_catalog: CategoryCatalog | None = None,
) -> tuple[str, str]:
    """Sprawdza tytuł, treść i czy wybrana kategoria istnieje."""
    clean_title = (title or "").strip()
    clean_body = (body or "").strip()
    errors: dict[str, str] = {}

    if not clean_title:
        errors["title"] = "Podaj tytuł posta."
    elif len(clean_title) > TITLE_MAX_LENGTH:
        errors["title"] = f"Tytuł może mieć maksymalnie {TITLE_MAX_LENGTH} znaków."

    if not clean_body:
        errors["body"] = "Wpisz treść posta."

    catalog = _get_category_catalog(category_catalog)
    if not category_id or not catalog.category_exists(category_id):
        errors["category"] = "Wybrana kategoria nie istnieje."

    if errors:
        raise ValidationError(errors)
    return clean_title, clean_body


def create_post(
    actor_id: int | None,
    category_id: int | None,
    title: str,
    body: str,
    *,
    access_checker: AccessChecker | None = None,
    category_catalog: CategoryCatalog | None = None,
) -> Post:
    """Tworzy nowy post po sprawdzeniu roli użytkownika i pól formularza."""
    checker = _get_access_checker(access_checker)
    if not checker.has_role(actor_id, "user"):
        raise PermissionDenied("Musisz mieć aktywne konto, żeby dodać post.")

    clean_title, clean_body = validate_post_fields(title, body, category_id, category_catalog)
    return Post.objects.create(
        author_id=actor_id,
        category_id=category_id,
        title=clean_title,
        body=clean_body,
    )


def update_post(
    actor_id: int | None,
    post: Post,
    category_id: int | None,
    title: str,
    body: str,
    *,
    access_checker: AccessChecker | None = None,
    category_catalog: CategoryCatalog | None = None,
) -> Post:
    """Aktualizuje post (tylko autor)."""
    if not can_edit_post(actor_id, post, access_checker):
        raise PermissionDenied("Tylko autor może edytować swój post.")

    clean_title, clean_body = validate_post_fields(title, body, category_id, category_catalog)
    post.category_id = category_id
    post.title = clean_title
    post.body = clean_body
    post.save(update_fields=["category", "title", "body", "updated_at"])
    return post


def delete_post(
    actor_id: int | None,
    post: Post,
    *,
    access_checker: AccessChecker | None = None,
) -> None:
    """Usuwa post z bazy (autor lub admin)."""
    if not can_delete_post(actor_id, post, access_checker):
        raise PermissionDenied("Nie masz uprawnień do usunięcia tego posta.")
    post.delete()


# --- Odczyt, filtrowanie, wyszukiwanie i sortowanie ---

def list_posts(
    *,
    category_slug: str = ALL_CATEGORIES_SLUG,
    search_query: str = "",
    sort: str = "recent",
    period: str = "all",
) -> QuerySet[Post]:
    """Zwraca publiczne posty z filtrowaniem, wyszukiwaniem i sortowaniem."""
    qs = (
        Post.objects.filter(is_hidden=False)
        .select_related("author", "category")
        .annotate(score=Coalesce(Sum("votes__value"), 0))
    )

    if category_slug and category_slug != ALL_CATEGORIES_SLUG:
        qs = qs.filter(category__slug=category_slug)

    query = (search_query or "").strip()[:SEARCH_MAX_LENGTH]
    if query:
        qs = qs.filter(Q(title__icontains=query) | Q(body__icontains=query))

    if sort == "top":
        period_info = PERIOD_BY_SLUG.get(period, PERIOD_BY_SLUG["all"])
        if period_info["days"] is not None:
            cutoff = timezone.now() - timedelta(days=period_info["days"])
            qs = qs.filter(created_at__gte=cutoff)
        return qs.order_by("-score", "-created_at")

    return qs.order_by("-created_at")


def attach_comments_count(posts: list[Post]) -> list[Post]:
    """Dopina liczbę widocznych komentarzy do listy postów (osobne zapytanie, żeby nie psuć Sum z głosów)."""
    if not posts:
        return posts
    ids = [post.pk for post in posts]
    counts = dict(
        Post.objects.filter(pk__in=ids)
        .annotate(cnt=Count("comments", filter=Q(comments__is_hidden=False)))
        .values_list("pk", "cnt")
    )
    for post in posts:
        post.comments_count = counts.get(post.pk, 0)
    return posts


def get_public_post(post_id: int) -> Post | None:
    """Pobiera pojedynczy publiczny post razem z bilansem głosów."""
    return (
        Post.objects.filter(pk=post_id, is_hidden=False)
        .select_related("author", "category")
        .annotate(score=Coalesce(Sum("votes__value"), 0))
        .first()
    )


def get_user_vote(post: Post, user_id: int | None) -> int:
    """Zwraca głos użytkownika na post (+1, -1 lub 0 jeśli nie głosował)."""
    if not user_id:
        return 0
    return post.votes.filter(user_id=user_id).values_list("value", flat=True).first() or 0
