import logging
import os
from django.apps import AppConfig

logger = logging.getLogger(__name__)

class AlertsConfig(AppConfig):
    name = 'alerts'
    
    # Não há mais signals: o relatório é processado uma única vez pela
    # ReportView, depois de gravadas todas as leituras.