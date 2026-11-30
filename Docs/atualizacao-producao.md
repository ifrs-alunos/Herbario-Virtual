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

### `6aba75c`: alertas por ponto de interesse, estados da doença e correções do bot

**O que muda para quem usa**

- Alertas automáticos e manuais só chegam a quem tem **ponto de interesse** com a estação dentro do raio. Quem não tem
  ponto não recebe nenhum alerta. O alerta manual ganhou a opção **Todas as estações**.
- O histórico de alertas separa automáticos de manuais. A estação ganhou o campo **Intervalo de envio (minutos)**.
- Os estados de cada doença (saudável, doente...) viram um cadastro próprio, e a aprovação de imagens de treino no
  painel escolhe doença e estado. A imagem aprovada vai para `media-ia/training/approved/<planta>/<doenca>/<estado>/`.
- A tela **Dados pessoais** mostra a situação do vínculo com o Telegram.
- O bot reinicia sozinho se parar de ouvir mensagens; o `/stop` numa conversa sem vínculo explica como vincular.
- O WhatsApp fica desligado. Código e dados continuam no repositório e no banco.

**Migrações** (todas entram no `migrate` do passo 6)

| Migração | O que faz |
|---|---|
| `alerts/0004_alerthistory_origin` | Cria a origem do histórico e marca como manuais os alertas cujo `details` começa com "Alerta manual" |
| `alerts/0005_station_interval_alerthistory_all_stations` | Cria o intervalo de envio da estação (vazio em todas) e permite histórico sem estação |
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
- Conferir os tipos de sensor cadastrados e cadastrar o intervalo de envio de cada estação, depois do aval dos
  pesquisadores.

## Histórico de implantações

Entradas movidas de [Atualizações pendentes](#atualizações-pendentes) depois de implantadas, da mais recente para a
mais antiga. Formato:

```
### AAAA-MM-DD: <commit em produção> (<quem implantou>)
- Entradas implantadas: <commits/PRs>
- Observações: <o que fugiu do esperado, ou "nenhuma">
```

Nenhuma implantação registrada ainda.
