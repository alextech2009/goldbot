from django.urls import path

from dashboard import views

app_name = "dashboard"

PLACEHOLDER_PAGES = [
    ("news", "News"),
    ("briefing", "Briefing"),
    ("history", "History & Analytics"),
    ("goal", "Goal"),
    ("ai-report-card", "AI Report Card"),
    ("backtest", "Backtest"),
    ("accounts", "Accounts"),
    ("settings", "Settings"),
    ("logs", "Logs"),
    ("help", "Help"),
]

urlpatterns = [
    path("", views.OverviewView.as_view(), name="overview"),
    path("trade/", views.TradeView.as_view(), name="trade"),
] + [
    path(
        f"{slug}/",
        views.PlaceholderView.as_view(extra_context={"page_title": title}),
        name=slug.replace("-", "_"),
    )
    for slug, title in PLACEHOLDER_PAGES
]
