"""Lokalne atrapy do testów jednostkowych modułu M3 (bez użycia w kodzie produkcyjnym)."""

from core.contracts import ContentRef, PostRef, RoleName

ROLE_LEVEL = {"user": 0, "moderator": 1, "admin": 2}


class FakeAccessChecker:
    """Prosta atrapa core.contracts.AccessChecker oparta na słowniku user_id -> rola."""

    def __init__(self, roles: dict[int, RoleName]) -> None:
        self._roles = roles

    def is_author(self, user_id: int | None, target: PostRef | ContentRef) -> bool:
        return user_id is not None and user_id in self._roles and target.author_id == user_id

    def has_role(self, user_id: int | None, role: RoleName) -> bool:
        if user_id is None or role not in ROLE_LEVEL:
            return False
        current = self._roles.get(user_id)
        return current is not None and ROLE_LEVEL[current] >= ROLE_LEVEL[role]
