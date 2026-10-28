from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("chat_bot", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="userprofile",
            name="incorrect_intent_count",
            field=models.PositiveIntegerField(default=0),
        ),
    ]