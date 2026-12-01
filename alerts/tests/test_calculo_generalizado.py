"""Cálculo generalizado dos modelos: fórmula livre, variáveis, regras de acumulação,
intervalo entre alertas por modelo e requisito que zera o acumulado.

Ver Docs/sugestoes-e-melhorias.md (itens 4 e 10).
"""

import importlib
import json
import math
from datetime import timedelta
from io import StringIO

import numexpr
from django.apps import apps
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from freezegun import freeze_time

from alerts.formula import FormulaError, names_in
from alerts.models import (
    AlertHistory, Constant, MathModel, MathModelResult, Report, Requirement, TypeSensor, Variable,
)
from alerts.models.mathmodel_requirement import MathModelRequirement
from alerts.tests.test_alertas_automaticos import CONSTANTES, FORMULA
from alerts.tests.test_modelos_em_teste import BaseModelos

MIGRACAO = importlib.import_module('alerts.migrations.0008_variaveis_regras_de_acumulacao')


def avaliar_como_antes(formula, constantes, dados):
    """Cópia do MathModel.evaluate_with_data anterior à generalização"""
    variaveis = {
        't': dados.get('t', 20) or 20,
        'rh': dados.get('rh', 0) or 0,
        'rain': dados.get('rain', 0) or 0,
    }
    local = {**variaveis, **constantes}
    for nome in ['tbs', 'topt', 'tbi', 'rmax', 'c']:
        if constantes.get(nome) is None:
            return 0.0
    try:
        t, tbs, topt, tbi = local['t'], local['tbs'], local['topt'], local['tbi']
        if (tbs - topt) == 0 or (topt - tbi) == 0:
            return 0.0
        if (t - tbi) / (topt - tbi) < 0:
            return 0.0
        resultado = float(numexpr.evaluate(formula, local_dict=local))
        if math.isnan(resultado) or math.isinf(resultado):
            return 0.0
        return resultado
    except Exception:
        return 0.0


class BaseCalculo(BaseModelos):

    def novo_modelo(self, nome, formula, constantes=None, **campos):
        campos.setdefault('alert_threshold', 100)
        modelo = MathModel.objects.create(
            name=nome, source_code=formula, disease=self.ferrugem,
            alert_message='Condições favoráveis para {disease}.', **campos,
        )
        modelo.stations.add(self.estacao)
        for nome_constante, valor in (constantes or {}).items():
            Constant.objects.create(mathmodel=modelo, name=nome_constante, value=valor)
        return modelo

    def relatorio(self, leituras, hora=None):
        dados = {'chipid': 'EST-1', 'readings': [{'sensor_name': n, 'value': v} for n, v in leituras.items()]}
        if hora:
            dados['time'] = hora
        return self.client.post(reverse('alerts:collect_data'), data=json.dumps(dados),
                                content_type='application/json')

    def acumulado(self, modelo):
        return self.janela(modelo).current_accumulated_value


class EquivalenciaFerrugemTests(BaseCalculo):
    """O modelo da ferrugem, com a fórmula ajustada pela migração, calcula o mesmo que antes"""

    CONJUNTOS = {
        'dos testes (expoente 13/12)': CONSTANTES,
        'do painel (expoente 2,25)': {'tbi': 9, 'topt': 22.5, 'tbs': 28.5, 'rmax': 0.04, 'c': 2},
        'com expoente inteiro (1)': {'tbi': 10, 'topt': 22, 'tbs': 34, 'rmax': 100, 'c': 1},
    }

    def grade(self):
        temperaturas = [x / 2 for x in range(-10, 81) if x != 0]  # -5 a 40 °C; 0 °C à parte
        for t in temperaturas:
            for rh in (0, 50, 85, 90, 100):
                yield {'t': float(t), 'rh': float(rh), 'rain': 0.0}

    def test_mesmo_valor_que_antes_em_toda_a_grade(self):
        for descricao, constantes in self.CONJUNTOS.items():
            modelo = self.novo_modelo('Ferrugem {}'.format(descricao), MIGRACAO.PREFIXO + FORMULA + ')', constantes)
            for dados in self.grade():
                with self.subTest(constantes=descricao, **dados):
                    self.assertAlmostEqual(
                        modelo.evaluate_with_data(dados), avaliar_como_antes(FORMULA, constantes, dados), places=9,
                    )

    def test_sem_o_where_o_expoente_inteiro_mudaria_o_resultado(self):
        """Por isso a migração põe a regra t < tbi na fórmula"""
        constantes = self.CONJUNTOS['com expoente inteiro (1)']
        modelo = self.novo_modelo('Sem where', FORMULA, constantes)
        dados = {'t': 5.0, 'rh': 90.0, 'rain': 0.0}

        self.assertEqual(avaliar_como_antes(FORMULA, constantes, dados), 0.0)
        self.assertNotEqual(modelo.evaluate_with_data(dados), 0.0)

    def test_zero_grau_deixou_de_valer_como_20(self):
        """Antes, `data.get('t') or 20` tratava 0 °C como 20 °C (favorável)"""
        modelo = self.novo_modelo('Ferrugem', MIGRACAO.PREFIXO + FORMULA + ')', CONSTANTES)
        dados = {'t': 0.0, 'rh': 90.0, 'rain': 0.0}

        self.assertGreater(avaliar_como_antes(FORMULA, CONSTANTES, dados), 0.5)
        self.assertEqual(modelo.evaluate_with_data(dados), 0.0)


class MigracaoTests(BaseCalculo):

    def test_poe_a_regra_na_formula_dos_modelos_da_ferrugem(self):
        ferrugem = self.novo_modelo('Ferrugem', FORMULA, CONSTANTES)
        outro = self.novo_modelo('Outro', 'rh * k', {'k': 1})

        MIGRACAO.preservar_formulas(apps, None)
        MIGRACAO.preservar_formulas(apps, None)  # rodar de novo não muda nada

        ferrugem.refresh_from_db()
        outro.refresh_from_db()
        self.assertEqual(ferrugem.source_code, 'where(t < tbi, 0, {})'.format(FORMULA))
        self.assertEqual(outro.source_code, 'rh * k')

        MIGRACAO.desfazer_formulas(apps, None)
        ferrugem.refresh_from_db()
        self.assertEqual(ferrugem.source_code, FORMULA)

    def test_variaveis_iniciais_cadastradas(self):
        self.assertEqual(
            {(v.name, v.default_value) for v in Variable.objects.all()},
            {('t', None), ('rh', None), ('rain', 0.0)},
        )


class FormulaTests(BaseCalculo):

    def test_nomes_da_formula(self):
        self.assertEqual(names_in('where(t < tbi, 0, exp(rh) * k)'), {'t', 'tbi', 'rh', 'k'})

    def test_sintaxe_e_funcao_invalidas(self):
        with self.assertRaises(FormulaError):
            names_in('t * (rh')
        with self.assertRaises(FormulaError):
            names_in('desconhecida(t)')
        with self.assertRaises(FormulaError):
            names_in('os.system(t)')

    def test_validacao_contra_variaveis_e_constantes(self):
        self.assertEqual(MathModel.validate_formula('t * k', ['k']), [])
        self.assertIn('Nome desconhecido na fórmula: k2', MathModel.validate_formula('t * k2', ['k'])[0])
        self.assertIn('Constante com o nome de uma variável: t', MathModel.validate_formula('t * 2', ['t'])[0])

    def test_regra_de_janela_exige_as_horas(self):
        modelo = self.novo_modelo('Janela', 't', accumulation_rule=MathModel.AccumulationRule.WINDOW_SUM)
        with self.assertRaises(ValidationError):
            modelo.full_clean()


class PainelTests(BaseCalculo):

    def setUp(self):
        super().setUp()
        admin = User.objects.create_superuser('admin', 'admin@exemplo.com', 'senha-de-teste')
        self.client.force_login(admin)

    def dados(self, **extra):
        dados = {
            'name': 'Modelo novo', 'disease': self.ferrugem.pk, 'stations': [self.estacao.pk],
            'source_code': 'rh * k', 'constants': 'k=0.01', 'alert_threshold': '1',
            'alert_message': 'Atenção', 'evaluation_period': 6, 'min_positive_reports': 3,
            'is_active': 'on', 'mode': 'test', 'accumulation_rule': 'sum', 'alert_cooldown_hours': 6,
        }
        dados.update(extra)
        return dados

    def test_cria_modelo_com_formula_valida(self):
        self.client.post(reverse('dashboard:mathmodel_add'), self.dados())

        modelo = MathModel.objects.get(name='Modelo novo')
        self.assertEqual(modelo.get_constants_dict(), {'k': 0.01})
        self.assertEqual(modelo.mode, MathModel.Mode.TEST)

    def test_recusa_formula_com_nome_desconhecido(self):
        resposta = self.client.post(reverse('dashboard:mathmodel_add'), self.dados(source_code='rh * k * z'))

        self.assertFalse(MathModel.objects.filter(name='Modelo novo').exists())
        self.assertContains(resposta, 'Nome desconhecido na fórmula: z')

    def test_editar_o_modelo_nao_apaga_os_resultados(self):
        self.enviar_relatorio()
        self.assertEqual(MathModelResult.objects.filter(mathmodel=self.modelo).count(), 1)

        dados = self.dados(name='Ferrugem', source_code=FORMULA, mode='production',
                           constants=';'.join('{}={}'.format(k, v) for k, v in CONSTANTES.items()))
        self.client.post(reverse('dashboard:mathmodel_edit', args=[self.modelo.pk]), dados)

        self.assertEqual(MathModelResult.objects.filter(mathmodel=self.modelo).count(), 1)

    def test_formulario_mostra_as_variaveis_cadastradas(self):
        Variable.objects.create(name='lw', label='Molhamento foliar', metrics='lw')

        pagina = self.client.get(reverse('dashboard:mathmodel_add'))

        self.assertContains(pagina, "insertInFormula('lw')")


class VariaveisTests(BaseCalculo):

    def setUp(self):
        super().setUp()
        Variable.objects.create(name='lw', label='Molhamento foliar', unit='h', metrics='lw')
        TypeSensor.objects.create(name='molhamento', metric='lw')

    def test_modelo_com_variavel_nova(self):
        modelo = self.novo_modelo('Molhamento', 'lw * k', {'k': 2})

        self.relatorio({'temperatura': 23, 'humidade': 90, 'molhamento': 0.5})

        self.assertEqual(MathModelResult.objects.get(mathmodel=modelo).value, 1.0)

    def test_relatorio_sem_a_variavel_obrigatoria_e_ignorado(self):
        modelo = self.novo_modelo('Molhamento', 'lw * k', {'k': 2})

        self.relatorio({'temperatura': 23, 'humidade': 90})

        self.assertFalse(MathModelResult.objects.filter(mathmodel=modelo).exists())
        # O da ferrugem, que não usa lw, rodou normalmente
        self.assertTrue(MathModelResult.objects.filter(mathmodel=self.modelo).exists())

    def test_modelo_so_de_chuva_roda_sem_temperatura_e_umidade(self):
        modelo = self.novo_modelo('Chuva', 'rain * k', {'k': 1})

        self.relatorio({'chuva': 3})

        self.assertEqual(MathModelResult.objects.get(mathmodel=modelo).value, 3.0)
        self.assertFalse(MathModelResult.objects.filter(mathmodel=self.modelo).exists())

    def test_variavel_com_padrao_vale_quando_falta(self):
        modelo = self.novo_modelo('Chuva', 'rain + rh * k', {'k': 0.01})

        self.relatorio({'temperatura': 23, 'humidade': 90})

        self.assertAlmostEqual(MathModelResult.objects.get(mathmodel=modelo).value, 0.9)

    def test_relatorio_traz_a_variavel_nova(self):
        self.relatorio({'molhamento': 0.7})

        self.assertEqual(Report.objects.get().get_sensor_data()['lw'], 0.7)

    def test_simulacao_tem_coluna_da_variavel_nova(self):
        import csv
        import os
        import tempfile

        self.relatorio({'temperatura': 23, 'humidade': 90, 'molhamento': 0.5})
        caminho = os.path.join(tempfile.mkdtemp(), 'sim.csv')
        self.addCleanup(os.remove, caminho)

        call_command('simular_modelo', self.modelo.pk, '--csv', caminho, stdout=StringIO())

        with open(caminho, encoding='utf-8') as arquivo:
            linha = next(csv.DictReader(arquivo))
        self.assertEqual(linha['lw'], '0.5')


class RegrasDeAcumulacaoTests(BaseCalculo):
    """Cada relatório vale 0,9 com rh=90 e 0,5 com rh=50 (fórmula rh * 0,01)"""

    def modelo_regra(self, regra, horas=None, limite=100):
        return self.novo_modelo('Regra', 'rh * k', {'k': 0.01}, accumulation_rule=regra, window_hours=horas,
                           alert_threshold=limite)

    def relatorios(self, *pares):
        for hora, rh in pares:
            self.relatorio({'temperatura': 23, 'humidade': rh}, hora='2026-10-01T{}:00-03:00'.format(hora))

    def test_soma_ate_o_limite_continua_igual(self):
        modelo = self.modelo_regra(MathModel.AccumulationRule.SUM)

        self.relatorios(('10:00', 90), ('11:00', 50))

        self.assertAlmostEqual(self.acumulado(modelo), 1.4)

    def test_valor_do_relatorio(self):
        modelo = self.modelo_regra(MathModel.AccumulationRule.INSTANT, limite=1.0)

        self.relatorios(('10:00', 90), ('11:00', 50))

        self.assertAlmostEqual(self.acumulado(modelo), 0.5)
        self.assertFalse(AlertHistory.objects.filter(math_model=modelo).exists())

    def test_soma_das_ultimas_horas(self):
        modelo = self.modelo_regra(MathModel.AccumulationRule.WINDOW_SUM, horas=2)

        self.relatorios(('10:00', 90), ('11:00', 90))
        self.assertAlmostEqual(self.acumulado(modelo), 1.8)

        # 13:30: a janela de 2 h começa às 11:30 e não pega os anteriores
        self.relatorios(('13:30', 50))
        self.assertAlmostEqual(self.acumulado(modelo), 0.5)

    def test_media_das_ultimas_horas(self):
        modelo = self.modelo_regra(MathModel.AccumulationRule.WINDOW_MEAN, horas=3)

        self.relatorios(('10:00', 90), ('11:00', 50))

        self.assertAlmostEqual(self.acumulado(modelo), 0.7)

    def test_alerta_recomeca_a_janela(self):
        modelo = self.modelo_regra(MathModel.AccumulationRule.WINDOW_SUM, horas=24, limite=1.5)

        self.relatorios(('10:00', 90), ('11:00', 90))
        self.assertEqual(AlertHistory.objects.filter(math_model=modelo).count(), 1)

        # Depois do alerta, a janela recomeça: os dois relatórios já alertados não contam
        self.relatorios(('12:00', 50))
        self.assertAlmostEqual(self.acumulado(modelo), 0.5)


class RequisitosTests(BaseCalculo):

    def requisito(self, modelo, **campos):
        requisito = Requirement.objects.create(name='Requisito', value=campos.pop('value', 0), **campos)
        MathModelRequirement.objects.create(math_model=modelo, requirement=requisito)
        return requisito

    def test_requisito_nao_atendido_zera_o_acumulado(self):
        self.requisito(self.modelo, parameter='humidity', operator='>', value=85)
        MathModel.objects.filter(pk=self.modelo.pk).update(alert_threshold=100)

        self.enviar_relatorio(rh=90)
        self.assertAlmostEqual(self.acumulado(self.modelo), 0.9)

        self.enviar_relatorio(rh=80)
        self.assertEqual(self.acumulado(self.modelo), 0.0)
        self.assertFalse(self.janela(self.modelo).is_accumulation_active)

        self.enviar_relatorio(rh=90)
        self.assertAlmostEqual(self.acumulado(self.modelo), 0.9)

    def test_requisito_personalizado_com_qualquer_variavel(self):
        self.requisito(self.modelo, parameter='custom', operator='>', custom_expression='(t >= 15) & (rh > 85)')
        MathModel.objects.filter(pk=self.modelo.pk).update(alert_threshold=100)

        self.enviar_relatorio(t=23, rh=90)
        self.assertAlmostEqual(self.acumulado(self.modelo), 0.9)

        self.enviar_relatorio(t=12, rh=90)
        self.assertEqual(self.acumulado(self.modelo), 0.0)

    def test_requisito_personalizado_valida_a_expressao(self):
        requisito = Requirement(name='R', parameter='custom', operator='>', value=0, custom_expression='lw > 1')
        with self.assertRaises(ValidationError):
            requisito.full_clean()


class IntervaloEntreAlertasTests(BaseCalculo):

    def test_intervalo_configurado_no_modelo(self):
        MathModel.objects.filter(pk=self.modelo.pk).update(alert_cooldown_hours=1)
        agora = timezone.now()

        with freeze_time(agora):
            self.enviar_relatorio()
        with freeze_time(agora + timedelta(hours=2)):
            self.enviar_relatorio()

        self.assertEqual(AlertHistory.objects.filter(math_model=self.modelo).count(), 2)

    def test_padrao_continua_6_horas(self):
        agora = timezone.now()

        with freeze_time(agora):
            self.enviar_relatorio()
        with freeze_time(agora + timedelta(hours=2)):
            self.enviar_relatorio()

        self.assertEqual(self.modelo.alert_cooldown_hours, 6)
        self.assertEqual(AlertHistory.objects.filter(math_model=self.modelo).count(), 1)

    def test_mensagem_aceita_as_variaveis_do_relatorio(self):
        Variable.objects.create(name='lw', label='Molhamento foliar', metrics='lw')
        TypeSensor.objects.create(name='molhamento', metric='lw')
        MathModel.objects.filter(pk=self.modelo.pk).update(alert_message='Molhamento de {lw} h')

        self.relatorio({'temperatura': 23, 'humidade': 90, 'molhamento': 4})

        self.assertEqual(AlertHistory.objects.get().alert_message, 'Molhamento de 4.0 h')


# ---------------------------------------------------------------------------
# Rodada de verificação antes do commit (30/11/2026)
# ---------------------------------------------------------------------------

class HoraDoRelatorioTests(BaseCalculo):
    """Estação que não envia `time`: o relatório fica com a hora certa e as regras de janela funcionam"""

    def test_relatorio_sem_hora_fica_com_a_hora_atual(self):
        antes = timezone.now()

        self.relatorio({'temperatura': 23, 'humidade': 90})

        hora = Report.objects.get().time
        self.assertLess(abs((hora - antes).total_seconds()), 120)

    def test_relatorio_com_hora_sem_fuso_vale_como_hora_de_brasilia(self):
        self.relatorio({'temperatura': 23, 'humidade': 90}, hora='2026-10-01T10:00:00')

        hora = timezone.localtime(Report.objects.get().time)
        self.assertEqual((hora.hour, hora.minute), (10, 0))

    def test_regra_de_janela_com_relatorios_sem_hora(self):
        modelo = self.novo_modelo('Janela', 'rh * k', {'k': 0.01},
                                  accumulation_rule=MathModel.AccumulationRule.WINDOW_SUM, window_hours=3)

        self.relatorio({'temperatura': 23, 'humidade': 90})
        self.relatorio({'temperatura': 23, 'humidade': 50})

        self.assertAlmostEqual(self.acumulado(modelo), 1.4)
        self.assertEqual(MathModelResult.objects.filter(mathmodel=modelo).count(), 2)


class ModeloSemLimiteTests(BaseCalculo):
    """Um modelo em teste pode não ter limite ainda: calcula e grava, só não alerta"""

    def test_modelo_sem_limite_grava_os_resultados(self):
        modelo = self.novo_modelo('Sem limite', 'rh * k', {'k': 0.01}, alert_threshold=None)

        self.relatorio({'temperatura': 23, 'humidade': 90})

        self.assertAlmostEqual(MathModelResult.objects.get(mathmodel=modelo).value, 0.9)
        self.assertFalse(AlertHistory.objects.filter(math_model=modelo).exists())


class HorasMinimasTests(BaseCalculo):
    """O alerta com horas mínimas continua agendado e sai depois do prazo"""

    def test_alerta_sai_depois_das_horas_minimas(self):
        MathModel.objects.filter(pk=self.modelo.pk).update(require_minimum_hours=True, min_conditions_hours=2)
        agora = timezone.now()

        with freeze_time(agora):
            self.enviar_relatorio()
        self.assertFalse(AlertHistory.objects.exists())
        self.assertIsNotNone(self.janela(self.modelo).expected_alert_time)

        with freeze_time(agora + timedelta(hours=3)):
            self.enviar_relatorio()
        self.assertEqual(AlertHistory.objects.filter(math_model=self.modelo).count(), 1)


class SimulacaoComRegrasNovasTests(BaseCalculo):

    def test_simulacao_com_regra_de_janela_e_requisito(self):
        modelo = self.novo_modelo('Janela', 'rh * k', {'k': 0.01}, is_active=False,
                                  accumulation_rule=MathModel.AccumulationRule.WINDOW_SUM, window_hours=24,
                                  alert_threshold=1.5)
        requisito = Requirement.objects.create(name='Úmido', parameter='humidity', operator='>', value=60)
        MathModelRequirement.objects.create(math_model=modelo, requirement=requisito)
        MathModel.objects.filter(pk=self.modelo.pk).update(is_active=False)

        # 10h 0,9 | 11h fora do requisito (zera) | 12h 0,9 | 13h 0,9 -> 1,8 alerta
        for hora, rh in (('10:00', 90), ('11:00', 50), ('12:00', 90), ('13:00', 90)):
            self.relatorio({'temperatura': 23, 'humidade': rh}, hora='2026-10-01T{}:00-03:00'.format(hora))

        saida = StringIO()
        call_command('simular_modelo', modelo.pk, stdout=saida)

        self.assertIn('4 relatório(s), 3 processado(s), 1 alerta(s)', saida.getvalue())
        self.assertIn('2026-10-01 13:00  EST-1', saida.getvalue())
        self.assertFalse(MathModelResult.objects.exists())


class CadastroTests(BaseCalculo):

    def test_variavel_nao_repete_metrica_nem_usa_nome_de_funcao(self):
        with self.assertRaises(ValidationError):
            Variable(name='temp2', label='Outra temperatura', metrics='c').full_clean()
        with self.assertRaises(ValidationError):
            Variable(name='exp', label='Nome de função', metrics='xyz').full_clean()
        with self.assertRaises(ValidationError):
            Variable(name='Vento', label='Maiúscula', metrics='vento').full_clean()
        Variable(name='vento', label='Vento', metrics='km/h').full_clean()

    def test_admin_confere_a_formula(self):
        admin = User.objects.create_superuser('admin', 'admin@exemplo.com', 'senha-de-teste')
        self.client.force_login(admin)
        url = reverse('admin:alerts_mathmodel_change', args=[self.modelo.pk])
        pagina = self.client.get(url)
        dados = {k: v for k, v in pagina.context['adminform'].form.initial.items() if v is not None}
        dados.update({
            'stations': [self.estacao.pk], 'source_code': FORMULA + ' * z', 'disease': self.ferrugem.pk,
            'mathmodel_requirements-TOTAL_FORMS': 0, 'mathmodel_requirements-INITIAL_FORMS': 0,
        })

        resposta = self.client.post(url, dados)

        self.assertContains(resposta, 'Nome desconhecido na fórmula: z')
        self.modelo.refresh_from_db()
        self.assertEqual(self.modelo.source_code, FORMULA)

    def test_relatorio_sem_leituras(self):
        self.relatorio({})

        dados = Report.objects.get().get_sensor_data()
        self.assertEqual((dados['t'], dados['rh'], dados['rain']), (None, None, None))
        self.assertFalse(MathModelResult.objects.exists())


class ResumoDadosTests(BaseCalculo):
    """Comando usado para comparar o servidor antigo e o novo na migração de VM"""

    def test_mostra_contagens_e_a_configuracao_dos_modelos(self):
        self.enviar_relatorio()
        saida = StringIO()

        call_command('resumo_dados', stdout=saida)

        texto = saida.getvalue()
        self.assertIn('alerts.Report 1', texto)
        # O de setUp e os dois da ferrugem de 6 h, cadastrados pela migração alerts/0010
        self.assertIn('alerts.MathModel {}'.format(MathModel.objects.count()), texto)
        self.assertEqual(MathModel.objects.count(), 3)
        self.assertIn('variável t | dht_t, bmp_t, c, cs, k | padrão None', texto)
        self.assertIn('modelo {} Ferrugem | modo production'.format(self.modelo.pk), texto)
        self.assertIn("estações ['EST-1']", texto)

    def test_nao_grava_nada(self):
        antes = {m._meta.label: m.objects.count() for m in (MathModel, Report, AlertHistory, MathModelResult)}

        call_command('resumo_dados', stdout=StringIO())

        depois = {m._meta.label: m.objects.count() for m in (MathModel, Report, AlertHistory, MathModelResult)}
        self.assertEqual(antes, depois)
