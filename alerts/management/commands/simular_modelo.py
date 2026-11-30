"""Roda um modelo matemático sobre os relatórios já gravados, sem enviar nada.

Serve para avaliar um modelo novo (ou uma versão alterada de um existente) com o
histórico das estações e comparar com outros modelos. Ver
Docs/sugestoes-e-melhorias.md e o README.

Como funciona:

- Tudo acontece dentro de uma transação que é desfeita no fim: nada do que a
  simulação grava (resultados, acumulado, alertas) fica no banco.
- O modelo é copiado para um modelo temporário em modo de teste. O acumulado do
  modelo original, que pode estar em produção, não é tocado, e o processamento
  normal das estações continua enquanto a simulação roda.
- Cada relatório passa por Report.processar_modelo, o mesmo código do
  processamento normal, com o relógio parado na hora do relatório (freezegun).
  Assim a regra das 6 horas e as horas mínimas valem como se os relatórios
  estivessem chegando naquele momento.
- O envio pelo Telegram fica bloqueado durante a simulação, além de o modelo
  temporário estar em modo de teste.
"""

import csv
import io
from contextlib import redirect_stdout
from datetime import datetime, time
from unittest.mock import patch

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from freezegun import freeze_time

from alerts.models import AlertHistory, MathModel, Report, Station
from alerts.models.mathmodel_requirement import MathModelRequirement


class _DesfazSimulacao(Exception):
    """Levantada no fim para desfazer a transação da simulação"""


def _envio_bloqueado(*args, **kwargs):
    raise RuntimeError("A simulação tentou enviar uma mensagem pelo Telegram")


class Command(BaseCommand):
    help = (
        "Simula um modelo matemático sobre os relatórios gravados e mostra os alertas que ele teria "
        "disparado. Não grava nada e não envia nada."
    )

    def add_arguments(self, parser):
        parser.add_argument('modelo', type=int, help="ID do modelo matemático")
        parser.add_argument(
            '--estacao', action='append', default=[],
            help="Identificador (station_id) de uma estação. Pode repetir. Padrão: as estações do modelo.",
        )
        parser.add_argument('--inicio', help="Data inicial, AAAA-MM-DD (inclusive)")
        parser.add_argument('--fim', help="Data final, AAAA-MM-DD (inclusive)")
        parser.add_argument('--csv', help="Grava o resultado de cada relatório neste arquivo CSV")

    def handle(self, *args, modelo, estacao, inicio, fim, csv=None, **options):
        try:
            original = MathModel.objects.select_related('disease').get(pk=modelo)
        except MathModel.DoesNotExist:
            disponiveis = ", ".join(
                "{} ({})".format(m.pk, m.name) for m in MathModel.objects.order_by('pk')
            ) or "nenhum"
            raise CommandError("Modelo {} não existe. Modelos: {}".format(modelo, disponiveis))

        estacoes = self._estacoes(original, estacao)
        relatorios = Report.objects.filter(station__in=estacoes).select_related('station').order_by('time', 'pk')
        if inicio:
            relatorios = relatorios.filter(time__gte=self._data(inicio, time.min))
        if fim:
            relatorios = relatorios.filter(time__lte=self._data(fim, time.max))

        total = relatorios.count()
        self.stdout.write("Simulando \"{}\" em {} estação(ões), {} relatório(s)...".format(
            original.name, len(estacoes), total))

        linhas, alertas = self._simular(original, estacoes, relatorios)

        if csv:
            self._gravar_csv(csv, linhas)
            self.stdout.write("Resultado por relatório gravado em {}".format(csv))

        self._resumo(original, estacoes, linhas, alertas)

    # --- Entrada ---------------------------------------------------------------

    def _estacoes(self, modelo, identificadores):
        if not identificadores:
            estacoes = list(modelo.stations.all())
            if not estacoes:
                raise CommandError("O modelo não tem estações. Informe uma com --estacao.")
            return estacoes

        estacoes = list(Station.objects.filter(station_id__in=identificadores))
        faltam = set(identificadores) - {e.station_id for e in estacoes}
        if faltam:
            raise CommandError("Estação não encontrada: {}".format(", ".join(sorted(faltam))))
        return estacoes

    def _data(self, texto, hora):
        try:
            dia = datetime.strptime(texto, '%Y-%m-%d').date()
        except ValueError:
            raise CommandError("Data inválida: {} (use AAAA-MM-DD)".format(texto))
        return timezone.make_aware(datetime.combine(dia, hora))

    # --- Simulação -------------------------------------------------------------

    def _simular(self, original, estacoes, relatorios):
        from alerts.models import Variable

        # t, rh e rain primeiro, na ordem de sempre, para que o CSV de antes e o de
        # depois de uma mudança possam ser comparados com diff
        cadastradas = [nome for nome, _, _ in Variable.catalog()]
        self.variaveis = [n for n in ('t', 'rh', 'rain') if n in cadastradas] + \
            sorted(n for n in cadastradas if n not in ('t', 'rh', 'rain'))
        linhas = []
        alertas = []

        try:
            with transaction.atomic(), \
                    patch('telegram_bot.services.send_telegram_message', _envio_bloqueado):
                copia = self._copiar(original, estacoes)

                for relatorio in relatorios.iterator(chunk_size=500):
                    antes = AlertHistory.objects.filter(math_model=copia).count()

                    # O processamento escreve muito no stdout: fica só no resumo
                    with freeze_time(relatorio.time), redirect_stdout(io.StringIO()):
                        resultado = relatorio.processar_modelo(copia)

                    novos = list(AlertHistory.objects.filter(math_model=copia).order_by('pk')[antes:])
                    dados = relatorio.get_sensor_data()

                    linhas.append({
                        'hora': timezone.localtime(relatorio.time).strftime('%Y-%m-%d %H:%M:%S'),
                        'estacao': relatorio.station.station_id,
                        # Uma coluna por variável cadastrada (t, rh, rain e as que vierem)
                        **{nome: dados.get(nome) for nome in self.variaveis},
                        'processado': resultado is not None,
                        'valor': round(resultado.value, 4) if resultado else None,
                        'acumulado': round(resultado.accumulated_value, 4) if resultado else None,
                        'alerta': bool(novos),
                    })

                    for alerta in novos:
                        alertas.append({
                            'hora': timezone.localtime(relatorio.time),
                            'estacao': relatorio.station.station_id,
                            'valor': alerta.alert_value,
                        })

                raise _DesfazSimulacao()
        except _DesfazSimulacao:
            pass

        return linhas, alertas

    def _copiar(self, original, estacoes):
        """Modelo temporário em teste, com as mesmas constantes, requisitos e fórmula"""

        copia = MathModel.objects.get(pk=original.pk)
        copia.pk = None
        copia.name = "[simulação] {}".format(original.name)[:100]
        copia.mode = MathModel.Mode.TEST
        # Inativo: o processamento normal das estações nunca o pega
        copia.is_active = False
        copia.save()

        copia.stations.set(estacoes)

        for constante in original.constant_set.all():
            constante.pk = None
            constante.mathmodel = copia
            constante.save()

        for vinculo in MathModelRequirement.objects.filter(math_model=original):
            vinculo.pk = None
            vinculo.math_model = copia
            vinculo.save()

        return copia

    # --- Saída -----------------------------------------------------------------

    def _gravar_csv(self, caminho, linhas):
        campos = ['hora', 'estacao'] + self.variaveis + ['processado', 'valor', 'acumulado', 'alerta']
        with open(caminho, 'w', newline='', encoding='utf-8') as arquivo:
            escritor = csv.DictWriter(arquivo, fieldnames=campos)
            escritor.writeheader()
            escritor.writerows(linhas)

    def _resumo(self, original, estacoes, linhas, alertas):
        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS("Modelo: {} (limite {})".format(original.name, original.alert_threshold)))

        for estacao in estacoes:
            daqui = [l for l in linhas if l['estacao'] == estacao.station_id]
            processados = sum(1 for l in daqui if l['processado'])
            disparos = [a for a in alertas if a['estacao'] == estacao.station_id]
            self.stdout.write("  {}: {} relatório(s), {} processado(s), {} alerta(s)".format(
                estacao.alias or estacao.station_id, len(daqui), processados, len(disparos)))

        if alertas:
            self.stdout.write("")
            self.stdout.write("Alertas que o modelo teria disparado:")
            for alerta in alertas:
                self.stdout.write("  {:%Y-%m-%d %H:%M}  {}  acumulado {:.3f}".format(
                    alerta['hora'], alerta['estacao'], alerta['valor']))
        else:
            self.stdout.write("Nenhum alerta no período.")

        self.stdout.write("")
        self.stdout.write("Nada foi gravado no banco nem enviado pelo Telegram.")
