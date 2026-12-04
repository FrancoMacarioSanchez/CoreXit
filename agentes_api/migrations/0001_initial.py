import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

import agentes_api.models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('igportal', '0002_varias_cuentas'),
    ]

    operations = [
        migrations.CreateModel(
            name='ClaveAgente',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nombre', models.CharField(help_text='Ej: OpenBot · contenido EntrenAR', max_length=100)),
                ('prefijo', models.CharField(editable=False, max_length=12, unique=True)),
                ('hash', models.CharField(editable=False, max_length=64)),
                ('requiere_aprobacion', models.BooleanField(default=True, help_text='Las publicaciones llegan como borrador y alguien del equipo las programa o publica.')),
                ('max_por_dia', models.PositiveIntegerField(default=10, help_text='Publicaciones por cuenta cada 24 h.', verbose_name='Máximo por día')),
                ('activa', models.BooleanField(default=True)),
                ('ultimo_uso', models.DateTimeField(blank=True, null=True)),
                ('creada', models.DateTimeField(auto_now_add=True)),
                ('creada_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('cuentas', models.ManyToManyField(help_text='Cuentas de Instagram en las que este agente puede publicar.', related_name='claves_agente', to='igportal.configuracioninstagram')),
            ],
            options={
                'verbose_name': 'clave de agente',
                'verbose_name_plural': 'claves de agentes',
            },
        ),
        migrations.CreateModel(
            name='Medio',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('tipo', models.CharField(choices=[('imagen', 'Imagen'), ('video', 'Video')], max_length=10)),
                ('extension', models.CharField(max_length=5)),
                ('archivo', models.FileField(upload_to=agentes_api.models._ruta_medio)),
                ('tamano', models.PositiveBigIntegerField(default=0)),
                ('origen_url', models.URLField(blank=True, max_length=1000)),
                ('creado', models.DateTimeField(auto_now_add=True)),
                ('clave', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='medios', to='agentes_api.claveagente')),
            ],
            options={
                'verbose_name': 'archivo de agente',
                'verbose_name_plural': 'archivos de agentes',
            },
        ),
        migrations.CreateModel(
            name='PublicacionAgente',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('referencia_externa', models.CharField(blank=True, help_text='ID de la pieza en el plan de contenidos, del bot, etc.', max_length=120)),
                ('idempotency_key', models.CharField(blank=True, max_length=80)),
                ('creada', models.DateTimeField(auto_now_add=True)),
                ('clave', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='publicaciones', to='agentes_api.claveagente')),
                ('medio', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='agentes_api.medio')),
                ('publicacion', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='origen_agente', to='igportal.publicacioninstagram')),
            ],
            options={
                'verbose_name': 'publicación de agente',
                'verbose_name_plural': 'publicaciones de agentes',
                'constraints': [models.UniqueConstraint(condition=models.Q(('idempotency_key', ''), _negated=True), fields=('clave', 'idempotency_key'), name='agentes_idempotencia_por_clave')],
            },
        ),
    ]
