import numexpr
import logging
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from datetime import timedelta
from .base import BaseModel
import asyncio

logger = logging.getLogger(__name__)

# Intervalo padrão entre dois alertas automáticos (MathModel.alert_cooldown_hours):
# nem do mesmo modelo e estação (trigger_alert), nem da mesma doença para o
# mesmo usuário (_send_telegram_direct).
DEFAULT_ALERT_COOLDOWN_HOURS = 6


class MathModel(BaseModel):

    class Mode(models.TextChoices):
        # Produção: o alerta vai para os usuários pelo Telegram.
        PRODUCTION = 'production', 'Produção'
        # Teste: o modelo calcula e registra tudo — resultados, acumulado e os
        # alertas que teria disparado (AlertHistory com origem "teste") —, mas não
        # envia nada a ninguém. Serve para comparar modelos com dados reais.
        TEST = 'test', 'Teste'

    class AccumulationRule(models.TextChoices):
        # Como o valor de cada relatório vira o número comparado com o limite
        # (ConditionWindow.current_accumulated_value). Ver _accumulated_value.
        SUM = 'sum', 'Soma até o limite'
        INSTANT = 'instant', 'Valor do relatório'
        WINDOW_SUM = 'window_sum', 'Soma das últimas N horas'
        WINDOW_MEAN = 'window_mean', 'Média das últimas N horas'
        # Horas, pelo relógio dos relatórios, em que a fórmula ficou favorável sem
        # interrupção. Não depende da frequência de envio da estação. Ver
        # _consecutive_hours_value.
        CONSECUTIVE_HOURS = 'consecutive_hours', 'Horas favoráveis seguidas'

    WINDOW_RULES = (AccumulationRule.WINDOW_SUM, AccumulationRule.WINDOW_MEAN)

    # Relógio do processamento: None é a hora atual (timezone.now). A simulação
    # pelo painel (alerts/simulacao_csv.py) põe aqui uma função que devolve a hora
    # da leitura simulada. Vale só para esta instância: ao contrário do
    # freezegun, não muda a hora das outras requisições do servidor.
    _clock = None
    # Constantes e variáveis da fórmula carregadas uma vez (preload_formula).
    # Só a simulação usa: no processamento normal cada relatório lê do banco.
    _formula_cache = None

    name = models.CharField("Nome do modelo matemático", max_length=100, blank=False)
    accumulation_rule = models.CharField(
        "Regra de acumulação",
        max_length=20,
        choices=AccumulationRule.choices,
        default=AccumulationRule.SUM,
        help_text="Soma até o limite: cada relatório soma seu valor, até atingir o limite. "
                  "Valor do relatório: compara o valor de cada relatório sozinho com o limite. "
                  "Soma/Média das últimas N horas: compara a soma ou a média dos valores da janela. "
                  "Horas favoráveis seguidas: soma as horas em que a fórmula ficou acima de zero, "
                  "ponderadas pelo valor dela (0 a 1), e compara com o limite, em horas.",
    )
    window_hours = models.PositiveIntegerField(
        "Janela (horas)",
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(24 * 30)],
        help_text="Tamanho da janela das regras \"Soma/Média das últimas N horas\".",
    )
    alert_cooldown_hours = models.PositiveIntegerField(
        "Intervalo entre alertas (horas)",
        default=DEFAULT_ALERT_COOLDOWN_HOURS,
        validators=[MinValueValidator(1), MaxValueValidator(24 * 30)],
        help_text="Depois de um alerta, o modelo não alerta de novo na mesma estação dentro deste intervalo, "
                  "e quem recebeu não recebe outro alerta da mesma doença.",
    )
    max_report_gap_hours = models.FloatField(
        "Maior intervalo sem dados (horas)",
        default=2.0,
        validators=[MinValueValidator(0.1), MaxValueValidator(48)],
        help_text="Regra \"Horas favoráveis seguidas\": se dois relatórios seguidos ficam mais longe que isto, "
                  "não dá para afirmar que as condições continuaram, e a contagem recomeça.",
    )
    interruption_tolerance_hours = models.FloatField(
        "Interrupção tolerada (horas)",
        default=0.0,
        validators=[MinValueValidator(0), MaxValueValidator(24)],
        help_text="Regra \"Horas favoráveis seguidas\": relatórios desfavoráveis por até este tempo pausam a "
                  "contagem em vez de zerá-la (oscilação do sensor, rajada de vento). 0 zera no primeiro.",
    )
    mode = models.CharField(
        "Modo",
        max_length=20,
        choices=Mode.choices,
        default=Mode.PRODUCTION,
        db_index=True,
        help_text="Produção: envia os alertas aos usuários. Teste: só calcula e registra os alertas que "
                  "teria enviado, para comparar modelos sem incomodar ninguém.",
    )
    source_code = models.TextField(max_length=1000)
    disease = models.ForeignKey('disease.Disease', verbose_name="Doença", on_delete=models.PROTECT, null=True, blank=True)
    stations = models.ManyToManyField('alerts.Station', verbose_name="Estações associadas", blank=True)
    alert_threshold = models.FloatField("Limite para alertas", null=True, blank=True)
    alert_message = models.TextField("Mensagem de alerta", blank=True)
    evaluation_period = models.PositiveIntegerField("Período de avaliação (horas)", default=6)
    require_continuous_reports = models.BooleanField("Requisito de relatórios contínuos", default=True)
    min_positive_reports = models.PositiveIntegerField("Mínimo de relatórios positivos", default=3)
    is_active = models.BooleanField("Ativo", default=True)
    requirements = models.ManyToManyField('alerts.Requirement', through='MathModelRequirement', verbose_name="Requisitos", blank=True)
    min_conditions_hours = models.PositiveIntegerField("Horas mínimas de condições favoráveis", default=6)
    require_minimum_hours = models.BooleanField("Exigir horas mínimas", default=False)
    accumulation_start_hours = models.PositiveIntegerField("Horas para iniciar acumulação", default=0)
    retrospective_analysis_hours = models.PositiveIntegerField("Horas para análise retrospectiva", default=6)

    class Meta:
        verbose_name = "Modelo matemático"
        verbose_name_plural = "Modelos matemáticos"
        ordering = ['name']

    def __str__(self):
        return f"{self.name}"

    @property
    def is_test(self):
        return self.mode == self.Mode.TEST

    @property
    def alert_origin(self):
        """Origem dos alertas automáticos deste modelo no AlertHistory"""
        from alerts.models.alert_history import AlertHistory

        return AlertHistory.Origin.TEST if self.is_test else AlertHistory.Origin.AUTOMATIC

    @property
    def alert_cooldown(self):
        return timedelta(hours=self.alert_cooldown_hours or DEFAULT_ALERT_COOLDOWN_HOURS)

    def now(self):
        """Hora do processamento: a atual, ou a da leitura simulada (ver _clock)"""
        return self._clock() if self._clock is not None else timezone.now()

    def preload_formula(self):
        """Guarda as constantes e as variáveis da fórmula para não ler o banco a cada relatório.

        Usado pela simulação, que processa milhares de leituras com o modelo
        parado. O processamento normal não chama: um modelo editado no painel
        vale já no relatório seguinte.
        """
        self._formula_cache = None
        self._formula_cache = {
            'constants': self.get_constants_dict(),
            'variables': self.formula_variables(),
            'requirements': [r for r in self.requirements.all() if r.is_active],
        }

    def get_constants_dict(self):
        if self._formula_cache is not None:
            return dict(self._formula_cache['constants'])
        constants = self.constant_set.all()
        return {constant.name: constant.value for constant in constants}

    # --- Fórmula -----------------------------------------------------------------

    def formula_names(self):
        """Nomes usados na fórmula (variáveis e constantes). Vazio se a fórmula for inválida."""
        from alerts.formula import FormulaError, names_in

        try:
            return names_in(self.source_code)
        except FormulaError:
            return set()

    def formula_variables(self):
        """{nome: valor padrão} das variáveis cadastradas que a fórmula usa"""
        from alerts.models.variable import Variable

        if self._formula_cache is not None:
            return dict(self._formula_cache['variables'])
        nomes = self.formula_names()
        return {nome: padrao for nome, _, padrao in Variable.catalog() if nome in nomes}

    def missing_variables(self, data):
        """Variáveis obrigatórias (sem valor padrão) da fórmula que faltam em `data`"""
        return sorted(
            nome for nome, padrao in self.formula_variables().items()
            if data.get(nome) is None and padrao is None
        )

    @classmethod
    def validate_formula(cls, source_code, constant_names, variable_names=None):
        """Lista de erros da fórmula: sintaxe, funções e nomes desconhecidos.

        Todo nome da fórmula tem de ser uma variável cadastrada (alerts.Variable)
        ou uma constante do modelo, e uma constante não pode ter o nome de uma
        variável. Usado pelo formulário do modelo, no painel e no admin.
        """
        from alerts.formula import FormulaError, names_in
        from alerts.models.variable import Variable

        if variable_names is None:
            variable_names = {nome for nome, _, _ in Variable.catalog()}
        constant_names = set(constant_names)

        try:
            nomes = names_in(source_code)
        except FormulaError as e:
            return [str(e)]

        erros = []
        conflito = constant_names & set(variable_names)
        if conflito:
            erros.append("Constante com o nome de uma variável: {}.".format(", ".join(sorted(conflito))))
        desconhecidos = nomes - set(variable_names) - constant_names
        if desconhecidos:
            erros.append(
                "Nome desconhecido na fórmula: {}. Use uma variável ({}) ou declare a constante.".format(
                    ", ".join(sorted(desconhecidos)), ", ".join(sorted(variable_names)))
            )
        return erros

    def variable_values(self, data):
        """Valores das variáveis da fórmula, com o padrão de cada uma quando faltar"""
        valores = {}
        for nome, padrao in self.formula_variables().items():
            valor = data.get(nome)
            valores[nome] = float(valor) if valor is not None else padrao
        return valores

    def evaluate_with_data(self, data: dict) -> float:
        """Valor da fórmula com os dados de um relatório.

        A fórmula é livre: usa as variáveis cadastradas (alerts.Variable) e as
        constantes do modelo, e é avaliada pelo numexpr. Resultado inválido (NaN
        ou infinito: divisão por zero, potência de base negativa...) ou erro na
        avaliação viram 0. Quem garante que as variáveis obrigatórias existem é
        process_accumulation (missing_variables); aqui, uma que falte também dá 0.
        """
        import math

        if not data:
            return 0.0

        variaveis = self.variable_values(data)
        if any(valor is None for valor in variaveis.values()):
            return 0.0

        local_dict = {**variaveis, **self.get_constants_dict()}

        try:
            result = float(numexpr.evaluate(self.source_code, local_dict=local_dict))
        except Exception as e:
            logger.error(f"Erro ao avaliar modelo {self.name}: {e}")
            return 0.0

        if math.isnan(result) or math.isinf(result):
            logger.warning(f"Resultado nan/inf gerado no modelo {self.name}")
            return 0.0

        return result

    def clean(self):
        if self.accumulation_rule in self.WINDOW_RULES and not self.window_hours:
            raise ValidationError({'window_hours': "Informe a janela, em horas, para esta regra de acumulação."})

    # --- Acumulação --------------------------------------------------------------

    def _accumulated_value(self, condition_window, station, report, current_value):
        """O número comparado com o limite depois deste relatório, conforme a regra.

        - Soma até o limite: o acumulado anterior mais o valor do relatório.
        - Valor do relatório: o próprio valor.
        - Soma/Média das últimas N horas: soma ou média dos valores gravados deste
          modelo e estação nas N horas até a hora do relatório, mais o atual. Só
          contam os relatórios da acumulação em curso: um alerta ou um requisito
          não atendido recomeçam a janela (ConditionWindow.accumulation_start_report).
        """
        from alerts.models.mathmodel_result import MathModelResult

        regra = self.accumulation_rule

        if regra == self.AccumulationRule.INSTANT:
            return current_value

        if regra == self.AccumulationRule.CONSECUTIVE_HOURS:
            return self._consecutive_hours_value(condition_window, report, current_value)

        if regra in self.WINDOW_RULES:
            fim = report.time
            if timezone.is_naive(fim):
                # Relatório criado por outro caminho (admin, comandos) com hora sem fuso
                fim = timezone.make_aware(fim)
            inicio = fim - timedelta(hours=self.window_hours or 1)
            if condition_window.accumulation_start_report and condition_window.accumulation_start_report > inicio:
                inicio = condition_window.accumulation_start_report
            valores = list(
                MathModelResult.objects.filter(
                    mathmodel=self, station=station, date__gte=inicio, date__lte=fim,
                ).values_list('value', flat=True)
            ) + [current_value]
            if regra == self.AccumulationRule.WINDOW_SUM:
                return sum(valores)
            return sum(valores) / len(valores)

        anterior = condition_window.current_accumulated_value if condition_window.is_accumulation_active else 0.0
        return anterior + current_value

    def _consecutive_hours_value(self, condition_window, report, current_value):
        """Horas favoráveis seguidas até este relatório (regra CONSECUTIVE_HOURS).

        O tempo vem da hora dos relatórios, não da quantidade deles: o mesmo clima
        dá o mesmo número numa estação que envia a cada 10 minutos e numa que envia
        de hora em hora. É a integral da favorabilidade (a fórmula, de 0 a 1) no
        tempo, pela regra do trapézio: o intervalo entre dois relatórios
        favoráveis seguidos (Δt) soma Δt × a média dos dois valores. Com a fórmula
        só 0 ou 1, são as horas entre o primeiro e o último relatório favorável:
        7 leituras horárias = 6 h. Um valor intermediário (na margem de tolerância
        do modelo) conta só parte do tempo.

        - Intervalo com uma ponta desfavorável (= 0): não soma.
        - Relatório desfavorável: se o último favorável foi há até
          `interruption_tolerance_hours`, a contagem fica parada; senão, zera.
        - Δt maior que `max_report_gap_hours`, ou primeiro relatório: não dá para
          afirmar que as condições continuaram; a contagem recomeça do zero.
        - Relatório fora de ordem ou repetido (Δt <= 0, reenvio): não soma.
        """
        anterior = condition_window.last_report_time
        acumulado = condition_window.current_accumulated_value if condition_window.is_accumulation_active else 0.0

        if anterior is None:
            return 0.0

        delta = (report.time - anterior).total_seconds() / 3600
        if delta <= 0:
            return acumulado
        if delta > (self.max_report_gap_hours or 0):
            return 0.0

        if current_value > 0:
            valor_anterior = condition_window.last_value or 0.0
            if valor_anterior <= 0:
                return acumulado
            media = (min(current_value, 1.0) + min(valor_anterior, 1.0)) / 2
            # Arredondado: 36 × (10 min / 60) somados em ponto flutuante dariam
            # 5,999..., e o limite de 6 h não seria atingido
            return round(acumulado + media * delta, 6)

        ultimo_favoravel = condition_window.last_favorable_report
        tolerancia = self.interruption_tolerance_hours or 0
        if acumulado > 0 and ultimo_favoravel is not None and tolerancia > 0:
            if (report.time - ultimo_favoravel).total_seconds() / 3600 <= tolerancia:
                return acumulado
        return 0.0

    def process_accumulation(self, station, report):
        """Processa um relatório para este modelo e estação.

        1. Relatório sem alguma variável obrigatória da fórmula: ignorado, sem
           mexer no acumulado.
        2. Requisito do modelo não atendido: **zera** o acumulado (e cancela um
           alerta agendado). Decisão de 30/11/2026 — ver Docs/sugestoes-e-melhorias.md, item 10.
        3. Senão, calcula a fórmula, atualiza o acumulado conforme a regra
           (_accumulated_value), verifica o limite e grava o MathModelResult.
        """
        from alerts.models.mathmodel_result import MathModelResult
        from alerts.models.tempo_de_analise import ConditionWindow

        try:
            print(f"🔍 Processando {self.name} para {station.alias} às {report.time}")

            current_data = report.get_sensor_data()

            faltam = self.missing_variables(current_data)
            if faltam:
                print(f"❌ Relatório sem {', '.join(faltam)} - ignorado")
                return None

            if not self._verificar_requisitos_do_modelo_para_janela(report):
                print("❌ Não atende requisitos - zerando o acumulado")
                self._reset_accumulation_for_station(station)
                # O relatório foi visto: a regra das horas seguidas mede o próximo
                # intervalo a partir dele
                from django.db.models import Q
                ConditionWindow.objects.filter(math_model=self, station=station).filter(
                    Q(last_report_time__isnull=True) | Q(last_report_time__lt=report.time)
                ).update(last_report_time=report.time, last_value=0.0)
                return None
            
            from django.utils import timezone
            import pytz
            
            tz_brasil = pytz.timezone('America/Sao_Paulo')
            current_time = self.now().astimezone(tz_brasil)
            
            print(f"🕒 TIMESTAMP BRASÍLIA: {current_time}")
            print(f"📍 Timezone: {current_time.tzinfo}")
            
            condition_window, created = ConditionWindow.objects.get_or_create(
                math_model=self,
                station=station,
                defaults={
                    'accumulation_start': current_time,
                    'last_valid_report': current_time,
                    'expected_alert_time': None,
                    'current_accumulated_value': 0.0,
                    'is_accumulation_active': False
                }
            )
            
            if not created and condition_window.accumulation_start and condition_window.accumulation_start.tzinfo is None:
                print(f"🔄 CORRIGINDO TIMEZONE da ConditionWindow existente")
                condition_window.accumulation_start = current_time
                condition_window.last_valid_report = current_time
                condition_window.save()
            
            # Cada relatório entra com o valor inteiro da fórmula, qualquer que
            # seja a frequência de envio da estação.
            current_value = self.evaluate_with_data(current_data)
            print(f"🧮 Valor calculado: {current_value:.3f}")

            if condition_window.is_accumulation_active:
                print("📈 Acumulação já está ativa")
            else:
                print("🚀 Iniciando nova acumulação")
                condition_window.accumulation_start = current_time
                condition_window.accumulation_start_report = report.time
                condition_window.expected_alert_time = None

            condition_window.current_accumulated_value = self._accumulated_value(
                condition_window, station, report, current_value,
            )
            # Hora (da estação) do último relatório processado e do último
            # favorável, para a regra das horas seguidas. Um relatório fora de
            # ordem não faz o relógio voltar.
            if condition_window.last_report_time is None or report.time > condition_window.last_report_time:
                condition_window.last_report_time = report.time
                condition_window.last_value = current_value
                if current_value > 0:
                    condition_window.last_favorable_report = report.time
            condition_window.is_accumulation_active = True
            condition_window.last_valid_report = current_time
            condition_window.save()

            print(f"➕ Acumulado ({self.get_accumulation_rule_display()}): "
                  f"{condition_window.current_accumulated_value:.3f}")

            self._check_and_trigger_alert(condition_window, report)
            
            result = MathModelResult.objects.create(
                mathmodel=self,
                station=station,
                value=current_value,
                accumulated_value=condition_window.current_accumulated_value,
                date=report.time,
                is_alert_triggered=False
            )
            
            print(f"✅ Processamento concluído - Acumulado: {condition_window.current_accumulated_value:.3f}")
            return result

        except Exception as e:
            print(f"❌ Erro em process_accumulation: {e}")
            import traceback
            traceback.print_exc()
            return None
        
    def _check_and_trigger_alert(self, condition_window, report):
        """Verifica e dispara alerta - COM TIMEZONE CORRETO"""
        from django.utils import timezone
        
        print(f"🔍 Verificando alerta para {condition_window.current_accumulated_value:.3f}")

        if self.alert_threshold is None:
            # Modelo sem limite (ex.: em teste, ainda sendo calibrado): calcula e
            # grava os resultados, mas não alerta
            print("ℹ️ Modelo sem limite de alerta: só registra os resultados")
            return False

        if condition_window.current_accumulated_value < self.alert_threshold:
            print(f"📊 Ainda não atingiu threshold: {condition_window.current_accumulated_value:.3f}/{self.alert_threshold}")
            return False
        
        print(f"✅ Threshold atingido: {condition_window.current_accumulated_value:.3f}/{self.alert_threshold}")
        
        if not self.require_minimum_hours or self.min_conditions_hours == 0:
            print("🚨 Disparando alerta IMEDIATO (sem horas mínimas)")
            self._trigger_alert_from_window(condition_window, report)
            return True

        current_time = timezone.localtime(self.now())
        
        if condition_window.expected_alert_time is not None:
            expected_local = timezone.localtime(condition_window.expected_alert_time)
            if current_time >= expected_local:
                print("🚨 DISPARANDO ALERTA AGENDADO - tempo mínimo atingido!")
                self._trigger_alert_from_window(condition_window, report)
                return True
            else:
                tempo_restante = expected_local - current_time
                print(f"⏳ Aguardando tempo mínimo: {tempo_restante}")
                return False
        
        alert_time = current_time + timedelta(hours=self.min_conditions_hours)
        condition_window.expected_alert_time = alert_time
        condition_window.save()
        
        print(f"⏰ Alerta AGENDADO para: {alert_time}")
        print(f"   Agora: {current_time}")
        print(f"   Horas requeridas: {self.min_conditions_hours}h")
        return False

    def _verificar_requisitos_do_modelo_para_janela(self, report):
        """Verifica se o relatório atende aos requisitos do modelo"""
        if self._formula_cache is not None:
            return all(r.validate_for_report(report) for r in self._formula_cache['requirements'])

        if not self.requirements.exists():
            return True
        
        print(f"🔍 Verificando {self.requirements.count()} requisitos")
        
        for requirement in self.requirements.all():
            if not requirement.is_active:
                continue
                
            atendido = requirement.validate_for_report(report)
            print(f"   {requirement.name}: {atendido}")
            
            if not atendido:
                print(f"❌ Requisito falhou: {requirement.name}")
                return False
        
        print("✅ Todos requisitos atendidos")
        return True

    def _extract_data_from_readings(self, report):
        """Método mantido para compatibilidade - usa get_sensor_data()"""
        return report.get_sensor_data()

    def _update_condition_hours(self, station, report):
        from alerts.models.tempo_de_analise import ConditionWindow
        
        try:
            condition_window, created = ConditionWindow.objects.get_or_create(
                math_model=self,
                station=station,
                defaults={
                    'window_start': report.time,
                    'conditions_met_minutes': 0.0,
                    'consecutive_positive_hours': 0.0,
                    'last_condition_time': report.time,
                    'is_minimum_met': False,
                    'first_positive_time': None,
                    'last_positive_time': None
                }
            )
            
            requirements_met = self._verificar_requisitos_do_modelo_para_janela(report)
            
            if created:
                print(f"🆕 ConditionWindow criado para {self.name} - {station.alias}")
                if requirements_met:
                    condition_window.conditions_met_minutes = 30.0
                    condition_window.consecutive_positive_hours = 0.5
                    condition_window.first_positive_time = report.time
                    condition_window.last_positive_time = report.time
                    condition_window.is_minimum_met = (30.0 >= self.min_conditions_hours * 60)
                    print(f"🆕 Primeiro relatório: +30min = {condition_window.conditions_met_minutes}min")
                condition_window.save()
                return condition_window
            
            MAX_GAP_MINUTES = 120
            MIN_INTERVAL_MINUTES = 10
            
            if requirements_met:
                time_diff_minutes = (report.time - condition_window.last_condition_time).total_seconds() / 60
                
                print(f"⏱️ Diferença desde último relatório: {time_diff_minutes:.1f} minutos")
                
                if time_diff_minutes <= MAX_GAP_MINUTES:
                    minutes_to_add = max(MIN_INTERVAL_MINUTES, time_diff_minutes)
                    condition_window.conditions_met_minutes += minutes_to_add
                    condition_window.consecutive_positive_hours = condition_window.conditions_met_minutes / 60
                    print(f"➕ Acumulando {minutes_to_add:.1f}min (gap: {time_diff_minutes:.1f}min)")
                else:
                    print(f"🔄 Nova acumulação - gap de {time_diff_minutes:.1f}min > {MAX_GAP_MINUTES}min")
                    condition_window.conditions_met_minutes = 30.0
                    condition_window.consecutive_positive_hours = 0.5
                    condition_window.window_start = report.time
                    condition_window.first_positive_time = report.time
                
                condition_window.last_condition_time = report.time
                condition_window.last_positive_time = report.time
                
                if condition_window.first_positive_time is None:
                    condition_window.first_positive_time = report.time
                
                condition_hours = condition_window.conditions_met_minutes / 60
                condition_window.is_minimum_met = (condition_hours >= self.min_conditions_hours)
                
                print(f"⏰ Acumulado: {condition_window.conditions_met_minutes:.1f}min ({condition_hours:.1f}h) de {self.min_conditions_hours}h - Mínimo: {condition_window.is_minimum_met}")
                
            else:
                if self.require_minimum_hours:
                    print("🔄 Condições não atendidas - resetando acumulação")
                    condition_window.conditions_met_minutes = 0
                    condition_window.consecutive_positive_hours = 0
                    condition_window.is_minimum_met = False
                    condition_window.first_positive_time = None
                else:
                    print("ℹ️ Condições não atendidas, mas horas mínimas não exigidas")
            
            condition_window.save()
            return condition_window
            
        except Exception as e:
            print(f"❌ Erro em _update_condition_hours: {e}")
            import traceback
            traceback.print_exc()
            return ConditionWindow(
                math_model=self,
                station=station,
                conditions_met_minutes=0,
                is_minimum_met=not self.require_minimum_hours
            )

    def _reset_condition_hours(self, station):
        from alerts.models.tempo_de_analise import ConditionWindow
        
        ConditionWindow.objects.filter(
            math_model=self,
            station=station
        ).update(
            conditions_met_minutes=0.0,
            consecutive_positive_hours=0.0,
            first_positive_time=None,
            last_positive_time=None,
            is_minimum_met=False,
            accumulation_reset=True
        )

    def trigger_alert(self, station, accumulated_value, current_data, condition_window=None):
        """Grava e envia um alerta automático deste modelo para a estação.

        Os destinatários são os usuários com ponto de interesse no raio da estação
        (ver alerts/recipients.py). Retorna o AlertHistory criado, ou None se não
        houve alerta. O que acontece com o acumulado (condition_window):

        - Alerta automático do mesmo modelo e estação nas últimas 6 h: não envia e
          **zera** o acumulado. O ciclo recomeça do zero, em vez de o acumulado
          crescer até a janela de 6 h acabar e disparar com um valor inflado.
        - Erro ao gravar ou ao enviar, ou o Telegram falhou para **todos** os
          destinatários: o registro é desfeito e o acumulado é **mantido**. O
          próximo relatório tenta de novo.
        - Ninguém no raio da estação: o alerta fica registrado (com "Enviado a 0
          de 0") e o acumulado é zerado, como num envio normal — não é um erro.
        - Modelo em teste (mode=TEST): o alerta é registrado com origem "teste" e
          nada é enviado. O resto segue igual, para que o histórico mostre
          exatamente os alertas que o modelo teria disparado em produção.

        Quem zera o acumulado depois de um alerta criado é _trigger_alert_from_window.
        """
        from alerts.models.alert_history import AlertHistory

        try:
            # Só os alertas da mesma origem contam: um alerta manual enviado pelo
            # painel não impede o automático do mesmo modelo e estação, e os de
            # um modelo em teste só barram os dele mesmo
            alerta_recente = AlertHistory.objects.filter(
                math_model=self,
                station=station,
                origin=self.alert_origin,
                timestamp__gte=self.now() - self.alert_cooldown
            ).exists()

            if alerta_recente:
                print("⏰ Alerta recente encontrado - evitando duplicação e zerando o acumulado")
                if condition_window is not None:
                    self._reset_accumulation(condition_window)
                return None

            disease_name = self.disease.name_disease if self.disease else "Doença"
            disease_description = getattr(self.disease, 'symptoms_disease', None) or "Condições favoráveis para desenvolvimento"

            # Todas as variáveis do relatório ({lw}, {vento}...) e os nomes de sempre
            format_data = {
                **{nome: valor for nome, valor in current_data.items() if valor is not None},
                'value': accumulated_value,
                'station': station.alias,
                'disease': disease_name,
                'temp': current_data.get('t', 0),
                't': current_data.get('t', 0),
                'rh': current_data.get('rh', 0),
                'humidity': current_data.get('rh', 0),
                'rain': current_data.get('rain', 0),
                'model': self.name
            }

            if self.alert_message:
                try:
                    alert_message = self.alert_message.format(**format_data)
                except KeyError as e:
                    print(f"⚠️ Variável não encontrada na mensagem: {e}")
                    alert_message = f"Condições favoráveis para {disease_name}. Valor: {accumulated_value:.3f}"
            else:
                alert_message = f"Condições favoráveis para {disease_name}."

            alerta = AlertHistory.objects.create(
                math_model=self,
                station=station,
                origin=self.alert_origin,
                details=f"Valor acumulado: {accumulated_value:.2f} | Modelo: {self.name}",
                # alert_value é obrigatório no banco: sem ele a gravação falhava
                # e o alerta automático nunca chegava ao envio pelo Telegram
                alert_value=accumulated_value,
                calculated_value=accumulated_value,
                alert_message=alert_message,
                alert_time=self.now(),
            )
            if self._clock is not None:
                # timestamp é auto_now_add: na simulação, passa a ser a hora da
                # leitura, para o intervalo entre alertas valer no tempo simulado
                AlertHistory.objects.filter(pk=alerta.pk).update(timestamp=alerta.alert_time)
                alerta.timestamp = alerta.alert_time

            if self.is_test:
                alerta.details += " | Modelo em teste: não enviado"
                alerta.save(update_fields=['details'])
                print(f"🧪 Alerta de teste registrado: {disease_name} - {accumulated_value:.3f} (não enviado)")
                return alerta

            try:
                enviados, total, ja_avisados = self._send_telegram_direct(
                    station, accumulated_value, current_data, alert_message,
                    condition_window, disease_name, disease_description,
                    alerta=alerta,
                )
            except Exception:
                alerta.delete()
                raise

            if total and not enviados:
                # Ninguém recebeu: sem registro, a checagem das 6 h não barra a
                # próxima tentativa, e o acumulado (mantido) dispara de novo
                print(f"❌ Telegram falhou para os {total} destinatários - alerta desfeito, acumulado mantido")
                alerta.delete()
                return None

            alerta.details += f" | Enviado a {enviados} de {total} usuário(s)"
            if ja_avisados:
                alerta.details += (
                    f" | {ja_avisados} já avisado(s) desta doença nas últimas "
                    f"{self.alert_cooldown_hours} h"
                )
            alerta.save(update_fields=['details'])

            print(f"✅ Alerta criado: {disease_name} - {accumulated_value:.3f} - enviado a {enviados}/{total}")
            return alerta

        except Exception as e:
            print(f"Erro no trigger_alert: {e}")
            import traceback
            traceback.print_exc()
            return None

    def recently_alerted_users(self):
        """TelegramUsers que já receberam um alerta automático desta doença
        dentro do intervalo entre alertas deste modelo, de qualquer modelo ou estação.

        Com vários modelos da mesma doença em produção, ou uma pessoa com pontos
        perto de duas estações, sem isto ela receberia um alerta de cada.
        Modelo sem doença: vale só para os alertas dele mesmo.
        """
        from alerts.models.alert_history import AlertHistory
        from telegram_bot.models import TelegramUser

        recentes = AlertHistory.objects.filter(
            origin=AlertHistory.Origin.AUTOMATIC,
            timestamp__gte=timezone.now() - self.alert_cooldown,
        )
        if self.disease_id:
            recentes = recentes.filter(math_model__disease_id=self.disease_id)
        else:
            recentes = recentes.filter(math_model=self)

        return TelegramUser.objects.filter(received_alerts__in=recentes).distinct()

    def _send_telegram_direct(self, station, accumulated_value, current_data, alert_message, condition_window=None, disease_name=None, disease_description=None, alerta=None):
        """Envia o alerta pelo Telegram a quem tem ponto de interesse no raio da estação.

        Quem já recebeu um alerta desta doença nas últimas 6 horas fica de fora
        (ver recently_alerted_users). Quem recebeu fica gravado em
        alerta.recipients.

        Retorna (enviados, total, ja_avisados): total não conta os já avisados.
        Erros sobem para trigger_alert, que desfaz o registro.
        """
        from alerts.recipients import telegram_users_near
        from telegram_bot.services import broadcast_alert_to, escape_md

        no_raio = telegram_users_near([station])
        usuarios = no_raio.exclude(pk__in=self.recently_alerted_users().values('pk'))
        ja_avisados = no_raio.count() - usuarios.count()

        if not usuarios.exists():
            if ja_avisados:
                print(f"Todos os {ja_avisados} usuário(s) no raio já foram avisados desta doença")
            else:
                print("Nenhum usuário com ponto de interesse no raio da estação")
            return 0, 0, ja_avisados

        temp = current_data.get('t', 0) or 0
        humidity = current_data.get('rh', 0) or 0

        # Os nomes vêm do cadastro e podem ter `_`, `*` ou `[`, que o Markdown do
        # Telegram interpreta. Fora do negrito, escape_md; dentro dele o escape não
        # vale e só o `*` atrapalha, então sai. A recomendação é texto livre de
        # quem cadastrou o modelo e fica como está: se a formatação dela estiver
        # quebrada, send_telegram_message reenvia como texto simples.
        doenca = (disease_name or "doença").upper().replace('*', '')

        full_message = (
            f"🚨 *ALERTA DE {doenca}* 🚨\n\n"
            f"📍 *Estação:* {escape_md(station.alias)}\n"
            f"📊 *Modelo:* {escape_md(self.name)}\n"
            f"🌡️ *Temperatura:* {temp:.1f}°C\n"
            f"💧 *Umidade:* {humidity:.1f}%\n"
            f"\n💬 *Recomendação:*\n{alert_message}"
        )

        usuarios = list(usuarios)
        recebeu = broadcast_alert_to(full_message, usuarios)

        if alerta is not None and recebeu:
            alerta.recipients.add(*recebeu)

        print(f"Alertas enviados: {len(recebeu)}/{len(usuarios)}")
        return len(recebeu), len(usuarios), ja_avisados

    def recalculate_all_windows(self, station=None):
        from alerts.models.tempo_de_analise import AnalysisWindow
        from alerts.models.report import Report

        windows = AnalysisWindow.objects.filter(math_model=self)
        if station:
            windows = windows.filter(station=station)

        recalculos = 0
        for window in windows:
            relatorios_na_janela = Report.objects.filter(
                station=window.station,
                time__gte=window.window_start,
                time__lt=window.window_end
            ).prefetch_related('readings__sensor__type')

            valid_reports = 0
            total_accumulated = 0.0

            for relatorio in relatorios_na_janela:
                if not self.missing_variables(relatorio.get_sensor_data()) and self._verificar_requisitos_do_modelo_para_janela(relatorio):
                    valid_reports += 1
                    relatorio_data = self._extract_data_from_readings(relatorio)
                    valor_relatorio = self.evaluate_with_data(relatorio_data)
                    total_accumulated += valor_relatorio

            window.reports_in_window = relatorios_na_janela.count()
            window.valid_reports = valid_reports
            window.accumulated_value = total_accumulated
            window.is_complete = (valid_reports >= relatorios_na_janela.count() * 0.8)
            window.save()
            recalculos += 1

        return recalculos

    def check_and_send_pending_alerts(self, station=None):
        from alerts.models.mathmodel_result import MathModelResult
        from alerts.models.alert_history import AlertHistory
        
        resultados_sem_alerta = MathModelResult.objects.filter(mathmodel=self, is_alert_triggered=True)
        
        if station:
            resultados_sem_alerta = resultados_sem_alerta.filter(station=station)
        
        alert_count = 0
        for resultado in resultados_sem_alerta:
            alerta_existente = AlertHistory.objects.filter(
                math_model=self,
                station=resultado.station,
                origin=self.alert_origin,
                calculated_value=resultado.accumulated_value,
                timestamp__date=resultado.date.date()
            ).exists()
            
            if not alerta_existente:
                current_data = {'t': resultado.value or 0, 'rh': 0, 'rain': 0}
                self.trigger_alert(resultado.station, resultado.accumulated_value, current_data)
                alert_count += 1
        
        return alert_count
    
    def analyze_retrospective_alert(self, station, current_report):
        from alerts.models.mathmodel_result import MathModelResult
        from alerts.models.tempo_de_analise import ConditionWindow
        from django.utils import timezone
        from datetime import timedelta
        
        try:
            condition_window, created = ConditionWindow.objects.get_or_create(
                math_model=self,
                station=station,
                defaults={
                    'window_start': current_report.time,
                    'conditions_met_minutes': 0.0,
                    'consecutive_positive_hours': 0.0,
                    'last_condition_time': current_report.time,
                    'is_minimum_met': False
                }
            )
            
            condition_window = self._update_condition_hours(station, current_report)
            
            consecutive_hours = condition_window.consecutive_positive_hours
            has_minimum_hours = consecutive_hours >= self.min_conditions_hours
            
            if not has_minimum_hours and self.require_minimum_hours:
                return False, 0.0, f"Horas insuficientes: {consecutive_hours:.2f}h"

            current_time = current_report.time
            analysis_start = current_time - timedelta(hours=self.retrospective_analysis_hours)
            
            all_results = MathModelResult.objects.filter(
                mathmodel=self,
                station=station,
                date__gte=analysis_start,
                date__lte=current_time
            ).order_by('date')
            
            if all_results.count() == 0:
                return False, 0.0, "Nenhum dado"
            
            current_accumulated = all_results.last().accumulated_value
            
            should_alert = (current_accumulated >= self.alert_threshold)
            if self.require_minimum_hours:
                should_alert = should_alert and has_minimum_hours
            
            history = f"Acumulado:{current_accumulated:.3f}|Horas:{consecutive_hours:.2f}/{self.min_conditions_hours}|Alerta:{should_alert}"
            
            return should_alert, current_accumulated, history
            
        except Exception as e:
            return False, 0.0, f"Erro: {e}"
        
    def _reset_accumulation_for_station(self, station):
        """Reseta acumulação para uma estação específica"""
        from alerts.models.tempo_de_analise import ConditionWindow
        
        try:
            condition_windows = ConditionWindow.objects.filter(
                math_model=self,
                station=station
            )
            
            for window in condition_windows:
                window.accumulation_start = None
                window.accumulation_start_report = None
                window.last_valid_report = None
                window.expected_alert_time = None
                window.current_accumulated_value = 0.0
                window.is_accumulation_active = False
                window.save()
            
            print(f"🔄 Acumulação resetada para {station.alias}")
            
        except Exception as e:
            print(f"❌ Erro ao resetar acumulação: {e}")

    def _schedule_alert(self, condition_window, report_time):
        """Agenda um alerta para daqui a X horas - CORREÇÃO TIMEZONE"""
        from django.utils import timezone
        from datetime import timedelta

        if not self.require_minimum_hours or self.min_conditions_hours == 0:
            print("🚨 Disparando alerta imediato (sem horas mínimas)")
            self._trigger_alert_from_window(condition_window)
            return

        if condition_window.expected_alert_time is not None:
            print(f"⏰ Alerta já agendado para: {condition_window.expected_alert_time}")
            return

        alert_time = timezone.now() + timedelta(hours=self.min_conditions_hours)

        condition_window.expected_alert_time = alert_time
        condition_window.save()

        print(f"⏰ Alerta agendado para: {alert_time}")
        print(f"   Agora: {timezone.now()}")
        print(f"   Duração requerida: {self.min_conditions_hours}h")

    def _reset_accumulation(self, condition_window):
        """Reseta completamente a acumulação"""
        condition_window.accumulation_start = None
        condition_window.accumulation_start_report = None
        condition_window.last_valid_report = None
        condition_window.expected_alert_time = None
        condition_window.current_accumulated_value = 0.0
        condition_window.is_accumulation_active = False
        condition_window.save()
        print("🔄 Acumulação resetada")

    def _check_pending_alerts(self, station):
        """Verifica e dispara alertas pendentes para esta estação"""
        from alerts.models.tempo_de_analise import ConditionWindow
        
        try:
            current_time = timezone.now()
            print(f"🔍 Verificando alertas pendentes para {self.name} - {station.alias}")
            
            pending_windows = ConditionWindow.objects.filter(
                math_model=self,
                station=station,
                is_accumulation_active=True,
                expected_alert_time__isnull=False
            )
            
            print(f"📋 Alertas pendentes encontrados: {pending_windows.count()}")
            
            for window in pending_windows:
                print(f"🔎 Analisando: Agendado para {window.expected_alert_time}")
                print(f"   ⏰ Já passou? {current_time >= window.expected_alert_time}")
                print(f"   📈 Acumulado: {window.current_accumulated_value}")
                print(f"   🎯 Threshold: {self.alert_threshold}")
                
                if (current_time >= window.expected_alert_time and 
                    window.current_accumulated_value >= self.alert_threshold):
                    print(f"🚨 DISPARANDO ALERTA AGENDADO!")
                    self._trigger_alert_from_window(window)
                else:
                    print(f"⏳ Ainda não é hora")
                    
        except Exception as e:
            print(f"❌ Erro ao verificar alertas pendentes: {e}")

    def _trigger_alert_from_window(self, condition_window, report=None):
        """Dispara o alerta de uma ConditionWindow e, se ele foi criado, zera o acumulado.

        `report` é o relatório que fez o acumulado atingir o limite: a temperatura e
        a umidade da mensagem vêm dele. Sem `report` (alerta agendado, disparado
        pela task), usa o relatório mais recente da estação. Antes o relatório era
        procurado pela hora exata de last_valid_report, que é a hora do servidor e
        nunca coincide com a do relatório — a mensagem saía com 0 °C e 0 %.
        """
        try:
            from alerts.models.report import Report

            if report is None:
                report = Report.objects.filter(station=condition_window.station).order_by('-time').first()

            current_data = report.get_sensor_data() if report else {'t': 0, 'rh': 0, 'rain': 0}

            alerta = self.trigger_alert(
                condition_window.station,
                condition_window.current_accumulated_value,
                current_data,
                condition_window
            )

            if alerta:
                print("🔄 Resetando acumulação após alerta disparado")
                self._reset_accumulation(condition_window)

        except Exception as e:
            print(f"❌ Erro ao disparar alerta: {e}")
