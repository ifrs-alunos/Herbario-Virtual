"""Painel → Alertas → Simular dados.

Envia um CSV com dados climáticos, escolhe as colunas, o tempo e os modelos, e
vê o que cada modelo teria feito com esses dados. Nada é gravado nem enviado:
ver alerts/simulacao_csv.py.
"""

from datetime import datetime

from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import TemplateView

from alerts.models import MathModel
from alerts.simulacao_csv import (
    MAX_BYTES, MAX_LEITURAS, MAX_PASSOS, ErroCSV, analisar_csv, catalogo_variaveis, ler_leituras, simular,
)


def _numero(texto):
    texto = (texto or '').strip().replace(',', '.')
    if not texto:
        return None
    try:
        return float(texto)
    except ValueError:
        raise ErroCSV("Número inválido: \"{}\".".format(texto))


def _coluna(texto):
    texto = (texto or '').strip()
    if texto == '':
        return None
    try:
        return int(texto)
    except ValueError:
        raise ErroCSV("Coluna inválida.")


def _arquivo(request):
    arquivo = request.FILES.get('arquivo')
    if arquivo is None:
        raise ErroCSV("Escolha um arquivo CSV.")
    if arquivo.size > MAX_BYTES:
        raise ErroCSV("O arquivo tem mais de {} MB.".format(MAX_BYTES // (1024 * 1024)))
    return arquivo.read()


@login_required
@permission_required('alerts.view_mathmodel', raise_exception=True)
@require_POST
def simulate_data_analyze(request):
    """Lê o CSV enviado e devolve as colunas e as sugestões (JSON) para a tela"""
    try:
        return JsonResponse(analisar_csv(_arquivo(request)))
    except ErroCSV as e:
        return JsonResponse({'erro': str(e)}, status=400)


class SimulateDataView(LoginRequiredMixin, PermissionRequiredMixin, TemplateView):
    template_name = 'dashboard/simulate_data.html'
    permission_required = 'alerts.view_mathmodel'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['link'] = 'simulate_data'
        context['modelos'] = (
            MathModel.objects.select_related('disease').prefetch_related('constant_set')
            .order_by('-is_active', 'name')
        )
        context['variaveis'] = catalogo_variaveis()
        context['max_leituras'] = MAX_LEITURAS
        context['max_passos'] = MAX_PASSOS
        context['max_mb'] = MAX_BYTES // (1024 * 1024)
        return context

    def post(self, request, *args, **kwargs):
        context = self.get_context_data(**kwargs)
        try:
            context.update(self._simular(request, context['variaveis']))
        except ErroCSV as e:
            context['erro'] = str(e)
        return self.render_to_response(context)

    def _simular(self, request, variaveis):
        conteudo = _arquivo(request)
        post = request.POST

        ids = [int(i) for i in post.getlist('modelos') if i.isdigit()]
        modelos = list(MathModel.objects.filter(pk__in=ids).select_related('disease').order_by('name'))
        if not modelos:
            raise ErroCSV("Escolha pelo menos um modelo para simular.")

        mapeamento = {v['name']: _coluna(post.get('col_' + v['name'])) for v in variaveis}
        mapeamento['data'] = _coluna(post.get('col_data'))
        hora_col = _coluna(post.get('col_hora'))
        usar_datas = mapeamento['data'] is not None and post.get('horarios') != 'fixo'

        quantidade = _numero(post.get('quantidade'))
        quantidade = int(quantidade) if quantidade else None
        intervalo = _numero(post.get('intervalo_min'))
        total = _numero(post.get('total_horas'))
        if not usar_datas and not intervalo and total and quantidade:
            intervalo = total * 60 / quantidade

        inicio = None
        if not usar_datas:
            texto = (post.get('inicio') or '').strip()
            try:
                inicio = timezone.make_aware(datetime.strptime(texto, '%Y-%m-%dT%H:%M')) if texto else None
            except ValueError:
                raise ErroCSV("Data e hora da primeira leitura inválida.")

        leituras = ler_leituras(
            conteudo, mapeamento, quantidade=quantidade, intervalo_min=intervalo, inicio=inicio,
            usar_datas=usar_datas, utc=bool(post.get('utc')), hora_col=hora_col if usar_datas else None,
        )

        # Modelo que usa uma variável obrigatória sem coluna ignoraria todas as leituras
        avisos = []
        for modelo in modelos:
            faltam = sorted(
                nome for nome, padrao in modelo.formula_variables().items()
                if padrao is None and mapeamento.get(nome) is None
            )
            if faltam:
                avisos.append("\"{}\" usa {}, sem coluna escolhida: todas as leituras serão ignoradas.".format(
                    modelo.name, ", ".join(faltam)))

        saidas = simular(modelos, leituras)

        periodo = {
            'inicio': leituras[0].time,
            'fim': leituras[-1].time,
            'leituras': len(leituras),
            'origem': 'datas do arquivo' if usar_datas else 'intervalo fixo',
        }
        passos = [(b.time - a.time).total_seconds() / 60 for a, b in zip(leituras, leituras[1:])]
        periodo['intervalo_min'] = round(sorted(passos)[len(passos) // 2], 2) if passos else intervalo
        periodo['total_horas'] = round(
            len(leituras) * (periodo['intervalo_min'] or 0) / 60, 2)

        usadas = [v for v in variaveis if mapeamento.get(v['name']) is not None]
        grafico = {
            'x': [timezone.localtime(l.time).strftime('%Y-%m-%d %H:%M:%S') for l in leituras],
            'variaveis': [
                {'nome': v['name'], 'rotulo': v['label'], 'unidade': v['unit'],
                 'y': [l.dados.get(v['name']) for l in leituras]}
                for v in usadas
            ],
            'modelos': [
                {
                    'nome': s['modelo'].name,
                    'limite': s['modelo'].alert_threshold,
                    'regra': s['modelo'].get_accumulation_rule_display(),
                    'valor': [l['valor'] for l in s['linhas']],
                    'acumulado': [l['acumulado'] for l in s['linhas']],
                    'alerta': [1 if l['alerta'] else 0 for l in s['linhas']],
                }
                for s in saidas
            ],
        }

        return {
            'resultados': saidas,
            'periodo': periodo,
            'avisos': avisos,
            'grafico': grafico,
            'colunas_usadas': usadas,
        }
