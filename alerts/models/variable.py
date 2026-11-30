from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models

from alerts.formula import FUNCTIONS
from .base import BaseModel

# Variáveis que existiam fixas no código antes desta tabela (Report.get_sensor_data
# e MathModel.evaluate_with_data). A migração alerts 0008 as cadastra; o código
# também as usa se a tabela estiver vazia, para nunca ficar sem t, rh e rain.
DEFAULT_VARIABLES = [
    {
        'name': 't', 'label': 'Temperatura', 'unit': '°C',
        'metrics': 'dht_t, bmp_t, c, cs, k', 'default_value': None,
    },
    {
        'name': 'rh', 'label': 'Umidade relativa', 'unit': '%',
        'metrics': 'dht_h, %, ur, pct', 'default_value': None,
    },
    {
        'name': 'rain', 'label': 'Chuva', 'unit': 'mm',
        'metrics': 'rain, mm', 'default_value': 0.0,
    },
]


def split_metrics(text):
    return [m.strip().lower() for m in (text or '').split(',') if m.strip()]


class Variable(BaseModel):
    """Uma variável que as fórmulas dos modelos e os requisitos podem usar.

    Liga um nome da fórmula (ex.: `t`) às métricas dos tipos de sensor que a
    alimentam (TypeSensor.metric). Um sensor novo — molhamento foliar, vento —
    passa a valer nas fórmulas cadastrando a variável aqui, sem mudar código.
    """

    name = models.CharField(
        "Nome na fórmula",
        max_length=30,
        unique=True,
        validators=[RegexValidator(
            r'^[a-z_][a-z0-9_]*$',
            "Use letras minúsculas, números e _, começando por letra. Ex.: t, rh, lw, vento_kmh.",
        )],
        help_text="Como a variável aparece nas fórmulas. Ex.: t, rh, rain, lw.",
    )
    label = models.CharField("Descrição", max_length=100, help_text="Ex.: Temperatura do ar")
    unit = models.CharField("Unidade", max_length=20, blank=True)
    metrics = models.CharField(
        "Métricas dos sensores",
        max_length=200,
        help_text="Métricas dos tipos de sensor que alimentam a variável, separadas por vírgula "
                  "(campo Métrica do Tipo de sensor). Ex.: dht_t, c",
    )
    default_value = models.FloatField(
        "Valor quando faltar",
        null=True,
        blank=True,
        help_text="Usado quando o relatório não traz a variável. Em branco, a variável é obrigatória: "
                  "o modelo que a usa não roda com um relatório sem ela.",
    )

    class Meta:
        verbose_name = "Variável"
        verbose_name_plural = "Variáveis"
        ordering = ['name']

    def __str__(self):
        return "{} ({})".format(self.name, self.label)

    @property
    def metric_list(self):
        return split_metrics(self.metrics)

    def clean(self):
        if self.name in FUNCTIONS:
            raise ValidationError({'name': "\"{}\" é o nome de uma função das fórmulas.".format(self.name)})

        repetidas = []
        for outra in Variable.objects.exclude(pk=self.pk):
            repetidas += [m for m in self.metric_list if m in outra.metric_list]
        if repetidas:
            raise ValidationError({'metrics': "Métrica já usada por outra variável: {}.".format(
                ", ".join(sorted(set(repetidas))))})

    @classmethod
    def catalog(cls):
        """[(nome, métricas, valor padrão)] de todas as variáveis cadastradas"""

        cadastradas = [(v.name, v.metric_list, v.default_value) for v in cls.objects.all()]
        if cadastradas:
            return cadastradas
        return [(v['name'], split_metrics(v['metrics']), v['default_value']) for v in DEFAULT_VARIABLES]
