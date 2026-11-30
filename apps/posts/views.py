"""Widoki modułu M3 (posty, tablica, wyszukiwanie i sortowanie)."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from apps.categories.models import Category

from .forms import PostForm
from .services import (
    ALL_CATEGORIES_SLUG,
    PERIOD_BY_SLUG,
    SEARCH_MAX_LENGTH,
    TOP_PERIODS,
    attach_comments_count,
    can_delete_post,
    can_edit_post,
    create_post,
    delete_post,
    get_public_post,
    get_user_vote,
    list_posts,
    update_post,
)


def _add_validation_errors(form: PostForm, error: ValidationError) -> None:
    """Przenosi błędy walidacji z serwisu na odpowiednie pola formularza."""
    if hasattr(error, "message_dict"):
        for field, msgs in error.message_dict.items():
            target = field if field in form.fields else None
            for msg in msgs:
                form.add_error(target, msg)
    else:
        form.add_error(None, error)


@require_GET
def post_list(request: HttpRequest) -> HttpResponse:
    """Tablica postów z filtrem kategorii, wyszukiwaniem i sortowaniem."""
    # Budujemy listę kategorii do dropdowna (opcja "Wszystko" + kategorie z bazy)
    categories = [{"name": "Wszystko", "slug": ALL_CATEGORIES_SLUG, "active": False}]
    for cat in Category.objects.all():
        categories.append({"name": cat.name, "slug": cat.slug, "active": False})

    raw_category = request.GET.get("category", ALL_CATEGORIES_SLUG)
    selected_category = next(
        (cat for cat in categories if cat["slug"] == raw_category),
        categories[0],
    )
    selected_category["active"] = True

    raw_sort = request.GET.get("sort", "recent")
    selected_sort = raw_sort if raw_sort in ("recent", "top") else "recent"

    raw_period = request.GET.get("t", "all")
    selected_period = raw_period if raw_period in PERIOD_BY_SLUG else "all"

    search_query = request.GET.get("q", "").strip()[:SEARCH_MAX_LENGTH]
    show_search = request.GET.get("search") == "1" or bool(search_query)

    posts = list(
        list_posts(
            category_slug=selected_category["slug"],
            search_query=search_query,
            sort=selected_sort,
            period=selected_period,
        )
    )
    attach_comments_count(posts)

    return render(
        request,
        "posts/post_list.html",
        {
            "categories": categories,
            "posts": posts,
            "selected_category": selected_category,
            "selected_sort": selected_sort,
            "selected_period": selected_period,
            "selected_period_label": PERIOD_BY_SLUG[selected_period]["label"],
            "top_periods": TOP_PERIODS,
            "search_query": search_query,
            "show_search": show_search,
        },
    )


@require_GET
def post_detail(request: HttpRequest, post_id: int) -> HttpResponse:
    """Strona szczegółów posta — przekazuje kontekst pod partiale M4, M5 i M6."""
    post = get_public_post(post_id)
    if post is None:
        raise Http404("Post nie istnieje.")

    comments = post.comments.filter(is_hidden=False).select_related("author")
    return render(
        request,
        "posts/post_detail.html",
        {
            "post": post,
            "comments": comments,
            "score": post.score,
            "user_vote": get_user_vote(post, request.user.id),
            "can_edit": can_edit_post(request.user.id, post),
            "can_delete": can_delete_post(request.user.id, post),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def post_create(request: HttpRequest) -> HttpResponse:
    """Dodawanie nowego posta przez zalogowanego użytkownika."""
    form = PostForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            post = create_post(
                request.user.id,
                category_id=form.cleaned_data["category"].pk,
                title=form.cleaned_data["title"],
                body=form.cleaned_data["body"],
            )
        except ValidationError as error:
            _add_validation_errors(form, error)
        else:
            messages.success(request, "Dodano post.")
            return redirect("posts:post_detail", post_id=post.pk)

    return render(
        request,
        "posts/post_form.html",
        {"form": form, "heading": "Nowy post", "submit_label": "Opublikuj"},
    )


@login_required
@require_http_methods(["GET", "POST"])
def post_edit(request: HttpRequest, post_id: int) -> HttpResponse:
    """Edycja istniejącego posta (tylko autor)."""
    post = get_public_post(post_id)
    if post is None:
        raise Http404("Post nie istnieje.")
    if not can_edit_post(request.user.id, post):
        raise PermissionDenied("Tylko autor może edytować swój post.")

    initial = {"category": post.category, "title": post.title, "body": post.body}
    form = PostForm(request.POST if request.method == "POST" else None, initial=initial)

    if request.method == "POST" and form.is_valid():
        try:
            update_post(
                request.user.id,
                post,
                category_id=form.cleaned_data["category"].pk,
                title=form.cleaned_data["title"],
                body=form.cleaned_data["body"],
            )
        except ValidationError as error:
            _add_validation_errors(form, error)
        else:
            messages.success(request, "Zapisano zmiany w poście.")
            return redirect("posts:post_detail", post_id=post.pk)

    return render(
        request,
        "posts/post_form.html",
        {
            "form": form,
            "post": post,
            "heading": "Edytuj post",
            "submit_label": "Zapisz zmiany",
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def post_delete(request: HttpRequest, post_id: int) -> HttpResponse:
    """Potwierdzenie i usunięcie posta (autor lub admin; samo usunięcie tylko przez POST)."""
    post = get_public_post(post_id)
    if post is None:
        raise Http404("Post nie istnieje.")
    if not can_delete_post(request.user.id, post):
        raise PermissionDenied("Nie masz uprawnień do usunięcia tego posta.")

    if request.method == "POST":
        delete_post(request.user.id, post)
        messages.success(request, "Usunięto post.")
        return redirect("posts:post_list")

    return render(request, "posts/post_confirm_delete.html", {"post": post})
