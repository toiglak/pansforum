"""Testy integracyjne modułu M2 na żywej bazie PostgreSQL i prawdziwym DjangoAccessChecker (bez atrap)."""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import Profile
from apps.categories.models import Category
from apps.categories.services import DjangoCategoryCatalog
from apps.posts.models import Post

User = get_user_model()


class CategoryIntegrationTests(TestCase):
    """Sprawdza pełne ścieżki HTTP dla wszystkich 4 widoków kategorii oraz kontraktu dla M3."""

    def setUp(self) -> None:
        self.admin = User.objects.create_user(username="admin1", password="safe-Pass-123")
        Profile.objects.create(user=self.admin, role=Profile.Role.ADMIN)

        # Użytkownik z is_staff=True, ale ze zwykłą rolą "user" na forum (nie może zarządzać kategoriami).
        self.student = User.objects.create_user(username="student1", password="safe-Pass-123", is_staff=True)
        Profile.objects.create(user=self.student, role=Profile.Role.USER)

        self.category = Category.objects.create(name="Przedmioty", slug="przedmioty", description="Zajęcia i sesja")

    # --- Kontrakt DjangoCategoryCatalog dla modułu M3 (2 testy) ---

    def test_catalog_returns_true_for_existing_category(self) -> None:
        catalog = DjangoCategoryCatalog()
        self.assertTrue(catalog.category_exists(self.category.pk))

    def test_catalog_returns_false_for_missing_category(self) -> None:
        catalog = DjangoCategoryCatalog()
        self.assertFalse(catalog.category_exists(99999))

    # --- Usługa 1: widok listy kategorii GET /categories/ (2 testy) ---

    def test_guest_sees_categories_without_admin_buttons(self) -> None:
        response = self.client.get(reverse("categories:list"))
        self.assertContains(response, "Przedmioty")
        self.assertContains(response, 'href="/?category=przedmioty"')
        self.assertNotContains(response, "Dodaj kategorię")
        self.assertNotContains(response, "Edytuj")

    def test_admin_sees_management_buttons_on_list(self) -> None:
        self.client.force_login(self.admin)
        response = self.client.get(reverse("categories:list"))
        self.assertContains(response, reverse("categories:create"))
        self.assertContains(response, reverse("categories:edit", args=[self.category.pk]))
        self.assertContains(response, reverse("categories:delete", args=[self.category.pk]))

    # --- Usługa 2: widok tworzenia kategorii /categories/create/ (2 testy) ---

    def test_admin_creates_category_via_post(self) -> None:
        self.client.force_login(self.admin)
        response = self.client.post(reverse("categories:create"), {
            "name": "Koła naukowe",
            "slug": "",
            "description": "Sekcje studenckie",
        })
        self.assertRedirects(response, reverse("categories:list"))
        self.assertTrue(Category.objects.filter(slug="kola-naukowe").exists())

    def test_student_gets_403_and_invalid_form_is_not_saved(self) -> None:
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse("categories:create")).status_code, 403)
        self.assertEqual(self.client.post(reverse("categories:create"), {"name": "Nowa"}).status_code, 403)

        self.client.force_login(self.admin)
        bad_response = self.client.post(reverse("categories:create"), {"name": "przedmioty", "slug": "", "description": ""})
        self.assertEqual(bad_response.status_code, 200)
        self.assertEqual(Category.objects.count(), 1)

    # --- Usługa 3: widok edycji kategorii /categories/<id>/edit/ (2 testy) ---

    def test_admin_updates_category_via_post(self) -> None:
        self.client.force_login(self.admin)
        edit_url = reverse("categories:edit", args=[self.category.pk])
        response = self.client.post(edit_url, {
            "name": "Zajęcia",
            "slug": "Koła i zajęcia",
            "description": "Nowy opis",
        })
        self.assertRedirects(response, reverse("categories:list"))
        self.category.refresh_from_db()
        self.assertEqual(self.category.name, "Zajęcia")
        self.assertEqual(self.category.slug, "kola-i-zajecia")

    def test_edit_denies_student_with_403_and_returns_404_for_missing_id(self) -> None:
        edit_url = reverse("categories:edit", args=[self.category.pk])
        self.client.force_login(self.student)
        self.assertEqual(self.client.post(edit_url, {"name": "Zmiana"}).status_code, 403)

        self.client.force_login(self.admin)
        missing_url = reverse("categories:edit", args=[99999])
        self.assertEqual(self.client.get(missing_url).status_code, 404)

    # --- Usługa 4: widok usuwania kategorii /categories/<id>/delete/ (2 testy) ---

    def test_get_shows_confirmation_and_post_deletes_empty_category(self) -> None:
        self.client.force_login(self.admin)
        delete_url = reverse("categories:delete", args=[self.category.pk])
        # Samo wejście GET wyświetla potwierdzenie i nie usuwa rekordu z bazy.
        self.assertContains(self.client.get(delete_url), "Przedmioty")
        self.assertTrue(Category.objects.filter(pk=self.category.pk).exists())

        response = self.client.post(delete_url)
        self.assertRedirects(response, reverse("categories:list"))
        self.assertFalse(Category.objects.filter(pk=self.category.pk).exists())

    def test_category_with_post_is_protected_and_student_gets_403(self) -> None:
        delete_url = reverse("categories:delete", args=[self.category.pk])
        self.client.force_login(self.student)
        self.assertEqual(self.client.post(delete_url).status_code, 403)

        # Gdy w kategorii istnieje post, baza blokuje usunięcie (PROTECT), a widok pokazuje komunikat błędu.
        Post.objects.create(author=self.student, category=self.category, title="Pytanie", body="Treść")
        self.client.force_login(self.admin)
        response = self.client.post(delete_url, follow=True)
        self.assertContains(response, "Nie można usunąć kategorii, która ma posty")
        self.assertTrue(Category.objects.filter(pk=self.category.pk).exists())
