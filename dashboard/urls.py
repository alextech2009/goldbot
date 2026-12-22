from django.urls import path

from dashboard import views

app_name = "dashboard"

PLACEHOLDER_PAGES = [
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
    path("news/", views.NewsView.as_view(), name="news"),
    path("briefing/", views.BriefingView.as_view(), name="briefing"),
] + [
    path(
        f"{slug}/",
        views.PlaceholderView.as_view(extra_context={"page_title": title}),
        name=slug.replace("-", "_"),
    )
    for slug, title in PLACEHOLDER_PAGES
]
