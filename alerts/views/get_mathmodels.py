"""Séries dos modelos matemáticos de uma estação, para a aba "Modelo matemático" do mapa.

Regras em alerts/charts.py e Docs/graficos.md.
"""

from django.http import JsonResponse

from alerts.charts import InvalidPeriod, models_series
from alerts.models import Station


def get_station_mathmodels(request, station_id, date_filter):
    """Uma série por modelo ativo e em produção da estação, só com os resultados dela.

    Antes a aba mostrava todos os modelos do sistema, com os resultados de todas
    as estações misturados numa linha só.
    """
    station = Station.objects.filter(id=station_id).first()
    if station is None:
        return JsonResponse({"models": [], "error": "Estação não encontrada"}, status=404)

    try:
        return JsonResponse(models_series(station, date_filter))
    except InvalidPeriod as e:
        return JsonResponse({"models": [], "error": str(e)}, status=400)
