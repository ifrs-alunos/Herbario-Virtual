"""Resumo dos dados do sistema, para comparar dois servidores.

Usado na migração para uma VM nova (Docs/migracao-nova-vm.md): roda-se no
servidor antigo e no novo e compara-se a saída com diff, que tem de sair vazio.
Só lê o banco; não grava nada.
"""

from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import DatabaseError
from django.db.models import Max


class Command(BaseCommand):
    help = (
        "Mostra a quantidade de registros de cada tabela, o último relatório e a configuração de cada "
        "modelo matemático, para comparar dois servidores com diff. Só lê o banco."
    )

    def handle(self, *args, **options):
        from alerts.models import MathModel, Report, Variable

        for modelo in sorted(apps.get_models(), key=lambda m: m._meta.label):
            # Sessões e log do admin mudam com o próprio uso do sistema
            if modelo._meta.app_label in ('sessions', 'admin'):
                continue
            try:
                self.stdout.write("{} {}".format(modelo._meta.label, modelo.objects.count()))
            except DatabaseError as e:
                self.stdout.write("{} ERRO {}".format(modelo._meta.label, type(e).__name__))

        self.stdout.write("último relatório: {}".format(Report.objects.aggregate(Max('time'))['time__max']))

        for variavel in Variable.objects.order_by('name'):
            self.stdout.write("variável {} | {} | padrão {}".format(
                variavel.name, ", ".join(variavel.metric_list), variavel.default_value))

        for m in MathModel.objects.order_by('pk'):
            self.stdout.write(" | ".join([
                "modelo {} {}".format(m.pk, m.name),
                "modo {} ativo {}".format(m.mode, m.is_active),
                "regra {} janela {} lacuna {}h tolerância {}h".format(
                    m.accumulation_rule, m.window_hours, m.max_report_gap_hours, m.interruption_tolerance_hours),
                "limite {} intervalo {}h".format(m.alert_threshold, m.alert_cooldown_hours),
                "fórmula {}".format(m.source_code),
                "constantes {}".format(sorted(m.get_constants_dict().items())),
                "estações {}".format(sorted(m.stations.values_list('station_id', flat=True))),
                "requisitos {}".format(sorted(m.requirements.values_list('name', flat=True))),
            ]))
