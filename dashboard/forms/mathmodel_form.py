from django import forms
from alerts.models import MathModel
from alerts.models.variable import Variable


def parse_constants(text):
    """{nome: valor} de "nome=valor;nome2=valor2". Levanta ValueError com a parte inválida."""
    constantes = {}
    for parte in (text or '').split(';'):
        if not parte.strip():
            continue
        if '=' not in parte:
            raise ValueError(parte.strip())
        nome, valor = parte.split('=', 1)
        try:
            constantes[nome.strip()] = float(valor.strip())
        except ValueError:
            raise ValueError(parte.strip())
    return constantes

class MathModelForm(forms.ModelForm):
    constants = forms.CharField(
        label="Constantes",
        help_text="Formato: nome=valor;nome2=valor2 (ex: k1=0.5;temp_min=18)",
        required=False,
        widget=forms.TextInput(attrs={
            'placeholder': 'k1=0.5;k2=1.2',
            'class': 'form-control'
        })
    )
    
    source_code = forms.CharField(
        label="Fórmula Matemática",
        help_text="Use as variáveis cadastradas (ex.: t, rh, rain), as constantes do modelo e as funções do "
                  "numexpr (where, exp, log, sqrt...). Ex.: where(t < tbi, 0, (t * k1) + (rh * k2))",
        widget=forms.Textarea(attrs={
            'rows': 3,
            'placeholder': '(t * k1) + (rh * k2) - rain',
            'class': 'form-control'
        })
    )
    
    alert_threshold = forms.FloatField(
        label="Limite de Alerta",
        required=False,
        help_text="Valor que dispara alertas quando atingido",
        widget=forms.NumberInput(attrs={
            'step': '0.1',
            'class': 'form-control'
        })
    )
    
    alert_message = forms.CharField(
        label="Mensagem de Alerta",
        required=False,
        help_text="Use {value} para o valor calculado e {station} para o nome da estação",
        widget=forms.Textarea(attrs={
            'rows': 2,
            'placeholder': 'Alerta! Valor {value} atingido na estação {station}',
            'class': 'form-control'
        })
    )

    class Meta:
        model = MathModel
        fields = [
            'name', 'constants', 'source_code', 'disease', 'stations',
            'alert_threshold', 'alert_message', 'evaluation_period',
            'min_positive_reports', 'is_active', 'mode', 'requirements',
            'accumulation_rule', 'window_hours', 'alert_cooldown_hours',
            'max_report_gap_hours', 'interruption_tolerance_hours',
        ]
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'disease': forms.Select(attrs={'class': 'form-control'}),
            'stations': forms.SelectMultiple(attrs={'class': 'form-control'}),
            'requirements': forms.SelectMultiple(attrs={'class': 'form-control'}),
            'evaluation_period': forms.NumberInput(attrs={'class': 'form-control'}),
            'min_positive_reports': forms.NumberInput(attrs={'class': 'form-control'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'mode': forms.Select(attrs={'class': 'form-control'}),
            'accumulation_rule': forms.Select(attrs={'class': 'form-control'}),
            'window_hours': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'alert_cooldown_hours': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'max_report_gap_hours': forms.NumberInput(attrs={'class': 'form-control', 'min': 0.1, 'step': 0.1}),
            'interruption_tolerance_hours': forms.NumberInput(attrs={'class': 'form-control', 'min': 0, 'step': 0.25}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Para o template mostrar as variáveis disponíveis na fórmula
        self.variables = list(Variable.objects.all())
        # Só valem para a regra "Horas favoráveis seguidas": em branco, o padrão
        for nome in self.OPCIONAIS_COM_PADRAO:
            self.fields[nome].required = False

    OPCIONAIS_COM_PADRAO = ('max_report_gap_hours', 'interruption_tolerance_hours')

    def _clean_com_padrao(self, nome):
        valor = self.cleaned_data.get(nome)
        return MathModel._meta.get_field(nome).default if valor is None else valor

    def clean_max_report_gap_hours(self):
        return self._clean_com_padrao('max_report_gap_hours')

    def clean_interruption_tolerance_hours(self):
        return self._clean_com_padrao('interruption_tolerance_hours')

    def clean(self):
        """Valida a fórmula contra as variáveis cadastradas e as constantes.

        As constantes vêm do campo de texto; se ele vier vazio na edição, valem
        as constantes já gravadas do modelo. (O admin tem o seu próprio
        formulário, em alerts/admin.py.)
        """
        cleaned = super().clean()
        source_code = cleaned.get('source_code')
        texto = cleaned.get('constants') or ''

        try:
            constantes = parse_constants(texto)
        except ValueError as e:
            self.add_error('constants', "Constante inválida: \"{}\". Use nome=valor;nome2=valor2.".format(e))
            return cleaned

        if not texto.strip() and self.instance.pk:
            constantes = self.instance.get_constants_dict()

        if source_code:
            for erro in MathModel.validate_formula(source_code, constantes.keys()):
                self.add_error('source_code', erro)

        return cleaned