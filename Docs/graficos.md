# Gráficos das estações no mapa

Como os dados das estações chegam ao sistema e viram os gráficos da janela da estação no mapa
(`/alertas/mapa`): recebimento, gravação, regras de validade, rotas, desenho, problemas conhecidos e como investigar.

Documentos relacionados: [historico-de-implementacoes.md](historico-de-implementacoes.md) (o que mudou e quando),
[sugestoes-e-melhorias.md](sugestoes-e-melhorias.md) (o que ainda falta) e
[migracao-nova-vm.md](migracao-nova-vm.md) (pendências da produção).

## Visão geral

```
Estação ──POST /alertas/coletar_dados──> ReportView
                                           ├─ grava Report (o relatório) e uma Reading por sensor
                                           └─ processa os modelos matemáticos ──> MathModelResult

Mapa (/alertas/mapa)
  ├─ marcador ──── passar o mouse ──> GET get/station/<id>/sensores        (balão: última leitura de cada sensor)
  ├─ marcador ──── clique ──────────> GET get/station/<id>                 (janela: sensores, "dados desde")
  ├─ aba "Dados meteorológicos" ────> GET get/sensor/<id>/<período>/data   (um gráfico por sensor)
  ├─ aba "Modelo matemático" ───────> GET get/station/<id>/mathmodels/<período>  (uma linha por modelo)
  └─ ?mathmodel=<id> (barra lateral) > GET get/station/<id>/mathmodel/<id>/color (cor do marcador)
```

Os gráficos não calculam nada novo: mostram as leituras gravadas e os resultados dos modelos, com as regras de
[Leituras válidas](#leituras-válidas) e [Períodos](#períodos). Todas as regras ficam em
[alerts/charts.py](../alerts/charts.py); as rotas só as transformam em JSON.

## 1. Recebimento

A estação envia um JSON para `/alertas/coletar_dados` ([report.py](../alerts/views/report.py)):

```json
{"chipid": "EST-1", "time": "2026-10-01T10:00:00-03:00",
 "readings": [{"sensor_name": "temperatura", "value": 23.4}, {"sensor_name": "humidade", "value": 88}]}
```

- `chipid` tem de ser igual ao `station_id` de uma estação cadastrada; senão o relatório é recusado.
- `time` é opcional. Sem ele, vale a hora em que o relatório chegou. Hora sem fuso vale como hora de Brasília.
- Cada leitura vira uma `Reading`, ligada ao `Sensor` da estação daquele tipo, com a hora do relatório.
  - O tipo é procurado pelo **nome** (`TypeSensor.name == sensor_name`). Se não existir, é criado com a métrica
    deduzida pelo nome: com "temp" vira `C`, com "hum" vira `%`, **qualquer outro vira `mm` (chuva)**. Ver o
    diagnóstico de [migracao-nova-vm.md](migracao-nova-vm.md#diagnóstico-das-estações).
  - O sensor da estação é criado na primeira leitura daquele tipo, com o nome `<estação> - <sensor_name>`.
- **NaN e infinito são gravados** (decisão da equipe de 30/11/2026). É o que um sensor como o DHT11 manda quando a
  leitura falha, e fica registrado que o sensor falhou naquele momento. Os gráficos e os modelos ignoram esses valores
  na hora de ler ([Leituras válidas](#3-leituras-válidas)).
- **Valor que não é número** (texto) é descartado antes de criar o sensor, e aparece no log como
  `Leitura descartada, valor não numérico`. O resto do relatório é gravado normalmente e a estação continua recebendo
  `"status": "sucesso"` (responder com erro poderia fazer o firmware reenviar sem parar).

## 2. Gravação

| Tabela | O que guarda | Campos usados pelos gráficos |
|---|---|---|
| `Report` | Um relatório por envio | `station`, `time` |
| `Reading` | Uma leitura por sensor e relatório | `sensor`, `value`, `time` (cópia da hora do relatório) |
| `Sensor` | Um sensor por tipo e estação | `name` (aparece no botão e no título), `type`, `station` |
| `TypeSensor` | O tipo, achado pelo nome enviado | `metric` (define a unidade e a variável da fórmula) |
| `MathModelResult` | Um resultado por modelo, estação e relatório | `mathmodel`, `station`, `value` (valor da fórmula), `date` |

`Reading.time` e `Reading.value` aceitam vazio no banco. Leituras antigas podem ter NaN, hora vazia ou hora errada: elas
**continuam no banco**, mas ficam fora dos gráficos.

## 3. Leituras válidas

Entram nos gráficos (e no balão, e no "dados desde") só as leituras que têm:

- hora;
- valor numérico **finito** (sem NaN nem infinito);
- hora até **1 dia no futuro** (`FUTURE_TOLERANCE`): uma estação com relógio adiantado não desloca o gráfico.

O mesmo vale para os resultados dos modelos. Nos modelos, uma leitura com NaN já gravada conta como **leitura
ausente**: o relatório fica sem aquela variável e o modelo que a usa o ignora, sem zerar o acumulado.

## 4. Períodos

Os botões **Dia, Semana, Mês, Ano e Total** valem para os sensores e para os modelos. O período termina na **última
leitura válida**, não em "agora": uma estação que parou de enviar continua mostrando os últimos dados que mandou, e o
título do gráfico diz qual período e qual agregação estão na tela.

| Período | Janela | Pontos |
|---|---|---|
| Dia | o dia (hora de Brasília) da última leitura válida | cada leitura |
| Semana | 7 dias até a última leitura | média por hora |
| Mês | 30 dias até a última leitura | média por dia |
| Ano | 365 dias até a última leitura | média por dia |
| Total | todo o histórico | média por dia |

Valor zero é um valor legítimo (chuva 0 mm) e aparece no gráfico.

## 5. Rotas

Todas respondem JSON **sempre**, inclusive nos erros, e nunca com `NaN` (o navegador recusaria a resposta inteira).

| Rota | Usada em | Resposta |
|---|---|---|
| `GET /alertas/get/station/<id>` | Abrir a janela | `station`, `station_id`, `alias`, `lat`, `lon`, `description`, `data_since` (primeira leitura válida), `sensors` (`{id: nome}`), `sensor_units`, `models` (modelos do gráfico) |
| `GET /alertas/get/station/<id>/sensores` | Balão do marcador | `{id_do_sensor: {sensor_name, last_report, sensor_metric (unidade), updated}}`, só sensores com leitura válida |
| `GET /alertas/get/sensor/<id>/<período>/data` | Gráfico do sensor | `x` (horas locais, `AAAA-MM-DD HH:MM:SS`), `y`, `name`, `unit`, `metric`, `period`, `period_label`, `aggregation`, `start`, `end`. Sem dados: `x` e `y` vazios, status 200. Período inválido: 400. Sensor inexistente: 404 |
| `GET /alertas/get/station/<id>/mathmodels/<período>` | Gráfico dos modelos | `{station, period, models: [série por modelo, no formato acima, com model e disease]}` |
| `GET /alertas/get/station/<id>/mathmodel/<id>/color` | Cor do marcador | `{result}`: último valor do modelo **nesta estação**, ou `null` |

`<período>` é `day`, `week`, `month`, `year` ou `all`. As horas vão sem fuso, já em hora de Brasília, porque o Plotly
não converte fusos.

**Modelos no gráfico:** só os **ativos, em produção e ligados à estação** (`alerts.charts.chart_models`). Os em teste
ficam fora porque o mapa é público; para avaliá-los, use o histórico de alertas e o `simular_modelo`. A linha de cada
modelo é o **valor da fórmula** em cada relatório (`MathModelResult.value`), não o acumulado.

## 6. Desenho no mapa

Tudo em [map.html](../alerts/templates/map.html), com Leaflet (mapa), Plotly (gráficos) e Bootstrap 5 (janela e barra
lateral). O JavaScript fica dentro do template, sem arquivo estático próprio, para não depender do `collectstatic` em
produção.

- **Marcadores:** um por estação com coordenadas (estação sem coordenadas não aparece no mapa).
  - Sem modelo escolhido, ficam verdes.
  - Com `?mathmodel=<id>` (barra lateral), nascem cinza e mudam de cor quando chega o último valor do modelo naquela
    estação: até 0,3 verde, até 0,6 amarelo, acima vermelho. Sem resultado, ficam cinza. Essa escala é antiga e não
    leva em conta o limite do modelo (item 18 de [sugestoes-e-melhorias.md](sugestoes-e-melhorias.md)).
- **Balão:** nome da estação e a última leitura válida de cada sensor, com unidade e hora.
- **Janela:** nome, "dados desde", coordenadas e descrição; abas de sensores e de modelos; botão "Baixar dados".
- **Gráfico:**
  - título com o nome, o período e a agregação; eixos com nome e unidade;
  - sem dados no período, o gráfico é apagado e aparece um aviso ("Sem leituras válidas de ... neste período"). **O
    gráfico anterior nunca fica na tela sob o botão de outro sensor;**
  - cada pedido leva um número, e só a resposta do pedido mais recente é desenhada: cliques rápidos não misturam
    gráficos.
- **Linha vermelha pontilhada** no gráfico dos modelos: a hora da última observação do sensor humano (tipo de sensor
  com métrica `human`), se houver.

### Responsividade

As janelas do mapa funcionam do celular pequeno (320 px) ao monitor, inclusive com o celular deitado. As regras ficam
num bloco `<style>` no próprio [map.html](../alerts/templates/map.html), e não no `alerts/css/map.css`, para não depender
do `collectstatic` em produção. A identidade visual (verde `#2c6b3a` das abas e botões, fontes) vem do `map.css` e do
Bootstrap e não foi alterada.

| Elemento | Comportamento |
|---|---|
| Janela da estação | Largura de até 1000 px, nunca maior que a tela menos uma margem. O conteúdo rola dentro da janela (`modal-dialog-scrollable`) quando não cabe na altura |
| Cabeçalho da janela | Título, botão de fechar e as abas "Dados meteorológicos / Modelo matemático" quebram em linhas no celular; lado a lado a partir de 768 px |
| Abas de sensores e de período | Quebram linha; nomes longos de sensor também quebram. O "Baixar dados" vai para baixo dos sensores no celular |
| Abas selecionadas | Verdes, pelas classes `sensor-button-active`, `date-active` e `display-button-active` do `map.css` (não o `active` azul do Bootstrap) |
| Gráfico | Largura da janela; altura de 450 px, ou 320 px abaixo de 576 px. Título em duas linhas (nome; período e agregação), eixo y com a unidade, legenda embaixo. É redesenhado quando a janela termina de abrir e quando a tela muda de tamanho |
| Balão do marcador | Acima do marcador, com quebra de linha e largura de até 320 px (ou 80% da tela) |
| Barra lateral | Nunca mais larga que a tela (o Bootstrap 5 a desenha com 400 px); um modelo por linha |

Verificado em 30/11/2026 com capturas de tela automáticas em WebKit (o motor do Safari) e Chromium, em 320, 360, 768 e
1366 px de largura e com o celular deitado (740 × 360): nenhum elemento fora da tela e nenhum erro de JavaScript.

## 7. Problemas corrigidos em 30/11/2026

O que fazia gráficos não aparecerem ou aparecerem sem sentido em produção. Todos reproduzidos com dados de teste antes
da correção e cobertos por testes em [test_graficos.py](../alerts/tests/test_graficos.py).

| Problema | Efeito antes |
|---|---|
| Leitura com NaN ia para o JSON, que o navegador recusa | Gráfico "Dia" não aparecia |
| Um NaN virava média anual NaN, trocada por 0 e descartada | Gráfico "Total" do sensor nunca aparecia |
| Leitura sem hora era tratada como "agora" | "Dia" vazio (procurava dados de hoje) e ponto falso no "Total" |
| Consulta vazia ou com erro não limpava o gráfico | O gráfico de um sensor aparecia sob o botão de outro |
| Sensor sem leituras dava erro 500 | Gráfico não aparecia |
| Aba dos modelos com todos os modelos e todas as estações numa linha | Linha em zigue-zague, sem sentido |
| "Total" era uma média por ano | Um ponto só para estações com menos de um ano |
| Balão com `%m` (mês) no lugar dos minutos | Hora errada no balão |
| Cor do marcador calculada depois de desenhado | Marcadores sempre verdes |
| Rota da cor sem tratar estação sem resultado, e com resultados de todas as estações | Erro 500, cor de outra estação |
| Bootstrap 4 e 5 carregados juntos; gráfico desenhado num elemento inexistente | Erros de JavaScript e comportamento estranho da janela |
| Estação sem coordenadas escrevia `[None, None]` no JavaScript | Nenhum marcador aparecia |
| Parâmetro na URL do mapa sem `mathmodel` | Página do mapa com erro 500 |
| Janela com largura `fit-content` e gráfico medido com a janela ainda fechada | No celular, gráfico de 700 px numa tela de 360; no notebook, gráfico ocupando metade da janela |
| Botão de fechar com a classe do Bootstrap 4 | Caixa cinza sem estilo, saindo da tela no celular |
| Balão sem quebra de linha, à esquerda do marcador | Saía da tela no celular |
| Barra lateral com 400 px fixos | Mais larga que um celular |

## 8. Limites e problemas conhecidos

- **Dados ruins continuam no banco.** São ignorados, não apagados. Apagar exige backup e decisão (item 18 das
  sugestões).
- **Histórico de modelos com buracos em produção:** até o `463d4bf`, salvar um modelo pelo painel apagava todos os
  resultados dele. O que se perdeu não volta.
- **Resultados duplicados em produção:** o código antigo processava cada relatório duas vezes; no "Dia" e na "Semana"
  aparecem pontos repetidos (nas médias, o efeito some).
- **Relatórios reenviados pela estação** são gravados de novo (problema 13 de `alertas-automaticos.md`).
- **Tipo de sensor deduzido pelo nome:** unidade errada, ou temperatura tratada como chuva, até alguém corrigir a
  métrica no admin.
- **Unidade** vem da métrica do tipo de sensor (`alerts.charts.UNITS`); métrica desconhecida aparece como está.
- O botão **"Baixar dados"** ([download_data_station.py](../alerts/views/download_data_station.py)) e a página
  `/alertas/visualizar/graficos` ([graph.py](../alerts/views/graph.py)) não foram revisados nesta etapa.

## 9. Como investigar um gráfico estranho

1. **No navegador:** abra as ferramentas de desenvolvedor (aba Rede), clique no sensor e veja a resposta de
   `get/sensor/<id>/<período>/data`: quantos pontos vieram, de que período, com que unidade.
2. **No servidor:** rode o diagnóstico abaixo. Ele só lê o banco e funciona tanto no código atual quanto no antigo
   (testado nos dois em 30/11/2026).

```bash
docker compose exec -T labfito python manage.py shell > ~/diagnostico-graficos.txt <<'PY'
from datetime import datetime, timedelta
from django.db.models import Count, Max, Min, Q
from django.utils import timezone
from alerts.models import Reading, Report, Sensor

agora = timezone.now()
invalido = Q(value__in=[float('nan'), float('inf'), float('-inf')])
futuro = Q(time__gt=agora + timedelta(days=1))
antigo = Q(time__lt=timezone.make_aware(datetime(2015, 1, 1)))
print('== LEITURAS')
print('  total:', Reading.objects.count())
print('  com NaN ou infinito:', Reading.objects.filter(invalido).count())
print('  sem valor:', Reading.objects.filter(value__isnull=True).count())
print('  sem hora:', Reading.objects.filter(time__isnull=True).count())
print('  com hora mais de 1 dia no futuro:', Reading.objects.filter(futuro).count())
print('  com hora antes de 2015:', Reading.objects.filter(antigo).count())
print('  relatórios repetidos (mesma estação e hora):',
      Report.objects.values('station', 'time').annotate(n=Count('id')).filter(n__gt=1).count())
print('\n== SENSORES (nome | estação | métrica | leituras | inválidas | sem hora | futuro | primeira e última)')
for s in Sensor.objects.select_related('type', 'station').annotate(
        n=Count('reading'),
        inv=Count('reading', filter=Q(reading__value__in=[float('nan'), float('inf'), float('-inf')])),
        semhora=Count('reading', filter=Q(reading__time__isnull=True)),
        fut=Count('reading', filter=Q(reading__time__gt=agora + timedelta(days=1))),
        primeira=Min('reading__time'), ultima=Max('reading__time')).order_by('station__station_id', 'name'):
    datas = '{} a {}'.format(*(timezone.localtime(d).strftime('%d/%m/%Y') if d else '-' for d in (s.primeira, s.ultima)))
    print('  {} | {} | {} | {} | {} | {} | {} | {}'.format(
        s.name, s.station.station_id if s.station else 'SEM ESTAÇÃO', s.type.metric, s.n, s.inv, s.semhora, s.fut, datas))
PY
```

Como ler:

| Na saída | Significa | Efeito antes da correção | Depois |
|---|---|---|---|
| "com NaN ou infinito" > 0 | O sensor falhou e a estação mandou NaN | Gráficos "Dia" e "Total" não apareciam | Gravadas (registro da falha) e ignoradas nos gráficos e nos modelos |
| "sem hora" > 0 | Leituras gravadas por outro caminho (admin, importação) | "Dia" vazio, ponto falso no "Total" | Ignoradas |
| "futuro" ou "antes de 2015" > 0 | Relógio da estação errado | Períodos deslocados, anos falsos | Futuro ignorado; antigo aparece no "Total" |
| Sensor com 0 leituras | Sensor criado por um nome enviado uma vez | Erro 500 | Aviso "sem leituras" |
| Sensor com métrica errada | Tipo criado automaticamente pelo nome | Unidade errada, modelo sem a variável | Corrigir a métrica no admin |
| Relatórios repetidos > 0 | A estação reenviou | Pontos duplicados | Continua (problema 13) |

## 10. Testes e conferência local

- Testes automáticos: `docker compose exec labfito python manage.py test alerts.tests.test_graficos`.
- **Conferência visual:** o desenho dos gráficos (Plotly no navegador) não é coberto pelos testes automáticos (eles
  conferem os dados e, em `test_janelas_responsivas_e_com_as_cores_da_identidade`, que as regras de responsividade estão
  na página). Para conferir, crie no ambiente local uma estação de demonstração com dez dias de leituras e os casos problemáticos (NaN,
  leitura sem hora, sensor sem leituras) e abra o mapa:

  ```bash
  docker compose exec -T labfito python manage.py shell <<'PY'
  import math
  from datetime import timedelta
  from django.utils import timezone
  from alerts.models import Station, TypeSensor, Sensor, Reading, MathModel, MathModelResult
  e, _ = Station.objects.get_or_create(station_id='DEMO-GRAFICOS', defaults={'alias': '[DEMO] Gráficos', 'lat_coordinate': -28.40, 'lon_coordinate': -50.88, 'description': 'Estação de demonstração dos gráficos (dados fictícios)'})
  tt = TypeSensor.objects.get_or_create(name='temperatura', defaults={'metric': 'C'})[0]
  tu = TypeSensor.objects.get_or_create(name='humidade', defaults={'metric': '%'})[0]
  tc = TypeSensor.objects.get_or_create(name='chuva', defaults={'metric': 'mm'})[0]
  st = Sensor.objects.get_or_create(name='[DEMO] Temperatura', type=tt, station=e)[0]
  su = Sensor.objects.get_or_create(name='[DEMO] Umidade', type=tu, station=e)[0]
  Sensor.objects.get_or_create(name='[DEMO] Chuva (sem leituras)', type=tc, station=e)
  Reading.objects.filter(sensor__station=e).delete()
  fim = timezone.now().replace(minute=0, second=0, microsecond=0)
  leituras = []
  for i in range(10 * 48):
      t = fim - timedelta(minutes=30 * i)
      h = timezone.localtime(t).hour
      leituras.append(Reading(sensor=st, value=round(18 + 6 * math.sin((h - 9) / 24 * 2 * math.pi), 2), time=t))
      leituras.append(Reading(sensor=su, value=round(75 - 15 * math.sin((h - 9) / 24 * 2 * math.pi), 2), time=t))
  Reading.objects.bulk_create(leituras)
  Reading.objects.create(sensor=st, value=float('nan'), time=fim - timedelta(minutes=15))
  Reading.objects.create(sensor=st, value=float('nan'), time=fim - timedelta(days=3))
  Reading.objects.create(sensor=su, value=99, time=None)
  m, _ = MathModel.objects.get_or_create(name='[DEMO] Modelo dos gráficos', defaults={'source_code': 'rh * k', 'alert_threshold': 1000})
  m.stations.add(e)
  MathModelResult.objects.filter(mathmodel=m).delete()
  MathModelResult.objects.bulk_create([MathModelResult(mathmodel=m, station=e, value=round(0.5 + 0.4 * math.sin(i / 8), 3), accumulated_value=0, date=fim - timedelta(hours=i)) for i in range(240)])
  PY
  ```

  O que conferir no mapa, na estação "[DEMO] Gráficos":

  | Onde | Esperado |
  |---|---|
  | Balão | Temperatura e umidade com a hora certa (minutos corretos) |
  | Janela | "dados desde" de 10 dias atrás; três botões de sensor |
  | Temperatura, Dia | Curva do dia, sem buraco nem erro pelo NaN |
  | Temperatura, Semana | Média por hora, 7 dias; Mês/Ano/Total: médias por dia |
  | Umidade, Dia | Curva do último dia (a leitura sem hora não esvazia o gráfico) |
  | Chuva (sem leituras) | Aviso "Sem leituras válidas", e não o gráfico do sensor anterior |
  | Aba Modelo matemático | Só o "[DEMO] Modelo dos gráficos", uma linha |
  | Celular (ou janela estreita do navegador) | Nada sai da tela; abas e cabeçalho quebram em linhas; o conteúdo rola dentro da janela |

  **Nunca rode este comando em produção.** Para remover a demonstração do ambiente local:

  ```bash
  docker compose exec -T labfito python manage.py shell <<'PY'
  from alerts.models import Station, Sensor, Reading, MathModel, MathModelResult
  m = MathModel.objects.filter(name='[DEMO] Modelo dos gráficos').first()
  if m:
      MathModelResult.objects.filter(mathmodel=m).delete(); m.delete()
  Reading.objects.filter(sensor__station__station_id='DEMO-GRAFICOS').delete()
  Sensor.objects.filter(station__station_id='DEMO-GRAFICOS').delete()
  Station.objects.filter(station_id='DEMO-GRAFICOS').delete()
  PY
  ```

## Como manter este documento

Atualize-o no mesmo commit sempre que mudar: o formato do envio das estações, as regras de leitura válida ou de
períodos ([charts.py](../alerts/charts.py)), uma rota dos gráficos, ou o que o mapa mostra.
