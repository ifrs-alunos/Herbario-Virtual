"""Quem recebe os alertas de uma estação.

Regra: recebe o alerta quem recebe alertas pelo Telegram
(TelegramUser.objects.receiving_alerts(): inscrição ativa e conta do sistema
vinculada e ativa) **e** tem pelo menos um ponto de interesse com a estação dentro
do raio do ponto (InterestPoint.radius_km). O raio é o do ponto do usuário: as
estações não têm raio próprio.

Vale para os alertas automáticos (MathModel.trigger_alert) e para os manuais do
painel. Ver Docs/alertas-automaticos.md.
"""


def telegram_users_near(stations):
    """TelegramUsers que devem receber um alerta de qualquer uma das `stations`.

    Cada usuário aparece uma vez, mesmo que tenha vários pontos perto, ou perto de
    mais de uma das estações. Estações sem coordenadas não alcançam ninguém.
    """

    from alerts.models import InterestPoint
    from telegram_bot.models import TelegramUser

    usuarios = TelegramUser.objects.receiving_alerts()

    stations = [s for s in stations if s.lat_coordinate is not None and s.lon_coordinate is not None]
    if not stations:
        return usuarios.none()

    pontos = (
        InterestPoint.objects
        .filter(profile__in=usuarios.values('profile'))
        .select_related('station')
    )

    perfis = set()
    for ponto in pontos:
        if ponto.profile_id not in perfis and ponto.stations_in_range(stations):
            perfis.add(ponto.profile_id)

    return usuarios.filter(profile_id__in=perfis)
