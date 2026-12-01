# Atualização do ambiente de produção

Guia para levar uma nova versão do Labfito ao servidor de produção. O repositório não tem deploy automático: enviar
código ao GitHub **não altera** o servidor. A atualização é feita à mão, no próprio servidor, seguindo este guia.

O guia tem duas partes:

- o [procedimento padrão](#procedimento-padrão), que vale para toda atualização;
- as [atualizações pendentes](#atualizações-pendentes), com o que cada versão ainda não implantada exige além do
  procedimento padrão (migrações, comandos, conferências).

## Como manter este guia

Este arquivo acompanha o desenvolvimento. A regra:

1. **Toda mudança que exige algo no servidor entra em [Atualizações pendentes](#atualizações-pendentes) no mesmo commit
   ou PR que a introduz.** Exemplos: migração, variável nova no `.env`, comando a rodar uma vez, serviço novo no
   `docker-compose.yaml`, dado a conferir ou cadastrar.
2. Cada entrada diz o commit (ou PR), o que muda para quem usa o sistema, o que fazer no servidor e como conferir.
3. **Depois do deploy**, quem implantou move as entradas para o [Histórico](#histórico-de-implantações), com a data e o
   commit que ficou em produção, e anota o que fugiu do esperado.
4. Se o procedimento padrão mudar (um passo novo para todas as atualizações), mude a seção dele, não só a entrada.
5. Se a mudança for de infraestrutura (serviço, volume, variável de ambiente, integração externa, tarefa agendada),
   atualize também o roteiro de [migração para uma VM nova](migracao-nova-vm.md).

## Antes de começar

- Acesso SSH ao servidor e permissão para usar o Docker nele.
- Escolha um horário de pouco uso: durante a recriação dos containers o site e o bot ficam fora do ar por alguns
  minutos, e alertas automáticos que chegarem nesse intervalo não são processados.
- Leia todas as entradas de [Atualizações pendentes](#atualizações-pendentes) até o commit que será implantado.

## Procedimento padrão

Todos os comandos são rodados na pasta do projeto no servidor.

### 1. Anotar a versão atual

```bash
git log -1 --format='%h %ci %s'
git log -1 --format=%H > ~/labfito-versao-anterior.txt
```

O commit anotado é o ponto de retorno se for preciso [desfazer](#como-desfazer). Compare-o com as entradas pendentes:
tudo o que veio depois dele será implantado agora.

### 2. Fazer backup

Sempre, e obrigatoriamente quando a atualização traz migrações. Um dump do PostgreSQL **não** inclui as imagens: elas
ficam em `media/` e `media-ia/`.

```bash
DATA=$(date +%Y-%m-%d_%H%M)
mkdir -p ~/backups

# Banco
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "${POSTGRES_DB:-$POSTGRES_USER}" -Fc' \
  > ~/backups/labfito-$DATA.dump

# Imagens
tar czf ~/backups/labfito-media-$DATA.tar.gz media media-ia
```

Confira que o dump não está vazio (`ls -lh ~/backups`) antes de seguir.

### 3. Atualizar o código

```bash
git status            # não deve haver alterações locais no servidor
git pull origin master
```

Se `git status` mostrar arquivos alterados no servidor, pare e descubra o motivo antes do `pull`. Ajustes que são só do
servidor (porta, por exemplo) ficam em `docker-compose.override.yml` e no `.env`, que não são versionados.

### 4. Conferir o `.env`

Compare com o `.env.example` e veja se a versão nova pede alguma variável (as entradas pendentes avisam). Em produção:

- `TELEGRAM_BOT_USERNAME=labfito_vacaria_bot`
- `TELEGRAM_BOT_TOKEN` com o token desse bot. O token é guardado pela equipe e nunca vai para o repositório.

Um `docker compose restart` **não** relê o `.env`. Por isso o passo seguinte recria os containers.

### 5. Recriar os containers

```bash
docker compose up -d --build
docker compose ps     # labfito, bot e db devem estar "Up"
```

### 6. Ver as migrações e aplicá-las

```bash
docker compose exec labfito python manage.py showmigrations | grep '\[ \]'   # o que falta aplicar
docker compose exec labfito python manage.py migrate
```

A lista do `showmigrations` deve bater com as migrações citadas nas entradas pendentes. Se aparecer alguma que nenhuma
entrada explica, pare e verifique antes do `migrate`.

### 7. Arquivos estáticos (a confirmar)

Se o servidor roda com `DEBUG = False` e os arquivos de `static/` são servidos por um servidor web, rode
`docker compose exec labfito python manage.py collectstatic --noinput` quando a versão traz CSS, JS ou imagens novos.
**A equipe precisa confirmar como a produção serve os estáticos e atualizar este passo.**

### 8. Passos específicos da versão

Os que estiverem nas [Atualizações pendentes](#atualizações-pendentes), na ordem em que aparecem.

### 9. Conferir

```bash
docker compose logs --tail 50 labfito
docker compose logs --tail 50 bot
```

- **Site:** a página inicial abre, o login funciona e o painel abre para um administrador.
- **Bot:** o log mostra `BOT RODANDO E OUVINDO MENSAGENS!` e nenhum erro `Conflict` (que indica outro processo usando o
  mesmo token). Mande `/ajuda` para o [@labfito_vacaria_bot](https://t.me/labfito_vacaria_bot) e veja se ele responde.
- **Log do Django:** nenhum erro novo em `/var/log/django/debug.log`.
- As conferências listadas nas entradas pendentes.

### 10. Registrar

Mova as entradas implantadas para o [Histórico](#histórico-de-implantações), com a data e o commit, e faça commit
desta mudança no repositório.

## Como desfazer

Se algo der errado depois do deploy:

1. Volte o código para a versão anotada no passo 1:
   ```bash
   git checkout $(cat ~/labfito-versao-anterior.txt)
   docker compose up -d --build
   ```
2. Se a atualização aplicou migrações, **restaure o banco do dump**. Não tente desfazer as migrações uma a uma: nem
   todas têm volta e a ordem entre os apps importa.
   ```bash
   docker compose stop labfito bot
   docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "${POSTGRES_DB:-$POSTGRES_USER}" --clean --if-exists' \
     < ~/backups/labfito-<DATA>.dump
   docker compose start labfito bot
   ```
3. Se a atualização mexeu em `media/` ou `media-ia/` (ex.: um comando que move imagens), restaure também o `.tar.gz`.
4. Volte o servidor para a `master` (`git checkout master`) só depois de corrigir o problema no repositório.

## Nunca em produção

- `python manage.py seed_diseases`: cria culturas e doenças **de exemplo**, para testes locais.
- Usar o token do bot de produção num `.env` local: os dois processos disputam as mensagens e se derrubam (erro
  `Conflict`).
- Editar `docker-compose.yaml` no servidor: ele é o mesmo do desenvolvimento. Ajustes do servidor vão no
  `docker-compose.override.yml`.

## Atualizações pendentes

Mudanças já na `master` que ainda não foram implantadas, da mais antiga para a mais nova.

> O commit em produção no momento em que este guia foi criado não está registrado. No primeiro uso, confira no passo 1
> qual é. Se for anterior a `2693485`, a atualização traz também os PRs #113 a #115 (permissões aditivas, telefone
> opcional no perfil, coluna `profile_id` em `accounts_contribuition`); as migrações deles entram no mesmo `migrate`.

> **Antes de implantar as entradas abaixo:** a produção tem acumulados inflados pelo código antigo, que podem disparar
> alertas falsos logo depois da atualização. A limpeza muda a ordem dos passos 5 e 6 do procedimento padrão. Os
> comandos e o porquê estão em
> [migracao-nova-vm.md → Acumulados inflados herdados do código antigo](migracao-nova-vm.md#acumulados-inflados-herdados-do-código-antigo).

### `6aba75c`: alertas por ponto de interesse, estados da doença e correções do bot

**O que muda para quem usa**

- Alertas automáticos e manuais só chegam a quem tem **ponto de interesse** com a estação dentro do raio. Quem não tem
  ponto não recebe nenhum alerta. O alerta manual ganhou a opção **Todas as estações**.
- O histórico de alertas separa automáticos de manuais.
- Os estados de cada doença (saudável, doente...) viram um cadastro próprio, e a aprovação de imagens de treino no
  painel escolhe doença e estado. A imagem aprovada vai para `media-ia/training/approved/<planta>/<doenca>/<estado>/`.
- A tela **Dados pessoais** mostra a situação do vínculo com o Telegram.
- O bot reinicia sozinho se parar de ouvir mensagens; o `/stop` numa conversa sem vínculo explica como vincular.
- O WhatsApp fica desligado. Código e dados continuam no repositório e no banco.

**Migrações** (todas entram no `migrate` do passo 6)

| Migração | O que faz |
|---|---|
| `alerts/0004_alerthistory_origin` | Cria a origem do histórico e marca como manuais os alertas cujo `details` começa com "Alerta manual" |
| `alerts/0005_station_interval_alerthistory_all_stations` | Permite histórico sem estação. Também cria o intervalo de envio da estação, que a `alerts/0006` da entrada seguinte remove |
| `disease/0006_diseasestate` | Cria o cadastro de estados e copia para ele os estados que cada doença já tinha |
| `telegram_bot/0009_telegramphoto_disease_state_fk` | Liga as imagens já aprovadas ao estado correspondente (criado se faltar) |
| `accounts/0010_desativa_whatsapp` | Tira os campos `whatsapp_*` do modelo do perfil sem apagar colunas nem tabelas: dá `DEFAULT false` às colunas e passa para o banco a regra de exclusão das tabelas do WhatsApp |

Nenhuma delas apaga dados, mas a atualização altera o banco: o backup do passo 2 é obrigatório.

**Passos específicos**

1. Ver se há imagens aprovadas antes da separação por pasta e movê-las:
   ```bash
   docker compose exec labfito python manage.py organize_approved_photos --dry-run
   docker compose exec labfito python manage.py organize_approved_photos   # só se o dry-run listou alguma
   ```
   O comando move arquivos em `media-ia/`: o backup do passo 2 precisa ter incluído essa pasta.

**Conferências**

- Admin → **Estados da doença** (ou a edição de cada doença): cada doença tem os estados esperados.
- Painel → **Módulos em desenvolvimento → Modelos de IA**: a tela de aprovação abre e lista doença e estado.
- Painel → **Alertas → Histórico de Alertas**: a coluna Origem aparece, e os alertas manuais antigos estão marcados
  como manuais.
- Pelo Telegram: `/ajuda` e `/stop` seguido de `/start` respondem normalmente.

**Depois do deploy** (pendências com a equipe, detalhadas no documento interno `Docs/alertas-automaticos.md`, que não
fica no repositório)

- Avisar os usuários de que precisam cadastrar um ponto de interesse para continuar recebendo alertas.
- Conferir as coordenadas das estações: estação sem coordenadas, ou em 0,0, não alcança ninguém.
- Conferir os tipos de sensor cadastrados.

### `d2cd036`: remoção do intervalo de envio das estações

**O que muda para quem usa**

- A estação não tem mais o campo **Intervalo de envio (minutos)**, no painel nem no admin.
- O acumulado dos modelos volta a somar o valor inteiro de cada relatório, sem ponderar pela frequência de envio da
  estação. É o comportamento de antes do `6aba75c`; como o campo nunca foi preenchido, os alertas não mudam.

**Migrações**

| Migração | O que faz |
|---|---|
| `alerts/0006_remove_station_report_interval_minutes` | Remove a coluna do intervalo de envio, criada pela `0005` e sempre vazia |

Implantada junto com o `6aba75c`, a `0005` cria a coluna e a `0006` a remove em seguida, no mesmo `migrate`. Nada a
fazer além do procedimento padrão.

**Conferências**

- Painel → **Alertas → Estações**: o formulário de uma estação abre e salva sem o campo de intervalo.

### `d2cd036`: modo de teste dos modelos e simulação sobre o histórico

Itens 1 e 2 de [sugestoes-e-melhorias.md](sugestoes-e-melhorias.md).

**O que muda para quem usa**

- Cada modelo matemático ganha o campo **Modo**: Produção (envia os alertas, como hoje) ou Teste (só calcula e registra
  no histórico, com a origem "Teste (não enviado)"). Todos os modelos existentes ficam em **Produção**.
- Quem já recebeu um alerta automático de uma doença nas últimas 6 horas não recebe outro da mesma doença, de nenhum
  modelo ou estação. O histórico passa a gravar quem recebeu cada alerta.
- O alerta manual só oferece modelos em produção.
- Comando novo `simular_modelo`, que roda um modelo sobre os relatórios gravados sem gravar nem enviar nada.

**Migrações**

| Migração | O que faz |
|---|---|
| `alerts/0007_mathmodel_mode_alerthistory_test_recipients` | Cria o modo do modelo (todos em produção), a tabela de destinatários de cada alerta e a origem "Teste" no histórico. Não altera nem apaga dados |

**Passos específicos**

Nenhum além do procedimento padrão.

**Conferências**

- Painel → **Alertas → Modelos Matemáticos**: a coluna Modo mostra todos em Produção.
- `docker compose exec labfito python manage.py simular_modelo <id>` com o id de um modelo em produção: mostra os
  alertas do período e termina com "Nada foi gravado no banco nem enviado pelo Telegram." A simulação de um período
  longo pode demorar alguns minutos e não interfere no processamento das estações.
- **Não usar** os comandos `recriar_janelas` e `testar_alertas` em produção: eles podem enviar alertas reais (item 9
  das sugestões).

### `463d4bf`: cálculo generalizado dos modelos e requisito que zera o acumulado

Itens 4 e 10 de [sugestoes-e-melhorias.md](sugestoes-e-melhorias.md).

**O que muda para quem usa**

- Modelos novos podem ter qualquer fórmula sobre as variáveis cadastradas (admin → **Variáveis**), escolher a regra de
  acumulação (soma até o limite, valor do relatório, soma ou média das últimas N horas) e o intervalo entre alertas
  (padrão 6 horas). A fórmula é conferida ao salvar.
- Um relatório fora dos requisitos de um modelo **zera** o acumulado dele na estação. Antes o acumulado ficava parado.
  Isso pode atrasar alertas em relação ao comportamento anterior, quando houver requisitos cadastrados.
- Salvar um modelo pelo painel não apaga mais os resultados dele.
- Para os modelos existentes, o cálculo é o mesmo, com duas correções: 0 °C deixa de valer como 20 °C, e um modelo sem
  as cinco constantes da ferrugem (`tbs`, `topt`, `tbi`, `rmax`, `c`), que sempre dava 0, passa a calcular a fórmula.

**Migrações**

| Migração | O que faz |
|---|---|
| `alerts/0008_variaveis_regras_de_acumulacao` | Cria a tabela de variáveis (com `t`, `rh` e `rain`), os campos de regra, janela e intervalo do modelo (padrão = comportamento anterior) e um campo na janela de acumulação. Reescreve a fórmula dos modelos da ferrugem como `where(t < tbi, 0, ...)`, regra que antes ficava no código. Nada é excluído |

**Passos específicos: deploy em duas etapas, para comparar o modelo da ferrugem antes e depois**

O `simular_modelo` chega no mesmo deploy que a mudança do cálculo. Para ter o "antes" com dados de produção:

1. Etapa 1, código anterior ao cálculo generalizado: depois do backup, em vez de `git pull origin master`:
   ```bash
   git fetch origin
   git checkout 39dc84b
   docker compose up -d --build
   docker compose exec labfito python manage.py migrate
   ```
2. Para cada modelo em produção (o id aparece no admin, na lista de Modelos matemáticos), gravar a simulação dos
   últimos meses:
   ```bash
   docker compose exec labfito python manage.py simular_modelo <id> --inicio <AAAA-MM-DD> --csv /code/antes-<id>.csv
   ```
3. Etapa 2, código atual:
   ```bash
   git checkout master
   git pull origin master
   docker compose up -d --build
   docker compose exec labfito python manage.py migrate
   docker compose exec labfito python manage.py simular_modelo <id> --inicio <AAAA-MM-DD> --csv /code/depois-<id>.csv
   diff antes-<id>.csv depois-<id>.csv
   ```
4. O `diff` deve sair vazio, a não ser:
   - em relatórios com exatamente 0 °C (antes valiam como 20 °C);
   - em modelos com requisitos cadastrados: agora um relatório fora dos requisitos zera o acumulado, o que muda os
     valores acumulados e pode adiar alertas.
   Qualquer outra diferença: pare e investigue antes de seguir. Para voltar, use [Como desfazer](#como-desfazer).
5. Apague os CSVs da pasta do projeto (`rm antes-*.csv depois-*.csv`).

**Conferências**

- Admin → **Variáveis**: `t`, `rh` e `rain`, com as métricas de antes.
- Admin → **Modelos matemáticos**: a fórmula do modelo da ferrugem começa com `where(t < tbi, 0, `.
- Tipos de sensor cujas métricas não alimentam nenhuma variável (as leituras deles não entram em nenhum modelo):
  ```bash
  docker compose exec labfito python manage.py shell -c "from alerts.models import TypeSensor, Variable; m={x for _, ms, _ in Variable.catalog() for x in ms}; print([(t.name, t.metric) for t in TypeSensor.objects.all() if (t.metric or '').lower() not in m])"
  ```
  Uma lista vazia é o esperado. Se aparecer algum tipo que devia contar (por exemplo, temperatura com uma métrica
  diferente), acrescente a métrica à variável certa no admin.
- Painel → **Modelos Matemáticos** → editar um modelo e salvar sem mudar nada: salva sem erro e os resultados continuam
  lá (admin → Resultados dos modelos matemáticos).
- Comando novo `resumo_dados`, que só lê o banco: `docker compose exec labfito python manage.py resumo_dados`. Mostra as
  contagens e a configuração de cada modelo. Guarde a saída: ela será a referência para a
  [migração para uma VM nova](migracao-nova-vm.md).

### `ca38456`: correção dos gráficos do mapa

Ver [graficos.md](graficos.md).

**O que muda para quem usa**

- Os gráficos da janela da estação passam a aparecer e a fazer sentido com os dados já gravados: leituras com NaN, sem
  hora ou no futuro são ignoradas, e cada período tem a sua agregação.
- A aba "Modelo matemático" mostra só os modelos em produção daquela estação.
- As janelas do mapa (balão, janela da estação, barra lateral) passam a caber em telas de celular.
- Nada muda no que é gravado: NaN e infinito enviados pelas estações continuam sendo gravados (só texto não numérico
  é descartado, como antes). Uma falha do sensor deixa de zerar o acumulado dos modelos: o relatório é ignorado pelo
  modelo. Nenhum dado existente é apagado ou alterado.

**Migrações:** nenhuma. **Passos específicos:** nenhum além do procedimento padrão. Nenhum arquivo estático mudou: o
CSS novo fica dentro do `map.html`, então não é preciso `collectstatic`.

**Conferências**

- Antes do deploy, rode o diagnóstico de [graficos.md](graficos.md#9-como-investigar-um-gráfico-estranho) e guarde a
  saída: ela mostra quantas leituras inválidas existem e em quais sensores.
- Depois do deploy, no mapa: abrir uma estação, ver os gráficos de cada sensor em Dia e Total, e a aba dos modelos,
  também num celular.
- Na simulação antes e depois de outras entradas (`simular_modelo`), relatórios com NaN já gravado podem mudar de
  resultado: antes o NaN entrava no cálculo, agora o relatório é ignorado pelo modelo. É esperado.

### Commit seguinte a `eeb6cfd`: modelo da ferrugem de 6 h e simulação com CSV pelo painel

Ver [historico-de-implementacoes.md](historico-de-implementacoes.md).

**O que muda para quem usa**

- Dois modelos novos, **em modo de teste** (não enviam nada): "Ferrugem asiática - 6 h favoráveis (estrito)" e
  "(com tolerância)". Passam a registrar no histórico de alertas, com origem "Teste (não enviado)", os alertas que
  teriam disparado.
- Regra de acumulação nova, **Horas favoráveis seguidas**, e dois campos novos no modelo (maior intervalo sem dados,
  interrupção tolerada). Os modelos existentes não mudam.
- Aba nova **Alertas → Simular dados** no painel (quem vê os modelos matemáticos).

**Migrações**

| Migração | O que faz |
|---|---|
| `alerts/0009_horas_favoraveis_seguidas` | Campos novos no modelo matemático (com padrão) e na janela de condições (vazios). Não altera dados |
| `alerts/0010_modelos_ferrugem_6h` | Cadastra os dois modelos, em teste, ligados à doença cujo nome tem "ferrugem" (e "asi") e às estações dos modelos ativos dela. Não toca em modelo existente; se já houver um com o mesmo nome, pula |

**Passos específicos:** nenhum além do procedimento padrão. Nenhum arquivo estático novo (CSS e JS dentro do template;
o Plotly vem do mesmo CDN do mapa).

**Conferências**

- Painel → Modelos Matemáticos: os dois modelos aparecem em **Teste**, com a doença e as estações certas. Se a doença
  ficou vazia (nome diferente em produção), escolha-a no painel. Revise as estações: as de coordenadas 0,0 ou de teste
  ligadas ao modelo da ferrugem (ver [migracao-nova-vm.md](migracao-nova-vm.md)) também foram ligadas a eles; em teste
  isso não envia nada, mas polui a comparação.
- Painel → Alertas → Simular dados: enviar um CSV pequeno (por exemplo, alguns dias do INMET de Vacaria) e conferir as
  colunas sugeridas e o resultado.
- Depois de alguns dias, o Histórico de Alertas deve ter alertas de origem "Teste (não enviado)" dos modelos novos
  quando houver noites úmidas e amenas.

## Histórico de implantações

Entradas movidas de [Atualizações pendentes](#atualizações-pendentes) depois de implantadas, da mais recente para a
mais antiga. Formato:

```
### AAAA-MM-DD: <commit em produção> (<quem implantou>)
- Entradas implantadas: <commits/PRs>
- Observações: <o que fugiu do esperado, ou "nenhuma">
```

Nenhuma implantação registrada ainda.
