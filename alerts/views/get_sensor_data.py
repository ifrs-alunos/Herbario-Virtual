"""Série de um sensor para o gráfico do mapa. Regras em alerts/charts.py e Docs/graficos.md."""

from django.http import JsonResponse

from alerts.charts import InvalidPeriod, sensor_series
from alerts.models import Sensor


def get_sensor_data(request, sensor_id, date_filter):
    """Série do sensor no período (day, week, month, year ou all).

    Sempre responde JSON. Sem dados no período, `x` e `y` vêm vazios com status
    200: o mapa mostra "sem dados" em vez de manter o gráfico anterior na tela.
    """
    sensor = Sensor.objects.select_related('type').filter(id=sensor_id).first()
    if sensor is None:
        return JsonResponse({"x": [], "y": [], "error": "Sensor não encontrado"}, status=404)

    try:
        return JsonResponse(sensor_series(sensor, date_filter))
    except InvalidPeriod as e:
        return JsonResponse({"x": [], "y": [], "error": str(e)}, status=400)
