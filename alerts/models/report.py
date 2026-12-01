from django.db import models
from django.utils import timezone
import logging
from datetime import timedelta
from .base import BaseModel

logger = logging.getLogger(__name__)

class Report(BaseModel):
    station = models.ForeignKey('Station', on_delete=models.CASCADE)
    time = models.DateTimeField(default=timezone.now)
    temperatura = models.FloatField(null=True, blank=True)
    umidade = models.FloatField(null=True, blank=True)
    tempo_chuva = models.FloatField(null=True, blank=True)
    risk_alert = models.BooleanField(default=False)
    reading_temp = models.FloatField(null=True, blank=True, verbose_name="Leitura Temperatura")
    reading_humidity = models.FloatField(null=True, blank=True, verbose_name="Leitura Umidade")
    reading_rain = models.FloatField(null=True, blank=True, verbose_name="Leitura Chuva")
    processed = models.BooleanField(default=False, verbose_name="Processado")
    processing = models.BooleanField(default=False, verbose_name="Em processamento")

    def save(self, *args, **kwargs):
        is_new = self._state.adding
        super().save(*args, **kwargs)
        
        if is_new:
            print(f"📋 Relatório {self.id} criado - AGUARDANDO READINGS VIA SIGNAL")

    def get_sensor_data(self):
        """Valor de cada variável cadastrada (alerts.Variable) neste relatório.

        A leitura de um sensor vai para a variável cuja lista de métricas contém a
        métrica do tipo do sensor. Variável sem leitura fica None — o valor padrão
        dela é aplicado só na hora de avaliar a fórmula (MathModel.variable_values).
        t, rh e rain estão sempre presentes, mesmo que alguém apague a variável,
        porque muito código ainda as lê diretamente.
        """
        from .variable import Variable

        catalogo = Variable.catalog()
        por_metrica = {metrica: nome for nome, metricas, _ in catalogo for metrica in metricas}

        sensor_data = {'t': None, 'rh': None, 'rain': None}
        sensor_data.update({nome: None for nome, _, _ in catalogo})

        from alerts.charts import is_valid_value

        if hasattr(self, 'readings') and self.readings.exists():
            for reading in self.readings.select_related('sensor__type'):
                nome = por_metrica.get((reading.sensor.type.metric or '').lower())
                # NaN e infinito (falha do sensor) contam como leitura ausente:
                # o relatório fica sem a variável, e o modelo que a usa o ignora
                if nome and is_valid_value(reading.value):
                    sensor_data[nome] = float(reading.value)

        return sensor_data

    def has_minimum_data(self):
        """Verifica se tem pelo menos temperatura e umidade dos SENSORES"""
        data = self.get_sensor_data()
        has_data = data['t'] is not None and data['rh'] is not None
        print(f"🔍 Dados mínimos dos sensores: {has_data} (t: {data['t']}, rh: {data['rh']})")
        return has_data

    def processar_relatorio_imediato(self):
        try:
            self.processing = True
            self.save()
            
            print(f"🔍 INICIANDO PROCESSAMENTO do relatório {self.id}")
            
            sensor_data = self.get_sensor_data()
            
            if self.has_minimum_data():
                print("✅ Dados mínimos atendidos pelos sensores")
                self.risk_alert = self._verificar_risco_por_requisitos()
            else:
                print(f"❌ Sem temperatura e umidade: indicador de risco desligado")
                self.risk_alert = False

            # Cada modelo confere se o relatório tem as variáveis que a fórmula
            # dele usa (MathModel.missing_variables): um modelo só de chuva roda
            # mesmo sem temperatura e umidade.
            print("🔄 Processando modelos matemáticos...")
            self._processar_modelos_matematicos()
            
            self.processed = True
            self.processing = False
            self.save()
            
        except Exception as e:
            print(f"❌ Erro no processamento do relatório {self.id}: {e}")
            self.processed = True
            self.processing = False
            self.risk_alert = False
            self.save()

    def _verificar_risco_por_requisitos(self):
        try:
            from .math_model import MathModel
            math_models = MathModel.objects.filter(stations=self.station, is_active=True)
            
            print(f"🔍 Verificando {math_models.count()} modelos para {self.station.alias}")

            for math_model in math_models:
                print(f"🔍 Analisando requisitos do modelo: {math_model.name}")
                
                if self._verificar_requisitos_do_modelo(math_model):
                    print(f"✅✅✅ REQUISITOS ATENDIDOS - Risco detectado!")
                    return True
            
            print(f"❌ Nenhum modelo atende aos requisitos")
            return False
            
        except Exception as e:
            print(f"❌ Erro ao verificar risco: {e}")
            return False

    def _processar_modelos_matematicos(self):
        try:
            from .math_model import MathModel
            
            math_models = MathModel.objects.filter(
                stations=self.station,
                is_active=True
            )

            print(f"🔍 Processando {math_models.count()} modelos matemáticos")

            for math_model in math_models:
                try:
                    self.processar_modelo(math_model)
                except Exception as e:
                    print(f"❌ Erro no modelo {math_model.name}: {e}")
                    continue

        except Exception as e:
            print(f"❌ Erro no processamento de modelos matemáticos: {e}")

    def processar_modelo(self, math_model):
        """Processa este relatório para um modelo: dados, requisitos, acumulado e alerta.

        É o mesmo caminho para o processamento normal e para a simulação de um
        modelo sobre o histórico (comando simular_modelo), para que os dois nunca
        divirjam. Quem confere as variáveis e os requisitos é
        MathModel.process_accumulation: relatório sem as variáveis do modelo é
        ignorado; requisito não atendido zera o acumulado. Retorna o
        MathModelResult, ou None se o modelo não processou.
        """
        print(f"🔍 Processando modelo: {math_model.name}")

        resultado = math_model.process_accumulation(self.station, self)

        if resultado is None:
            print(f"❌ process_accumulation retornou None para {math_model.name}")
        return resultado

    def _verificar_requisitos_do_modelo(self, math_model):
        try:
            if not math_model.requirements.exists():
                print(f"🔍 Modelo {math_model.name} não tem requisitos - considerado atendido")
                return True
            
            for requirement in math_model.requirements.all():
                if not requirement.is_active:
                    continue
                    
                atendido = requirement.validate_for_report(self)
                print(f"🔍 Requisito {requirement.name}: {atendido}")
                
                if not atendido:
                    return False
            
            return True
            
        except Exception as e:
            print(f"❌ Erro ao verificar requisitos do modelo {math_model.name}: {e}")
            return False

    def processar_relatorio(self):
        self.processar_relatorio_imediato()

    class Meta:
        verbose_name = "Relatório"
        verbose_name_plural = "Relatórios"
        ordering = ['-time']