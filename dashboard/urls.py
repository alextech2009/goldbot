from django.urls import path

from dashboard import views

app_name = "dashboard"

PLACEHOLDER_PAGES = [
    ("goal", "Goal"),
]

urlpatterns = [
    path("", views.OverviewView.as_view(), name="overview"),
    path("trade/", views.TradeView.as_view(), name="trade"),
    path("signals/", views.SignalsView.as_view(), name="signals"),
    path("news/", views.NewsView.as_view(), name="news"),
    path("briefing/", views.BriefingView.as_view(), name="briefing"),
    path("history/", views.HistoryView.as_view(), name="history"),
    path("yesterday-today/", views.YesterdayTodayView.as_view(), name="yesterday_today"),
    path("ai-report-card/", views.AiReportCardView.as_view(), name="ai_report_card"),
    path("backtest/", views.BacktestView.as_view(), name="backtest"),
    path("accounts/", views.AccountsView.as_view(), name="accounts"),
    path("instruments/", views.InstrumentsView.as_view(), name="instruments"),
    path("settings/", views.SettingsView.as_view(), name="settings"),
    path("backups/", views.BackupsView.as_view(), name="backups"),
    path("settings/diagnostics/", views.ExportDiagnosticsView.as_view(), name="export_diagnostics"),
    path("logs/", views.LogsView.as_view(), name="logs"),
    path("help/", views.HelpView.as_view(), name="help"),
    path("notifications/poll/", views.notifications_poll, name="notifications_poll"),
    path("setup/", views.SetupWizardView.as_view(), name="setup_wizard"),
] + [
    path(
        f"{slug}/",
        views.PlaceholderView.as_view(extra_context={"page_title": title}),
        name=slug.replace("-", "_"),
    )
    for slug, title in PLACEHOLDER_PAGES
]
