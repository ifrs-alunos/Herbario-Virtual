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
| 4 | [Generalizar o cálculo dos modelos matemáticos](#4-generalizar-o-cálculo) | Em discussão |
| 5 | [Base para modelos de IA sobre os dados das estações](#5-base-para-modelos-de-ia) | Futuro, depois de atualizar Python e Django |
| 6 | [Atualizar Python e Django](#6-atualizar-python-e-django) | Proposto |
| 7 | [Tela de comparação de modelos no painel](#7-tela-de-comparação-de-modelos) | Proposto, depende do 3 para medir acerto |
| 8 | [Tirar o processamento de dentro da requisição da estação](#8-processamento-fora-da-requisição) | Proposto |
| 9 | [Comandos antigos que podem disparar alertas reais](#9-comandos-antigos-que-disparam-alertas) | Proposto |
| 10 | [Requisito não atendido não zera o acumulado](#10-requisito-não-atendido-não-zera-o-acumulado) | Para decidir |
| 11 | [Campos do modelo matemático sem efeito](#11-campos-sem-efeito-no-modelo-matemático) | Proposto |
| 12 | [Qualidade dos dados das estações](#12-qualidade-dos-dados-das-estações) | Aberto, depende do firmware e dos pesquisadores |
| 13 | [Simulação pelo painel](#13-simulação-pelo-painel) | Proposto |

## 1. Modo de teste por modelo

**Implementado em 30/11/2026.**

Todo modelo matemático tem um **Modo**: **Produção** ou **Teste** (painel → Alertas → Modelos Matemáticos, e admin).

- **Produção:** como sempre: calcula, acumula e envia o alerta pelo Telegram.
- **Teste:** calcula, acumula e registra no histórico os alertas que **teria** disparado, com a origem "Teste (não
  enviado)". Nada é enviado a ninguém. Todo o resto (limite, regra das 6 horas, zerar o acumulado depois do alerta)
  funciona igual à produção, para que o histórico de um modelo em teste mostre exatamente o que ele faria em produção.
- O alerta manual do painel só oferece e só aceita modelos em produção.
- Modelos já existentes ficam em produção: nada muda para eles.

**Um alerta por doença por usuário.** Com mais de um modelo da mesma doença em produção, ou com uma pessoa que tem
pontos de interesse perto de duas estações, ela receberia um alerta de cada. Agora, quem já recebeu um alerta
automático de uma doença nas últimas 6 horas não recebe outro da mesma doença, de nenhum modelo ou estação. O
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
  hora do relatório. A regra das 6 horas e as horas mínimas valem como se os relatórios estivessem chegando naquele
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

**Em discussão.** Hoje o cálculo só serve para fórmulas do tipo da ferrugem:

- `MathModel.evaluate_with_data` exige as constantes `tbs`, `topt`, `tbi`, `rmax` e `c` em qualquer modelo e devolve
  0, sem erro visível, se faltar alguma. Também faz uma verificação própria da fórmula da ferrugem (base negativa).
- Só existem as variáveis `t`, `rh` e `rain`, e a temperatura ausente vira 20 °C.
- A regra de acumulação é uma só para todos os modelos (somar até o limite), e as 6 horas entre alertas são fixas no
  código.

### Como funcionaria

1. **Fórmula livre.** Ao salvar o modelo, o sistema confere se toda constante e variável usada na fórmula existe, e
   mostra o erro na hora, em vez de calcular 0 em produção. As verificações próprias da ferrugem saem; elas não mudam
   o resultado, porque quando são acionadas a conta daria inválida, que já é tratada como 0.
2. **Variáveis cadastráveis.** Uma tabela liga cada variável da fórmula (`t`, `rh`, `rain`, e no futuro molhamento
   foliar, vento...) aos tipos de sensor, no lugar da lista fixa em `Report.get_sensor_data`. Cada modelo passa a
   exigir só as variáveis que usa, em vez de sempre temperatura e umidade.
3. **Regra de acumulação por modelo.** "Somar até o limite" (a atual) seria o padrão. Outras opções: média das últimas
   N horas, soma diária, valor instantâneo. Cada regra é uma peça de código isolada.
4. **Intervalo entre alertas por modelo**, com padrão de 6 horas (hoje fixo no código).

### Mudanças no banco

Só adições, nada é excluído:

| Tabela | Mudança |
|---|---|
| Modelo matemático | 3 campos novos, com padrão igual ao comportamento atual: regra de acumulação, janela (horas) e intervalo entre alertas |
| Nova: Variáveis | Criada já com `t`, `rh` e `rain`, ligadas aos mesmos tipos de sensor de hoje |
| Requisitos | O "parâmetro" (hoje temperatura, umidade ou personalizado) passa a aceitar as variáveis cadastradas |
| Constantes, resultados, histórico, janelas de acumulação | Sem mudança. Médias móveis podem ser calculadas a partir dos resultados já gravados |

Remover os campos sem efeito (item 11) é uma decisão à parte, não necessária para este item.

### Pontos de atenção

- **O modelo da ferrugem está em produção.** O código do cálculo muda; a simulação (item 2) antes e depois da mudança,
  sobre o mesmo período, precisa dar resultados idênticos.
- **"Dados mínimos"** deixa de ser sempre temperatura e umidade: um modelo só de chuva, por exemplo, hoje nunca roda.
- **O significado do acumulado muda com a regra** (numa média móvel não é soma). Telas e gráficos precisam deixar isso
  claro.
- **A mensagem de alerta** só aceita as variáveis fixas (`{t}`, `{rh}`, `{rain}`) e passaria a aceitar as cadastradas.
- **O item 10 precisa estar decidido** (requisito não atendido zera ou só pula o relatório), porque a nova estrutura
  tem de definir isso explicitamente.

### Trabalho em produção

1. Implantar antes os itens 1 e 2. Com o código atual, rodar `simular_modelo` no modelo da ferrugem sobre um período
   longo e guardar o CSV.
2. Deploy do item 4 e `migrate` (campos novos com padrão e a tabela de variáveis já preenchida).
3. Rodar a mesma simulação e comparar com o CSV do passo 1: precisam ser iguais.
4. Conferir os tipos de sensor cadastrados, dos quais as variáveis dependem (problema 11 de `alertas-automaticos.md`).

Nada muda para os usuários.

### O que isso permite

- Criar pelo painel, sem programar, modelos com qualquer fórmula sobre as variáveis cadastradas e uma das regras de
  acumulação existentes, e avaliá-los com o modo de teste e a simulação.
- Usar um sensor novo cadastrando a variável no admin.
- Só uma regra de acumulação de tipo novo exige código, isolado num ponto.
- Regras de acumulação, resultados e modo de teste formam a base que os modelos de IA (item 5) vão reaproveitar.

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

## 10. Requisito não atendido não zera o acumulado

A documentação interna diz que um requisito não atendido zera o acumulado do modelo. No processamento real, porém,
`Report.processar_modelo` pula o modelo quando o requisito falha, antes de chegar ao código que zeraria. Na prática o
acumulado fica parado e continua a crescer no próximo relatório favorável. É preciso decidir com os pesquisadores qual
é o comportamento certo; a simulação (item 2) reproduz o comportamento atual, qualquer que seja.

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

Hoje a simulação é um comando. Uma tela no painel (escolher modelo, estação e período, ver os alertas e baixar o CSV)
permitiria que a equipe de pesquisa a usasse sem acesso ao servidor. Para períodos longos, precisa rodar fora da
requisição (item 8).
