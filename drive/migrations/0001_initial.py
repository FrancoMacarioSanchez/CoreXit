import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

import drive.models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='ConexionDrive',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('email', models.EmailField(blank=True, max_length=254)),
                ('nombre', models.CharField(blank=True, max_length=120)),
                ('refresh_token_cifrado', models.TextField(blank=True, editable=False)),
                ('carpeta_raiz_id', models.CharField(default='root', help_text='"root" = Mi unidad completa.', max_length=120, verbose_name='ID de la carpeta raíz')),
                ('carpeta_raiz_nombre', models.CharField(default='Mi unidad', max_length=255)),
                ('conectado', models.DateTimeField(blank=True, null=True)),
                ('actualizado', models.DateTimeField(auto_now=True)),
                ('conectado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'conexión con Google Drive',
                'verbose_name_plural': 'conexión con Google Drive',
            },
        ),
        migrations.CreateModel(
            name='ArchivoTemporal',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('drive_id', models.CharField(max_length=120)),
                ('nombre', models.CharField(max_length=255)),
                ('mime', models.CharField(max_length=100)),
                ('tipo', models.CharField(choices=[('imagen', 'Imagen'), ('video', 'Video')], max_length=10)),
                ('extension', models.CharField(max_length=5)),
                ('archivo', models.FileField(blank=True, upload_to=drive.models._ruta_temporal)),
                ('tamano', models.PositiveBigIntegerField(default=0)),
                ('creado', models.DateTimeField(auto_now_add=True)),
                ('borrado', models.DateTimeField(blank=True, help_text='Cuándo se quitó del servidor.', null=True)),
                ('motivo_borrado', models.CharField(blank=True, max_length=120)),
                ('creado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'archivo temporal de Drive',
                'verbose_name_plural': 'archivos temporales de Drive',
                'ordering': ['-creado'],
            },
        ),
    ]
