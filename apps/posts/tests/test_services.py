"""Testy serwisów i kontraktów modułu M3 (z atrapami i z bazą danych)."""

from datetime import timedelta
from unittest.mock import Mock

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from apps.accounts.models import Profile
from apps.categories.models import Category
from apps.comments.models import Comment
from apps.posts.models import Post
from apps.posts.services import (
    DjangoPostContentLookup,
    DjangoPostModeration,
    DjangoPostReader,
    attach_comments_count,
    create_post,
    delete_post,
    list_posts,
    update_post,
    validate_post_fields,
)
from apps.votes.models import Vote
from tests.fakes import FakeCategoryCatalog

from .fakes import FakeAccessChecker

User = get_user_model()


class PostServicesWithFakesTests(SimpleTestCase):
    """Testy jednostkowe bez bazy — korzystają wyłącznie z atrap CategoryCatalog i AccessChecker."""

    def setUp(self) -> None:
        self.catalog = FakeCategoryCatalog(existing_ids=[1, 2])
        self.checker = FakeAccessChecker({10: "user", 20: "moderator", 30: "admin"})

    def test_validate_rejects_missing_category(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            validate_post_fields("Tytuł", "Treść", 999, category_catalog=self.catalog)
        self.assertIn("category", ctx.exception.message_dict)

    def test_validate_rejects_blank_fields_and_too_long_title(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            validate_post_fields("   ", "   ", 1, category_catalog=self.catalog)
        self.assertIn("title", ctx.exception.message_dict)
        self.assertIn("body", ctx.exception.message_dict)

        with self.assertRaises(ValidationError) as ctx:
            validate_post_fields("a" * 201, "Treść", 1, category_catalog=self.catalog)
        self.assertIn("title", ctx.exception.message_dict)

    def test_create_denied_without_user_role(self) -> None:
        for actor_id in (None, 999):
            with self.assertRaises(PermissionDenied):
                create_post(
                    actor_id,
                    1,
                    "Tytuł",
                    "Treść",
                    access_checker=self.checker,
                    category_catalog=self.catalog,
                )

    def test_edit_and_delete_denied_for_non_author(self) -> None:
        fake_post = Mock(spec=Post, pk=5, author_id=10, category_id=1, is_hidden=False)

        # Inny użytkownik, moderator ani admin nie mogą edytować cudzego posta
        for actor_id in (None, 20, 30, 999):
            with self.assertRaises(PermissionDenied):
                update_post(
                    actor_id,
                    fake_post,
                    1,
                    "Nowy tytuł",
                    "Nowa treść",
                    access_checker=self.checker,
                    category_catalog=self.catalog,
                )

        # Gość i moderator nie mogą usunąć cudzego posta
        for actor_id in (None, 20, 999):
            with self.assertRaises(PermissionDenied):
                delete_post(actor_id, fake_post, access_checker=self.checker)
        fake_post.delete.assert_not_called()


class PostServicesDatabaseTests(TestCase):
    """Testy CRUD, filtrowania, wyszukiwania, sortowania i kontraktów M3 z bazą."""

    def setUp(self) -> None:
        self.author = User.objects.create_user(username="jan", password="secret123!")
        Profile.objects.create(user=self.author, role=Profile.Role.USER)

        self.other = User.objects.create_user(username="ania", password="secret123!")
        Profile.objects.create(user=self.other, role=Profile.Role.USER)

        self.admin = User.objects.create_user(username="admin_user", password="secret123!")
        Profile.objects.create(user=self.admin, role=Profile.Role.ADMIN)

        self.cat_sesja = Category.objects.create(name="Sesja", slug="sesja")
        self.cat_ogloszenia = Category.objects.create(name="Ogłoszenia", slug="ogloszenia")
        self.catalog = FakeCategoryCatalog(existing_ids=[self.cat_sesja.pk, self.cat_ogloszenia.pk])

    def test_crud_happy_path_and_admin_delete(self) -> None:
        post = create_post(
            self.author.pk,
            self.cat_sesja.pk,
            "  Pytanie o egzamin  ",
            "  Kiedy jest termin?  ",
            category_catalog=self.catalog,
        )
        self.assertEqual(post.title, "Pytanie o egzamin")
        self.assertEqual(post.body, "Kiedy jest termin?")

        updated = update_post(
            self.author.pk,
            post,
            self.cat_ogloszenia.pk,
            "Zmieniony tytuł",
            "Zmieniona treść",
            category_catalog=self.catalog,
        )
        self.assertEqual(updated.category_id, self.cat_ogloszenia.pk)
        self.assertEqual(updated.title, "Zmieniony tytuł")

        # Admin może usunąć cudzy post
        delete_post(self.admin.pk, updated)
        self.assertFalse(Post.objects.filter(pk=post.pk).exists())

    def test_list_posts_filters_searches_and_sorts(self) -> None:
        old_post = Post.objects.create(
            author=self.author,
            category=self.cat_ogloszenia,
            title="Stare ogłoszenie",
            body="Materiały z biblioteki",
        )
        # Cofamy datę utworzenia starego posta o 10 dni
        Post.objects.filter(pk=old_post.pk).update(created_at=timezone.now() - timedelta(days=10))

        new_post = Post.objects.create(
            author=self.author,
            category=self.cat_sesja,
            title="Nowe pytanie o kolokwium",
            body="Czy wolno mieć notatki?",
        )
        hidden_post = Post.objects.create(
            author=self.author,
            category=self.cat_sesja,
            title="Ukryty post",
            body="Nie powinien się pokazać",
            is_hidden=True,
        )

        # Dodajemy głosy i komentarze (stary post ma wyższy wynik)
        Vote.objects.create(user=self.author, post=old_post, value=Vote.Value.UP)
        Vote.objects.create(user=self.other, post=old_post, value=Vote.Value.UP)
        Vote.objects.create(user=self.author, post=new_post, value=Vote.Value.UP)
        Comment.objects.create(post=new_post, author=self.other, body="Widoczny komentarz")
        Comment.objects.create(post=new_post, author=self.other, body="Ukryty", is_hidden=True)

        # Domyślnie: najnowsze, bez ukrytych
        recent = list(list_posts())
        self.assertEqual([p.pk for p in recent], [new_post.pk, old_post.pk])
        self.assertNotIn(hidden_post.pk, [p.pk for p in recent])

        # Licznik komentarzy pomija ukryte
        attach_comments_count(recent)
        self.assertEqual(recent[0].comments_count, 1)
        self.assertEqual(recent[1].comments_count, 0)

        # Filtr po kategorii
        by_cat = list(list_posts(category_slug="sesja"))
        self.assertEqual([p.pk for p in by_cat], [new_post.pk])

        # Wyszukiwanie po tytule i treści
        by_search = list(list_posts(search_query="biblioteki"))
        self.assertEqual([p.pk for p in by_search], [old_post.pk])

        # Sortowanie top (od początku) — wygrywa old_post z wynikiem +2
        top_all = list(list_posts(sort="top", period="all"))
        self.assertEqual([p.pk for p in top_all], [old_post.pk, new_post.pk])

        # Sortowanie top za dzisiaj — zostaje tylko new_post
        top_today = list(list_posts(sort="top", period="today"))
        self.assertEqual([p.pk for p in top_today], [new_post.pk])

    def test_contracts_reader_lookup_and_moderation(self) -> None:
        post = Post.objects.create(
            author=self.author,
            category=self.cat_sesja,
            title="Post do kontraktów",
            body="Treść",
        )
        reader = DjangoPostReader()
        lookup = DjangoPostContentLookup()
        moderation = DjangoPostModeration()

        # Publiczny post jest widoczny dla PostReader i ContentLookup
        ref = reader.get_post(post.pk)
        self.assertIsNotNone(ref)
        self.assertEqual(ref.author_id, self.author.pk)

        target = lookup.get_target("post", post.pk)
        self.assertIsNotNone(target)
        self.assertFalse(target.hidden)
        self.assertIsNone(lookup.get_target("comment", post.pk))

        # Moderacja ukrywa bez fizycznego usuwania z bazy
        self.assertFalse(moderation.hide_content("comment", post.pk))
        self.assertFalse(moderation.hide_content("post", 999999))
        self.assertTrue(moderation.hide_content("post", post.pk))

        self.assertTrue(Post.objects.filter(pk=post.pk, is_hidden=True).exists())
        self.assertIsNone(reader.get_post(post.pk))
        hidden_target = lookup.get_target("post", post.pk)
        self.assertIsNotNone(hidden_target)
        self.assertTrue(hidden_target.hidden)
