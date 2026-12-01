from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('correo', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='casilla',
            name='ultimo_uid_notificado',
            field=models.PositiveBigIntegerField(blank=True, editable=False, help_text='Último mail de Recibidos avisado por push', null=True),
        ),
    ]
