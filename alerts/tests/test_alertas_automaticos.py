"""Fluxo automático: relatório da estação -> acumulado do modelo -> histórico -> Telegram.

Ver Docs/alertas-automaticos.md.
"""

import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from accounts.models import Profile
from alerts.models import AlertHistory, Constant, InterestPoint, MathModel, MathModelResult, Report, Station
from alerts.models.tempo_de_analise import ConditionWindow
from alerts.recipients import telegram_users_near
from disease.models import Culture, Disease
from telegram_bot.models import TelegramUser

# Com estas constantes, t=23 (temperatura ótima) e rh=90 dão 0,9
CONSTANTES = {'tbi': 10, 'topt': 23, 'tbs': 35, 'rmax': 100, 'c': 1}
FORMULA = 'c * ((tbs - t) / (tbs - topt)) * ((t - tbi) / (topt - tbi)) ** ((topt - tbi) / (tbs - topt)) * (rh / rmax)'

VACARIA = (-28.4553, -50.9538)
# ~11 km ao norte de VACARIA (0,1° de latitude)
NORTE_11KM = (-28.3553, -50.9538)
# ~111 km ao norte de VACARIA
LONGE = (-27.4553, -50.9538)


def criar_usuario_telegram(username, chat_id):
    user = User.objects.create_user(username, f'{username}@exemplo.com', 'senha-de-teste')
    profile = Profile.objects.get(user=user)
    TelegramUser.objects.create(chat_id=chat_id, profile=profile)
    return profile


def criar_ponto(profile, coordenadas, radius_km=20, nome='Lavoura'):
    return InterestPoint.objects.create(
        profile=profile, name=nome, kind=InterestPoint.Kind.COORDINATES,
        latitude=coordenadas[0], longitude=coordenadas[1], radius_km=radius_km,
    )


class AlertasAutomaticosTests(TestCase):

    def setUp(self):
        patcher = patch('telegram_bot.services.send_telegram_message', return_value=(True, 200))
        self.enviar = patcher.start()
        self.addCleanup(patcher.stop)

        self.estacao = Station.objects.create(
            station_id='EST-1', alias='Estação 1', lat_coordinate=VACARIA[0], lon_coordinate=VACARIA[1],
        )
        soja = Culture.objects.create(name='Soja')
        doenca = Disease.objects.create(
            name_disease='Ferrugem asiática', scientific_name_disease='Phakopsora pachyrhizi',
            culture_disease=soja, symptoms_disease='Pústulas nas folhas',
        )
        self.modelo = MathModel.objects.create(
            name='Ferrugem', source_code=FORMULA, disease=doenca,
            alert_threshold=100, alert_message='Condições favoráveis para {disease}.',
        )
        self.modelo.stations.add(self.estacao)
        for nome, valor in CONSTANTES.items():
            Constant.objects.create(mathmodel=self.modelo, name=nome, value=valor)

        # Ana tem um ponto de interesse a 11 km da estação, dentro do raio de 20 km
        self.ana = criar_usuario_telegram('ana', 501)
        criar_ponto(self.ana, NORTE_11KM)

    def enviar_relatorio(self, t=23, rh=90, chipid='EST-1'):
        return self.client.post(
            reverse('alerts:collect_data'),
            data=json.dumps({
                'chipid': chipid,
                'readings': [
                    {'sensor_name': 'temperatura', 'value': t},
                    {'sensor_name': 'humidade', 'value': rh},
                ],
            }),
            content_type='application/json',
        )

    def janela(self):
        return ConditionWindow.objects.get(math_model=self.modelo, station=self.estacao)

    def com_limite(self, limite):
        MathModel.objects.filter(pk=self.modelo.pk).update(alert_threshold=limite)

    def chats_notificados(self):
        return sorted(chamada[0][0] for chamada in self.enviar.call_args_list)

    # --- Processamento -----------------------------------------------------------

    def test_relatorio_e_somado_uma_unica_vez(self):
        resposta = self.enviar_relatorio()

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(MathModelResult.objects.filter(mathmodel=self.modelo).count(), 1)
        self.assertAlmostEqual(self.janela().current_accumulated_value, 0.9)
        self.assertTrue(Report.objects.get().processed)

    def test_relatorios_seguidos_acumulam_um_valor_cada(self):
        for _ in range(3):
            self.enviar_relatorio()

        self.assertEqual(MathModelResult.objects.filter(mathmodel=self.modelo).count(), 3)
        self.assertAlmostEqual(self.janela().current_accumulated_value, 2.7)

    # --- Intervalo de envio ------------------------------------------------------

    def test_sem_intervalo_cada_relatorio_soma_o_valor_inteiro(self):
        self.assertEqual(self.estacao.accumulation_weight, 1.0)

        self.enviar_relatorio()

        self.assertAlmostEqual(self.janela().current_accumulated_value, 0.9)

    def test_intervalo_de_envio_pondera_o_acumulado(self):
        Station.objects.filter(pk=self.estacao.pk).update(report_interval_minutes=30)

        self.enviar_relatorio()
        self.enviar_relatorio()

        # Dois relatórios de meia hora = uma hora de condições: 0,9 × 0,5 × 2
        self.assertAlmostEqual(self.janela().current_accumulated_value, 0.9)
        # O resultado guarda o valor sem peso
        self.assertEqual(
            [round(v, 3) for v in MathModelResult.objects.values_list('value', flat=True)], [0.9, 0.9],
        )

    def test_peso_do_intervalo(self):
        for minutos, peso in ((10, 1 / 6), (60, 1.0), (120, 2.0)):
            self.estacao.report_interval_minutes = minutos
            self.assertAlmostEqual(self.estacao.accumulation_weight, peso)

    # --- Disparo e envio ---------------------------------------------------------

    def test_limite_atingido_grava_historico_e_envia_pelo_telegram(self):
        self.com_limite(0.5)

        self.enviar_relatorio()

        alerta = AlertHistory.objects.get(math_model=self.modelo, station=self.estacao)
        self.assertAlmostEqual(alerta.alert_value, 0.9)
        self.assertAlmostEqual(alerta.calculated_value, 0.9)
        self.assertEqual(alerta.alert_message, 'Condições favoráveis para Ferrugem asiática.')
        self.assertIn('Enviado a 1 de 1', alerta.details)
        self.assertEqual(self.chats_notificados(), [501])
        # Depois do alerta o acumulado recomeça
        self.assertEqual(self.janela().current_accumulated_value, 0.0)
        self.assertFalse(self.janela().is_accumulation_active)

    def test_mensagem_traz_temperatura_e_umidade_do_relatorio(self):
        self.com_limite(0.5)

        self.enviar_relatorio(t=23, rh=90)

        texto = self.enviar.call_args[0][1]
        self.assertIn('23.0°C', texto)
        self.assertIn('90.0%', texto)

    def test_nomes_com_caracteres_de_markdown_sao_escapados(self):
        # Um `_` ou `[` sem par faria o Telegram recusar o alerta inteiro
        Station.objects.filter(pk=self.estacao.pk).update(alias='[TESTE] estacao_1')
        MathModel.objects.filter(pk=self.modelo.pk).update(name='modelo_*ferrugem')
        self.com_limite(0.5)

        self.enviar_relatorio()

        texto = self.enviar.call_args[0][1]
        self.assertIn('*Estação:* \\[TESTE] estacao\\_1', texto)
        self.assertIn('*Modelo:* modelo\\_\\*ferrugem', texto)

    # --- Destinatários -----------------------------------------------------------

    def test_so_recebe_quem_tem_ponto_no_raio_da_estacao(self):
        longe = criar_usuario_telegram('bia', 502)
        criar_ponto(longe, LONGE)
        criar_usuario_telegram('caio', 503)  # sem ponto de interesse
        self.com_limite(0.5)

        self.enviar_relatorio()

        self.assertEqual(self.chats_notificados(), [501])

    def test_raio_e_o_do_ponto_do_usuario(self):
        perto_com_raio_curto = criar_usuario_telegram('bia', 502)
        criar_ponto(perto_com_raio_curto, NORTE_11KM, radius_km=5)
        longe_com_raio_grande = criar_usuario_telegram('caio', 503)
        criar_ponto(longe_com_raio_grande, LONGE, radius_km=150)

        self.assertEqual(
            sorted(telegram_users_near([self.estacao]).values_list('chat_id', flat=True)), [501, 503],
        )

    def test_varios_pontos_perto_recebem_uma_mensagem(self):
        criar_ponto(self.ana, VACARIA, nome='Sede')
        self.com_limite(0.5)

        self.enviar_relatorio()

        self.assertEqual(self.chats_notificados(), [501])

    def test_ponto_do_tipo_estacao_usa_as_coordenadas_dela(self):
        bia = criar_usuario_telegram('bia', 502)
        InterestPoint.objects.create(
            profile=bia, name='Estação', kind=InterestPoint.Kind.STATION, station=self.estacao, radius_km=1,
        )

        self.assertIn(502, telegram_users_near([self.estacao]).values_list('chat_id', flat=True))

    def test_estacao_sem_coordenadas_nao_alcanca_ninguem(self):
        sem_coordenadas = Station.objects.create(station_id='EST-2', alias='Sem coordenadas')

        self.assertFalse(telegram_users_near([sem_coordenadas]).exists())

    # --- Acumulado quando o envio é barrado ou falha (problema 5) ----------------

    def test_alerta_barrado_pelas_6_horas_zera_o_acumulado(self):
        self.com_limite(0.5)
        self.enviar_relatorio()
        self.enviar.reset_mock()

        self.enviar_relatorio()

        self.assertEqual(AlertHistory.objects.filter(origin=AlertHistory.Origin.AUTOMATIC).count(), 1)
        self.enviar.assert_not_called()
        self.assertEqual(self.janela().current_accumulated_value, 0.0)
        self.assertFalse(self.janela().is_accumulation_active)

    def test_telegram_falhou_para_todos_desfaz_e_mantem_o_acumulado(self):
        self.com_limite(0.5)
        self.enviar.return_value = (False, 500)

        self.enviar_relatorio()

        self.assertFalse(AlertHistory.objects.exists())
        self.assertAlmostEqual(self.janela().current_accumulated_value, 0.9)

        # O próximo relatório tenta de novo, com o acumulado somado
        self.enviar.return_value = (True, 200)
        self.enviar_relatorio()

        alerta = AlertHistory.objects.get()
        self.assertAlmostEqual(alerta.alert_value, 1.8)
        self.assertEqual(self.janela().current_accumulated_value, 0.0)

    def test_erro_no_envio_desfaz_e_mantem_o_acumulado(self):
        self.com_limite(0.5)

        with patch('alerts.recipients.telegram_users_near', side_effect=RuntimeError('falhou')):
            self.enviar_relatorio()

        self.assertFalse(AlertHistory.objects.exists())
        self.assertAlmostEqual(self.janela().current_accumulated_value, 0.9)

    def test_ninguem_no_raio_registra_o_alerta_e_zera_o_acumulado(self):
        InterestPoint.objects.all().delete()
        self.com_limite(0.5)

        self.enviar_relatorio()

        alerta = AlertHistory.objects.get()
        self.assertIn('Enviado a 0 de 0', alerta.details)
        self.enviar.assert_not_called()
        self.assertEqual(self.janela().current_accumulated_value, 0.0)

    # --- Alertas manuais ---------------------------------------------------------

    def test_alerta_manual_nao_bloqueia_o_automatico(self):
        self.com_limite(0.5)
        AlertHistory.objects.create(
            math_model=self.modelo, station=self.estacao, origin=AlertHistory.Origin.MANUAL,
            alert_value=0.15, calculated_value=0.15, alert_message='Teste manual',
        )

        self.enviar_relatorio()

        automatico = AlertHistory.objects.get(origin=AlertHistory.Origin.AUTOMATIC)
        self.assertAlmostEqual(automatico.alert_value, 0.9)
        self.enviar.assert_called_once()

    def enviar_alerta_manual(self, station, mensagem='Atenção para {disease} em {station}'):
        admin = User.objects.create_superuser('admin', 'admin@exemplo.com', 'senha-de-teste')
        self.client.force_login(admin)
        return self.client.post(reverse('dashboard:manual_alert'), {
            'math_model': self.modelo.pk, 'station': station, 'message': mensagem, 'value': '0.15',
        })

    def test_alerta_manual_segue_o_raio_da_estacao(self):
        longe = criar_usuario_telegram('bia', 502)
        criar_ponto(longe, LONGE)

        self.enviar_alerta_manual(self.estacao.pk)

        alerta = AlertHistory.objects.get()
        self.assertEqual(alerta.origin, AlertHistory.Origin.MANUAL)
        self.assertEqual(alerta.station, self.estacao)
        self.assertEqual(alerta.alert_message, 'Atenção para Ferrugem asiática em Estação 1')
        self.assertIn('Enviado a 1 de 1', alerta.details)
        self.assertEqual(self.chats_notificados(), [501])

    def test_alerta_manual_para_todas_as_estacoes(self):
        # Bia está longe da Estação 1, mas perto da Estação 2
        Station.objects.create(station_id='EST-2', alias='Estação 2', lat_coordinate=LONGE[0], lon_coordinate=LONGE[1])
        bia = criar_usuario_telegram('bia', 502)
        criar_ponto(bia, LONGE)
        criar_usuario_telegram('caio', 503)  # sem ponto de interesse

        self.enviar_alerta_manual('all')

        alerta = AlertHistory.objects.get()
        self.assertIsNone(alerta.station)
        self.assertEqual(alerta.station_label, 'Todas as estações')
        self.assertEqual(alerta.alert_message, 'Atenção para Ferrugem asiática em todas as estações')
        self.assertEqual(self.chats_notificados(), [501, 502])

    def test_lista_do_painel_mostra_todas_as_estacoes(self):
        self.enviar_alerta_manual('all')

        pagina = self.client.get(reverse('dashboard:alert_history'))

        self.assertContains(pagina, 'Todas as estações')

    def test_str_do_historico(self):
        alerta = AlertHistory.objects.create(
            math_model=self.modelo, station=self.estacao,
            alert_value=1, alert_message='Teste',
        )

        self.assertEqual(str(alerta), 'Alerta automático Ferrugem - Estação 1')

        self.estacao.alias = None
        self.assertEqual(str(alerta), 'Alerta automático Ferrugem - EST-1')

        alerta.station = None
        alerta.origin = AlertHistory.Origin.MANUAL
        self.assertEqual(str(alerta), 'Alerta manual Ferrugem - Todas as estações')
