import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('dashboard', '0011_servicio_prefijo_en_schema'),
    ]

    operations = [
        migrations.AlterField(
            model_name='facturacliente',
            name='estado',
            field=models.CharField(choices=[('borrador', 'Borrador'), ('pendiente', 'Pendiente de Pago'), ('pagado', 'Pagado'),
                                            ('vencido', 'Vencido'), ('anulado', 'Anulado')], default='pendiente', max_length=15),
        ),
        migrations.AlterField(
            model_name='facturacliente',
            name='numero_comprobante',
            field=models.CharField(blank=True, default='', help_text='Ej: 00001-00000145 (obligatorio para emitir)', max_length=20),
        ),
        migrations.AddField(
            model_name='facturacliente',
            name='consumo_desde',
            field=models.DateField(blank=True, help_text='Período de consumo (tokens de IA, etc.) que se factura', null=True),
        ),
        migrations.AddField(
            model_name='facturacliente',
            name='consumo_hasta',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='facturacliente',
            name='notas',
            field=models.TextField(blank=True, default='', help_text='Notas internas (el cliente no las ve)'),
        ),
        migrations.AddField(
            model_name='facturacliente',
            name='creada_por',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+',
                                    to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='facturacliente',
            name='actualizada',
            field=models.DateTimeField(auto_now=True, null=True),
        ),
        migrations.CreateModel(
            name='ItemFactura',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tipo', models.CharField(choices=[('abono', 'Abono del plan'), ('consumo', 'Consumo (tokens de IA, etc.)'),
                                                   ('servicio', 'Servicio / implementación'), ('descuento', 'Descuento'),
                                                   ('otro', 'Otro')], default='abono', max_length=10)),
                ('descripcion', models.CharField(max_length=200)),
                ('cantidad', models.DecimalField(decimal_places=3, default=1, max_digits=14)),
                ('unidad', models.CharField(blank=True, default='', help_text='Ej: mes, 1.000 tokens, hora', max_length=20)),
                ('precio_unitario', models.DecimalField(decimal_places=4, default=0, max_digits=14)),
                ('costo', models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True,
                                              help_text='Costo para CoreX (p. ej. lo que cobra Google por esos tokens). Solo staff.')),
                ('detalle', models.JSONField(blank=True, default=dict, help_text='Datos de origen (tokens, análisis, período)')),
                ('orden', models.PositiveSmallIntegerField(default=0)),
                ('factura', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='items',
                                              to='dashboard.facturacliente')),
            ],
            options={'verbose_name': 'Ítem de factura', 'verbose_name_plural': 'Ítems de factura', 'ordering': ['orden', 'id']},
        ),
    ]
