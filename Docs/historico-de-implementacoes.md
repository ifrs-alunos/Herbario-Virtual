# Histórico de implementações

Registro do que foi implementado no Labfito, da mais recente para a mais antiga: o que mudou, por quê, onde está no
código e como foi verificado. Complementa os outros documentos desta pasta:

- [sugestoes-e-melhorias.md](sugestoes-e-melhorias.md): o que foi proposto e a situação de cada item;
- [atualizacao-producao.md](atualizacao-producao.md): o que cada versão exige no servidor.

## Como manter este documento

Cada implementação ganha uma entrada no topo, no mesmo commit que a introduz: data, commit (ou "commit seguinte a
`<hash>`" quando ainda não existe), o que mudou para quem usa, onde está no código, migrações e testes. Decisões
tomadas no caminho (o que se escolheu não fazer, e por quê) também entram.

---

## 30/11/2026: modelo da ferrugem de 6 h e aba "Simular dados" (`8df569b`)

**Modelo da ferrugem-asiática pela premissa das 6 horas.** Alerta quando a temperatura fica entre 17 e 25 °C e a
umidade acima de 85 % durante 6 horas seguidas. Cadastrado pela migração `alerts/0010` em **duas versões, em modo de
teste**, para medir o acerto ao lado dos outros modelos sem enviar nada:

| Modelo | Fórmula (0 a 1) | Interrupção tolerada |
|---|---|---|
| Ferrugem asiática - 6 h favoráveis (estrito) | 1 se 17 ≤ t ≤ 25 e rh > 85; senão 0 | 0 (uma leitura fora zera) |
| Ferrugem asiática - 6 h favoráveis (com tolerância) | produto de dois fatores: temperatura (1 na faixa, caindo em linha reta até 0 a 1 °C fora dela, constante `mt`) e umidade (1 acima de 85 %, caindo até 0 em 82 %, constante `mh`) | 1 hora |

Os dois: regra **Horas favoráveis seguidas**, limite 6 (horas), sem horas mínimas extras, intervalo entre alertas de
6 h, maior intervalo sem dados de 2 h, doença ferrugem-asiática (procurada pelo nome) e as estações dos modelos ativos
dessa doença (ou todas, se não houver). Constantes `tmin`, `tmax`, `ur` (e `mt`, `mh`) editáveis no painel.

O "com tolerância" é a resposta a "contabilizar variações naturais": sensores de umidade baratos (DHT) erram alguns
pontos perto da saturação, e uma rajada ou uma leitura isolada não seca a folha. Por isso, perto dos limites a leitura
conta só parte do tempo, em vez de zerar, e uma interrupção curta pausa a contagem. Os valores das margens (1 °C, 3
pontos, 1 hora) são um ponto de partida para os pesquisadores calibrarem, não um resultado de pesquisa.

**Regra de acumulação nova, "Horas favoráveis seguidas"** (`MathModel._consecutive_hours_value`), disponível para
qualquer modelo. Mede tempo pela **hora dos relatórios**, não pela quantidade: o mesmo clima dá o mesmo número numa
estação que envia a cada 10 min e numa que envia de hora em hora (resolve, para os modelos que a usam, o problema da
frequência de envio). É a integral da fórmula no tempo pela regra do trapézio: o intervalo entre dois relatórios
favoráveis seguidos soma Δt × média dos dois valores. Com fórmula 0/1, são as horas entre o primeiro e o último
relatório favorável (7 leituras horárias = 6 h). Lacuna maior que **Maior intervalo sem dados** recomeça do zero;
relatório desfavorável dentro da **Interrupção tolerada** pausa em vez de zerar; relatório repetido ou fora de ordem não
soma. Campos novos no modelo (`max_report_gap_hours`, `interruption_tolerance_hours`) e na `ConditionWindow`
(`last_report_time`, `last_value`, `last_favorable_report`), migração `alerts/0009`.

Consequência a conhecer: com 6 h de limite e 6 h de intervalo entre alertas, num período longo e contínuo de condições
favoráveis o modelo alerta às 6 h e depois às 18 h (às 12 h o alerta anterior ainda está dentro do intervalo, e a
contagem zera).

**Aba "Simular dados"** (Painel → Alertas), em [dashboard/views/simulacao.py](../dashboard/views/simulacao.py) e
[simulate_data.html](../dashboard/templates/dashboard/simulate_data.html):

1. Envia um CSV. O sistema descobre separador, linha do cabeçalho (pula os metadados do INMET), vírgula decimal e
   codificação, e sugere a coluna de cada variável das fórmulas e da data/hora: pelo nome (português ou inglês,
   descartando máxima, mínima, orvalho...) e, se o nome não disser, pelos valores. Data e hora em colunas separadas e
   hora UTC (INMET) são reconhecidas. Tudo pode ser corrigido na tela.
2. Tempo: quantidade de leituras, intervalo e tempo total (mudar um recalcula o outro), e a primeira leitura; ou as
   datas do próprio arquivo.
3. Escolhe os modelos (qualquer um, em produção ou teste, ativo ou não).
4. Mostra a comparação (alertas, primeiro alerta, maior acumulado, leituras favoráveis e ignoradas), os alertas de cada
   modelo, um gráfico com uma faixa por modelo (e uma variável do arquivo) e baixa o resultado por leitura em CSV.

O motor ([alerts/simulacao_csv.py](../alerts/simulacao_csv.py)) roda cada modelo pelo mesmo
`MathModel.process_accumulation` das estações, numa transação desfeita no fim, com uma estação temporária e cópias dos
modelos em teste e inativas. Decisões:

- **Sem freezegun na tela.** O servidor roda o `runserver`, com várias threads; congelar o relógio do processo mudaria
  a hora dos relatórios reais que chegassem durante a simulação. O modelo ganhou um relógio próprio (`MathModel.now()`,
  `_clock`), que só a cópia da simulação troca. Pelo mesmo motivo o Telegram não é bloqueado com `patch` (as cópias em
  teste já não enviam), e os `print` e logs do processamento são calados só na thread da simulação.
- **Limite de 20 mil leituras × modelos por simulação** (~30 s; cada passo faz as mesmas 3 consultas ao banco do
  processamento real). Mais que isso precisa rodar fora da requisição (item 8 das sugestões).
- O comando `simular_modelo` passou a usar a mesma função de cópia (`copiar_para_simulacao`).

**Arquivos de exemplo** para testar a aba (dados inventados, com o resultado esperado de cada noite):
[simulacao-estacao-10min.csv](simulacao-estacao-10min.csv) (estação a cada 10 min, vírgula; uma noite favorável, uma
com 30 min a 84 % de umidade e uma a 16,3 °C) e [simulacao-inmet-horario.CSV](simulacao-inmet-horario.CSV) (formato do
INMET, horário em UTC; uma noite favorável, uma com uma hora seca, uma com 3 h sem dados e uma a 26 °C). O estrito
alerta só na primeira noite de cada arquivo; o com tolerância, também na segunda.

**Também:** campos novos no formulário do modelo e no admin; `resumo_dados` mostra lacuna e tolerância de cada modelo.

**Testes:** [test_simulacao_csv.py](../alerts/tests/test_simulacao_csv.py) (30 testes: fórmulas, a regra em leituras
horárias e de 10 min, interrupções, margens, lacunas, reenvio, intervalo entre alertas, caminho real das estações,
leitura de CSV do INMET e genéricos, a tela e as permissões). `test_calculo_generalizado` ajustado à contagem de
modelos. Suíte: 449 testes, só os 3 erros de importação já existentes (`test_math_model`, `test_requirements`,
`whatsapp_messages`). Tela conferida no WebKit a 1366 e 390 px com um CSV no formato do INMET.

## 30/11/2026: correção dos gráficos do mapa (`ca38456`)

Gráficos que não apareciam ou apareciam sem sentido em produção. Os problemas foram reproduzidos com dados de teste
antes da correção; o funcionamento completo está em [graficos.md](graficos.md).

- **Recebimento:** NaN e infinito continuam sendo **gravados**, por decisão da equipe (registram a falha do sensor);
  os gráficos e os modelos os ignoram na leitura. Valor que não é número (texto) é descartado antes de criar o sensor
  (antes o sensor era criado e a leitura falhava depois), sem afetar o resto do relatório
  (`ReportView._processar_leituras`). A estação continua recebendo "sucesso". Nenhum dado existente é apagado ou
  alterado.
- **Modelos:** NaN já gravado conta como leitura ausente (`Report.get_sensor_data`): o modelo ignora o relatório em
  vez de zerar o acumulado pelo requisito não atendido. Mudança de comportamento dos alertas, intencional.
- **Regras dos gráficos** em módulo novo, [alerts/charts.py](../alerts/charts.py): leituras válidas (com hora, valor
  finito, até 1 dia no futuro), períodos Dia/Semana/Mês/Ano/Total que terminam na última leitura válida, com médias por
  hora ou por dia nos períodos longos (o "Total" era uma média por ano).
- **Rotas** reescritas sobre esse módulo, sempre com JSON válido: `get/station/<id>` (com coordenadas, descrição,
  "dados desde" e modelos), `get/station/<id>/sensores` (hora com minutos, antes `%m`), `get/sensor/<id>/<período>/data`
  (vazio com 200 em vez de 404/500, com nome, unidade e agregação), cor do marcador (resultado da própria estação,
  `null` sem resultado).
- **Rota nova** `get/station/<id>/mathmodels/<período>` no lugar de `get/mathmodels/<período>`: só os modelos ativos e
  em produção da estação, com os resultados dela (antes, todos os modelos e estações numa linha só).
- **Mapa** ([map.html](../alerts/templates/map.html)): JavaScript reescrito. Gráfico apagado com aviso quando não há
  dados (antes ficava o do sensor anterior), só a resposta do último clique é desenhada, títulos, eixos e unidades,
  cor dos marcadores aplicada de fato, estação sem coordenadas fora do mapa (antes impedia todos os marcadores), só o
  Bootstrap 5 (o 4 era carregado junto), parâmetros inválidos na URL não derrubam a página. Botões Semana, Mês e Ano
  voltaram para os sensores.
- **Responsividade das janelas do mapa**, sem mudar a identidade visual: janela da estação limitada à largura da tela e
  rolando por dentro, cabeçalho e abas quebrando em linhas, gráfico redimensionado ao abrir a janela (antes ficava com
  700 px, saindo da tela do celular e ocupando metade da janela no notebook), botão de fechar do Bootstrap 5 (o do 4
  aparecia sem estilo), balão com quebra de linha acima do marcador, barra lateral nunca mais larga que a tela. As
  regras ficam num `<style>` no `map.html`, para não depender do `collectstatic`. Conferido com capturas de tela
  automáticas em WebKit e Chromium de 320 a 1366 px, sem elementos fora da tela nem erros de JavaScript.
- **Sem migração.** Os dados inválidos continuam no banco, só ficam fora dos gráficos.
- **Diagnóstico** dos dados dos gráficos em produção, só leitura, testado no código atual e no antigo
  ([graficos.md](graficos.md#9-como-investigar-um-gráfico-estranho)).

**Testes:** [test_graficos.py](../alerts/tests/test_graficos.py), 23 testes, que leem o JSON como o navegador (recusando
NaN): NaN gravado e texto descartado no recebimento, NaN gravado fora do gráfico, falha do sensor não zera o acumulado, NaN gravado conta como ausente, cada período, NaN,
leitura sem hora, leitura no futuro, zero legítimo, sensor sem leituras, erros de rota, balão, janela, modelos por
estação, cor do marcador, página do mapa e regras de responsividade. O JavaScript da página renderizada passou no verificador de sintaxe do Node;
o desenho no navegador precisa de conferência visual (roteiro em [graficos.md](graficos.md#10-testes-e-conferência-local)).

## 30/11/2026: cálculo generalizado dos modelos e requisito que zera o acumulado (`463d4bf`)

Itens 4 e 10 de [sugestoes-e-melhorias.md](sugestoes-e-melhorias.md). Objetivo: cadastrar modelos novos pelo painel,
sem programar.

**Requisito não atendido zera o acumulado (item 10)**

- Decisão da equipe: por enquanto, um relatório fora dos requisitos zera o acumulado do modelo na estação e cancela um
  alerta agendado. `Report.processar_modelo` deixou de conferir os requisitos e pular o modelo; quem confere é
  `MathModel.process_accumulation`, que zera.

**Fórmula livre e variáveis**

- [alerts/formula.py](../alerts/formula.py) lê a fórmula sem executá-la (`ast`): nomes usados, sintaxe e funções
  permitidas do numexpr.
- Tabela nova `Variable` ([variable.py](../alerts/models/variable.py)): nome na fórmula, descrição, unidade, métricas
  dos tipos de sensor e valor para quando faltar. `Report.get_sensor_data` passou a montar os dados a partir dela, no
  lugar da lista fixa de métricas; `t`, `rh` e `rain` continuam sempre presentes.
- `MathModel.evaluate_with_data` avalia qualquer fórmula com as variáveis e as constantes do modelo. Saíram as
  exigências próprias da ferrugem (as cinco constantes e a checagem de base negativa).
- `MathModel.missing_variables`: o relatório precisa ter as variáveis obrigatórias que a fórmula usa (antes, sempre
  temperatura e umidade). O processamento roda os modelos mesmo sem temperatura e umidade; cada modelo decide.
- `MathModel.validate_formula`: usado pelo formulário do painel e pelo do admin ao salvar.

**Regras de acumulação e intervalo entre alertas**

- `MathModel.accumulation_rule` (soma até o limite, valor do relatório, soma e média das últimas N horas),
  `window_hours` e `alert_cooldown_hours` (padrão 6; substitui a constante fixa). `_accumulated_value` calcula o número
  comparado com o limite. As regras de janela usam os `MathModelResult` gravados, a partir de
  `ConditionWindow.accumulation_start_report` (campo novo), que recomeça depois de um alerta ou requisito não atendido.

**Requisitos e mensagem**

- O requisito com parâmetro "Personalizado" passou a avaliar a expressão com qualquer variável cadastrada. Antes caía
  sempre em "não atendido", porque uma versão antiga e sem uso de `_validate_custom_expression`, no fim do arquivo,
  sobrescrevia a outra. As duas versões antigas sem uso foram removidas.
- A mensagem do alerta aceita qualquer variável do relatório (`{lw}`...).

**Painel e admin**

- Formulário do modelo: regra de acumulação, janela, intervalo entre alertas, variáveis disponíveis vindas da tabela,
  funções `where`, `exp`, `log` e `sqrt`, e um bloco com os erros de validação (antes os erros da fórmula e das
  constantes não apareciam).
- Admin: Variáveis, e os campos novos no modelo matemático.
- **Corrigido:** salvar um modelo pelo painel apagava todos os resultados dele e tentava recalcular 30 dias com um código
  que não produzia nada. Os resultados agora ficam (`MathModelFormMixin.validate_form`).
- O CSV do `simular_modelo` tem uma coluna por variável, com `t`, `rh` e `rain` primeiro, na ordem de antes.

**Preservação do modelo da ferrugem**

- A migração `alerts/0008` reescreve a fórmula dos modelos com as cinco constantes da ferrugem como
  `where(t < tbi, 0, <fórmula anterior>)`, a regra que antes estava no código. Reverso: tira o `where`.
- Verificado: teste de equivalência com uma cópia do cálculo antigo em toda uma grade (t de −5 a 40 °C, cinco umidades,
  três conjuntos de constantes, inclusive um de expoente inteiro), e a simulação do modelo local deu o mesmo CSV antes
  e depois.
- Mudanças de comportamento, ambas correções: 0 °C era tratado como 20 °C e agora vale 0 °C; um modelo sem as cinco
  constantes da ferrugem, que sempre dava 0, agora calcula a sua fórmula.

**Migração:** `alerts/0008_variaveis_regras_de_acumulacao`. Só adições: tabela de variáveis (já com `t`, `rh` e
`rain`), três campos no modelo, um na janela de acumulação, o texto de ajuda da expressão do requisito e a fórmula da
ferrugem com o `where`.

**Rodada de verificação antes do commit.** Varredura de todas as telas do painel e do admin, dos comandos e de nomes
removidos, mais testes novos. Corrigido:

- Hora do relatório **sem fuso** quando a estação não envia `time` (`datetime.now()` em `ReportView`): as regras de
  janela comparavam essa hora com horas gravadas, com fuso, e o modelo falhava sem gravar resultado. Agora a hora sempre
  tem fuso (`timezone.now()`, e hora enviada sem fuso vale como hora de Brasília, como o Django já gravava). A hora
  gravada não muda.
- **Modelo sem limite de alerta** não gravava resultados (a comparação com o limite vazio dava erro). Agora calcula e
  grava, só não alerta. Útil para modelos em teste, ainda sem limite definido.

Encontrado e anotado em [sugestoes-e-melhorias.md](sugestoes-e-melhorias.md), sem mudança (já existia): salvar um
relatório pelo admin reprocessa todos os modelos sobre ele (item 9); três telas com erro 500 e o `import_database_cepadi`
sem `pandas` (item 16).

**Comando `resumo_dados`** ([resumo_dados.py](../alerts/management/commands/resumo_dados.py)): contagens de todas as
tabelas, último relatório, variáveis e configuração completa de cada modelo, para comparar dois servidores com `diff`.
Só lê o banco. Criado para a migração de VM.

**Roteiro de migração para uma VM nova** ([migracao-nova-vm.md](migracao-nova-vm.md)): inventário do que compõe o
sistema, levantamento no servidor atual, ensaio, corte, conferência, recriação dos modelos e como voltar atrás. Os dois
caminhos de cópia do banco foram ensaiados localmente: dump completo → `pg_restore` (resumo idêntico ao original) e só
os modelos em JSON → `loaddata` num banco vazio (modelos e variáveis idênticos). O ensaio corrigiu a lista do
`dumpdata`, que não incluía as doenças, culturas e regiões de que os modelos dependem.

**Testes:** [test_calculo_generalizado.py](../alerts/tests/test_calculo_generalizado.py), 41 testes: equivalência com o
cálculo antigo, 0 °C, migração, validação da fórmula, painel (cria, recusa, não apaga resultados, mostra variáveis),
admin recusa fórmula inválida, variável nova, modelo só de chuva, valor padrão, as quatro regras, requisito que zera,
requisito personalizado, intervalo por modelo, mensagem com variável, relatório sem hora e sem fuso, modelo sem limite,
horas mínimas, simulação com regra de janela e requisito, cadastro de variáveis, relatório sem leituras e
`resumo_dados`.

## 30/11/2026: modo de teste dos modelos e simulação sobre o histórico (`d2cd036`)

Itens 1 e 2 de [sugestoes-e-melhorias.md](sugestoes-e-melhorias.md). Objetivo: poder rodar vários modelos ao mesmo
tempo sobre os dados das estações e compará-los sem incomodar os usuários.

**Modo de teste**

- Campo **Modo** no modelo matemático (`MathModel.mode`): Produção ou Teste. No painel (lista e formulário dos modelos)
  e no admin. Modelos existentes ficam em Produção.
- Em teste, `MathModel.trigger_alert` grava o alerta no histórico com a origem nova `AlertHistory.Origin.TEST` ("Teste
  (não enviado)") e não envia nada. Limite, regra das 6 horas (contada separadamente por origem) e zerar o acumulado
  depois do alerta funcionam como em produção.
- O alerta manual do painel só oferece e só aceita modelos em produção (`ManualAlertView`).

**Um alerta por doença por usuário**

- `AlertHistory.recipients` grava quem recebeu cada alerta automático.
- `MathModel.recently_alerted_users` devolve quem recebeu um alerta automático da mesma doença nas últimas 6 horas, de
  qualquer modelo ou estação; `_send_telegram_direct` tira essas pessoas do envio. Os detalhes do alerta registram
  quantas foram poupadas.
- O intervalo de 6 horas virou a constante `ALERT_COOLDOWN` em [math_model.py](../alerts/models/math_model.py).
- `telegram_bot.services.broadcast_alert_to` envia e devolve a lista de quem recebeu; `broadcast_alert` continua com a
  mesma assinatura.

**Simulação**

- Comando [simular_modelo](../alerts/management/commands/simular_modelo.py): roda um modelo sobre os relatórios
  gravados (por estação e período, com CSV opcional) e mostra os alertas que ele teria disparado.
- Roda numa transação desfeita no fim, sobre uma cópia temporária do modelo em modo de teste, com o relógio parado na
  hora de cada relatório (`freezegun`) e o envio pelo Telegram bloqueado. O modelo original e o processamento normal
  das estações não são afetados.
- O processamento de um modelo para um relatório foi extraído para `Report.processar_modelo`
  ([report.py](../alerts/models/report.py)), usado pelo fluxo normal e pela simulação, para que os dois nunca divirjam.

**Encontrado no caminho**

- Um requisito não atendido **não** zera o acumulado no fluxo real: `Report.processar_modelo` pula o modelo antes de
  `process_accumulation`, que é quem zeraria. A documentação dizia o contrário. O comportamento ficou como está, para
  decisão dos pesquisadores (item 10 das sugestões).
- Os comandos `recriar_janelas` e `testar_alertas` reprocessam pelo caminho normal e podem enviar alertas reais (item 9).
- Quatro campos do modelo matemático não têm efeito: `evaluation_period`, `require_continuous_reports`,
  `min_positive_reports` e `accumulation_start_hours` (item 11).

**Migração:** `alerts/0007_mathmodel_mode_alerthistory_test_recipients`. Só adiciona campos e a tabela de
destinatários.

**Testes:** [test_modelos_em_teste.py](../alerts/tests/test_modelos_em_teste.py), 15 testes: modo de teste, regra das
6 horas em teste, teste não barra produção, alerta manual sem modelos em teste, um alerta por doença, destinatários
gravados, simulação (alertas certos, nada gravado nem enviado, acumulado do original intacto, período, CSV).

## 30/11/2026: remoção do intervalo de envio das estações (`d2cd036`)

- Saíram o campo **Intervalo de envio (minutos)** da estação (`Station.report_interval_minutes`) e o peso
  `Station.accumulation_weight`, criados no `6aba75c`. `MathModel.process_accumulation` voltou a somar o valor inteiro
  de cada relatório, como antes.
- Decisão da equipe: não exigir que se cadastre a frequência de envio de cada estação. O campo nunca foi preenchido,
  então nenhum acumulado mudou.
- Consequência conhecida: estações que enviam com mais frequência acumulam mais rápido (problema 12 de
  `alertas-automaticos.md`, documento interno, reaberto).
- **Migração:** `alerts/0006_remove_station_report_interval_minutes` (remove a coluna, sempre vazia). A `0005` foi
  mantida porque já estava na `master`.
- **Testes:** os três testes do intervalo deram lugar a `test_cada_relatorio_soma_o_valor_inteiro`.

## 30/11/2026: guia de atualização da produção (`669a541`)

- [atualizacao-producao.md](atualizacao-producao.md): procedimento de deploy manual (backup, `git pull`, `.env`,
  containers, migrações, conferência, como desfazer) e a lista do que cada versão pendente exige no servidor.
- Regra: toda mudança que exige algo no servidor entra no guia no mesmo commit.
- O `.gitignore` continua deixando `Docs/` fora do repositório, com exceção dos documentos que precisam ser
  compartilhados: este, o guia e as sugestões.

## 30/11/2026: alertas por ponto de interesse, estados da doença, correções do bot e WhatsApp (`6aba75c`)

**Alertas**

- Automáticos e manuais só chegam a quem tem ponto de interesse com a estação no raio
  ([recipients.py](../alerts/recipients.py)). O alerta manual pode ir para todas as estações.
- O histórico registra a origem (automático ou manual): migração `alerts/0004`. O alerta manual não bloqueia mais o
  automático.

**Estados da doença e imagens de treino**

- Os estados de cada doença viraram cadastro próprio (`DiseaseState`, migração `disease/0006`), e a imagem de treino
  aprovada aponta para ele (`telegram_bot/0009`).
- Aprovar uma imagem move o arquivo para `media-ia/training/approved/<planta>/<doenca>/<estado>/`. O comando
  `organize_approved_photos` reorganiza as já aprovadas.

**Bot do Telegram**

- Mensagens com Markdown inválido (um `_` sem par no nome de uma estação ou no texto do alerta manual) eram recusadas
  pelo Telegram, e o alerta não chegava a ninguém. Agora os nomes são escapados e, se o Telegram recusar a formatação, o
  envio é refeito em texto simples (`send_telegram_message`).
- Se o bot parava de ouvir mensagens (sem rede ao iniciar, token recusado), o processo continuava vivo sem fazer nada e
  o Docker não o reiniciava. Agora o processo encerra com erro e o Docker o reinicia ([manage_bot.py](../manage_bot.py)).
  Sem token, o serviço fica parado avisando no log.
- O `/stop` numa conversa sem vínculo dizia "sua conta continua vinculada". Agora explica como vincular.
- Verificado de ponta a ponta com o bot de teste: comandos, envio de fotos para treino (com descrição) e teste, e
  aprovação no painel.

**WhatsApp**

- App desligado (fora do `INSTALLED_APPS` e das URLs) **sem apagar código nem dados**. A migração `accounts/0010` só dá
  `DEFAULT false` às colunas `whatsapp_*` do perfil (sem isso, criar perfil falhava) e passa para o banco a regra de
  exclusão das tabelas do app, igual à dos modelos. Como reativar está em `whatsapp_messages/__init__.py`.
