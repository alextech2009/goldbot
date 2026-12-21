from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView

from core.settings_store import get_setting


class OverviewView(LoginRequiredMixin, TemplateView):
    template_name = "dashboard/overview.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["active_symbols"] = get_setting("active_symbols")
        return context


class PlaceholderView(LoginRequiredMixin, TemplateView):
    template_name = "dashboard/placeholder.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["page_title"] = kwargs.get("page_title", "")
        return context
