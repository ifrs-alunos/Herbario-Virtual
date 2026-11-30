from django.db import models
from django.utils import timezone
from .base import BaseModel


class AlertHistory(BaseModel):
    """Registro de cada alerta enviado, automático ou manual.

    Os automáticos também servem para não repetir o alerta: MathModel.trigger_alert
    não envia outro do mesmo modelo e estação dentro de 6 horas. Essa checagem
    considera só os automáticos — um alerta manual não bloqueia o automático.
    """

    class Origin(models.TextChoices):
        AUTOMATIC = 'automatic', 'Automático'
        MANUAL = 'manual', 'Manual'
        # Alerta que um modelo em modo de teste teria disparado. Não foi enviado.
        TEST = 'test', 'Teste (não enviado)'

    math_model = models.ForeignKey(
        'MathModel',
        on_delete=models.CASCADE,
        verbose_name="Modelo Matemático"
    )
    # Vazio só no alerta manual enviado para "Todas as estações"
    station = models.ForeignKey(
        'Station',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        verbose_name="Estação",
        help_text="Vazio: alerta manual enviado para todas as estações.",
    )
    origin = models.CharField(
        "Origem",
        max_length=20,
        choices=Origin.choices,
        default=Origin.AUTOMATIC,
        db_index=True,
        help_text="Automático: disparado por um modelo matemático. Manual: enviado pelo painel. "
                  "Teste: o que um modelo em modo de teste teria disparado, sem envio.",
    )
    # Quem recebeu de fato o alerta automático. É o que impede a mesma pessoa de
    # receber dois alertas da mesma doença em 6 horas (MathModel.recently_alerted_users).
    recipients = models.ManyToManyField(
        'telegram_bot.TelegramUser',
        blank=True,
        related_name='received_alerts',
        verbose_name="Destinatários",
    )
    alert_time = models.DateTimeField("Data/Hora do Alerta", default=timezone.now)
    alert_value = models.FloatField("Valor do Alerta")
    alert_message = models.TextField("Mensagem de Alerta")
    created_at = models.DateTimeField("Criado em", auto_now_add=True)
    details = models.TextField("Detalhes", blank=True)
    calculated_value = models.FloatField("Valor Calculado", null=True, blank=True)
    timestamp = models.DateTimeField("Timestamp", auto_now_add=True, null=True, blank=True)

    class Meta:
        verbose_name = "Histórico de Alerta"
        verbose_name_plural = "Históricos de Alertas"
        ordering = ['-alert_time']

    @property
    def station_label(self):
        if self.station is None:
            return "Todas as estações"
        return self.station.alias or self.station.station_id

    def __str__(self):
        estacao = self.station_label
        return f"Alerta {self.get_origin_display().lower()} {self.math_model.name} - {estacao}"
