from django import forms
from django.contrib.auth import get_user_model

from dashboard.models import Servicio
from igportal.models import ConfiguracionInstagram

from .models import Pieza

ENTRADA_FECHA = ['%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M', '%Y-%m-%d']


def _sistemas(campo):
    campo.queryset = Servicio.objects.filter(activo=True).order_by('nombre')
    campo.empty_label = 'CoreX'


class PiezaForm(forms.ModelForm):
    fecha = forms.DateTimeField(
        required=False, label='Sale el', input_formats=ENTRADA_FECHA,
        widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
        help_text='Vacío = sin fecha (queda en el banco de ideas).')

    class Meta:
        model = Pieza
        fields = ['servicio', 'titulo', 'estado', 'canal', 'formato', 'cuenta', 'fecha', 'pilar', 'responsable',
                  'idea', 'copy', 'media_url']
        widgets = {
            'idea': forms.Textarea(attrs={'rows': 4}),
            'copy': forms.Textarea(attrs={'rows': 6, 'maxlength': 2200}),
            'titulo': forms.TextInput(attrs={'placeholder': 'Ej: 3 errores al cobrar la cuota'}),
            'pilar': forms.TextInput(attrs={'list': 'pilares', 'autocomplete': 'off'}),
            'media_url': forms.URLInput(attrs={'placeholder': 'https://…/archivo.jpg'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _sistemas(self.fields['servicio'])
        self.fields['cuenta'].queryset = ConfiguracionInstagram.objects.filter(activa=True).select_related('servicio')
        self.fields['cuenta'].empty_label = 'La del sistema (automática)'
        self.fields['cuenta'].label_from_instance = lambda c: f'{c.etiqueta} · {c.servicio or "CoreX"}'
        self.fields['responsable'].queryset = get_user_model().objects.filter(is_staff=True, is_active=True).order_by('username')
        self.fields['responsable'].label_from_instance = lambda u: u.get_full_name() or u.username
        self.fields['responsable'].empty_label = 'Sin asignar'
        # «Programada» y «Publicada» las maneja el sistema (programar en Instagram / sincronizar).
        if self.instance.estado not in ('programada', 'publicada'):
            self.fields['estado'].choices = [c for c in Pieza.ESTADOS if c[0] not in ('programada', 'publicada')]

    def clean_media_url(self):
        url = (self.cleaned_data.get('media_url') or '').strip()
        if url and not url.lower().startswith('https://'):
            raise forms.ValidationError('Tiene que ser una dirección pública que empiece con https://')
        return url

    def clean(self):
        data = super().clean()
        cuenta, servicio = data.get('cuenta'), data.get('servicio')
        if cuenta and cuenta.servicio_id and servicio and cuenta.servicio_id != servicio.pk:
            self.add_error('cuenta', f'Esa cuenta es de {cuenta.servicio}. Elegí una de {servicio} o dejala automática.')
        return data


class IdeaRapidaForm(forms.ModelForm):
    class Meta:
        model = Pieza
        fields = ['titulo', 'servicio', 'canal', 'formato']
        widgets = {'titulo': forms.TextInput(attrs={'placeholder': 'Anotá una idea…', 'autocomplete': 'off'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _sistemas(self.fields['servicio'])
