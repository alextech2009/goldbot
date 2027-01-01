from django.db import migrations, models


def copy_affects_to_symbol_effect(apps, schema_editor):
    """One-time carry-over for the affects_xauusd/affects_eurusd-style
    flat fields being replaced by HeadlineSymbolEffect rows (see
    news/models.py's Headline docstring) — every already-analyzed
    headline keeps exactly the same affects/direction reading it had,
    just reshaped. Only XAUUSD/EURUSD ever existed before this addon, so
    that's all there is to carry over; USDJPY/BTCUSD start with none.
    """
    Headline = apps.get_model("news", "Headline")
    HeadlineSymbolEffect = apps.get_model("news", "HeadlineSymbolEffect")
    effects = [
        HeadlineSymbolEffect(
            headline=headline, symbol="XAUUSD", affects=headline.affects_xauusd, direction=headline.direction_xauusd,
        )
        for headline in Headline.objects.filter(analyzed=True)
    ] + [
        HeadlineSymbolEffect(
            headline=headline, symbol="EURUSD", affects=headline.affects_eurusd, direction=headline.direction_eurusd,
        )
        for headline in Headline.objects.filter(analyzed=True)
    ]
    HeadlineSymbolEffect.objects.bulk_create(effects)


class Migration(migrations.Migration):

    dependencies = [
        ("news", "0003_headlinesymboleffect"),
    ]

    operations = [
        migrations.RunPython(copy_affects_to_symbol_effect, migrations.RunPython.noop),
        migrations.RemoveField(model_name="headline", name="affects_xauusd"),
        migrations.RemoveField(model_name="headline", name="affects_eurusd"),
        migrations.RemoveField(model_name="headline", name="direction_xauusd"),
        migrations.RemoveField(model_name="headline", name="direction_eurusd"),
    ]
