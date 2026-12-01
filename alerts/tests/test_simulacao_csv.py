"""Regra "Horas favoráveis seguidas", modelos da ferrugem de 6 h e simulação com CSV pelo painel.

Ver Docs/historico-de-implementacoes.md (30/11/2026).
"""

import json
from datetime import datetime, timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from alerts.models import AlertHistory, MathModel, MathModelResult, Station
from alerts.models.tempo_de_analise import ConditionWindow
from alerts.simulacao_csv import ErroCSV, LeituraSimulada, analisar_csv, ler_leituras, simular
from alerts.tests.test_alertas_automaticos import NORTE_11KM, VACARIA, criar_ponto, criar_usuario_telegram

ESTRITO = 'Ferrugem asiática - 6 h favoráveis (estrito)'
TOLERANCIA = 'Ferrugem asiática - 6 h favoráveis (com tolerância)'
INICIO = timezone.make_aware(datetime(2026, 11, 20, 0, 0))


def leituras(valores, passo_min=60, inicio=INICIO):
    """LeituraSimulada de cada (t, rh), uma a cada passo_min minutos"""
    return [
        LeituraSimulada(inicio + timedelta(minutes=passo_min * i), {'t': t, 'rh': rh, 'rain': None})
        for i, (t, rh) in enumerate(valores)
    ]


class BaseSimulacao(TestCase):

    def setUp(self):
        patcher = patch('telegram_bot.services.send_telegram_message', return_value=(True, 200))
        self.enviar = patcher.start()
        self.addCleanup(patcher.stop)
        self.estrito = MathModel.objects.get(name=ESTRITO)
        self.tolerancia = MathModel.objects.get(name=TOLERANCIA)

    def horas_dos_alertas(self, saida):
        return [timezone.localtime(a['hora']).strftime('%d %H:%M') for a in saida['alertas']]


class ModelosDaFerrugemTests(BaseSimulacao):
    """Os dois modelos cadastrados pela migração alerts/0010"""

    def test_cadastrados_em_teste_com_a_regra_das_horas_seguidas(self):
        for modelo in (self.estrito, self.tolerancia):
            self.assertEqual(modelo.mode, MathModel.Mode.TEST)
            self.assertTrue(modelo.is_active)
            self.assertEqual(modelo.accumulation_rule, MathModel.AccumulationRule.CONSECUTIVE_HOURS)
            self.assertEqual(modelo.alert_threshold, 6.0)
            self.assertEqual(modelo.validate_formula(modelo.source_code, modelo.get_constants_dict().keys()), [])
        self.assertEqual(self.estrito.interruption_tolerance_hours, 0)
        self.assertEqual(self.tolerancia.interruption_tolerance_hours, 1.0)

    def test_formula_estrita_segue_a_premissa(self):
        casos = {(17, 86): 1, (25, 86): 1, (21, 99): 1, (16.9, 90): 0, (25.1, 90): 0, (21, 85): 0, (21, 85.1): 1}
        for (t, rh), esperado in casos.items():
            self.assertEqual(self.estrito.evaluate_with_data({'t': t, 'rh': rh}), esperado, (t, rh))

    def test_formula_com_tolerancia_conta_parte_perto_dos_limites(self):
        casos = {(21, 90): 1, (16.5, 90): 0.5, (25.5, 90): 0.5, (16, 90): 0, (26, 90): 0,
                 (21, 83.5): 0.5, (21, 82): 0, (16.5, 83.5): 0.25}
        for (t, rh), esperado in casos.items():
            self.assertAlmostEqual(self.tolerancia.evaluate_with_data({'t': t, 'rh': rh}), esperado, 6, (t, rh))


class HorasSeguidasTests(BaseSimulacao):
    """A regra, pela simulação (que usa MathModel.process_accumulation)"""

    def test_alerta_com_6_horas_favoraveis_em_leituras_horarias(self):
        # A 1ª leitura não tem anterior: conta a partir dela. 7 leituras = 6 h.
        saida, = simular([self.estrito], leituras([(21, 90)] * 10))

        self.assertEqual(self.horas_dos_alertas(saida), ['20 06:00'])
        self.assertEqual(saida['alertas'][0]['acumulado'], 6.0)

    def test_o_tempo_nao_depende_da_frequencia_de_envio(self):
        a_cada_10_min = leituras([(21, 90)] * 60, passo_min=10)
        saida, = simular([self.estrito], a_cada_10_min)

        self.assertEqual(self.horas_dos_alertas(saida), ['20 06:00'])

    def test_uma_leitura_fora_zera_no_estrito(self):
        valores = [(21, 90)] * 5 + [(21, 80)] + [(21, 90)] * 6
        saida, = simular([self.estrito], leituras(valores))

        self.assertEqual(saida['resumo']['alertas'], 0)
        self.assertEqual(saida['linhas'][5]['acumulado'], 0)

    def test_interrupcao_curta_so_pausa_no_modelo_com_tolerancia(self):
        # 4 h favoráveis (00 às 04 h), uma leitura seca às 05 h, favoráveis das 06 às 08 h.
        # Os intervalos com a leitura seca na ponta (04-05 e 05-06) não contam.
        valores = [(21, 90)] * 5 + [(21, 70)] + [(21, 90)] * 3
        saida, = simular([self.tolerancia], leituras(valores))

        acumulados = [l['acumulado'] for l in saida['linhas']]
        self.assertEqual(acumulados[4], 4.0)
        self.assertEqual(acumulados[5], 4.0)  # pausado, não zerado
        self.assertEqual(acumulados[6], 4.0)
        self.assertEqual(self.horas_dos_alertas(saida), ['20 08:00'])

    def test_interrupcao_longa_zera_mesmo_com_tolerancia(self):
        valores = [(21, 90)] * 5 + [(21, 70)] * 2 + [(21, 90)] * 3
        saida, = simular([self.tolerancia], leituras(valores))

        self.assertEqual(saida['linhas'][6]['acumulado'], 0)
        self.assertEqual(saida['resumo']['alertas'], 0)

    def test_leitura_na_margem_conta_parte_do_tempo(self):
        valores = [(21, 90), (21, 90), (16.5, 90), (21, 90)]
        saida, = simular([self.tolerancia], leituras(valores))

        # Trapézio: (1 + 0,5) / 2 = 0,75 h em cada intervalo com a leitura na margem
        self.assertEqual([l['acumulado'] for l in saida['linhas']], [0, 1.0, 1.75, 2.5])

    def test_lacuna_de_dados_maior_que_o_limite_recomeca(self):
        antes = leituras([(21, 90)] * 4)
        depois = leituras([(21, 90)] * 4, inicio=antes[-1].time + timedelta(hours=3))
        saida, = simular([self.estrito], antes + depois)

        self.assertEqual([l['acumulado'] for l in saida['linhas']], [0, 1, 2, 3, 0, 1, 2, 3])

    def test_intervalo_entre_alertas_vale_no_tempo_simulado(self):
        # 20 h favoráveis. Alerta às 6 h, e a contagem zera. Às 12 h soma 6 h de novo,
        # mas o alerta das 6 h está dentro do intervalo entre alertas (6 h): não sai, e zera.
        # Às 18 h sai o segundo.
        saida, = simular([self.estrito], leituras([(21, 90)] * 21))

        self.assertEqual(self.horas_dos_alertas(saida), ['20 06:00', '20 18:00'])

    def test_varios_modelos_na_mesma_simulacao(self):
        # 4 h a 21 °C e depois 16,5 °C (meio grau abaixo da faixa)
        valores = [(21, 90)] * 5 + [(16.5, 90)] * 5
        estrito, tolerancia = simular([self.estrito, self.tolerancia], leituras(valores))

        self.assertEqual(estrito['resumo']['alertas'], 0)
        # 4 + 0,75 + 0,5 + 0,5 + 0,5 = 6,25 às 08 h
        self.assertEqual(self.horas_dos_alertas(tolerancia), ['20 08:00'])


class ProcessamentoNormalTests(BaseSimulacao):
    """A regra pelo caminho das estações: relatórios chegando pela rota de coleta"""

    def setUp(self):
        super().setUp()
        self.estacao = Station.objects.create(
            station_id='EST-1', alias='Estação 1', lat_coordinate=VACARIA[0], lon_coordinate=VACARIA[1],
        )
        self.estrito.stations.add(self.estacao)
        self.ana = criar_usuario_telegram('ana', 501)
        criar_ponto(self.ana, NORTE_11KM)

    def relatorio(self, hora, t=21, rh=90):
        dados = {'chipid': 'EST-1', 'time': hora.isoformat(), 'readings': [
            {'sensor_name': 'temperatura', 'value': t}, {'sensor_name': 'humidade', 'value': rh},
        ]}
        return self.client.post(reverse('alerts:collect_data'), data=json.dumps(dados),
                                content_type='application/json')

    def test_relatorios_horarios_registram_o_alerta_de_teste_sem_enviar(self):
        for i in range(7):
            self.relatorio(INICIO + timedelta(hours=i))

        alerta = AlertHistory.objects.get(math_model=self.estrito)
        self.assertEqual(alerta.origin, AlertHistory.Origin.TEST)
        self.assertIn('6.0 horas seguidas', alerta.alert_message)
        self.enviar.assert_not_called()
        janela = ConditionWindow.objects.get(math_model=self.estrito, station=self.estacao)
        self.assertEqual(janela.current_accumulated_value, 0.0)
        self.assertEqual(janela.last_report_time, INICIO + timedelta(hours=6))

    def test_relatorio_repetido_nao_soma_tempo(self):
        for i in range(4):
            self.relatorio(INICIO + timedelta(hours=i))
        self.relatorio(INICIO + timedelta(hours=1))  # reenvio antigo
        self.relatorio(INICIO + timedelta(hours=3))  # mesmo horário

        janela = ConditionWindow.objects.get(math_model=self.estrito, station=self.estacao)
        self.assertEqual(janela.current_accumulated_value, 3.0)


class SimulacaoNaoGravaNadaTests(BaseSimulacao):

    def test_nada_fica_no_banco_e_o_relogio_real_nao_muda(self):
        modelos, estacoes = MathModel.objects.count(), Station.objects.count()

        antes = timezone.now()
        simular([self.estrito, self.tolerancia], leituras([(21, 90)] * 10))

        self.assertGreater(timezone.now(), antes)  # nada de freezegun
        self.assertEqual(MathModel.objects.count(), modelos)
        self.assertEqual(Station.objects.count(), estacoes)
        self.assertFalse(MathModelResult.objects.exists())
        self.assertFalse(AlertHistory.objects.exists())
        self.assertFalse(ConditionWindow.objects.exists())

    def test_modelo_em_producao_e_simulado_sem_enviar(self):
        MathModel.objects.filter(pk=self.estrito.pk).update(mode=MathModel.Mode.PRODUCTION)
        self.estrito.refresh_from_db()

        saida, = simular([self.estrito], leituras([(21, 90)] * 8))

        self.assertEqual(saida['resumo']['alertas'], 1)
        self.enviar.assert_not_called()

    def test_limite_de_leituras_por_modelos(self):
        with patch('alerts.simulacao_csv.MAX_PASSOS', 10):
            with self.assertRaises(ErroCSV):
                simular([self.estrito, self.tolerancia], leituras([(21, 90)] * 6))


INMET = (
    "REGIAO:;S\nUF:;RS\nESTACAO:;VACARIA\nCODIGO (WMO):;A880\nLATITUDE:;-28,51\nLONGITUDE:;-50,88\n"
    "ALTITUDE:;964\nDATA DE FUNDACAO:;2006-07-07\n"
    "Data;Hora UTC;PRECIPITAÇÃO TOTAL, HORÁRIO (mm);TEMPERATURA DO AR - BULBO SECO, HORARIA (°C);"
    "TEMPERATURA DO PONTO DE ORVALHO (°C);TEMPERATURA MÁXIMA NA HORA ANT. (AUT) (°C);"
    "UMIDADE REL. MAX. NA HORA ANT. (AUT) (%);UMIDADE RELATIVA DO AR, HORARIA (%);\n"
    "2026/11/20;0300 UTC;0;21,5;19,1;22;95;90;\n"
    "2026/11/20;0400 UTC;0,2;21,0;19,0;21,6;96;92;\n"
    "2026/11/20;0500 UTC;;20,8;18,9;21,1;96;93;\n"
).encode('latin-1')


class LeituraDoCsvTests(TestCase):

    def test_arquivo_do_inmet(self):
        a = analisar_csv(INMET)

        self.assertEqual(a['separador'], ';')
        self.assertTrue(a['virgula_decimal'])
        self.assertEqual(a['linha_cabecalho'], 9)
        self.assertEqual(a['total_linhas'], 3)
        self.assertEqual(a['sugestoes']['t'], {'coluna': 3, 'motivo': 'nome'})  # bulbo seco, não máxima nem orvalho
        self.assertEqual(a['sugestoes']['rh'], {'coluna': 7, 'motivo': 'nome'})  # horária, não máxima
        self.assertEqual(a['sugestoes']['rain'], {'coluna': 2, 'motivo': 'nome'})
        self.assertEqual((a['data']['coluna'], a['data']['hora_coluna'], a['data']['utc']), (0, 1, True))
        self.assertEqual(a['intervalo_min'], 60)
        self.assertEqual(a['inicio'], '2026-11-20T00:00')  # 03:00 UTC = 00:00 em Brasília

        lidas = ler_leituras(INMET, {'t': 3, 'rh': 7, 'rain': 2, 'data': 0}, utc=True, hora_col=1)
        self.assertEqual([timezone.localtime(l.time).hour for l in lidas], [0, 1, 2])
        self.assertEqual(lidas[0].dados['t'], 21.5)
        self.assertEqual(lidas[1].dados['rain'], 0.2)
        self.assertIsNone(lidas[2].dados['rain'])  # célula vazia

    def test_nomes_em_ingles_e_virgula_como_separador(self):
        texto = b"datetime,air_temp,relative humidity,rainfall\n2026-11-20 00:00,20.1,91,0\n2026-11-20 00:30,20.0,92,0\n"
        a = analisar_csv(texto)

        self.assertEqual(a['separador'], ',')
        self.assertEqual({k: v['coluna'] for k, v in a['sugestoes'].items()}, {'t': 1, 'rh': 2, 'rain': 3})
        self.assertEqual(a['intervalo_min'], 30)

    def test_sem_nomes_conhecidos_sugere_pelos_valores(self):
        linhas = ["A;B;C"] + ["{},{};{};0".format(18 + i % 5, i % 10, 80 + i % 15) for i in range(30)]
        a = analisar_csv("\n".join(linhas).encode())

        self.assertEqual(a['separador'], ';')
        self.assertEqual(a['sugestoes']['t'], {'coluna': 0, 'motivo': 'valores'})
        self.assertEqual(a['sugestoes']['rh'], {'coluna': 1, 'motivo': 'valores'})
        self.assertIsNone(a['data']['coluna'])

    def test_intervalo_fixo_e_quantidade(self):
        texto = b"t;rh\n21;90\n22;91\n23;92\n24;93\n"
        inicio = timezone.make_aware(datetime(2026, 1, 1, 6, 0))

        lidas = ler_leituras(texto, {'t': 0, 'rh': 1, 'data': None}, quantidade=3, intervalo_min=15, inicio=inicio)

        self.assertEqual([l.time for l in lidas], [inicio + timedelta(minutes=15 * i) for i in range(3)])
        self.assertEqual([l.dados['t'] for l in lidas], [21, 22, 23])

    def test_erros_que_vao_para_a_tela(self):
        with self.assertRaises(ErroCSV):
            analisar_csv(b"")
        with self.assertRaises(ErroCSV):
            analisar_csv(b"apenas uma coluna\n1\n2\n")
        with self.assertRaises(ErroCSV):
            ler_leituras(b"t;rh\n21;90\n", {'t': 0, 'rh': 1}, quantidade=5, intervalo_min=60, inicio=INICIO)
        with self.assertRaises(ErroCSV):
            ler_leituras(b"t;rh\n21;90\n", {'t': 0, 'rh': 1}, intervalo_min=None, inicio=INICIO)


class TelaSimularDadosTests(BaseSimulacao):

    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_superuser('admin', 'admin@exemplo.com', 'senha-de-teste')
        self.client.force_login(self.admin)
        self.url = reverse('dashboard:simulate_data')

    def csv(self, conteudo=b"data;temp;ur\n" + b"\n".join(
            "2026-11-20 {:02d}:00;21,0;90".format(h).encode() for h in range(10))):
        return SimpleUploadedFile('dados.csv', conteudo, content_type='text/csv')

    def test_pagina_e_link_no_menu(self):
        resposta = self.client.get(self.url)

        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, 'Simular dados')
        self.assertContains(resposta, ESTRITO)

    def test_analisar_devolve_as_colunas_sugeridas(self):
        resposta = self.client.post(reverse('dashboard:simulate_data_analyze'), {'arquivo': self.csv()})

        self.assertEqual(resposta.status_code, 200)
        dados = resposta.json()
        self.assertEqual(dados['sugestoes']['t']['coluna'], 1)
        self.assertEqual(dados['sugestoes']['rh']['coluna'], 2)
        self.assertEqual(dados['data']['coluna'], 0)

    def test_analisar_arquivo_invalido(self):
        resposta = self.client.post(reverse('dashboard:simulate_data_analyze'),
                                    {'arquivo': self.csv(b"nada aqui")})
        self.assertEqual(resposta.status_code, 400)
        self.assertIn('erro', resposta.json())

    def test_simular_mostra_os_resultados(self):
        resposta = self.client.post(self.url, {
            'arquivo': self.csv(), 'col_data': '0', 'col_t': '1', 'col_rh': '2', 'col_rain': '',
            'col_hora': '', 'horarios': 'arquivo', 'quantidade': '10',
            'modelos': [self.estrito.pk, self.tolerancia.pk],
        })

        self.assertEqual(resposta.status_code, 200)
        resultados = resposta.context['resultados']
        self.assertEqual([r['resumo']['alertas'] for r in resultados], [1, 1])
        self.assertEqual(resposta.context['periodo']['leituras'], 10)
        self.assertContains(resposta, '20/11/2026 06:00')
        self.assertContains(resposta, 'sim-dados')

    def test_simular_com_intervalo_fixo_calculado_pelo_tempo_total(self):
        resposta = self.client.post(self.url, {
            'arquivo': self.csv(), 'col_data': '0', 'col_t': '1', 'col_rh': '2', 'horarios': 'fixo',
            'quantidade': '10', 'intervalo_min': '', 'total_horas': '5', 'inicio': '2026-12-01T00:00',
            'modelos': [self.estrito.pk],
        })

        periodo = resposta.context['periodo']
        self.assertEqual(periodo['intervalo_min'], 30)
        self.assertEqual(timezone.localtime(periodo['inicio']).day, 1)
        self.assertEqual(resposta.context['resultados'][0]['resumo']['alertas'], 0)  # 4,5 h < 6 h

    def test_avisa_variavel_obrigatoria_sem_coluna(self):
        resposta = self.client.post(self.url, {
            'arquivo': self.csv(), 'col_data': '0', 'col_t': '1', 'col_rh': '', 'quantidade': '10',
            'modelos': [self.estrito.pk],
        })

        self.assertEqual(len(resposta.context['avisos']), 1)
        self.assertEqual(resposta.context['resultados'][0]['resumo']['ignoradas'], 10)

    def test_sem_modelo_mostra_erro(self):
        resposta = self.client.post(self.url, {'arquivo': self.csv(), 'col_t': '1', 'col_rh': '2'})

        self.assertContains(resposta, 'Escolha pelo menos um modelo')

    def test_exige_permissao(self):
        comum = User.objects.create_user('comum', 'comum@exemplo.com', 'senha-de-teste')
        self.client.force_login(comum)

        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(
            self.client.post(reverse('dashboard:simulate_data_analyze'), {'arquivo': self.csv()}).status_code, 403)
