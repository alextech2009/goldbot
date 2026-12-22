from django.urls import path

from dashboard import views

app_name = "dashboard"

PLACEHOLDER_PAGES = [
    ("goal", "Goal"),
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
    path("history/", views.HistoryView.as_view(), name="history"),
    path("ai-report-card/", views.AiReportCardView.as_view(), name="ai_report_card"),
    path("backtest/", views.BacktestView.as_view(), name="backtest"),
] + [
    path(
        f"{slug}/",
        views.PlaceholderView.as_view(extra_context={"page_title": title}),
        name=slug.replace("-", "_"),
    )
    for slug, title in PLACEHOLDER_PAGES
]
