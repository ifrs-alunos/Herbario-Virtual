# Sugestões e melhorias

Lista viva do que foi proposto para a evolução do Labfito, com a situação de cada item. O objetivo de fundo é poder
rodar **vários modelos ao mesmo tempo** sobre os dados das estações (modelos matemáticos agora, modelos de IA no
futuro), comparar os resultados e chegar ao modelo que funciona melhor.

## Como manter este documento

- Sugestão nova entra na tabela e ganha uma seção, mesmo que seja só uma linha.
- Quando a situação muda (decidido, adiado, implementado), atualize a tabela e a seção, com a data.
- Item implementado continua aqui, com o resumo do que foi feito e onde está no código. O registro completo de cada
  implementação fica em [historico-de-implementacoes.md](historico-de-implementacoes.md), e o que ela exige no
  servidor, em [atualizacao-producao.md](atualizacao-producao.md).

## Situação

| # | Sugestão | Situação |
|---|---|---|
| 1 | [Modo de teste por modelo e um alerta por doença por usuário](#1-modo-de-teste-por-modelo) | ✅ Implementado (30/11/2026) |
| 2 | [Simular um modelo sobre o histórico sem enviar alertas](#2-simulação-sobre-o-histórico) | ✅ Implementado (30/11/2026) |
| 3 | [Registrar as ocorrências de doença observadas no campo](#3-registro-de-ocorrências-no-campo) | Adiado (decisão de 30/11/2026) |
| 4 | [Generalizar o cálculo dos modelos matemáticos](#4-generalizar-o-cálculo) | ✅ Implementado (30/11/2026) |
| 5 | [Base para modelos de IA sobre os dados das estações](#5-base-para-modelos-de-ia) | Futuro, depois de atualizar Python e Django |
| 6 | [Atualizar Python e Django](#6-atualizar-python-e-django) | Proposto |
| 7 | [Tela de comparação de modelos no painel](#7-tela-de-comparação-de-modelos) | Proposto, depende do 3 para medir acerto |
| 8 | [Tirar o processamento de dentro da requisição da estação](#8-processamento-fora-da-requisição) | Proposto |
| 9 | [Comandos antigos que podem disparar alertas reais](#9-comandos-antigos-que-disparam-alertas) | Proposto |
| 10 | [Requisito não atendido zera o acumulado](#10-requisito-não-atendido-zera-o-acumulado) | ✅ Decidido e implementado (30/11/2026) |
| 11 | [Campos do modelo matemático sem efeito](#11-campos-sem-efeito-no-modelo-matemático) | Proposto |
| 12 | [Qualidade dos dados das estações](#12-qualidade-dos-dados-das-estações) | Aberto, depende do firmware e dos pesquisadores |
| 13 | [Simulação pelo painel](#13-simulação-pelo-painel) | ✅ Implementado com arquivo CSV (30/11/2026); com o histórico das estações, proposto |
| 14 | [Variáveis pelo painel](#14-variáveis-pelo-painel) | Proposto |
| 15 | [Mais regras de acumulação](#15-mais-regras-de-acumulação) | "Horas favoráveis seguidas" implementada (30/11/2026); outras conforme os modelos pedirem |
| 16 | [Erros pequenos encontrados na verificação](#16-erros-pequenos-encontrados-na-verificação) | Proposto |
| 17 | [Backup automático e logs persistentes](#17-backup-automático-e-logs-persistentes) | Proposto, junto com a migração de VM |
| 18 | [Gráficos: dados inválidos no banco e cor dos marcadores](#18-gráficos-dados-inválidos-no-banco-e-cor-dos-marcadores) | Proposto |
| 19 | [Calibrar os modelos da ferrugem de 6 h](#19-calibrar-os-modelos-da-ferrugem-de-6-h) | Em teste desde 30/11/2026, aguardando os pesquisadores |

## 1. Modo de teste por modelo

**Implementado em 30/11/2026.**

Todo modelo matemático tem um **Modo**: **Produção** ou **Teste** (painel → Alertas → Modelos Matemáticos, e admin).

- **Produção:** como sempre: calcula, acumula e envia o alerta pelo Telegram.
- **Teste:** calcula, acumula e registra no histórico os alertas que **teria** disparado, com a origem "Teste (não
  enviado)". Nada é enviado a ninguém. Todo o resto (limite, intervalo entre alertas, zerar o acumulado depois do alerta)
  funciona igual à produção, para que o histórico de um modelo em teste mostre exatamente o que ele faria em produção.
- O alerta manual do painel só oferece e só aceita modelos em produção.
- Modelos já existentes ficam em produção: nada muda para eles.

**Um alerta por doença por usuário.** Com mais de um modelo da mesma doença em produção, ou com uma pessoa que tem
pontos de interesse perto de duas estações, ela receberia um alerta de cada. Agora, quem já recebeu um alerta
automático de uma doença dentro do intervalo entre alertas do modelo (padrão 6 horas, ver item 4) não recebe outro da mesma doença, de nenhum modelo ou estação. O
histórico grava quem recebeu cada alerta (campo Destinatários) e, nos detalhes, quantos foram poupados por já terem
sido avisados.

Código: `MathModel.mode`, `MathModel.recently_alerted_users` e `MathModel.trigger_alert`
([math_model.py](../alerts/models/math_model.py)); `AlertHistory.Origin.TEST` e `AlertHistory.recipients`
([alert_history.py](../alerts/models/alert_history.py)). Migração `alerts/0007`. Testes em
[test_modelos_em_teste.py](../alerts/tests/test_modelos_em_teste.py).

## 2. Simulação sobre o histórico

**Implementado em 30/11/2026.**

Roda um modelo sobre os relatórios já gravados e mostra os alertas que ele teria disparado. Não grava nada e não envia
nada.

```bash
docker compose exec labfito python manage.py simular_modelo <id do modelo>
docker compose exec labfito python manage.py simular_modelo 3 --inicio 2026-10-01 --fim 2026-10-31
docker compose exec labfito python manage.py simular_modelo 3 --estacao EST-1 --csv /code/simulacao.csv
```

- O modelo é copiado para um modelo temporário em teste, e tudo roda numa transação desfeita no fim. O modelo
  original, mesmo em produção, não é tocado, e as estações continuam sendo processadas normalmente durante a simulação.
- Cada relatório passa pelo mesmo código do processamento normal (`Report.processar_modelo`), com o relógio parado na
  hora do relatório. O intervalo entre alertas e as horas mínimas valem como se os relatórios estivessem chegando naquele
  momento.
- O `--csv` grava uma linha por relatório: hora, estação, temperatura, umidade, chuva, valor da fórmula, acumulado
  depois do relatório (zerado quando houve alerta) e se houve alerta.

Uso típico: alterar uma cópia de um modelo (outra constante, outro limite), deixá-la em teste e simular as duas sobre
o mesmo período para comparar quantos alertas cada uma daria e quando.

Código: [simular_modelo.py](../alerts/management/commands/simular_modelo.py). Testes em
[test_modelos_em_teste.py](../alerts/tests/test_modelos_em_teste.py).

## 3. Registro de ocorrências no campo

**Adiado por decisão de 30/11/2026.**

Para saber qual modelo é melhor, é preciso comparar os alertas com o que de fato aconteceu: quando e onde a doença
apareceu. Hoje o sistema guarda só o que os modelos calcularam. A proposta é um cadastro simples de ocorrências (data,
local ou estação, doença, gravidade, quem observou), alimentado pelo painel ou pelo bot. Com ele dá para contar, por
modelo, alertas certos, alarmes falsos e ocorrências sem alerta.

Depende de a equipe de pesquisa definir como as ocorrências serão observadas e registradas.

## 4. Generalizar o cálculo

**Implementado em 30/11/2026.** Antes, o cálculo só servia para fórmulas do tipo da ferrugem: exigia as constantes
`tbs`, `topt`, `tbi`, `rmax` e `c` em todo modelo (sem elas, devolvia 0 em silêncio), conhecia só `t`, `rh` e `rain`,
só rodava com temperatura e umidade, tinha uma única regra de acumulação e 6 horas fixas entre alertas.

### Como funciona agora

1. **Fórmula livre**, avaliada pelo numexpr, com as variáveis cadastradas, as constantes do modelo e as funções do
   numexpr (`where`, `exp`, `log`, `sqrt`, `abs`, `sin`...). Ao salvar, no painel e no admin, a fórmula é conferida:
   sintaxe, funções, e todo nome tem de ser uma variável ou uma constante do modelo. Resultado inválido (divisão por
   zero, potência de base negativa) continua virando 0.
2. **Variáveis cadastráveis** (admin → **Variáveis**): cada uma liga um nome da fórmula às métricas dos tipos de sensor
   que a alimentam, e pode ter um valor para quando faltar. Começa com `t` e `rh` (obrigatórias) e `rain` (0 quando
   falta), ligadas às mesmas métricas de antes. Cada modelo só exige as variáveis que a fórmula dele usa: um modelo só
   de chuva roda mesmo sem temperatura e umidade.
3. **Regra de acumulação por modelo**: *Soma até o limite* (a de sempre, padrão), *Valor do relatório*, *Soma das
   últimas N horas* e *Média das últimas N horas*. As regras de janela usam os resultados já gravados do modelo e
   recomeçam depois de um alerta ou de um requisito não atendido.
4. **Intervalo entre alertas por modelo** (padrão 6 horas): vale para não repetir o alerta do modelo na estação e para
   não mandar outro da mesma doença a quem já recebeu.
5. **Requisito personalizado** passa a funcionar (antes sempre dava "não atendido"): uma expressão com qualquer
   variável, como `(t >= 15) & (rh > 85)`.
6. **A mensagem do alerta** aceita qualquer variável do relatório, como `{lw}`.

### Cadastrar um modelo novo

1. Se o modelo usa uma medida que ainda não é variável (ex.: molhamento foliar), cadastre-a em admin → Variáveis, com
   a métrica do tipo de sensor que a mede (admin → Tipos de sensor).
2. No painel, em Alertas → Modelos Matemáticos, crie o modelo em modo **Teste**: fórmula, constantes, regra de
   acumulação, limite e intervalo entre alertas.
3. Rode `simular_modelo` sobre o histórico para ver quantos alertas ele daria e quando, e deixe-o em teste recebendo os
   dados reais pelo tempo que for preciso.
4. Quando estiver bom, passe-o para **Produção**.

### Preservação do modelo da ferrugem

- A regra "t abaixo de `tbi` vale 0", que antes ficava escondida no código, foi para a fórmula: a migração
  `alerts/0008` reescreve a fórmula dos modelos que têm as cinco constantes da ferrugem como
  `where(t < tbi, 0, <fórmula anterior>)`. Sem isso, com um expoente inteiro, a potência de base negativa passaria a dar
  um número em vez de 0.
- Um teste compara o cálculo novo com uma cópia do antigo em toda uma grade de temperaturas e umidades, para três
  conjuntos de constantes, e a simulação do modelo local deu o mesmo CSV antes e depois.
- Duas mudanças de comportamento, ambas correções: **0 °C** era tratado como 20 °C (`t or 20`) e agora vale 0 °C; e um
  modelo sem as cinco constantes da ferrugem, que antes sempre dava 0, agora calcula a sua fórmula.

### Mudanças no banco

Só adições, nada foi excluído:

| Tabela | Mudança |
|---|---|
| Modelo matemático | Campos regra de acumulação, janela (horas) e intervalo entre alertas, com padrão igual ao comportamento anterior. Fórmula da ferrugem com o `where` (ver acima) |
| Nova: Variáveis | Criada com `t`, `rh` e `rain` |
| Janela de acumulação (`ConditionWindow`) | Campo novo: a hora do relatório que abriu a acumulação em curso, usada pelas regras de janela |
| Requisitos | Só o texto de ajuda da expressão personalizada |
| Constantes, resultados, histórico | Sem mudança |

### Também corrigido

Salvar um modelo pelo painel **apagava todos os resultados dele** e tentava recalcular os últimos 30 dias com um
código que não produzia nada. Agora os resultados ficam; para ver um modelo com os dados já gravados, use
`simular_modelo`.

Código: [formula.py](../alerts/formula.py), [variable.py](../alerts/models/variable.py), `MathModel.evaluate_with_data`,
`_accumulated_value` e `process_accumulation` ([math_model.py](../alerts/models/math_model.py)),
`Report.get_sensor_data` ([report.py](../alerts/models/report.py)), `Requirement._validate_custom_expression`
([requirement.py](../alerts/models/requirement.py)). Testes em
[test_calculo_generalizado.py](../alerts/tests/test_calculo_generalizado.py).

## 5. Base para modelos de IA

**Futuro, depois da atualização do sistema (item 6).** Hoje não há nada para rodar IA sobre os dados das estações: a
tela "Modelos de IA" do painel só faz a curadoria das fotos enviadas pelo bot, para treinar um modelo de imagem. Falta:

- cadastro de modelos (nome, versão, arquivo treinado, entradas e saídas);
- preparação dos dados: séries montadas a partir das leituras (ex.: últimas 24 h de temperatura e umidade);
- execução fora da requisição da estação (item 8);
- uma tabela de resultados comum a modelos matemáticos e de IA, para compará-los do mesmo jeito (item 7);
- o modo de teste (item 1) e a simulação (item 2) valendo também para eles.

## 6. Atualizar Python e Django

O container usa Python 3.7 (sem atualizações de segurança desde 2023) e Django 3.2 (sem suporte desde 2024). As
bibliotecas atuais de IA (PyTorch, TensorFlow, scikit-learn recentes) não instalam no Python 3.7. É pré-requisito do
item 5 e recomendável por segurança mesmo sem ele.

## 7. Tela de comparação de modelos

Uma tela no painel que mostre, por período e estação, os alertas de cada modelo (produção e teste) lado a lado, com os
valores acumulados. Sem o item 3, compara só quantos alertas e quando; com ele, também quem acertou.

## 8. Processamento fora da requisição

O cálculo de todos os modelos e o envio de todas as mensagens acontecem dentro da requisição da estação, que espera
tudo terminar (problema 14 de `alertas-automaticos.md`, documento interno). Com mais modelos, e principalmente com
modelos de IA, isso precisa ir para uma fila ou um processo separado. O Celery, que existe no código para isso, não
funciona (problema 6).

## 9. Comandos antigos que disparam alertas

Os comandos `recriar_janelas` e `testar_alertas` reprocessam relatórios pelo caminho normal e podem **enviar alertas
reais** aos usuários. Não devem ser usados em produção. Sugestão: removê-los ou reescrevê-los sobre o `simular_modelo`.

O mesmo vale para o **admin de Relatórios**: salvar um relatório novo ou editado pelo admin (`ReportAdmin.save_model`)
roda todos os modelos de novo sobre ele. O valor é somado outra vez ao acumulado e pode sair um alerta real. Encontrado
na verificação de 30/11/2026. Sugestão: tirar o reprocessamento do admin, ou fazê-lo só em modelos em teste.

## 10. Requisito não atendido zera o acumulado

**Decidido e implementado em 30/11/2026: um relatório fora dos requisitos zera o acumulado** do modelo na estação (e
cancela um alerta agendado), por enquanto.

Antes, `Report.processar_modelo` pulava o modelo quando um requisito falhava, antes de chegar ao código que zeraria, e
o acumulado ficava parado. Agora quem confere os requisitos é `MathModel.process_accumulation`, que zera. Um relatório
sem as variáveis do modelo continua sendo só ignorado, sem zerar. A simulação (item 2) reproduz a regra nova.

A regra pode ser revista com os pesquisadores: uma oscilação momentânea de um sensor apaga horas de condições
favoráveis.

## 11. Campos sem efeito no modelo matemático

`evaluation_period`, `require_continuous_reports`, `min_positive_reports` e `accumulation_start_hours` aparecem no
formulário e no admin, mas nenhum código os lê. `retrospective_analysis_hours` só é lido por um método que nada chama.
Sugestão: retirá-los do formulário (ou removê-los, com migração) para não dar a impressão de que controlam algo.

## 12. Qualidade dos dados das estações

Problemas já registrados em `alertas-automaticos.md` (documento interno) que distorcem qualquer comparação entre
modelos:

- relatórios reenviados pela estação são somados de novo, e a acumulação usa a hora do servidor (problema 13);
- o tipo de sensor é deduzido pelo nome (problema 11);
- a rota de coleta não tem autenticação (problema 15);
- o acumulado depende da frequência de envio de cada estação (problema 12, reaberto em 30/11/2026 com a remoção do
  intervalo de envio).

## 13. Simulação pelo painel

**Implementado com arquivo CSV em 30/11/2026:** Painel → Alertas → **Simular dados**. Envia um CSV de dados climáticos
(inclusive o do INMET, como baixado), o sistema sugere as colunas, escolhe-se o tempo (quantidade × intervalo = total,
ou as datas do arquivo) e os modelos, e vê-se a comparação, os alertas, o gráfico e o CSV por leitura. Nada é gravado
nem enviado. Código em [alerts/simulacao_csv.py](../alerts/simulacao_csv.py); detalhes e decisões em
[historico-de-implementacoes.md](historico-de-implementacoes.md).

Ainda proposto:

- simular pelo painel também sobre o **histórico de uma estação** (o que o comando `simular_modelo` faz), reaproveitando
  a mesma tela de resultados;
- tirar a simulação de dentro da requisição (item 8), para passar do limite atual de 20 mil leituras × modelos (~30 s).
  Até lá, arquivos maiores precisam ser divididos.

## 14. Variáveis pelo painel

As variáveis das fórmulas são cadastradas só pelo admin. Uma tela no painel, junto dos modelos, facilitaria para a
equipe de pesquisa, mostrando também quais tipos de sensor não alimentam nenhuma variável.

## 15. Mais regras de acumulação

**30/11/2026:** implementada **Horas favoráveis seguidas** (integral da fórmula de 0 a 1 no tempo, pela hora dos
relatórios, com lacuna máxima e interrupção tolerada), usada pelos modelos do item 19. Ela não depende da frequência de
envio da estação, o que resolve o problema 12 para os modelos que a usam.

Antes dela havia quatro regras (soma até o limite, valor do relatório, soma e média das últimas N horas). Outras podem ser
necessárias para modelos futuros, como soma diária (graus-dia, zerando à meia-noite), horas consecutivas acima de um
valor ou máximo da janela. Cada regra nova é um trecho isolado em `MathModel._accumulated_value`, com teste.

## 16. Erros pequenos encontrados na verificação

Encontrados na varredura de 30/11/2026, já existiam antes e não afetam os alertas:

- `/painel/checar-senha/` dá erro 500 quando aberto direto (espera o envio de um formulário com `password`).
- `/tinymce/filebrowser/` e `/tinymce/flatpages_link_list/` dão erro 500: recursos do editor TinyMCE que não estão
  configurados (`filebrowser` e `django.contrib.sites` não estão instalados). Podem ser tirados das URLs.
- O comando `import_database_cepadi` não roda: importa `pandas`, que não está no `requirements.txt`, e lê um arquivo
  fixo `alerts/cepadi.csv`.

## 17. Backup automático e logs persistentes

- Não se sabe se o servidor atual tem rotina de backup. O roteiro de [migração de VM](migracao-nova-vm.md) prevê um
  backup diário do banco e das imagens para fora da VM nova, com teste de restauração.
- Os logs do Django ficam dentro do container (`/var/log/django`) e se perdem a cada recriação. Um volume no
  `docker-compose.yaml` os preservaria.

## 18. Gráficos: dados inválidos no banco e cor dos marcadores

Pendências da correção dos gráficos de 30/11/2026 (ver [graficos.md](graficos.md)):

- **Limpar os dados inválidos já gravados** (leituras com NaN, sem hora, com hora no futuro). Hoje são só ignorados
  pelos gráficos e pelos modelos. Apagar é alteração de dados: exige backup, o diagnóstico de
  [graficos.md](graficos.md#9-como-investigar-um-gráfico-estranho) para saber o volume, e decisão da equipe.
- **Escala de cor dos marcadores** (até 0,3 verde, até 0,6 amarelo, acima vermelho sobre o último valor da fórmula):
  antiga e arbitrária, não usa o limite nem o acumulado do modelo. Poderia ser a fração do acumulado em relação ao
  limite.
- **"Baixar dados" e `/alertas/visualizar/graficos`** não foram revisados e podem ter os mesmos problemas de NaN e de
  leituras sem hora.

## 19. Calibrar os modelos da ferrugem de 6 h

Dois modelos em **teste** desde 30/11/2026 (migração `alerts/0010`), pela premissa "17 a 25 °C e umidade acima de 85 %
durante 6 horas seguidas": um **estrito** e um **com tolerância** a variações naturais (margens de 1 °C e 3 pontos de
umidade que contam parte do tempo, e interrupção de até 1 hora que pausa em vez de zerar). Detalhes em
[historico-de-implementacoes.md](historico-de-implementacoes.md).

Para levar com os pesquisadores:

- as margens e a tolerância (1 °C, 3 pontos, 1 h) são um ponto de partida, não um resultado de pesquisa;
- a umidade de 85 % é um substituto do molhamento foliar; se as estações ganharem sensor de molhamento, ele pode entrar
  como variável;
- com 6 h de limite e 6 h de intervalo entre alertas, um período contínuo e longo dá alerta às 6 h e às 18 h;
- **medir o acerto** de cada modelo depende de saber quando a doença apareceu de fato (item 3, adiado). Até lá, a
  comparação é entre os modelos (quantos alertas, quando) e com a percepção da equipe no campo.
