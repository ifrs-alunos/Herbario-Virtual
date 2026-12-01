"""Séries dos gráficos do mapa: leituras dos sensores e resultados dos modelos.

As rotas de alerts/views/station.py, get_sensor_data.py e get_mathmodels.py só
transformam estas séries em JSON. Ver Docs/graficos.md.

Regras:

- Só entram leituras **válidas**: com hora, com valor, valor finito (sem NaN nem
  infinito) e hora até 1 dia no futuro (estação com relógio errado não desloca o
  gráfico). Leituras inválidas continuam no banco, só ficam fora dos gráficos.
- Os períodos terminam na **última leitura válida**, não em "agora": uma estação
  que parou de enviar continua mostrando os últimos dados que mandou.
- Períodos longos usam médias, para o gráfico ter sentido e não pesar:

  | Período | Janela                          | Pontos            |
  |---------|---------------------------------|-------------------|
  | day     | o dia (local) da última leitura | cada leitura      |
  | week    | 7 dias até a última leitura     | média por hora    |
  | month   | 30 dias até a última leitura    | média por dia     |
  | year    | 365 dias até a última leitura   | média por dia     |
  | all     | todo o histórico                | média por dia     |
"""

import math
from collections import namedtuple
from datetime import timedelta

from django.db.models import Avg
from django.db.models.functions import TruncDay, TruncHour
from django.utils import timezone

# Leitura com hora além disto no futuro é tratada como relógio errado
FUTURE_TOLERANCE = timedelta(days=1)

Period = namedtuple('Period', 'key label span trunc aggregation')

PERIODS = {
    'day': Period('day', 'Dia', None, None, 'cada leitura'),
    'week': Period('week', 'Semana', timedelta(days=7), 'hour', 'média por hora'),
    'month': Period('month', 'Mês', timedelta(days=30), 'day', 'média por dia'),
    'year': Period('year', 'Ano', timedelta(days=365), 'day', 'média por dia'),
    'all': Period('all', 'Total', None, 'day', 'média por dia'),
}

# Unidade mostrada no eixo, pela métrica do tipo de sensor (TypeSensor.metric)
UNITS = {
    'c': '°C', 'cs': '°C', 'k': 'K', 'dht_t': '°C', 'bmp_t': '°C',
    '%': '%', 'ur': '%', 'pct': '%', 'dht_h': '%',
    'mm': 'mm', 'rain': 'mm', 'wm2': 'W/m²', 'm/s': 'm/s', 'm_s': 'm/s',
    'mbar': 'mbar', 'v': 'V',
}

INVALID_VALUES = (float('nan'), float('inf'), float('-inf'))


class InvalidPeriod(ValueError):
    pass


def is_valid_value(value):
    """Valor que pode ser gravado numa leitura: número finito"""
    try:
        return value is not None and not isinstance(value, bool) and math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def unit_for(metric):
    return UNITS.get((metric or '').lower(), metric or '')


def period_for(key):
    try:
        return PERIODS[key]
    except KeyError:
        raise InvalidPeriod("Período desconhecido: {}. Use {}.".format(key, ", ".join(PERIODS)))


def valid_readings(sensor):
    """Leituras do sensor que entram nos gráficos (ver as regras no topo)"""
    # No PostgreSQL, NaN = NaN é verdadeiro: o exclude pega as leituras com NaN
    return (
        sensor.reading_set
        .filter(time__isnull=False, value__isnull=False, time__lte=timezone.now() + FUTURE_TOLERANCE)
        .exclude(value__in=INVALID_VALUES)
    )


def _local_day_bounds(moment):
    inicio = timezone.localtime(moment).replace(hour=0, minute=0, second=0, microsecond=0)
    return inicio, inicio + timedelta(days=1)


def _fmt(moment):
    """Hora local sem fuso, como o Plotly espera (ele não converte fusos)"""
    return timezone.localtime(moment).strftime('%Y-%m-%d %H:%M:%S')


def _series(queryset, time_field, value_field, period):
    """(x, y, início, fim) do período, terminando no registro mais recente do queryset"""
    ultimo = queryset.order_by('-' + time_field).values_list(time_field, flat=True).first()
    if ultimo is None:
        return [], [], None, None

    if period.key == 'day':
        inicio, fim = _local_day_bounds(ultimo)
        queryset = queryset.filter(**{time_field + '__gte': inicio, time_field + '__lt': fim})
    elif period.span:
        inicio, fim = ultimo - period.span, ultimo
        queryset = queryset.filter(**{time_field + '__gt': inicio, time_field + '__lte': fim})
    else:
        inicio, fim = queryset.order_by(time_field).values_list(time_field, flat=True).first(), ultimo

    if period.trunc is None:
        pontos = queryset.order_by(time_field).values_list(time_field, value_field)
    else:
        trunc = TruncHour if period.trunc == 'hour' else TruncDay
        pontos = (
            queryset.annotate(bucket=trunc(time_field))
            .values('bucket').annotate(media=Avg(value_field))
            .order_by('bucket').values_list('bucket', 'media')
        )

    x, y = [], []
    for momento, valor in pontos:
        if momento is not None and is_valid_value(valor):
            x.append(_fmt(momento))
            y.append(round(float(valor), 4))
    return x, y, inicio, fim


def _payload(x, y, inicio, fim, period, **extra):
    dados = {
        'x': x,
        'y': y,
        'period': period.key,
        'period_label': period.label,
        'aggregation': period.aggregation,
        'start': _fmt(inicio) if inicio else None,
        'end': _fmt(fim) if fim else None,
    }
    dados.update(extra)
    return dados


def sensor_series(sensor, period_key):
    """Série de um sensor no período, com nome, unidade e a última leitura válida"""
    period = period_for(period_key)
    x, y, inicio, fim = _series(valid_readings(sensor), 'time', 'value', period)
    return _payload(
        x, y, inicio, fim, period,
        sensor=sensor.id,
        name=sensor.name,
        metric=sensor.type.metric,
        unit=unit_for(sensor.type.metric),
    )


def model_results(mathmodel, station):
    """Resultados do modelo nesta estação que entram nos gráficos"""
    return (
        mathmodel.mathmodelresult_set
        .filter(station=station, date__isnull=False, date__lte=timezone.now() + FUTURE_TOLERANCE)
        .exclude(value__in=INVALID_VALUES)
    )


def chart_models(station):
    """Modelos mostrados no gráfico da estação: ativos e em produção, ligados a ela.

    Os em teste ficam fora: o mapa é público, e o resultado deles ainda está
    sendo avaliado (ver o comando simular_modelo e o histórico de alertas).
    """
    from alerts.models import MathModel

    return (
        MathModel.objects
        .filter(stations=station, is_active=True, mode=MathModel.Mode.PRODUCTION)
        .select_related('disease')
        .order_by('name')
    )


def models_series(station, period_key):
    """Uma série por modelo da estação: o valor da fórmula em cada relatório"""
    period = period_for(period_key)
    series = []
    for modelo in chart_models(station):
        x, y, inicio, fim = _series(model_results(modelo, station), 'date', 'value', period)
        series.append(_payload(
            x, y, inicio, fim, period,
            model=modelo.id,
            name=modelo.name,
            disease=modelo.disease.name_disease if modelo.disease else '',
        ))
    return {'station': station.id, 'period': period.key, 'models': series}


def first_valid_reading_time(station):
    """Hora da leitura válida mais antiga da estação ("dados desde")"""
    from alerts.models import Reading

    primeira = (
        Reading.objects
        .filter(sensor__station=station, time__isnull=False, value__isnull=False,
                time__lte=timezone.now() + FUTURE_TOLERANCE)
        .exclude(value__in=INVALID_VALUES)
        .order_by('time').values_list('time', flat=True).first()
    )
    return primeira


def last_valid_reading(sensor):
    return valid_readings(sensor).order_by('-time').first()


__all__ = [
    'PERIODS', 'InvalidPeriod', 'chart_models', 'first_valid_reading_time', 'is_valid_value',
    'last_valid_reading', 'model_results', 'models_series', 'period_for', 'sensor_series',
    'unit_for', 'valid_readings',
]
