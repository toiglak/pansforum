"""Testy widoków HTTP modułu M3 (tablica, szczegóły, CRUD i uprawnienia)."""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import Profile
from apps.categories.models import Category
from apps.posts.models import Post

User = get_user_model()


class PostViewsTests(TestCase):
    def setUp(self) -> None:
        self.author = User.objects.create_user(username="kasia", password="secret123!")
        Profile.objects.create(user=self.author, role=Profile.Role.USER)

        self.other = User.objects.create_user(username="tomek", password="secret123!")
        Profile.objects.create(user=self.other, role=Profile.Role.USER)

        self.admin = User.objects.create_user(username="admin_m3", password="secret123!")
        Profile.objects.create(user=self.admin, role=Profile.Role.ADMIN)

        self.cat1 = Category.objects.create(name="Przedmioty", slug="przedmioty")
        self.cat2 = Category.objects.create(name="Ogłoszenia", slug="ogloszenia")

        self.post = Post.objects.create(
            author=self.author,
            category=self.cat1,
            title="Projekt z zasad programowania",
            body="Jak działa moduł M3?",
        )

    def test_post_list_renders_filter_search_and_empty_state(self) -> None:
        resp = self.client.get(reverse("posts:post_list"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Projekt z zasad programowania")

        # Filtr kategorii z brakiem wyników pokazuje stan pusty
        empty = self.client.get(reverse("posts:post_list"), {"category": "ogloszenia"})
        self.assertContains(empty, "Brak postów")

        # Wyszukiwanie po fragmencie treści
        found = self.client.get(reverse("posts:post_list"), {"search": "1", "q": "moduł M3"})
        self.assertContains(found, "Projekt z zasad programowania")

    def test_post_detail_renders_integration_context_and_404_for_hidden(self) -> None:
        url = reverse("posts:post_detail", args=[self.post.pk])
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["post"].pk, self.post.pk)
        self.assertIn("comments", resp.context)
        self.assertIn("score", resp.context)
        self.assertIn("user_vote", resp.context)

        # Ukryty lub nieistniejący post zwraca 404
        self.post.is_hidden = True
        self.post.save(update_fields=["is_hidden"])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(reverse("posts:post_detail", args=[99999])).status_code, 404)

    def test_create_post_requires_login_and_validates_input(self) -> None:
        create_url = reverse("posts:post_create")

        # Gość trafia na stronę logowania
        guest_resp = self.client.get(create_url)
        self.assertEqual(guest_resp.status_code, 302)
        self.assertIn("/accounts/login/", guest_resp.url)

        self.client.force_login(self.author)

        # Błąd walidacji przy pustym tytule
        bad_resp = self.client.post(create_url, {"category": self.cat1.pk, "title": "", "body": "Treść"})
        self.assertEqual(bad_resp.status_code, 200)
        self.assertEqual(Post.objects.count(), 1)

        # Poprawne dodanie posta
        ok_resp = self.client.post(
            create_url,
            {"category": self.cat2.pk, "title": "Nowy wpis", "body": "Opis wpisu"},
        )
        self.assertEqual(ok_resp.status_code, 302)
        self.assertEqual(Post.objects.count(), 2)

    def test_edit_post_only_for_author(self) -> None:
        edit_url = reverse("posts:post_edit", args=[self.post.pk])

        # Inny użytkownik i admin dostają 403
        for user in (self.other, self.admin):
            self.client.force_login(user)
            self.assertEqual(self.client.get(edit_url).status_code, 403)
            self.assertEqual(
                self.client.post(
                    edit_url, {"category": self.cat1.pk, "title": "Hacked", "body": "Nie"}
                ).status_code,
                403,
            )

        # Autor edytuje poprawnie
        self.client.force_login(self.author)
        resp = self.client.post(
            edit_url,
            {"category": self.cat2.pk, "title": "Poprawiony tytuł", "body": "Nowa treść"},
        )
        self.assertEqual(resp.status_code, 302)
        self.post.refresh_from_db()
        self.assertEqual(self.post.title, "Poprawiony tytuł")
        self.assertEqual(self.post.category_id, self.cat2.pk)

    def test_delete_post_permissions_and_post_method(self) -> None:
        delete_url = reverse("posts:post_delete", args=[self.post.pk])

        # Inny użytkownik dostaje 403
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(delete_url).status_code, 403)
        self.assertTrue(Post.objects.filter(pk=self.post.pk).exists())

        # GET tylko pokazuje potwierdzenie, nie usuwa posta
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(delete_url).status_code, 200)
        self.assertTrue(Post.objects.filter(pk=self.post.pk).exists())

        # POST jako admin usuwa post
        resp = self.client.post(delete_url)
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(Post.objects.filter(pk=self.post.pk).exists())
