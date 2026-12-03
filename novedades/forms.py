from django import forms

from dashboard.models import ClienteProfile, Servicio

from .models import Novedad

FECHA = forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M')
FORMATOS = ['%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M']


class NovedadForm(forms.ModelForm):
    publicar_desde = forms.DateTimeField(label='Se publica el', input_formats=FORMATOS, widget=FECHA,
                                         help_text='Ahora o más adelante (queda programada).')
    visible_hasta = forms.DateTimeField(label='Deja de verse el', required=False, input_formats=FORMATOS, widget=FECHA,
                                        help_text='Vacío = queda siempre visible.')

    class Meta:
        model = Novedad
        fields = ['titulo', 'tipo', 'cuerpo', 'audiencia', 'alcance', 'servicio', 'clientes', 'link_url', 'link_texto',
                  'fijada', 'publicar_desde', 'visible_hasta', 'notificar']
        widgets = {
            'cuerpo': forms.Textarea(attrs={'rows': 8}),
            'titulo': forms.TextInput(attrs={'placeholder': 'Ej: Nueva función de facturación en GestionAR'}),
            'clientes': forms.SelectMultiple(attrs={'size': 8}),
            'link_url': forms.URLInput(attrs={'placeholder': 'https://…'}),
            'link_texto': forms.TextInput(attrs={'placeholder': 'Ver más'}),
            'audiencia': forms.RadioSelect,
            'alcance': forms.RadioSelect,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['servicio'].queryset = Servicio.objects.filter(activo=True).order_by('nombre')
        self.fields['servicio'].empty_label = '— Elegí el sistema —'
        self.fields['clientes'].queryset = ClienteProfile.objects.select_related('user').order_by('empresa', 'nombre')
        self.fields['clientes'].label_from_instance = lambda c: (
            f'{c.nombre_visible} · {c.nombre}' if c.empresa and c.nombre and c.empresa != c.nombre else c.nombre_visible)

    def clean(self):
        data = super().clean()
        if data.get('audiencia') in ('clientes', 'todos'):
            if data.get('alcance') == 'servicio' and not data.get('servicio'):
                self.add_error('servicio', 'Elegí el sistema.')
            if data.get('alcance') == 'clientes' and not data.get('clientes'):
                self.add_error('clientes', 'Elegí al menos un cliente.')
        desde, hasta = data.get('publicar_desde'), data.get('visible_hasta')
        if desde and hasta and hasta <= desde:
            self.add_error('visible_hasta', 'Tiene que ser después de la fecha de publicación.')
        if data.get('link_texto') and not data.get('link_url'):
            self.add_error('link_url', 'Falta el link del botón.')
        return data
