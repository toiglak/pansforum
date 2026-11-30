from core.contracts import ContentKind, ContentRef, PostRef, RoleName
from dataclasses import replace

class FakeContentLookup:
    """Atrapa wyszukiwania postów i komentarzy na potrzeby testów."""

    def __init__(self):
        # Słownik przechowujący przykładowe posty i komentarze.
        self.tresci = {}

    def add_target(self, target: ContentRef):
        # Dodajemy treść, wykorzystując jej rodzaj i identyfikator.
        self.tresci[(target.kind, target.id)] = target

    def get_target(self, kind: ContentKind, id: int) -> ContentRef | None:
        # Zwracamy szukaną treść lub None, jeśli nie istnieje.
        return self.tresci.get((kind, id))


class FakeAccessChecker:
    """Atrapa sprawdzania uprawnień użytkowników."""

    # Hierarchia uprawnień użytkowników.
    POZIOMY_ROL = {
        "user": 0,
        "moderator": 1,
        "admin": 2,
    }

    def __init__(self):
        # Słownik przechowujący identyfikatory użytkowników i ich role.
        self.role = {}

    def add_user(self, user_id: int, role: RoleName):
        # Dodajemy przykładowego użytkownika do atrapy.
        self.role[user_id] = role

    def has_role(self, user_id: int | None, role: RoleName) -> bool:
        # Sprawdzamy, czy użytkownik istnieje i czy rola jest poprawna.
        if user_id not in self.role or role not in self.POZIOMY_ROL:
            return False

        # Pobieramy aktualną rolę użytkownika.
        aktualna_rola = self.role[user_id]

        # Wyższa rola posiada również uprawnienia niższej roli.
        return self.POZIOMY_ROL[aktualna_rola] >= self.POZIOMY_ROL[role]

    def is_author(
        self, user_id: int | None, target: PostRef | ContentRef
    ) -> bool:
        # Sprawdzamy, czy użytkownik istnieje i jest autorem treści.
        return user_id in self.role and user_id == target.author_id


class FakeContentModeration:
    """Atrapa ukrywania zgłoszonych postów i komentarzy."""

    def __init__(self, lookup: FakeContentLookup):
        # Korzystamy z treści przechowywanych przez pierwszą atrapę.
        self.lookup = lookup

    def hide_content(self, kind: ContentKind, id: int) -> bool:
        # Wyszukujemy treść, którą moderator chce ukryć.
        tresc = self.lookup.get_target(kind, id)

        # Jeżeli treść nie istnieje, operacja się nie powiedzie.
        if tresc is None:
            return False

        # Tworzymy kopię treści z ustawionym stanem ukrycia.
        ukryta_tresc = replace(tresc, hidden=True)

        # Zapisujemy zmienioną treść w atrapie.
        self.lookup.add_target(ukryta_tresc)

        # Informujemy, że operacja zakończyła się sukcesem.
        return True
