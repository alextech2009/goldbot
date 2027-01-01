from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("news", "0002_headline_web_search_sources_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="HeadlineSymbolEffect",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "symbol",
                    models.CharField(
                        choices=[("XAUUSD", "XAUUSD"), ("EURUSD", "EURUSD"), ("USDJPY", "USDJPY"), ("BTCUSD", "BTCUSD")],
                        max_length=10,
                    ),
                ),
                ("affects", models.BooleanField(default=False)),
                (
                    "direction",
                    models.CharField(
                        blank=True,
                        choices=[("bullish", "Bullish"), ("bearish", "Bearish"), ("neutral", "Neutral")],
                        max_length=10,
                    ),
                ),
                (
                    "headline",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="symbol_effects", to="news.headline"
                    ),
                ),
            ],
        ),
        migrations.AddConstraint(
            model_name="headlinesymboleffect",
            constraint=models.UniqueConstraint(fields=("headline", "symbol"), name="unique_headline_symbol_effect"),
        ),
    ]
