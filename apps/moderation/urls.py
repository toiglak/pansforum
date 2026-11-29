from django.urls import path

from . import views


# Nazwa modułu wykorzystywana przy tworzeniu adresów URL.
app_name = "moderation"


urlpatterns = [
    # Formularz zgłaszania posta lub komentarza.
    path(
        "report/<str:target_type>/<int:target_id>/",
        views.submit_report,
        name="submit_report",
    ),

    # Panel moderatora z kolejką oczekujących zgłoszeń.
    path(
        "queue/",
        views.report_queue,
        name="report_queue",
    ),

    # Rozpatrywanie konkretnego zgłoszenia.
    path(
        "review/<int:report_id>/",
        views.review_report,
        name="review_report",
    ),
]
