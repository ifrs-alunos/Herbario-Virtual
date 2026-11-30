import logging
import numexpr
from django.db import models
from django.db.models import Q
from .base import BaseModel

logger = logging.getLogger(__name__)

class Requirement(BaseModel):
    PARAMETER_CHOICES = [
        ('temperature', 'Temperatura'),
        ('humidity', 'Umidade'), 
        ('custom', 'Personalizado'),
    ]

    MATH_OPERATORS = [
        ('>', 'Maior que'),
        ('<', 'Menor que'),
        ('>=', 'Maior ou igual'),
        ('<=', 'Menor ou igual'),
        ('==', 'Igual a'),
        ('!=', 'Diferente de'),
    ]

    name = models.CharField(
        "Nome do requisito",
        max_length=200,
        help_text="Nome descritivo para identificar o requisito"
    )
    parameter = models.CharField(
        "Parâmetro",
        max_length=20,
        choices=PARAMETER_CHOICES,
        help_text="Parâmetro meteorológico a ser verificado"
    )
    operator = models.CharField(
        "Operador", 
        max_length=3,
        choices=MATH_OPERATORS,
        help_text="Operador de comparação"
    )
    value = models.FloatField("Valor de referência", help_text="Valor limite para comparação")
    duration_hours = models.FloatField(
        "Duração mínima (horas)",
        null=True,
        blank=True,
        help_text="Tempo mínimo que a condição deve ser mantida (opcional)"
    )
    custom_expression = models.TextField(
        "Expressão personalizada",
        blank=True,
        help_text="Para o parâmetro Personalizado. Usa as variáveis cadastradas (t, rh, rain e outras), "
                  "com & (e) e | (ou). Ex.: (t >= 15) & (rh > 85)"
    )
    is_active = models.BooleanField("Ativo", default=True, help_text="Se desmarcado, este requisito será ignorado")

    class Meta:
        verbose_name = "Requisito"
        verbose_name_plural = "Requisitos"
        ordering = ['name']

    def __str__(self):
        return f"{self.name} ({self.get_parameter_display()} {self.operator} {self.value})"

    def validate_for_report(self, report):
        try:
            sensor_data = report.get_sensor_data()
            
            print(f"🔍 Validando requisito {self.name}:")
            print(f"   Parâmetro: {self.parameter}, Operador: {self.operator}, Valor: {self.value}")
            print(f"   Dados: t={sensor_data['t']}, rh={sensor_data['rh']}")
            
            if self.parameter == 'temperature' and sensor_data['t'] is not None:
                temp = sensor_data['t']
                value = self.value
                
                if self.operator == '>': result = temp > value
                elif self.operator == '<': result = temp < value
                elif self.operator == '>=': result = temp >= value
                elif self.operator == '<=': result = temp <= value
                elif self.operator == '==': result = temp == value
                elif self.operator == '!=': result = temp != value
                else: result = False
                    
                print(f"   Comparação: {temp} {self.operator} {value} = {result}")
                return result
                
            elif self.parameter == 'humidity' and sensor_data['rh'] is not None:
                humidity = sensor_data['rh']
                value = self.value
                
                if self.operator == '>': result = humidity > value
                elif self.operator == '<': result = humidity < value
                elif self.operator == '>=': result = humidity >= value
                elif self.operator == '<=': result = humidity <= value
                elif self.operator == '==': result = humidity == value
                elif self.operator == '!=': result = humidity != value
                else: result = False
                    
                print(f"   Comparação: {humidity} {self.operator} {value} = {result}")
                return result

            elif self.parameter == 'custom' and (self.custom_expression or '').strip():
                return self._validate_custom_expression(sensor_data)

            print(f"❌ Não foi possível validar requisito {self.name}")
            return False
            
        except Exception as e:
            print(f"❌ Erro ao validar requisito {self.name}: {e}")
            return False

    def _validate_custom_expression(self, sensor_data) -> bool:
        """Avalia a expressão personalizada com as variáveis do relatório.

        Aceita qualquer variável cadastrada (alerts.Variable), com a sintaxe do
        numexpr: `rh > 85`, `(t >= 15) & (t <= 28)`, `(rain > 0) | (rh > 95)`.
        Variável sem leitura usa o valor padrão dela; sem padrão, o requisito
        não é atendido.
        """
        import numexpr

        from alerts.formula import FormulaError, names_in
        from alerts.models.variable import Variable

        expressao = self.custom_expression.strip()
        try:
            nomes = names_in(expressao)
        except FormulaError as e:
            print(f"❌ Expressão inválida no requisito {self.name}: {e}")
            return False

        padroes = {nome: padrao for nome, _, padrao in Variable.catalog()}
        valores = {}
        for nome in nomes:
            valor = sensor_data.get(nome)
            if valor is None:
                valor = padroes.get(nome)
            if valor is None:
                print(f"   Sem valor para {nome}: requisito não atendido")
                return False
            valores[nome] = float(valor)

        try:
            resultado = bool(numexpr.evaluate(expressao, local_dict=valores))
        except Exception as e:
            print(f"❌ Erro ao avaliar a expressão do requisito {self.name}: {e}")
            return False

        print(f"   Expressão: {expressao} = {resultado}")
        return resultado

    def clean(self):
        from django.core.exceptions import ValidationError

        from alerts.formula import FormulaError, names_in
        from alerts.models.variable import Variable

        if self.parameter != 'custom':
            return
        if not (self.custom_expression or '').strip():
            raise ValidationError({'custom_expression': "Informe a expressão do requisito personalizado."})
        try:
            nomes = names_in(self.custom_expression)
        except FormulaError as e:
            raise ValidationError({'custom_expression': str(e)})
        variaveis = {nome for nome, _, _ in Variable.catalog()}
        desconhecidos = nomes - variaveis
        if desconhecidos:
            raise ValidationError({'custom_expression': "Variável desconhecida: {}. Cadastradas: {}.".format(
                ", ".join(sorted(desconhecidos)), ", ".join(sorted(variaveis)))})

    def get_filter_condition(self):
        field_mapping = {
            'temperature': 'temperatura',
            'humidity': 'umidade',
        }
        
        field_name = field_mapping.get(self.parameter)
        if not field_name:
            return Q()
        
        operator_mapping = {
            '>': '__gt',
            '>=': '__gte',
            '<': '__lt', 
            '<=': '__lte',
            '==': '',
            '!=': '__ne'
        }
        
        lookup = operator_mapping.get(self.operator, '')
        filter_kwarg = f"{field_name}{lookup}" if lookup else field_name
        
        return Q(**{filter_kwarg: self.value})

    @property
    def field_name(self):
        field_mapping = {
            'temperature': 'temperatura',
            'humidity': 'umidade',
        }
        return field_mapping.get(self.parameter, '')