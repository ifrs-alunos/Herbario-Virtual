"""Simulação de modelos matemáticos com dados climáticos de um arquivo CSV.

Usado pela tela "Simular dados" do painel (dashboard/views/simulacao.py). Duas
partes:

1. **Leitura do arquivo** (analisar_csv, ler_leituras): descobre o separador,
   a linha do cabeçalho (arquivos do INMET têm linhas de metadados antes), a
   vírgula decimal, e sugere qual coluna é cada variável das fórmulas (t, rh,
   rain e as cadastradas em alerts.Variable) e a data/hora, pelo nome da coluna
   e, se o nome não disser, pelos valores.

2. **Simulação** (simular): roda cada modelo escolhido sobre as leituras pelo
   mesmo código do processamento normal (MathModel.process_accumulation), sem
   gravar nem enviar nada:

   - tudo acontece numa transação desfeita no fim;
   - os relatórios do arquivo ficam ligados a uma estação temporária, criada
     dentro dessa transação;
   - cada modelo é copiado para um modelo temporário **em teste** (não envia) e
     **inativo** (o processamento das estações reais não o pega);
   - o relógio do modelo temporário anda com as leituras (MathModel._clock).
     O comando simular_modelo usa o freezegun, que congela a hora do processo
     inteiro: num servidor web com várias threads, isso mudaria a hora dos
     relatórios reais que chegassem durante a simulação.
"""

import csv
import io
import logging
import math
import re
import statistics
import sys
import threading
import unicodedata
import uuid
from collections import Counter
from datetime import datetime, timedelta

import pytz
from django.db import transaction
from django.utils import timezone

# Limites para a simulação caber numa requisição. Cada leitura × modelo passa
# pelo processamento normal (3 consultas ao banco) e leva ~1,5 ms: 20 mil passos
# são ~30 s. Para mais, a simulação precisaria rodar fora da requisição (item 8
# de Docs/sugestoes-e-melhorias.md).
MAX_BYTES = 10 * 1024 * 1024
MAX_LEITURAS = 20000
MAX_PASSOS = 20000  # leituras × modelos

AUSENTES = {'', 'na', 'n/a', 'nan', 'null', 'none', '-', '--', '-9999', '-9999.0', '-9999,0', '#n/d', '#n/a'}


class ErroCSV(ValueError):
    """Arquivo ou configuração que não dá para simular. A mensagem vai para a tela."""


# --- Texto e números ------------------------------------------------------------


def _normalizar(texto):
    """Minúsculas, sem acento, sem unidades entre parênteses, só letras, números e espaço"""
    texto = unicodedata.normalize('NFKD', texto or '').encode('ascii', 'ignore').decode('ascii').lower()
    texto = re.sub(r'\(.*?\)|\[.*?\]', ' ', texto)
    texto = re.sub(r'[^a-z0-9]+', ' ', texto)
    return texto.strip()


def decodificar(conteudo):
    """Texto do arquivo: UTF-8 (com ou sem BOM) ou, se não for, Latin-1 (INMET, Excel antigo)"""
    if isinstance(conteudo, str):
        return conteudo
    try:
        return conteudo.decode('utf-8-sig')
    except UnicodeDecodeError:
        return conteudo.decode('latin-1')


def numero(texto, virgula_decimal=False):
    """float do texto da célula, ou None se vazia, ausente ou não numérica"""
    if texto is None:
        return None
    texto = texto.strip().replace(' ', '').replace(' ', '')
    if texto.lower() in AUSENTES:
        return None
    if virgula_decimal:
        texto = texto.replace('.', '').replace(',', '.') if texto.count(',') == 1 and '.' in texto \
            else texto.replace(',', '.')
    try:
        valor = float(texto)
    except ValueError:
        return None
    if math.isnan(valor) or math.isinf(valor) or valor <= -9999:
        return None
    return valor


# --- Estrutura do arquivo -------------------------------------------------------


def _linhas(texto, separador):
    return list(csv.reader(io.StringIO(texto), delimiter=separador))


def _estrutura(texto):
    """(separador, índice da linha do cabeçalho, linhas) do arquivo.

    O separador é o que dá o mesmo número de colunas (mais de uma) ao maior
    número de linhas. No empate, tabulação e ponto e vírgula vêm antes da
    vírgula: com vírgula decimal ("21,5;90,1"), a vírgula também dá colunas
    regulares, mas erradas. O cabeçalho é a primeira linha com esse número de
    colunas: o que vem antes são metadados (o INMET põe 8 linhas de "REGIAO:;S"
    etc. antes da tabela).
    """
    melhor = None
    amostra = '\n'.join(texto.splitlines()[:400])
    for prioridade, separador in enumerate(('\t', ';', ',', '|')):
        linhas = [l for l in _linhas(amostra, separador) if any(c.strip() for c in l)]
        if not linhas:
            continue
        # Número de colunas mais comum nas últimas linhas (empate: o maior). Num
        # arquivo curto, só o último terço, para os metadados do início não pesarem.
        fim = linhas[-min(20, max(3, len(linhas) // 3)):]
        frequencia = Counter(len(l) for l in fim)
        contagem = max(frequencia, key=lambda n: (frequencia[n], n))
        if contagem < 2:
            continue
        pontos = (sum(1 for l in linhas if len(l) == contagem), -prioridade)
        if melhor is None or pontos > melhor[0]:
            melhor = (pontos, separador, contagem)

    if melhor is None:
        raise ErroCSV("Não encontrei as colunas do arquivo. Use vírgula, ponto e vírgula ou tabulação como separador.")

    _, separador, colunas = melhor
    linhas = [l for l in _linhas(texto, separador) if any(c.strip() for c in l)]
    for indice, linha in enumerate(linhas):
        if len(linha) >= colunas:
            return separador, indice, linhas
    raise ErroCSV("Não encontrei a linha do cabeçalho do arquivo.")


def _cabecalho_tem_nomes(linha):
    """True se a maioria das células da linha não é número (é um cabeçalho)"""
    textos = [c for c in linha if c.strip()]
    if not textos:
        return False
    return sum(1 for c in textos if numero(c, True) is None) >= len(textos) / 2


# --- Datas ----------------------------------------------------------------------

FORMATOS_DATA_HORA = [
    '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%dT%H:%M',
    '%d/%m/%Y %H:%M:%S', '%d/%m/%Y %H:%M', '%Y/%m/%d %H:%M:%S', '%Y/%m/%d %H:%M',
    '%d-%m-%Y %H:%M:%S', '%d-%m-%Y %H:%M', '%d/%m/%y %H:%M', '%Y-%m-%d %H', '%d/%m/%Y %H',
    '%Y-%m-%d', '%d/%m/%Y', '%Y/%m/%d', '%d-%m-%Y',
]
FORMATOS_HORA = ['%H:%M:%S', '%H:%M', '%H%M', '%H']


def _limpar_data(texto):
    texto = (texto or '').strip()
    texto = re.sub(r'\s*(utc|gmt|z)$', '', texto, flags=re.I)
    texto = re.sub(r'\.\d+$', '', texto)  # frações de segundo
    texto = re.sub(r'([+-]\d{2}:?\d{2})$', '', texto).strip()  # fuso explícito: ignorado
    return texto


def _formato(valores, formatos):
    """Primeiro formato que lê todos os valores da amostra (dia antes do mês, como no Brasil)"""
    amostra = [_limpar_data(v) for v in valores if (v or '').strip()][:50]
    if not amostra:
        return None
    for formato in formatos:
        try:
            for valor in amostra:
                datetime.strptime(valor, formato)
            return formato
        except ValueError:
            continue
    return None


def _parece_hora_utc(nome):
    return 'utc' in _normalizar(nome).split() or 'gmt' in _normalizar(nome).split()


# --- Identificação das colunas --------------------------------------------------

# Nomes de coluna de cada variável, já normalizados. Palavra inteira ou expressão.
SINONIMOS = {
    't': ['t', 'temp', 'temperatura', 'temperature', 'tar', 't ar', 'temp ar', 'air temp', 'air temperature',
          'tmed', 'tmean', 't med', 'tc', 't2m', 'bulbo seco', 'temperatura do ar', 'temp c', 'temperatura c',
          'temperatura media', 'tempc'],
    'rh': ['rh', 'ur', 'umidade', 'umidade relativa', 'humidity', 'relative humidity', 'hum', 'umid',
           'urmed', 'ur med', 'rh2m', 'umidade do ar', 'umidade relativa do ar', 'humidade', 'rh pct',
           'umidade media'],
    'rain': ['rain', 'chuva', 'precipitacao', 'precip', 'prcp', 'prec', 'pluviometria', 'rainfall', 'ppt',
             'precipitacao total', 'chuva mm', 'pluviosidade'],
}
SINONIMOS_DATA = ['data hora', 'datahora', 'datetime', 'date time', 'timestamp', 'data', 'date', 'dia', 'dt',
                  'data medicao', 'momento', 'horario', 'time']
SINONIMOS_HORA = ['hora', 'hora utc', 'horario', 'time', 'hour', 'hh mm']

# Palavras que indicam outra grandeza com nome parecido: máxima, mínima, ponto
# de orvalho, do solo... (o INMET tem "TEMPERATURA MÁXIMA NA HORA ANT.")
PENALIDADES = ['max', 'maxima', 'maximo', 'min', 'minima', 'minimo', 'orvalho', 'dew', 'solo', 'soil',
               'ant', 'anterior', 'sensacao', 'heat', 'index', 'indice', 'radiacao', 'vento', 'wind',
               'pressao', 'pressure', 'rajada', 'flag', 'qc', 'status']


def _pontos_nome(nome_normalizado, sinonimos):
    """0 a 10: quanto o nome da coluna parece com algum dos sinônimos"""
    palavras = nome_normalizado.split()
    if not palavras:
        return 0
    pontos = 0
    for sinonimo in sinonimos:
        if nome_normalizado == sinonimo:
            pontos = max(pontos, 10)
        elif len(sinonimo) > 2 and (' ' + sinonimo + ' ') in (' ' + nome_normalizado + ' '):
            pontos = max(pontos, 6)
        elif len(sinonimo) <= 2 and sinonimo in palavras:
            pontos = max(pontos, 5)
    if pontos and any(p in palavras for p in PENALIDADES):
        pontos -= 4
    return max(pontos, 0)


def _faixa_combina(variavel, valores):
    """Pontos (0 a 3) de os valores numéricos combinarem com a variável"""
    if len(valores) < 3:
        return 0
    menor, maior = min(valores), max(valores)
    mediana = statistics.median(valores)
    if variavel == 'rh':
        return 3 if 0 <= menor and maior <= 100 and mediana >= 35 else 0
    if variavel == 't':
        return 3 if -20 <= menor and maior <= 50 and -5 <= mediana <= 40 and maior - menor > 0.5 else 0
    if variavel == 'rain':
        zeros = sum(1 for v in valores if v == 0) / len(valores)
        return 2 if menor >= 0 and zeros >= 0.4 else 0
    return 0


def catalogo_variaveis():
    """[{name, label, unit, obrigatoria}] das variáveis das fórmulas"""
    from alerts.models.variable import DEFAULT_VARIABLES, Variable

    cadastradas = list(Variable.objects.all())
    if cadastradas:
        return [{'name': v.name, 'label': v.label, 'unit': v.unit, 'obrigatoria': v.default_value is None}
                for v in cadastradas]
    return [{'name': v['name'], 'label': v['label'], 'unit': v['unit'], 'obrigatoria': v['default_value'] is None}
            for v in DEFAULT_VARIABLES]


def analisar_csv(conteudo, variaveis=None):
    """Estrutura do arquivo e sugestão de qual coluna é cada variável e a data/hora.

    Retorna um dicionário pronto para JSON, usado pela tela para montar a
    escolha das colunas. As sugestões dizem o motivo: 'nome' (o cabeçalho
    combina) ou 'valores' (o cabeçalho não diz, mas a faixa de valores combina).
    """
    if conteudo is None or len(conteudo) == 0:
        raise ErroCSV("O arquivo está vazio.")
    if len(conteudo) > MAX_BYTES:
        raise ErroCSV("O arquivo tem mais de {} MB.".format(MAX_BYTES // (1024 * 1024)))

    texto = decodificar(conteudo)
    separador, inicio, linhas = _estrutura(texto)
    cabecalho = linhas[inicio]
    tem_nomes = _cabecalho_tem_nomes(cabecalho)
    dados = linhas[inicio + 1:] if tem_nomes else linhas[inicio:]
    ncol = len(cabecalho)
    if not tem_nomes:
        cabecalho = ['Coluna {}'.format(i + 1) for i in range(ncol)]
    nomes = [c.strip() or 'Coluna {}'.format(i + 1) for i, c in enumerate(cabecalho)]

    # Vírgula decimal: separador não é vírgula e há números como "21,5"
    amostra_dados = dados[:300]
    virgula = separador != ',' and any(
        re.fullmatch(r'-?\d*,\d+', (c or '').strip()) for l in amostra_dados for c in l
    )

    colunas = []
    for i, nome in enumerate(nomes):
        celulas = [l[i] for l in amostra_dados if i < len(l)]
        valores = [v for v in (numero(c, virgula) for c in celulas) if v is not None]
        preenchidas = [c for c in celulas if (c or '').strip() and c.strip().lower() not in AUSENTES]
        colunas.append({
            'indice': i,
            'nome': nome,
            'numerica': bool(preenchidas) and len(valores) >= 0.8 * len(preenchidas),
            'exemplos': [c.strip() for c in preenchidas[:3]],
            'min': min(valores) if valores else None,
            'max': max(valores) if valores else None,
            '_valores': valores,
            '_celulas': celulas,
        })

    if variaveis is None:
        variaveis = catalogo_variaveis()

    # Data e hora
    data_col, hora_col, formato_data, formato_hora = None, None, None, None
    candidatas = sorted(
        ((_pontos_nome(_normalizar(c['nome']), SINONIMOS_DATA), c) for c in colunas),
        key=lambda par: -par[0],
    )
    for pontos, coluna in candidatas + [(0, c) for c in colunas]:
        formato = _formato(coluna['_celulas'], FORMATOS_DATA_HORA)
        if formato and (pontos or not coluna['numerica']):
            data_col, formato_data = coluna['indice'], formato
            break
    if data_col is not None and '%H' not in formato_data:
        # Só a data: procura a hora em outra coluna (INMET: "Data" e "Hora UTC")
        for coluna in colunas:
            if coluna['indice'] == data_col:
                continue
            nome = _normalizar(coluna['nome'])
            formato = _formato(coluna['_celulas'], FORMATOS_HORA)
            if formato and (_pontos_nome(nome, SINONIMOS_HORA) or not coluna['numerica']):
                hora_col, formato_hora = coluna['indice'], formato
                break

    usadas = {data_col, hora_col} - {None}
    sugestoes = {}

    # 1º pelo nome; 2º, para quem sobrou, pelos valores
    for variavel in variaveis:
        sinonimos = list(SINONIMOS.get(variavel['name'], []))
        sinonimos += [_normalizar(variavel['name']), _normalizar(variavel['label'])]
        melhor = None
        for coluna in colunas:
            if coluna['indice'] in usadas or not coluna['numerica']:
                continue
            pontos = _pontos_nome(_normalizar(coluna['nome']), [s for s in sinonimos if s])
            if pontos >= 5:
                pontos += _faixa_combina(variavel['name'], coluna['_valores'])
                if melhor is None or pontos > melhor[0]:
                    melhor = (pontos, coluna['indice'])
        if melhor:
            sugestoes[variavel['name']] = {'coluna': melhor[1], 'motivo': 'nome'}
            usadas.add(melhor[1])

    for variavel in variaveis:
        if variavel['name'] in sugestoes or variavel['name'] not in ('t', 'rh', 'rain'):
            continue
        for coluna in colunas:
            if coluna['indice'] in usadas or not coluna['numerica']:
                continue
            if any(p in _normalizar(coluna['nome']).split() for p in PENALIDADES):
                continue
            if _faixa_combina(variavel['name'], coluna['_valores']) >= 2:
                sugestoes[variavel['name']] = {'coluna': coluna['indice'], 'motivo': 'valores'}
                usadas.add(coluna['indice'])
                break

    resultado = {
        'separador': {'\t': 'tabulação'}.get(separador, separador),
        'virgula_decimal': virgula,
        'linha_cabecalho': inicio + 1 if tem_nomes else None,
        'total_linhas': len(dados),
        'colunas': [{k: v for k, v in c.items() if not k.startswith('_')} for c in colunas],
        'previa': [l[:ncol] for l in dados[:5]],
        'variaveis': variaveis,
        'sugestoes': sugestoes,
        'data': {
            'coluna': data_col, 'formato': formato_data,
            'hora_coluna': hora_col, 'formato_hora': formato_hora,
            'utc': bool(hora_col is not None and _parece_hora_utc(nomes[hora_col]))
            or bool(data_col is not None and _parece_hora_utc(nomes[data_col])),
        },
        'intervalo_min': None,
        'inicio': None,
        'fim': None,
    }

    if data_col is not None:
        try:
            horas = _horarios(dados[:2000], data_col, hora_col, resultado['data']['utc'])
        except ErroCSV:
            horas = []
        horas = sorted(h for h in horas if h is not None)
        if len(horas) >= 2:
            passos = [(b - a).total_seconds() / 60 for a, b in zip(horas, horas[1:]) if b > a]
            if passos:
                resultado['intervalo_min'] = round(statistics.median(passos), 2)
            resultado['inicio'] = timezone.localtime(horas[0]).strftime('%Y-%m-%dT%H:%M')
            resultado['fim'] = timezone.localtime(horas[-1]).strftime('%Y-%m-%dT%H:%M')

    return resultado


def _horarios(linhas, data_col, hora_col, utc):
    """datetime (com fuso) de cada linha; None onde a data não pôde ser lida"""
    datas = [l[data_col] if data_col < len(l) else '' for l in linhas]
    formato = _formato(datas, FORMATOS_DATA_HORA)
    if formato is None:
        raise ErroCSV("Não consegui ler as datas da coluna escolhida (ex.: \"{}\").".format(
            next((d for d in datas if d.strip()), '')))
    formato_hora = None
    if hora_col is not None:
        horas = [l[hora_col] if hora_col < len(l) else '' for l in linhas]
        formato_hora = _formato(horas, FORMATOS_HORA)
        if formato_hora is None:
            raise ErroCSV("Não consegui ler as horas da coluna escolhida (ex.: \"{}\").".format(
                next((h for h in horas if h.strip()), '')))

    fuso = pytz.utc if utc else timezone.get_current_timezone()
    resultado = []
    for linha in linhas:
        try:
            momento = datetime.strptime(_limpar_data(linha[data_col]), formato)
            if formato_hora:
                hora = datetime.strptime(_limpar_data(linha[hora_col]), formato_hora)
                momento = momento.replace(hour=hora.hour, minute=hora.minute, second=hora.second)
            resultado.append(fuso.localize(momento) if hasattr(fuso, 'localize') else timezone.make_aware(momento, fuso))
        except (ValueError, IndexError):
            resultado.append(None)
    return resultado


# --- Leituras -------------------------------------------------------------------


class LeituraSimulada:
    """Faz o papel de um Report na simulação.

    MathModel.process_accumulation e Requirement.validate_for_report só usam
    `time` e `get_sensor_data()`. Nada vai para o banco.
    """

    def __init__(self, time, dados):
        self.time = time
        self.dados = dados

    def get_sensor_data(self):
        return dict(self.dados)


def ler_leituras(conteudo, mapeamento, quantidade=None, intervalo_min=None, inicio=None,
                 usar_datas=True, utc=False, hora_col=None):
    """Lista de LeituraSimulada, em ordem de tempo.

    mapeamento: {variável: índice da coluna} (as não mapeadas ficam None, e o
    modelo aplica o valor padrão delas). Com `usar_datas` e a coluna 'data' no
    mapeamento, a hora vem do arquivo; senão, a primeira leitura é `inicio` e
    cada uma é `intervalo_min` minutos depois da anterior. `quantidade` limita
    às primeiras N linhas.
    """
    from alerts.models.variable import Variable

    texto = decodificar(conteudo)
    separador, inicio_tabela, linhas = _estrutura(texto)
    cabecalho = linhas[inicio_tabela]
    dados = linhas[inicio_tabela + 1:] if _cabecalho_tem_nomes(cabecalho) else linhas[inicio_tabela:]
    virgula = separador != ',' and any(
        re.fullmatch(r'-?\d*,\d+', (c or '').strip()) for l in dados[:300] for c in l
    )

    if not dados:
        raise ErroCSV("O arquivo não tem linhas de dados.")
    if quantidade:
        if quantidade > len(dados):
            raise ErroCSV("O arquivo tem {} linha(s) de dados; a quantidade de leituras não pode passar disso."
                          .format(len(dados)))
        dados = dados[:quantidade]
    if len(dados) > MAX_LEITURAS:
        raise ErroCSV("São {} leituras; o máximo por simulação é {}. Informe uma quantidade menor ou divida "
                      "o arquivo.".format(len(dados), MAX_LEITURAS))

    data_col = mapeamento.get('data')
    if usar_datas and data_col is not None:
        horarios = _horarios(dados, data_col, hora_col, utc)
        ruins = [i for i, h in enumerate(horarios) if h is None]
        if ruins:
            raise ErroCSV("{} linha(s) sem data válida (a primeira é a linha {} dos dados).".format(
                len(ruins), ruins[0] + 1))
    else:
        if not intervalo_min or intervalo_min <= 0:
            raise ErroCSV("Informe o intervalo entre as leituras.")
        if inicio is None:
            raise ErroCSV("Informe a data e hora da primeira leitura.")
        horarios = [inicio + timedelta(minutes=intervalo_min * i) for i in range(len(dados))]

    nomes = {nome for nome, _, _ in Variable.catalog()} | {'t', 'rh', 'rain'}
    leituras = []
    for linha, momento in zip(dados, horarios):
        valores = {nome: None for nome in nomes}
        for variavel, coluna in mapeamento.items():
            if variavel == 'data' or coluna is None:
                continue
            valores[variavel] = numero(linha[coluna], virgula) if coluna < len(linha) else None
        leituras.append(LeituraSimulada(momento, valores))

    leituras.sort(key=lambda l: l.time)
    return leituras


# --- Silêncio do processamento --------------------------------------------------


class _SaidaPorThread(io.TextIOBase):
    """stdout que descarta o que as threads em simulação escrevem.

    O processamento dos modelos escreve várias linhas por relatório; com
    milhares de leituras, isso encheria o log do servidor. redirect_stdout
    trocaria o stdout de todas as threads; este só cala a da simulação.
    """

    def __init__(self, original):
        self.original = original
        self.caladas = set()

    def write(self, texto):
        if threading.get_ident() in self.caladas:
            return len(texto)
        return self.original.write(texto)

    def flush(self):
        return self.original.flush()


_trava_saida = threading.Lock()


class _FiltroPorThread(logging.Filter):
    """Descarta os registros de log das threads em simulação (ex.: "Erro ao avaliar modelo")"""

    def __init__(self):
        super().__init__()
        self.caladas = set()

    def filter(self, registro):
        return threading.get_ident() not in self.caladas


_filtro_log = _FiltroPorThread()
LOGGERS_CALADOS = ('alerts.models.math_model', 'alerts.models.requirement')


class _Silencio:
    def __enter__(self):
        with _trava_saida:
            if not isinstance(sys.stdout, _SaidaPorThread):
                sys.stdout = _SaidaPorThread(sys.stdout)
            self.saida = sys.stdout
            self.saida.caladas.add(threading.get_ident())
            _filtro_log.caladas.add(threading.get_ident())
            for nome in LOGGERS_CALADOS:
                if _filtro_log not in logging.getLogger(nome).filters:
                    logging.getLogger(nome).addFilter(_filtro_log)

    def __exit__(self, *exc):
        with _trava_saida:
            self.saida.caladas.discard(threading.get_ident())
            _filtro_log.caladas.discard(threading.get_ident())
            if not self.saida.caladas and sys.stdout is self.saida:
                sys.stdout = self.saida.original


# --- Simulação ------------------------------------------------------------------


class _Desfaz(Exception):
    """Levantada no fim para desfazer a transação da simulação"""


def copiar_para_simulacao(original, estacoes):
    """Modelo temporário em teste e inativo, com as mesmas constantes, requisitos e fórmula"""
    from alerts.models import MathModel
    from alerts.models.mathmodel_requirement import MathModelRequirement

    copia = MathModel.objects.get(pk=original.pk)
    copia.pk = None
    copia.name = "[simulação] {}".format(original.name)[:100]
    copia.mode = MathModel.Mode.TEST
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


def simular(modelos, leituras):
    """Roda os modelos sobre as leituras e devolve o resultado de cada um.

    Nada fica gravado e nada é enviado. Retorna [{modelo, linhas, alertas,
    resumo}] na ordem de `modelos`; cada linha é uma leitura: hora, valor da
    fórmula, acumulado, se processou e se disparou alerta.
    """
    from alerts.models import MathModel, Station

    if len(leituras) * max(len(modelos), 1) > MAX_PASSOS:
        raise ErroCSV("São {} leituras × {} modelo(s): o máximo é {} por simulação. Use menos leituras ou menos "
                      "modelos.".format(len(leituras), len(modelos), MAX_PASSOS))

    saidas = []
    try:
        with transaction.atomic(), _Silencio():
            sufixo = uuid.uuid4().hex[:8]
            estacao = Station.objects.create(
                station_id='SIM-{}'.format(sufixo), slug='simulacao-{}'.format(sufixo),
                alias='Simulação (arquivo CSV)', description='Estação temporária da simulação pelo painel',
            )

            for original in modelos:
                copia = copiar_para_simulacao(original, [estacao])
                assert copia.mode == MathModel.Mode.TEST and not copia.is_active
                copia.preload_formula()

                agora = {'hora': None}
                copia._clock = lambda: agora['hora']

                disparos = []
                disparar = copia.trigger_alert

                def registrar(*args, _disparar=disparar, _disparos=disparos, **kwargs):
                    alerta = _disparar(*args, **kwargs)
                    if alerta is not None:
                        _disparos.append(alerta)
                    return alerta

                # Só nesta instância (temporária) do modelo
                copia.trigger_alert = registrar

                linhas = []
                for leitura in leituras:
                    agora['hora'] = leitura.time
                    antes = len(disparos)
                    resultado = copia.process_accumulation(estacao, leitura)
                    alertou = len(disparos) > antes
                    acumulado = resultado.accumulated_value if resultado else None
                    if alertou:
                        # O resultado gravado tem o acumulado já zerado pelo
                        # alerta; aqui interessa o valor que disparou
                        acumulado = disparos[-1].alert_value
                    linhas.append({
                        'hora': leitura.time,
                        'valor': resultado.value if resultado else None,
                        'acumulado': acumulado,
                        'processado': resultado is not None,
                        'alerta': alertou,
                    })

                saidas.append({
                    'modelo': original,
                    'linhas': linhas,
                    'alertas': [
                        {'hora': linha['hora'], 'acumulado': alerta.alert_value}
                        for linha, alerta in _alertas_por_linha(linhas, disparos)
                    ],
                })

            raise _Desfaz()
    except _Desfaz:
        pass

    for saida in saidas:
        saida['resumo'] = _resumo(saida['modelo'], saida['linhas'], saida['alertas'])
    return saidas


def _alertas_por_linha(linhas, disparos):
    alertas = iter(disparos)
    for linha in linhas:
        if linha['alerta']:
            yield linha, next(alertas)


def _resumo(modelo, linhas, alertas):
    processadas = [l for l in linhas if l['processado']]
    favoraveis = [l for l in processadas if (l['valor'] or 0) > 0]
    acumulados = [l['acumulado'] for l in processadas if l['acumulado'] is not None]
    return {
        'leituras': len(linhas),
        'processadas': len(processadas),
        'ignoradas': len(linhas) - len(processadas),
        'favoraveis': len(favoraveis),
        'pct_favoraveis': round(100 * len(favoraveis) / len(processadas), 1) if processadas else 0,
        'max_acumulado': max(acumulados) if acumulados else None,
        'alertas': len(alertas),
        'primeiro_alerta': alertas[0]['hora'] if alertas else None,
        'limite': modelo.alert_threshold,
    }
