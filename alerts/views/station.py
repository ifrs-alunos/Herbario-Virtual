"""Rotas da estação usadas pelo mapa (alerts/templates/map.html). Ver Docs/graficos.md."""

from django.http import JsonResponse
from django.utils.timezone import localtime

from alerts.charts import (
    chart_models, first_valid_reading_time, last_valid_reading, model_results, unit_for,
)
from alerts.models import MathModel, Station


def _station_or_404(station_id):
    return Station.objects.filter(id=station_id).first()


def get_station(request, station_id):
    """Dados da janela da estação: sensores (botões do gráfico) e desde quando há dados"""
    station = _station_or_404(station_id)
    if station is None:
        return JsonResponse({"error": "Estação não encontrada"}, status=404)

    desde = first_valid_reading_time(station)

    sensores = {}
    for sensor in station.sensor_set.select_related('type').order_by('name', 'id'):
        sensores[sensor.id] = sensor.name

    return JsonResponse({
        "station": station.id,
        "station_id": station.station_id,
        "alias": station.alias,
        "lat": station.lat_coordinate,
        "lon": station.lon_coordinate,
        "description": station.description or "",
        "data_since": localtime(desde).strftime("%d/%m/%Y %H:%M") if desde else None,
        # Formato de antes ({id: nome}), mantido para não quebrar quem já o lê
        "sensors": sensores,
        "sensor_units": {
            sensor.id: unit_for(sensor.type.metric)
            for sensor in station.sensor_set.select_related('type')
        },
        "models": [{"id": m.id, "name": m.name} for m in chart_models(station)],
    })


def get_station_sensors_data(request, station_id):
    """Balão do marcador: a última leitura válida de cada sensor"""
    station = _station_or_404(station_id)
    if station is None:
        return JsonResponse({"error": "Estação não encontrada"}, status=404)

    dict_sensors = {}
    for sensor in station.sensor_set.select_related('type').order_by('name', 'id'):
        leitura = last_valid_reading(sensor)
        if leitura:
            dict_sensors[sensor.id] = {
                "sensor_name": sensor.name,
                "last_report": leitura.value,
                "sensor_metric": unit_for(sensor.type.metric),
                # %M são os minutos (antes estava %m, o mês)
                "updated": localtime(leitura.time).strftime("%d/%m/%Y %H:%M"),
            }

    return JsonResponse(dict_sensors)


def get_station_mathmodel_color(request, station_id, mathmodel_id):
    """Último resultado do modelo nesta estação, para a cor do marcador.

    `result` é None quando a estação não está ligada ao modelo ou ainda não tem
    resultado; o mapa mantém então o marcador cinza.
    """
    station = _station_or_404(station_id)
    if station is None:
        return JsonResponse({"result": None, "error": "Estação não encontrada"}, status=404)

    modelo = MathModel.objects.filter(id=mathmodel_id, stations=station).first()
    ultimo = model_results(modelo, station).order_by('-date').first() if modelo else None

    return JsonResponse({"result": ultimo.value if ultimo else None})
