# Herbário Virtual
Herbário Virtual de plantas daninhas

OBS: SE RODAR ESSE PROJETO PELA PRIMERA VEZ, CRIE UM ARQUIVO DENTRO DA PASTA 'config' CHAMADO 'local_settings.py' E COLOQUE
AS CONFIGURAÇÕES DO AMBIENTE LOCAL, INCLUINDO, OBRIGATORIAMENTE, OS DADOS LOCAIS DO BANCO DE DADOS. DO CONTRÁRIO, UM ERRO
SERÁ DISPARADO.

### Ambiente de desenvolvimento

#### Docker
Para executar o projeto em um ambiente de desenvolvimento, é necessário ter o Docker e Docker Compose instalados. 

Siga as instruções do site oficial: https://docs.docker.com/get-docker/

#### Executando o projeto
1. Clone o repositório

2. Abra a pasta do projeto no seu editor de código de preferência

3. Crie o arquivo `.env` a partir do modelo: `cp .env.example .env`
   - O arquivo `.env` é um arquivo de configuração usado no Docker Compose, onde você pode definir variáveis de ambiente para o projeto
   - O `.env` **não é versionado** (está no `.gitignore`): cada ambiente tem o seu, com as próprias senhas e tokens
   - Veja a seção [Variáveis de ambiente](#variáveis-de-ambiente) para o que cada variável faz, e a seção [Bot do Telegram](#bot-do-telegram) para configurar o bot

4. Edite o arquivo `local_settings.py` dentro da pasta `config` com as configurações do ambiente local
   - O arquivo `local_settings.py` é um arquivo de configuração do Django, onde você pode definir as configurações do ambiente local
   - Você pode copiar o arquivo `local_settings.py.example` e renomeá-lo para `local_settings.py` para facilitar
   - Você pode definir outras configurações do ambiente local conforme necessário
   - A configuração do banco de dados pode ser realizada da seguinte forma:
   
    ```py
   DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql_psycopg2',
        'NAME': os.environ.get("POSTGRES_DB"),
        'USER': os.environ.get("POSTGRES_USER"),
        'PASSWORD': os.environ.get("POSTGRES_PASSWORD"),
        'HOST': "db",
        'PORT': '5432'
        }
    }
    ```

5. Execute o comando `docker compose up` na raiz do projeto
   - Isso vai criar os containers do projeto e instalar as dependências, bem como subir o banco de dados
   - Sobem três serviços: `labfito` (o site), `bot` (o bot do Telegram) e `db` (PostgreSQL)

6. Acesse o projeto em http://localhost:8000 

7. Para executar comandos de gerenciamento do Django, execute o comando `docker compose run labfito python manage.py <comando>`
   #### Exemplos: 
   - Criar super usuário `docker compose run labfito python manage.py createsuperuser`
   - Criar migrações `docker compose run labfito python manage.py makemigrations`
   - Aplicar migrações `docker compose run labfito python manage.py migrate`
   - Rodar os testes `docker compose run labfito python manage.py test accounts dashboard disease herbarium telegram_bot`

#### Ajustes só da sua máquina (outra porta, por exemplo)
Se a porta 8000 já estiver em uso, **não altere o `docker-compose.yaml`**, que é o mesmo de produção. Crie um arquivo
`docker-compose.override.yml` na raiz do projeto. O Docker Compose lê esse arquivo automaticamente, e ele está no
`.gitignore`:

```yaml
services:
  labfito:
    ports: !override
      - "8001:8000"
```

### Variáveis de ambiente

Todas ficam no `.env` de cada ambiente. O modelo com os nomes está em `.env.example`.

| Variável | Para que serve |
|---|---|
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Banco de dados |
| `SECRET_KEY` | Chave secreta do Django |
| `SITE_URL` | Endereço público do site, usado nas mensagens do bot. Padrão: `https://labfito.vacaria.ifrs.edu.br` |
| `TELEGRAM_BOT_USERNAME` | Nome do bot do Telegram, **sem** o `@`. Padrão: `labfito_vacaria_bot` (produção) |
| `TELEGRAM_BOT_TOKEN` | Token do bot do Telegram. **Sem valor padrão**: sem ele, o bot não funciona |

Depois de alterar o `.env`, recrie os containers com `docker compose up -d`. Um `docker compose restart` **não** relê o `.env`.

### Bot do Telegram

O sistema envia alertas e recebe imagens por um bot do Telegram. **Cada ambiente usa o seu próprio bot**, para que
testes nunca cheguem a usuários reais:

| Ambiente | Bot |
|---|---|
| Produção | [@labfito_vacaria_bot](https://t.me/labfito_vacaria_bot) |
| Desenvolvimento | `@labfito_teste_bot`, ou um bot seu criado no [@BotFather](https://t.me/BotFather) |

Regras:

- **O token nunca vai para o código nem para o repositório**, que é público. Ele fica só no `.env` de cada ambiente.
  Quem tiver um token exposto por engano deve revogá-lo no @BotFather (`/revoke`) e gerar outro.
- **Nunca use o token de produção no seu `.env` local.** O Telegram só permite uma instância lendo mensagens por bot.
  Com o mesmo token nos dois lugares, o bot local e o de produção se derrubam alternadamente (erro `Conflict` no log).
- Se `TELEGRAM_BOT_TOKEN` estiver vazio, o serviço `bot` fica parado, avisando no log a cada hora, e nenhum alerta sai
  pelo Telegram. O site continua funcionando normalmente. Depois de preencher o token, recrie o serviço com
  `docker compose up -d bot`.
- Se o bot parar de ouvir mensagens (sem rede ao iniciar, token recusado), o processo encerra com erro e o Docker o
  reinicia sozinho. Para acompanhar: `docker compose logs -f bot`.

No `.env` de desenvolvimento:

```
TELEGRAM_BOT_USERNAME=labfito_teste_bot
TELEGRAM_BOT_TOKEN=<token do bot de teste>
```

#### Imagens enviadas ao bot

Contribuidores e administradores com a conta vinculada podem enviar imagens (uma ou várias, avulsas ou em álbum). O bot
pergunta se elas servem para **treinar** (resposta `1`) ou **testar** (resposta `2`) o modelo, uma vez por lote, e só
então baixa os arquivos:

| Resposta | Pasta |
|---|---|
| `1` — treinar | `media-ia/training/pending/` |
| `2` — testar | `media-ia/test/` |

Depois da resposta `1`, o bot pede uma breve descrição de cada imagem de treino (planta, se está saudável, que doença
pode ter). Num lote com várias imagens, ele marca cada uma com um número e a pessoa responde uma linha por imagem
(`1 - Folha de soja saudável`), numa mensagem só ou em várias. A imagem só vai para a revisão depois de descrita.

As imagens de treino só entram no modelo depois de revisadas por um administrador no painel, em **Módulos em
desenvolvimento → Modelos de IA** (permissão `telegram_bot.approve_telegramphoto`, do grupo `admins`). Isso vale também
para as imagens enviadas por um administrador. Na revisão, quem aprova escolhe a doença (a planta é a cultura dela) e o
estado, um dos estados cadastrados para aquela doença. Aprovar move o arquivo para
`media-ia/training/approved/<planta>/<doenca>/<estado>/` (ex.: `soja/ferrugem-asiatica/doente/`), pasta criada na
primeira aprovação de cada combinação. Reprovar apaga só o arquivo: o registro fica no banco com a decisão, quem decidiu
e quando. Imagens de teste não passam por revisão. Imagens de treino gravadas antes da revisão existir (direto em
`media-ia/training/`) também aparecem na fila.

Imagens aprovadas antes da separação por pasta, ou cuja doença ou estado mudou depois, são reorganizadas com:

```
docker compose exec labfito python manage.py organize_approved_photos --dry-run   # só mostra o que faria
docker compose exec labfito python manage.py organize_approved_photos
```

O comando pode ser rodado mais de uma vez. Imagens sem doença ou estado (apagados depois da aprovação) ficam onde estão
e aparecem no relatório.

O banco (`TelegramPhoto`) guarda só os dados do envio e o caminho do arquivo relativo a `media-ia/`; o binário fica na
pasta. `media-ia/` não é servida pelo site e as imagens não são versionadas. No admin, a pré-visualização passa por uma
rota restrita à equipe.

#### Comandos e ajuda

| Comando | O que faz |
|---|---|
| `/start` | Vincula a conversa à conta do Labfito (pelo `@` informado no perfil) e volta a receber alertas |
| `/stop` | Para de receber alertas, sem desfazer o vínculo. Numa conversa sem vínculo, explica como vincular |
| `/teste` | Mostra um exemplo de alerta |
| `/ajuda` ou `/help` | Explica o que o bot faz para o tipo de conta de quem pergunta |

Qualquer mensagem que o bot não sabe tratar (texto solto, comando inexistente, figurinha, áudio, vídeo...) recebe a
mesma ajuda, chamando a pessoa pelo nome. Há um texto para cada tipo de conta: sem vínculo, usuário comum, contribuidor
e administrador.

#### Formatação dos alertas

As mensagens usam o Markdown do Telegram, em que `_`, `*`, `` ` `` e `[` têm significado. No alerta automático, os
nomes da estação e do modelo são escapados. Se mesmo assim o Telegram recusar a formatação (por exemplo, um `_` sem par
na mensagem digitada no alerta manual), o envio é refeito em texto simples: o alerta chega sem negrito, mas chega.

### Pontos de interesse

Em **Alertas → Pontos de Interesse**, no painel, cada usuário cadastra os locais para os quais quer receber alertas:
endereço urbano, endereço rural, coordenadas ou uma estação já cadastrada. Cada ponto tem um raio em km (padrão 20). Os
pontos do usuário logado aparecem no mapa (`/alertas/mapa`) junto das estações. Os alertas, automáticos e manuais, só
chegam a quem tem pelo menos um ponto com a estação dentro do raio (ver `alerts/recipients.py`).

O fundo dos mapas vem do [OpenStreetMap](https://www.openstreetmap.org/), sem conta, token nem custo. A política de uso
dele pede atribuição visível e o `Referer` do site; por isso as páginas com mapa têm uma
`<meta name="referrer" content="strict-origin-when-cross-origin">`.

A busca de endereços usa o [Nominatim](https://nominatim.org/) (OpenStreetMap), consultado pelo servidor. Por isso o
servidor precisa de acesso de saída a `nominatim.openstreetmap.org`. Endereço rural costuma não ser encontrado; nesse
caso o usuário marca o local clicando no mapa. `GEOCODING_URL` e `GEOCODING_USER_AGENT` podem ser definidas no settings
para trocar o serviço ou a identificação enviada a ele, mas não são obrigatórias.

Os testes ficam em `alerts/tests/test_interest_points.py`. Rode o módulo pelo nome, porque os outros testes de `alerts`
estão quebrados:

```bash
docker compose exec labfito python manage.py test alerts.tests.test_interest_points
```

### Modelos matemáticos: cadastro, teste e simulação

Modelos novos são cadastrados pelo painel (Alertas → Modelos Matemáticos), sem programar:

- **Fórmula** livre, com as variáveis cadastradas no admin (**Variáveis**: `t`, `rh`, `rain` e as que forem criadas,
  cada uma ligada às métricas dos tipos de sensor), as constantes do modelo e funções como `where`, `exp`, `log` e
  `sqrt`. A fórmula é conferida ao salvar.
- **Regra de acumulação**: soma até o limite, valor do relatório, soma ou média das últimas N horas, ou **horas
  favoráveis seguidas** (tempo pela hora dos relatórios, independente da frequência de envio da estação).
- **Intervalo entre alertas** (padrão 6 horas).
- **Requisitos**: um relatório fora dos requisitos zera o acumulado do modelo na estação.

Cada modelo matemático tem um **Modo**. Em **Produção**, envia os alertas pelo Telegram. Em **Teste**, calcula e
registra no histórico os alertas que teria disparado (origem "Teste (não enviado)"), sem enviar nada: serve para
avaliar modelos novos com os dados reais, em paralelo aos de produção. Uma pessoa recebe no máximo um alerta automático
de cada doença dentro do intervalo entre alertas do modelo, mesmo com vários modelos da doença em produção.

Para avaliar um modelo com os relatórios já gravados, sem gravar nem enviar nada:

```bash
docker compose exec labfito python manage.py simular_modelo <id do modelo> [--estacao <station_id>] \
  [--inicio AAAA-MM-DD] [--fim AAAA-MM-DD] [--csv arquivo.csv]
```

Para testar modelos com dados de um arquivo CSV (por exemplo, do INMET), sem gravar nem enviar nada, use o painel:
**Alertas → Simular dados**. O sistema identifica as colunas, e mostra os alertas e o acumulado de cada modelo escolhido.

Os próximos passos para rodar e comparar vários modelos (e, no futuro, modelos de IA) estão em
[Docs/sugestoes-e-melhorias.md](Docs/sugestoes-e-melhorias.md), e o registro do que já foi implementado, em
[Docs/historico-de-implementacoes.md](Docs/historico-de-implementacoes.md).

### Gráficos das estações

O mapa (`/alertas/mapa`) mostra, ao clicar numa estação, os gráficos das leituras de cada sensor e dos modelos
matemáticos dela. O funcionamento (recebimento, leituras válidas, períodos, rotas, desenho) e como investigar um gráfico
estranho estão em [Docs/graficos.md](Docs/graficos.md).

### Produção

O repositório não tem deploy automático. Enviar código ao GitHub **não altera** o servidor: a atualização é feita no
próprio servidor, seguindo o guia [Docs/atualizacao-producao.md](Docs/atualizacao-producao.md). Ele tem o
procedimento completo (backup, atualização, migrações, conferência e como desfazer) e a lista do que cada versão ainda
não implantada exige no servidor.

**Toda mudança que exige algo no servidor** (migração, variável nova no `.env`, comando a rodar uma vez, dado a
conferir) **entra na seção "Atualizações pendentes" desse guia, no mesmo commit ou PR.**

A produção será levada para uma VM nova. O roteiro (backup, ensaio, corte, conferência e como voltar atrás) está em
[Docs/migracao-nova-vm.md](Docs/migracao-nova-vm.md), que precisa acompanhar toda mudança de infraestrutura: serviço,
volume, variável de ambiente, integração externa ou tarefa agendada nova.
