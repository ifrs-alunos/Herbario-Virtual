"""Gráficos do mapa: recebimento das leituras, séries dos sensores e dos modelos, balão e cor.

Ver Docs/graficos.md.
"""

import json
import math
from datetime import datetime, timedelta
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from alerts.models import (
    Constant, MathModel, MathModelResult, Reading, Report, Sensor, Station, TypeSensor,
)
from alerts.tests.test_alertas_automaticos import CONSTANTES, FORMULA


def hora(texto):
    """Hora local (Brasília) a partir de 'AAAA-MM-DD HH:MM'"""
    return timezone.make_aware(datetime.strptime(texto, '%Y-%m-%d %H:%M'))


def json_do_navegador(resposta):
    """Lê a resposta como o navegador lê: NaN e Infinity não são JSON válido"""
    def recusa(constante):
        raise ValueError("JSON inválido no navegador: {}".format(constante))
    return json.loads(resposta.content.decode(), parse_constant=recusa)


class BaseGraficos(TestCase):

    def setUp(self):
        self.estacao = Station.objects.create(station_id='EST-1', alias='Estação 1',
                                              lat_coordinate=-28.45, lon_coordinate=-50.95)
        self.outra = Station.objects.create(station_id='EST-2', alias='Estação 2',
                                            lat_coordinate=-28.55, lon_coordinate=-50.85)
        tipo_t = TypeSensor.objects.create(name='temperatura', metric='C')
        tipo_u = TypeSensor.objects.create(name='humidade', metric='%')
        self.temp = Sensor.objects.create(name='Temperatura', type=tipo_t, station=self.estacao)
        self.umid = Sensor.objects.create(name='Umidade', type=tipo_u, station=self.estacao)

    def leitura(self, sensor, valor, quando):
        return Reading.objects.create(sensor=sensor, value=valor, time=quando)

    def serie(self, sensor, periodo):
        resposta = self.client.get(reverse('alerts:get_sensor_data', args=[sensor.id, periodo]))
        return resposta.status_code, json_do_navegador(resposta)


class RecebimentoTests(BaseGraficos):

    def enviar(self, leituras):
        return self.client.post(reverse('alerts:collect_data'), data=json.dumps({
            'chipid': 'EST-1', 'readings': [{'sensor_name': n, 'value': v} for n, v in leituras],
        }), content_type='application/json')

    def test_nan_e_gravado_e_texto_e_descartado(self):
        """Decisão de 30/11/2026: NaN e infinito (falha do sensor) ficam gravados"""
        resposta = self.enviar([('temperatura', 'nan'), ('humidade', 90), ('vento', 'abc'), ('chuva', 'inf')])

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json()['status'], 'sucesso')
        gravadas = {l.sensor.type.name: l.value for l in Report.objects.get().readings.all()}
        self.assertEqual(set(gravadas), {'temperatura', 'humidade', 'chuva'})
        self.assertTrue(math.isnan(gravadas['temperatura']))
        self.assertEqual(gravadas['chuva'], float('inf'))
        self.assertEqual(gravadas['humidade'], 90.0)
        # Texto não vira leitura nem cria sensor
        self.assertFalse(TypeSensor.objects.filter(name='vento').exists())

    def test_nan_gravado_fica_fora_do_grafico(self):
        self.enviar([('temperatura', 23)])
        self.enviar([('temperatura', 'nan')])

        status, dados = self.serie(self.temp, 'day')

        self.assertEqual(dados['y'], [23.0])

    def test_falha_do_sensor_nao_zera_o_acumulado(self):
        """Antes, o NaN entrava no cálculo: requisito não atendido e acumulado zerado"""
        from alerts.models import Requirement
        from alerts.models.mathmodel_requirement import MathModelRequirement
        from alerts.models.tempo_de_analise import ConditionWindow

        modelo = MathModel.objects.create(name='Ferrugem', source_code=FORMULA, alert_threshold=100)
        modelo.stations.add(self.estacao)
        for nome, valor in CONSTANTES.items():
            Constant.objects.create(mathmodel=modelo, name=nome, value=valor)
        requisito = Requirement.objects.create(name='Temperatura', parameter='temperature', operator='>', value=10)
        MathModelRequirement.objects.create(math_model=modelo, requirement=requisito)

        self.enviar([('temperatura', 23), ('humidade', 90)])
        self.enviar([('temperatura', 'nan'), ('humidade', 90)])

        janela = ConditionWindow.objects.get(math_model=modelo, station=self.estacao)
        self.assertAlmostEqual(janela.current_accumulated_value, 0.9)
        self.assertTrue(janela.is_accumulation_active)

    def test_nan_ja_gravado_conta_como_leitura_ausente(self):
        relatorio = Report.objects.create(station=self.estacao, time=timezone.now())
        Reading.objects.create(sensor=self.temp, value=float('nan'), time=relatorio.time, report=relatorio)
        Reading.objects.create(sensor=self.umid, value=90, time=relatorio.time, report=relatorio)

        dados = relatorio.get_sensor_data()

        self.assertIsNone(dados['t'])
        self.assertEqual(dados['rh'], 90.0)


class SerieDoSensorTests(BaseGraficos):

    def test_dia_ignora_nan_e_e_json_valido(self):
        self.leitura(self.temp, 20, hora('2026-10-01 08:00'))
        self.leitura(self.temp, float('nan'), hora('2026-10-01 09:00'))
        self.leitura(self.temp, 22, hora('2026-10-01 10:00'))

        status, dados = self.serie(self.temp, 'day')

        self.assertEqual(status, 200)
        self.assertEqual(dados['x'], ['2026-10-01 08:00:00', '2026-10-01 10:00:00'])
        self.assertEqual(dados['y'], [20.0, 22.0])
        self.assertEqual((dados['name'], dados['unit'], dados['period_label']), ('Temperatura', '°C', 'Dia'))

    def test_leitura_sem_hora_nao_muda_o_dia_mostrado(self):
        """Antes, a leitura sem hora virava "agora" e o Dia procurava dados de hoje"""
        self.leitura(self.umid, 80, hora('2026-10-01 08:00'))
        self.leitura(self.umid, 85, None)

        status, dados = self.serie(self.umid, 'day')

        self.assertEqual(dados['x'], ['2026-10-01 08:00:00'])
        self.assertEqual(dados['y'], [80.0])

    def test_leitura_no_futuro_e_ignorada(self):
        self.leitura(self.temp, 20, hora('2026-10-01 08:00'))
        self.leitura(self.temp, 99, timezone.now() + timedelta(days=400))

        status, dados = self.serie(self.temp, 'day')

        self.assertEqual(dados['y'], [20.0])

    def test_total_e_media_por_dia_e_um_nan_nao_o_derruba(self):
        """Antes era uma média por ano, e um único NaN apagava o Total"""
        self.leitura(self.temp, 20, hora('2026-10-01 08:00'))
        self.leitura(self.temp, 22, hora('2026-10-01 20:00'))
        self.leitura(self.temp, float('nan'), hora('2026-10-02 08:00'))
        self.leitura(self.temp, 18, hora('2026-10-02 09:00'))
        self.leitura(self.temp, 0, hora('2026-10-03 09:00'))  # zero é valor legítimo

        status, dados = self.serie(self.temp, 'all')

        self.assertEqual(status, 200)
        self.assertEqual(dados['x'], ['2026-10-01 00:00:00', '2026-10-02 00:00:00', '2026-10-03 00:00:00'])
        self.assertEqual(dados['y'], [21.0, 18.0, 0.0])
        self.assertEqual(dados['aggregation'], 'média por dia')

    def test_semana_e_media_por_hora_dos_7_dias_ate_a_ultima_leitura(self):
        self.leitura(self.temp, 10, hora('2026-09-20 08:00'))  # mais de 7 dias antes: fora
        self.leitura(self.temp, 20, hora('2026-10-01 08:10'))
        self.leitura(self.temp, 22, hora('2026-10-01 08:40'))
        self.leitura(self.temp, 30, hora('2026-10-02 09:00'))

        status, dados = self.serie(self.temp, 'week')

        self.assertEqual(dados['x'], ['2026-10-01 08:00:00', '2026-10-02 09:00:00'])
        self.assertEqual(dados['y'], [21.0, 30.0])

    def test_mes_e_ano(self):
        self.leitura(self.temp, 10, hora('2025-09-01 08:00'))
        self.leitura(self.temp, 20, hora('2026-09-15 08:00'))
        self.leitura(self.temp, 30, hora('2026-10-01 08:00'))

        self.assertEqual(self.serie(self.temp, 'month')[1]['y'], [20.0, 30.0])
        self.assertEqual(self.serie(self.temp, 'year')[1]['y'], [20.0, 30.0])
        self.assertEqual(self.serie(self.temp, 'all')[1]['y'], [10.0, 20.0, 30.0])

    def test_sensor_sem_leituras_responde_vazio_sem_erro(self):
        status, dados = self.serie(self.umid, 'day')

        self.assertEqual(status, 200)
        self.assertEqual((dados['x'], dados['y']), ([], []))

    def test_sensor_inexistente_e_periodo_invalido(self):
        self.assertEqual(self.client.get(reverse('alerts:get_sensor_data', args=[999, 'day'])).status_code, 404)
        status, dados = self.serie(self.temp, 'decada')
        self.assertEqual(status, 400)
        self.assertIn('Período desconhecido', dados['error'])


class EstacaoTests(BaseGraficos):

    def test_balao_mostra_a_hora_com_minutos_e_ignora_leituras_invalidas(self):
        self.leitura(self.temp, 21, hora('2026-10-01 08:40'))
        self.leitura(self.temp, float('nan'), hora('2026-10-01 08:50'))
        self.leitura(self.umid, 85, None)

        dados = json_do_navegador(self.client.get(reverse('alerts:get_station_data', args=[self.estacao.id])))

        self.assertEqual(dados[str(self.temp.id)]['updated'], '01/10/2026 08:40')
        self.assertEqual(dados[str(self.temp.id)]['last_report'], 21.0)
        self.assertEqual(dados[str(self.temp.id)]['sensor_metric'], '°C')
        self.assertNotIn(str(self.umid.id), dados)

    def test_dados_da_janela(self):
        self.leitura(self.temp, 21, hora('2026-09-01 08:00'))
        self.leitura(self.temp, float('nan'), hora('2026-08-01 08:00'))
        producao = MathModel.objects.create(name='Produção', source_code='t', alert_threshold=1)
        teste = MathModel.objects.create(name='Teste', source_code='t', alert_threshold=1, mode=MathModel.Mode.TEST)
        producao.stations.add(self.estacao)
        teste.stations.add(self.estacao)

        dados = json_do_navegador(self.client.get(reverse('alerts:get_station', args=[self.estacao.id])))

        self.assertEqual(dados['data_since'], '01/09/2026 08:00')
        self.assertEqual((dados['lat'], dados['lon']), (-28.45, -50.95))
        self.assertEqual(dados['sensors'], {str(self.temp.id): 'Temperatura', str(self.umid.id): 'Umidade'})
        self.assertEqual([m['name'] for m in dados['models']], ['Produção'])

    def test_estacao_inexistente(self):
        self.assertEqual(self.client.get(reverse('alerts:get_station', args=[999])).status_code, 404)


class ModelosDaEstacaoTests(BaseGraficos):

    def setUp(self):
        super().setUp()
        self.modelo = MathModel.objects.create(name='Ferrugem', source_code='t', alert_threshold=1)
        self.modelo.stations.add(self.estacao, self.outra)
        for h, (aqui, la) in enumerate([(0.9, 0.1), (0.8, 0.2)]):
            MathModelResult.objects.create(mathmodel=self.modelo, station=self.estacao, value=aqui,
                                           date=hora('2026-10-01 0{}:00'.format(h + 8)))
            MathModelResult.objects.create(mathmodel=self.modelo, station=self.outra, value=la,
                                           date=hora('2026-10-01 0{}:30'.format(h + 8)))

    def series(self, estacao, periodo='day'):
        resposta = self.client.get(reverse('alerts:get_station_mathmodels', args=[estacao.id, periodo]))
        return resposta.status_code, json_do_navegador(resposta)

    def test_so_os_resultados_da_estacao(self):
        """Antes a aba misturava as estações numa linha só"""
        status, dados = self.series(self.estacao)

        self.assertEqual(status, 200)
        self.assertEqual(len(dados['models']), 1)
        self.assertEqual(dados['models'][0]['y'], [0.9, 0.8])
        self.assertEqual(self.series(self.outra)[1]['models'][0]['y'], [0.1, 0.2])

    def test_so_modelos_ativos_em_producao_ligados_a_estacao(self):
        for nome, campos in [('Inativo', {'is_active': False}), ('Em teste', {'mode': MathModel.Mode.TEST})]:
            outro = MathModel.objects.create(name=nome, source_code='t', alert_threshold=1, **campos)
            outro.stations.add(self.estacao)
        MathModel.objects.create(name='De outra estação', source_code='t').stations.add(self.outra)

        nomes = [m['name'] for m in self.series(self.estacao)[1]['models']]

        self.assertEqual(nomes, ['Ferrugem'])

    def test_periodo_total_e_estacao_inexistente(self):
        dados = self.series(self.estacao, 'all')[1]
        self.assertEqual(dados['models'][0]['y'], [0.85])
        self.assertEqual(self.client.get(
            reverse('alerts:get_station_mathmodels', args=[999, 'day'])).status_code, 404)

    def test_cor_do_marcador_usa_o_ultimo_resultado_da_propria_estacao(self):
        url = reverse('alerts:get_station_mathmodel_color', args=[self.estacao.id, self.modelo.id])
        self.assertEqual(self.client.get(url).json(), {'result': 0.8})

        sem_resultado = Station.objects.create(station_id='EST-3', lat_coordinate=-28, lon_coordinate=-50)
        url = reverse('alerts:get_station_mathmodel_color', args=[sem_resultado.id, self.modelo.id])
        resposta = self.client.get(url)
        self.assertEqual((resposta.status_code, resposta.json()), (200, {'result': None}))


class PaginaDoMapaTests(BaseGraficos):

    def test_estacao_sem_coordenadas_fica_fora_e_a_pagina_abre(self):
        Station.objects.create(station_id='SEM-COORD', alias='Sem coordenadas')

        resposta = self.client.get(reverse('alerts:map_url'))

        self.assertEqual(resposta.status_code, 200)
        self.assertNotIn('None', resposta.content.decode().split('const stationMarkers')[1].split('L.layerGroup')[0])
        self.assertEqual(list(resposta.context['stations']), [self.estacao, self.outra])

    def test_parametro_invalido_nao_derruba_a_pagina(self):
        for consulta in ('?mathmodel=abc', '?station_modal=1'):
            self.assertEqual(self.client.get(reverse('alerts:map_url') + consulta).status_code, 200)

    def test_pagina_usa_as_rotas_novas(self):
        html = self.client.get(reverse('alerts:map_url')).content.decode()

        self.assertIn('/mathmodels/day', html)
        self.assertNotIn('bootstrap/4.1.3/js', html)

    def test_janelas_responsivas_e_com_as_cores_da_identidade(self):
        """Regras de responsividade no próprio template (sem depender do collectstatic)"""
        html = self.client.get(reverse('alerts:map_url')).content.decode()

        for trecho in ('station-modal-dialog', 'modal-dialog-scrollable', '.station-tooltip',
                       '.offcanvas-start', "'sensor-button', 'sensor-button-active'", "'date-button', 'date-active'",
                       'class="btn-close" data-bs-dismiss="modal"'):
            self.assertIn(trecho, html)
        # Sem a largura fixa antiga da janela nem o botão de fechar do Bootstrap 4
        self.assertNotIn('max-width: fit-content', html)
        self.assertNotIn('class="close"', html)
