from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("payments", "0002_payment_batch"),
    ]

    operations = [
        migrations.AddField(
            model_name="payment",
            name="request_key",
            field=models.UUIDField(blank=True, db_index=True, null=True),
        ),
        migrations.AddConstraint(
            model_name="payment",
            constraint=models.UniqueConstraint(
                condition=models.Q(("request_key__isnull", False)),
                fields=("declared_by", "request_key"),
                name="unique_payment_request_key",
            ),
        ),
    ]
