from django.shortcuts import render
from django.utils.timezone import localtime

from alerts.models import InterestPoint, MathModel, Sensor, Station


def get_map(request):
    """Esta função cria um mapa mostrando todas as estações cadastradas
    e suas respectivas situações. Consulte a codumentação do Folium para saber mais sobre poup, icons, tooltips, markers..."""

    from alerts.charts import last_valid_reading

    # Estação sem coordenadas não vai para o mapa: no template, [None, None]
    # vira um erro de JavaScript que impedia todos os marcadores de aparecer
    query_station = Station.objects.filter(lat_coordinate__isnull=False, lon_coordinate__isnull=False)

    # Modelos da barra lateral (cor dos marcadores): os mesmos dos gráficos,
    # ativos, em produção e com doença
    mathmodels = (
        MathModel.objects
        .filter(disease__isnull=False, is_active=True, mode=MathModel.Mode.PRODUCTION)
        .select_related("disease__culture_disease")
        .order_by("name")
    )

    # ?mathmodel=<id> colore os marcadores por aquele modelo. Valor inválido é ignorado
    # (antes, um parâmetro qualquer sem "mathmodel" derrubava a página)
    try:
        mathmodel_get = int(request.GET.get("mathmodel", ""))
    except ValueError:
        mathmodel_get = None

    # Linha vertical no gráfico dos modelos: a última observação do sensor humano
    human_sensor = Sensor.objects.filter(type__metric="human").first()
    leitura_humana = last_valid_reading(human_sensor) if human_sensor else None

    context = {
        "stations": query_station,
        "interest_points": interest_points_for_map(request.user),
        "mathmodels": mathmodels,
        "mathmodel": mathmodel_get,
        "human_sensor": human_sensor,
        "human_sensor_time": localtime(leitura_humana.time).strftime("%Y-%m-%d %H:%M:%S") if leitura_humana else "",
    }

    return render(request, "map.html", context)


def interest_points_for_map(user):
    """Pontos de interesse do usuário logado, no formato usado pelo mapa"""
    if not user.is_authenticated:
        return []

    points = []
    for point in InterestPoint.objects.filter(profile__user=user).select_related("station"):
        coordinates = point.coordinates
        if coordinates is None:
            continue
        points.append({
            "name": point.name,
            "kind": point.get_kind_display(),
            "location": point.location_label,
            "radius_km": point.radius_km,
            "lat": coordinates[0],
            "lon": coordinates[1],
        })
    return points
