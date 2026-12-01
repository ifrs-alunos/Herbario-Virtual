"""Cadastra os modelos "Ferrugem asiática - 6 h favoráveis", em modo de teste.

Premissa: alerta quando a temperatura fica entre 17 e 25 °C e a umidade acima de
85 % durante 6 horas seguidas. Usam a regra de acumulação "Horas favoráveis
seguidas" (migração 0009), que mede as horas pela hora dos relatórios, e não
pela quantidade deles. Dois modelos, para comparar:

- **estrito**: a premissa ao pé da letra. Qualquer leitura fora da faixa zera.
- **com tolerância**: absorve variações naturais e do sensor. Perto dos limites
  (até 1 °C e 3 pontos de umidade fora), a leitura conta só parte do tempo,
  em vez de zerar; uma interrupção de até 1 hora pausa a contagem.

Ficam em modo de teste: calculam e registram os alertas que teriam disparado,
sem enviar nada, para medir o acerto ao lado dos outros modelos. Ver
Docs/historico-de-implementacoes.md (30/11/2026).

Os valores estão copiados aqui, e não importados do código, para a migração não
mudar se o código mudar. Se um modelo com o mesmo nome já existir, não é tocado.
"""

from django.db import migrations

# Fator de cada variável (0 a 1), multiplicados: 1 dentro da faixa, caindo em
# linha reta até 0 na margem (mt °C abaixo de tmin ou acima de tmax; mh pontos
# abaixo de ur). Com mt = mh = 0 seria a regra estrita, mas o estrito usa a
# fórmula direta, mais fácil de ler.
FORMULA_TOLERANCIA = (
    "where((t >= tmin) & (t <= tmax), 1.0, "
    "where((t > tmin - mt) & (t < tmin), (t - tmin + mt) / mt, "
    "where((t > tmax) & (t < tmax + mt), (tmax + mt - t) / mt, 0.0))) * "
    "where(rh > ur, 1.0, where(rh > ur - mh, (rh - ur + mh) / mh, 0.0))"
)
FORMULA_ESTRITA = "where((t >= tmin) & (t <= tmax) & (rh > ur), 1.0, 0.0)"

MENSAGEM = (
    "Condições favoráveis à ferrugem-asiática na estação {station}: {value:.1f} horas seguidas com "
    "temperatura entre 17 e 25 °C e umidade acima de 85 %. Monitore a lavoura e avalie o controle."
)

COMUM = {
    'accumulation_rule': 'consecutive_hours',
    'alert_threshold': 6.0,
    'alert_cooldown_hours': 6,
    'max_report_gap_hours': 2.0,
    'require_minimum_hours': False,
    'min_conditions_hours': 0,
    'mode': 'test',
    'is_active': True,
    'alert_message': MENSAGEM,
}

MODELOS = [
    {
        'name': 'Ferrugem asiática - 6 h favoráveis (estrito)',
        'source_code': FORMULA_ESTRITA,
        'interruption_tolerance_hours': 0.0,
        'constantes': [
            ('tmin', 17.0, 'Temperatura mínima favorável (°C)'),
            ('tmax', 25.0, 'Temperatura máxima favorável (°C)'),
            ('ur', 85.0, 'Umidade relativa mínima (%), exclusiva'),
        ],
    },
    {
        'name': 'Ferrugem asiática - 6 h favoráveis (com tolerância)',
        'source_code': FORMULA_TOLERANCIA,
        'interruption_tolerance_hours': 1.0,
        'constantes': [
            ('tmin', 17.0, 'Temperatura mínima favorável (°C)'),
            ('tmax', 25.0, 'Temperatura máxima favorável (°C)'),
            ('ur', 85.0, 'Umidade relativa mínima (%), exclusiva'),
            ('mt', 1.0, 'Margem de temperatura (°C): fora da faixa por até isto, a leitura conta parcialmente'),
            ('mh', 3.0, 'Margem de umidade (pontos de %): abaixo de ur por até isto, a leitura conta parcialmente'),
        ],
    },
]


def _ferrugem(Disease):
    candidatas = Disease.objects.filter(name_disease__icontains='ferrugem')
    return candidatas.filter(name_disease__icontains='asi').first() or candidatas.first()


def criar_modelos(apps, schema_editor):
    MathModel = apps.get_model('alerts', 'MathModel')
    Constant = apps.get_model('alerts', 'Constant')
    Station = apps.get_model('alerts', 'Station')
    Disease = apps.get_model('disease', 'Disease')

    doenca = _ferrugem(Disease)

    # As mesmas estações dos modelos ativos da doença; sem eles, todas
    estacoes = Station.objects.none()
    if doenca is not None:
        estacoes = Station.objects.filter(
            mathmodel__disease=doenca, mathmodel__is_active=True,
        ).distinct()
    if not estacoes.exists():
        estacoes = Station.objects.all()

    for dados in MODELOS:
        if MathModel.objects.filter(name=dados['name']).exists():
            continue
        modelo = MathModel.objects.create(
            name=dados['name'],
            source_code=dados['source_code'],
            interruption_tolerance_hours=dados['interruption_tolerance_hours'],
            disease=doenca,
            **COMUM,
        )
        modelo.stations.set(list(estacoes))
        for nome, valor, descricao in dados['constantes']:
            Constant.objects.create(mathmodel=modelo, name=nome, value=valor, description=descricao)


def remover_modelos(apps, schema_editor):
    MathModel = apps.get_model('alerts', 'MathModel')
    MathModelResult = apps.get_model('alerts', 'MathModelResult')

    modelos = MathModel.objects.filter(name__in=[dados['name'] for dados in MODELOS])
    # MathModelResult protege o modelo (on_delete=PROTECT)
    MathModelResult.objects.filter(mathmodel__in=modelos).delete()
    modelos.delete()


class Migration(migrations.Migration):

    dependencies = [
        ('alerts', '0009_horas_favoraveis_seguidas'),
        ('disease', '0006_diseasestate'),
    ]

    operations = [
        migrations.RunPython(criar_modelos, remover_modelos),
    ]
