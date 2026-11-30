"""Modelos em modo de teste, um alerta por doença por usuário e simulação sobre o histórico.

Ver Docs/sugestoes-e-melhorias.md (itens 1 e 2).
"""

import csv
import json
import os
import tempfile
from io import StringIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import reverse

from alerts.models import AlertHistory, Constant, MathModel, MathModelResult, Station
from alerts.models.tempo_de_analise import ConditionWindow
from alerts.tests.test_alertas_automaticos import (
    CONSTANTES, FORMULA, NORTE_11KM, VACARIA, criar_ponto, criar_usuario_telegram,
)
from disease.models import Culture, Disease


class BaseModelos(TestCase):

    def setUp(self):
        patcher = patch('telegram_bot.services.send_telegram_message', return_value=(True, 200))
        self.enviar = patcher.start()
        self.addCleanup(patcher.stop)

        self.estacao = Station.objects.create(
            station_id='EST-1', alias='Estação 1', lat_coordinate=VACARIA[0], lon_coordinate=VACARIA[1],
        )
        soja = Culture.objects.create(name='Soja')
        self.ferrugem = Disease.objects.create(
            name_disease='Ferrugem asiática', scientific_name_disease='Phakopsora pachyrhizi',
            culture_disease=soja, symptoms_disease='Pústulas nas folhas',
        )
        self.oidio = Disease.objects.create(
            name_disease='Oídio', scientific_name_disease='Microsphaera diffusa',
            culture_disease=soja, symptoms_disease='Pó branco nas folhas',
        )
        self.modelo = self.criar_modelo('Ferrugem')

        # Ana tem um ponto de interesse a 11 km da estação, dentro do raio de 20 km
        self.ana = criar_usuario_telegram('ana', 501)
        criar_ponto(self.ana, NORTE_11KM)

    def criar_modelo(self, nome, doenca=None, modo=MathModel.Mode.PRODUCTION, limite=0.5):
        modelo = MathModel.objects.create(
            name=nome, source_code=FORMULA, disease=doenca or self.ferrugem, mode=modo,
            alert_threshold=limite, alert_message='Condições favoráveis para {disease}.',
        )
        modelo.stations.add(self.estacao)
        for nome_constante, valor in CONSTANTES.items():
            Constant.objects.create(mathmodel=modelo, name=nome_constante, value=valor)
        return modelo

    def enviar_relatorio(self, t=23, rh=90, hora=None):
        dados = {
            'chipid': 'EST-1',
            'readings': [
                {'sensor_name': 'temperatura', 'value': t},
                {'sensor_name': 'humidade', 'value': rh},
            ],
        }
        if hora:
            dados['time'] = hora
        return self.client.post(
            reverse('alerts:collect_data'), data=json.dumps(dados), content_type='application/json',
        )

    def janela(self, modelo):
        return ConditionWindow.objects.get(math_model=modelo, station=self.estacao)

    def chats_notificados(self):
        return sorted(chamada[0][0] for chamada in self.enviar.call_args_list)


class ModoTesteTests(BaseModelos):

    def test_modelo_em_teste_registra_o_alerta_e_nao_envia(self):
        MathModel.objects.filter(pk=self.modelo.pk).update(mode=MathModel.Mode.TEST)

        self.enviar_relatorio()

        alerta = AlertHistory.objects.get()
        self.assertEqual(alerta.origin, AlertHistory.Origin.TEST)
        self.assertIn('Modelo em teste: não enviado', alerta.details)
        self.assertFalse(alerta.recipients.exists())
        self.enviar.assert_not_called()
        # O resto segue como em produção: o acumulado zera depois do alerta
        self.assertEqual(self.janela(self.modelo).current_accumulated_value, 0.0)
        self.assertEqual(MathModelResult.objects.filter(mathmodel=self.modelo).count(), 1)

    def test_regra_das_6_horas_vale_para_o_modelo_em_teste(self):
        MathModel.objects.filter(pk=self.modelo.pk).update(mode=MathModel.Mode.TEST)

        self.enviar_relatorio()
        self.enviar_relatorio()

        self.assertEqual(AlertHistory.objects.filter(origin=AlertHistory.Origin.TEST).count(), 1)
        self.assertEqual(self.janela(self.modelo).current_accumulated_value, 0.0)

    def test_modelo_em_teste_nao_barra_o_de_producao(self):
        em_teste = self.criar_modelo('Ferrugem v2', modo=MathModel.Mode.TEST)

        self.enviar_relatorio()

        self.assertEqual(AlertHistory.objects.get(math_model=em_teste).origin, AlertHistory.Origin.TEST)
        producao = AlertHistory.objects.get(math_model=self.modelo)
        self.assertEqual(producao.origin, AlertHistory.Origin.AUTOMATIC)
        self.assertEqual(self.chats_notificados(), [501])

    def test_alerta_manual_nao_oferece_nem_aceita_modelo_em_teste(self):
        em_teste = self.criar_modelo('Ferrugem v2', modo=MathModel.Mode.TEST)
        admin = User.objects.create_superuser('admin', 'admin@exemplo.com', 'senha-de-teste')
        self.client.force_login(admin)

        pagina = self.client.get(reverse('dashboard:manual_alert'))
        self.assertEqual(list(pagina.context['math_models']), [self.modelo])

        self.client.post(reverse('dashboard:manual_alert'), {
            'math_model': em_teste.pk, 'station': self.estacao.pk, 'message': 'Atenção', 'value': '1',
        })
        self.assertFalse(AlertHistory.objects.exists())
        self.enviar.assert_not_called()

    def test_painel_mostra_o_modo(self):
        self.criar_modelo('Ferrugem v2', modo=MathModel.Mode.TEST)
        admin = User.objects.create_superuser('admin', 'admin@exemplo.com', 'senha-de-teste')
        self.client.force_login(admin)

        pagina = self.client.get(reverse('dashboard:mathmodel_update'))

        self.assertContains(pagina, 'Produção')
        self.assertContains(pagina, 'Teste')


class UmAlertaPorDoencaTests(BaseModelos):
    """Com vários modelos da mesma doença em produção, cada pessoa recebe um alerta só"""

    def test_dois_modelos_da_mesma_doenca_avisam_uma_vez(self):
        segundo = self.criar_modelo('Ferrugem v2')

        self.enviar_relatorio()

        self.assertEqual(self.chats_notificados(), [501])
        alertas = {a.math_model_id: a for a in AlertHistory.objects.all()}
        self.assertEqual(len(alertas), 2)
        recebeu = [a for a in alertas.values() if a.recipients.exists()]
        self.assertEqual(len(recebeu), 1)
        self.assertEqual(list(recebeu[0].recipients.values_list('chat_id', flat=True)), [501])
        barrado = [a for a in alertas.values() if not a.recipients.exists()][0]
        self.assertIn('Enviado a 0 de 0', barrado.details)
        self.assertIn('1 já avisado(s) desta doença nas últimas 6 h', barrado.details)
        # O barrado também zera o acumulado, como um envio normal
        self.assertEqual(self.janela(segundo).current_accumulated_value, 0.0)

    def test_doencas_diferentes_avisam_as_duas(self):
        self.criar_modelo('Oídio', doenca=self.oidio)

        self.enviar_relatorio()

        self.assertEqual(self.chats_notificados(), [501, 501])

    def test_quem_ainda_nao_foi_avisado_recebe(self):
        segundo = self.criar_modelo('Ferrugem v2', limite=100)

        # 1º relatório: o primeiro modelo avisa a Ana
        self.enviar_relatorio()
        self.enviar.reset_mock()

        # Bia cadastra um ponto, e o segundo modelo passa a disparar
        bia = criar_usuario_telegram('bia', 502)
        criar_ponto(bia, VACARIA)
        MathModel.objects.filter(pk=segundo.pk).update(alert_threshold=0.5)

        self.enviar_relatorio()

        # Ana já foi avisada da ferrugem há pouco; só a Bia recebe
        self.assertEqual(self.chats_notificados(), [502])

    def test_recebidos_ficam_gravados(self):
        self.enviar_relatorio()

        alerta = AlertHistory.objects.get()
        self.assertEqual(list(alerta.recipients.values_list('chat_id', flat=True)), [501])


class SimularModeloTests(BaseModelos):

    def setUp(self):
        super().setUp()
        # Relatórios gravados com o modelo desligado: só histórico, nada processado
        MathModel.objects.filter(pk=self.modelo.pk).update(is_active=False)
        for hora in ('2026-10-01T10:00:00-03:00', '2026-10-01T11:00:00-03:00', '2026-10-01T17:00:00-03:00'):
            self.enviar_relatorio(hora=hora)
        MathModel.objects.filter(pk=self.modelo.pk).update(is_active=True)
        self.enviar.reset_mock()

    def simular(self, *args, **kwargs):
        saida = StringIO()
        call_command('simular_modelo', self.modelo.pk, *args, stdout=saida, **kwargs)
        return saida.getvalue()

    def test_mostra_os_alertas_que_o_modelo_teria_disparado(self):
        saida = self.simular()

        # 10h: alerta. 11h: barrado pelas 6 h (e zera). 17h: 7 h depois, alerta de novo
        self.assertIn('3 relatório(s), 3 processado(s), 2 alerta(s)', saida)
        self.assertIn('2026-10-01 10:00  EST-1', saida)
        self.assertIn('2026-10-01 17:00  EST-1', saida)
        self.assertNotIn('2026-10-01 11:00  EST-1', saida)

    def test_nao_grava_nada_nem_envia(self):
        modelos_antes = MathModel.objects.count()

        self.simular()

        self.assertFalse(AlertHistory.objects.exists())
        self.assertFalse(MathModelResult.objects.exists())
        self.assertFalse(ConditionWindow.objects.exists())
        self.assertEqual(MathModel.objects.count(), modelos_antes)
        self.enviar.assert_not_called()

    def test_nao_mexe_no_acumulado_do_modelo_original(self):
        MathModel.objects.filter(pk=self.modelo.pk).update(alert_threshold=100)
        self.enviar_relatorio()
        acumulado = self.janela(self.modelo).current_accumulated_value

        self.simular()

        self.assertAlmostEqual(self.janela(self.modelo).current_accumulated_value, acumulado)
        self.assertEqual(MathModelResult.objects.filter(mathmodel=self.modelo).count(), 1)

    def test_periodo(self):
        saida = self.simular('--inicio', '2026-10-02')

        self.assertIn('0 relatório(s)', saida)
        self.assertIn('Nenhum alerta no período.', saida)

    def test_csv_tem_uma_linha_por_relatorio(self):
        caminho = os.path.join(tempfile.mkdtemp(), 'simulacao.csv')
        self.addCleanup(os.remove, caminho)

        self.simular('--csv', caminho)

        with open(caminho, encoding='utf-8') as arquivo:
            linhas = list(csv.DictReader(arquivo))
        self.assertEqual([l['alerta'] for l in linhas], ['True', 'False', 'True'])
        self.assertEqual(linhas[0]['valor'], '0.9')

    def test_modelo_inexistente(self):
        with self.assertRaises(CommandError):
            call_command('simular_modelo', 9999, stdout=StringIO())
