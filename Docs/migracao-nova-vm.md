# Migração da produção para uma nova VM

Roteiro para levar o Labfito do servidor atual para uma máquina virtual nova, sem perder dados: banco, imagens,
modelos matemáticos, usuários, vínculos com o Telegram e configurações.

**Situação:** planejada, ainda não realizada. Este documento é mantido atualizado conforme o sistema evolui (ver
[Como manter](#como-manter-este-documento)), para estar pronto quando a migração for marcada.

Documentos relacionados: [atualizacao-producao.md](atualizacao-producao.md) (deploy de versões novas) e
[historico-de-implementacoes.md](historico-de-implementacoes.md).

## Pendências da produção

Pendências do sistema em produção que precisam ser resolvidas na primeira vez que o código atual rodar com os dados de
produção. Isso acontece na atualização de versão do servidor atual (ver
[atualizacao-producao.md](atualizacao-producao.md)) ou, se a migração for feita antes dela, na VM nova. Marque cada
uma como resolvida, com a data, quando for feita.

### Acumulados inflados herdados do código antigo

**Situação:** pendente. Encontrada no teste de ponta a ponta de 30/11/2026, no ambiente local.

**O problema.** A produção roda uma versão anterior ao `6aba75c`, com dois defeitos já corrigidos no código atual:

- cada relatório era processado **duas vezes**, e o valor entrava em dobro no acumulado;
- o alerta automático **não conseguia ser gravado** (faltava um campo obrigatório), então o acumulado nunca voltava a
  zero depois de atingir o limite.

O acumulado de cada modelo e estação (`ConditionWindow.current_accumulated_value`) pode, portanto, estar muito acima do
real e crescendo há semanas. No teste local, o primeiro relatório processado pelo código novo encontrou 2,7 acumulados
pelo código antigo e disparou o alerta com 3,6 em vez de 0,9.

**O risco.** Com o código novo, o primeiro relatório favorável depois da atualização pode disparar **um alerta
imediato, com valor inflado**, para todos os usuários com ponto de interesse perto da estação, sem que as condições
atuais justifiquem.

**O que fazer:** zerar os acumulados **depois do `migrate` e antes de o site voltar a receber relatórios**, para que cada
modelo recomece a contar com o código novo.

1. Antes da atualização, com o código antigo ainda no ar, registre os valores atuais (para o histórico e para decidir se
   algum deve ser mantido):
   ```bash
   docker compose exec labfito python manage.py shell -c "from alerts.models.tempo_de_analise import ConditionWindow as W; [print(w.math_model_id, w.math_model.name, '|', w.station.station_id, '| acumulado', round(w.current_accumulated_value, 3), '| limite', w.math_model.alert_threshold, '| ativa', w.is_accumulation_active) for w in W.objects.select_related('math_model', 'station').order_by('math_model_id')]" > ~/acumulados-antes.txt
   ```
2. Na atualização, troque `docker compose up -d --build` + `migrate` por esta ordem, para que nenhum relatório seja
   processado entre a migração e a limpeza:
   ```bash
   docker compose build
   docker compose stop labfito bot
   docker compose run --rm labfito python manage.py migrate
   docker compose run --rm labfito python manage.py shell -c "from alerts.models.tempo_de_analise import ConditionWindow as W; print(W.objects.update(current_accumulated_value=0.0, is_accumulation_active=False, accumulation_start=None, accumulation_start_report=None, last_valid_report=None, expected_alert_time=None), 'janela(s) zerada(s)')"
   docker compose up -d
   ```
   O campo `accumulation_start_report` só existe depois da migração `alerts/0008`: a limpeza tem de vir depois do
   `migrate`.
3. Confira que todos os acumulados estão em 0 (repita o comando do passo 1) e acompanhe os primeiros alertas no
   histórico do painel.

Os resultados já gravados (`MathModelResult`) e o histórico de alertas não são apagados: só o acumulado em curso
recomeça. Na migração para a VM nova, se a limpeza já tiver sido feita na atualização do servidor atual, não há nada a
repetir.

### Pré-requisitos dos alertas automáticos

**Situação:** pendente. Levantado em 30/11/2026. Providenciar **antes da migração para a VM nova**; a maior parte pode
ser feita já, no servidor atual.

O código dos alertas automáticos está pronto e testado de ponta a ponta no ambiente local (relatório da estação →
cálculo imediato do modelo → alerta no Telegram). O que falta são dados e informações de produção:

| # | Pré-requisito | Por que importa | Como providenciar | Situação |
|---|---|---|---|---|
| 1 | **Nomes de sensor que as estações enviam** (`sensor_name`) e a métrica de cada um | O nome vira um tipo de sensor, cuja métrica vira uma variável da fórmula (`t`, `rh`, `rain`). Um nome sem cadastro ganha a métrica pelo nome: com "temp" vira temperatura, com "hum" vira umidade, **qualquer outro vira chuva**, e o modelo da ferrugem nunca roda, sem erro visível | Rodar o [diagnóstico](#diagnóstico-das-estações) no servidor atual. Tipo com métrica errada: corrigir em admin → Tipos de sensor (ou, no código atual, acrescentar a métrica à variável certa em admin → Variáveis) | Pendente |
| 2 | **`chipid` de cada estação igual ao `station_id` cadastrado** | Relatório com `chipid` desconhecido é recusado | Diagnóstico: estação cadastrada que "nunca enviou" pode estar enviando com outro `chipid` (ver o log de erros `Estação ... não encontrada`) | Pendente |
| 3 | **As estações estão enviando dados hoje** | Sem relatórios, não há cálculo nem alerta | Diagnóstico: último relatório e quantidade na última semana de cada estação | Pendente |
| 4 | **Coordenadas de todas as estações** | Estação sem coordenadas, ou em 0,0, não alcança ninguém. Três estações ligadas ao modelo da ferrugem estão em 0,0, e uma parece ser de teste ("Estação Falsa Leonardo") | Corrigir as coordenadas, desligar a estação do modelo ou removê-la (decisão da equipe) | Pendente |
| 5 | **Estações enviam para o domínio ou para um IP fixo** | Se for IP, as estações param de chegar quando a VM mudar | Ver [Estações: domínio ou IP](#estações-domínio-ou-ip) | Pendente |
| 6 | **Usuários com ponto de interesse e Telegram vinculado** | Desde o `6aba75c`, quem não tem ponto de interesse perto da estação não recebe nenhum alerta | Avisar os usuários antes do deploy do código atual; conferir em admin → Pontos de interesse | Pendente |
| 7 | **Acumulados inflados do código antigo** | Alerta falso logo depois da atualização | Ver [Acumulados inflados](#acumulados-inflados-herdados-do-código-antigo) | Pendente |
| 8 | **Configuração do modelo da ferrugem aprovada pelos pesquisadores**: limite, constantes, requisitos e horas mínimas | O acumulado depende da frequência de envio de cada estação (problema 12 de `alertas-automaticos.md`, documento interno): o mesmo modelo alerta com cerca de 10 h de condições numa estação que envia a cada 10 min e com 31 h numa que envia de hora em hora. "Horas mínimas" dependem do Celery, que não funciona: o alerta só sai no relatório seguinte ao prazo | Levar aos pesquisadores; testar mudanças com o modo de teste e o `simular_modelo` | Pendente |
| 9 | **Token do bot de produção** | Sem ele, nenhum alerta sai | Copiar o `.env` do servidor atual (Fases 1 e 3) | Previsto no roteiro |

Os **gráficos** do mapa dependem dos mesmos dados. Leituras inválidas já gravadas (NaN, sem hora, hora errada) são
ignoradas desde a correção dos gráficos, mas vale rodar junto o diagnóstico de
[graficos.md](graficos.md#9-como-investigar-um-gráfico-estranho), que mostra quantas existem e em quais sensores.

Pendências do firmware que afetam a **qualidade** dos alertas, mas não impedem o funcionamento (problemas 13 e 15 de
`alertas-automaticos.md`): se a estação envia a hora da leitura (`time`); se reenvia o relatório quando não recebe
resposta (o reenvio é somado de novo); se consegue enviar um token de autenticação (hoje qualquer pessoa que saiba o
`chipid` pode enviar leituras).

#### Diagnóstico das estações

Responde aos itens 1, 2 e 3. **Só lê o banco** e funciona tanto no código atual quanto no código antigo que está em
produção (testado nos dois em 30/11/2026). Rode no servidor atual, na pasta do projeto, e guarde a saída:

```bash
docker compose exec -T labfito python manage.py shell > ~/diagnostico-estacoes.txt <<'PY'
from datetime import timedelta
from django.utils import timezone
from alerts.models import TypeSensor, Station, Report, MathModel

try:  # código atual: variáveis cadastradas
    from alerts.models import Variable
    MAPA = {m: n for n, ms, _ in Variable.catalog() for m in ms}
except ImportError:  # código antigo: mapeamento fixo
    MAPA = {m: 't' for m in ('dht_t', 'bmp_t', 'c', 'cs', 'k')}
    MAPA.update({m: 'rh' for m in ('dht_h', '%', 'ur', 'pct')})
    MAPA.update({m: 'rain' for m in ('rain', 'mm')})

agora = timezone.now()
print('== TIPOS DE SENSOR (nome que a estação envia -> métrica -> variável da fórmula)')
for ts in TypeSensor.objects.order_by('name'):
    print('  {!r:24} métrica {!r:8} -> {}'.format(ts.name, ts.metric, MAPA.get((ts.metric or '').lower(), 'NENHUMA (leitura ignorada)')))

print('\n== ESTAÇÕES')
for e in Station.objects.order_by('station_id'):
    modelos = list(MathModel.objects.filter(stations=e).values_list('name', flat=True))
    sensores = sorted(set(e.sensor_set.values_list('type__name', flat=True)))
    ultimo = Report.objects.filter(station=e).order_by('-time').first()
    semana = Report.objects.filter(station=e, time__gte=agora - timedelta(days=7)).count()
    print('- {} ({})'.format(e.station_id, e.alias))
    print('    coordenadas: {}, {}{}'.format(e.lat_coordinate, e.lon_coordinate,
          '  <-- SEM LOCALIZAÇÃO: alerta não chega a ninguém' if not e.lat_coordinate or not e.lon_coordinate else ''))
    print('    modelos: {}'.format(modelos or 'nenhum'))
    print('    tipos de sensor: {}'.format(sensores or 'nenhum'))
    if ultimo is None:
        print('    último relatório: NUNCA ENVIOU (ou envia com outro chipid)')
        continue
    dados = ultimo.get_sensor_data()
    print('    último relatório: {} | relatórios nos últimos 7 dias: {}'.format(
        timezone.localtime(ultimo.time).strftime('%d/%m/%Y %H:%M'), semana))
    print('    dados extraídos do último: t={} rh={} rain={}{}'.format(
        dados.get('t'), dados.get('rh'), dados.get('rain'),
        '' if dados.get('t') is not None and dados.get('rh') is not None
        else '  <-- SEM TEMPERATURA OU UMIDADE: o modelo da ferrugem não roda'))
    leituras = ultimo.readings.select_related('sensor__type')
    print('    leituras do último: {}'.format(
        ', '.join('{}={} ({})'.format(l.sensor.type.name, l.value, l.sensor.type.metric) for l in leituras) or 'nenhuma'))
PY
```

Como ler a saída:

- **Tipos de sensor:** todo nome que mede temperatura tem de terminar em `-> t`, e todo de umidade em `-> rh`. Um tipo
  de temperatura com `-> rain` foi cadastrado automaticamente com a métrica errada: corrija a métrica.
- **Estações ligadas a um modelo:** precisam de coordenadas, de relatórios recentes e de `t` e `rh` preenchidos no último
  relatório. As linhas marcadas com `<--` são os problemas a resolver.
- **Estações que nunca enviaram:** confira o `chipid` no firmware, ou se a estação está desligada.

Exemplo da saída no ambiente local (estação de teste):

```
== TIPOS DE SENSOR (nome que a estação envia -> métrica -> variável da fórmula)
  'humidade'               métrica '%'      -> rh
  'temperatura'            métrica 'C'      -> t

== ESTAÇÕES
- TESTE-IFRS-VAC ([TESTE] IFRS Campus Vacaria)
    coordenadas: -28.4553184, -50.9538192
    modelos: ['[TESTE] Ferrugem asiática - IFRS Vacaria']
    tipos de sensor: ['humidade', 'temperatura']
    último relatório: 30/11/2026 20:04 | relatórios nos últimos 7 dias: 1
    dados extraídos do último: t=23.0 rh=90.0 rain=None
    leituras do último: temperatura=23.0 (C), humidade=90.0 (%)
```

Quando o diagnóstico for feito, registre aqui o resultado (data, estações em ordem e o que foi corrigido) e marque os
itens 1, 2 e 3 como resolvidos.

## Visão geral

| Fase | O quê | Afeta os usuários? |
|---|---|---|
| [0. Levantamento](#fase-0-levantamento-no-servidor-atual) | Descobrir tudo o que existe no servidor atual | Não |
| [1. VM nova](#fase-1-preparar-a-vm-nova) | Pedir a VM à TI, instalar Docker, baixar o código | Não |
| [2. Ensaio](#fase-2-ensaio-completo-sem-tirar-o-servidor-atual-do-ar) | Restaurar uma cópia na VM nova e conferir tudo, com o servidor atual no ar | Não |
| [3. Corte](#fase-3-corte-a-migração-de-fato) | Parar o atual, copiar os dados finais, ligar a VM nova, trocar o DNS | Sim, por cerca de 1 hora |
| [4. Conferência](#fase-4-conferência-depois-do-corte) | Comparar os dois servidores e acompanhar | Não |
| [5. Depois](#fase-5-depois-da-migração) | Backup na VM nova, desligar a antiga | Não |

Regra geral: **o servidor atual não é alterado nem apagado** até a VM nova estar conferida. Se algo der errado, basta
voltar o DNS e religar o atual ([Como voltar atrás](#como-voltar-atrás)).

## O que compõe o sistema

Tudo isto precisa chegar à VM nova:

| Parte | Onde está no servidor atual | Como vai para a VM nova |
|---|---|---|
| Código | Pasta do projeto, clonada do GitHub (`ifrs-alunos/Herbario-Virtual`) | `git clone` e `git checkout` **do mesmo commit** do servidor atual |
| `.env` | Pasta do projeto. **Não está no GitHub.** Senha do banco, `SECRET_KEY`, `SITE_URL`, usuário e token do bot | Cópia do arquivo, por canal seguro |
| `config/local_settings.py` | Pasta do projeto. **Não está no GitHub.** `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`, `HOSTNAME`, `DATABASES` | Cópia do arquivo, por canal seguro |
| `docker-compose.override.yml` | Pasta do projeto, se existir. Não está no GitHub. Ajustes só do servidor (ex.: porta) | Cópia do arquivo |
| Banco de dados | PostgreSQL 16, no container `db`, dados no volume Docker `<pasta>_postgres_data` | Dump (`pg_dump`) e restauração (`pg_restore`) |
| Imagens do site | `media/` (fotos de plantas e doenças enviadas pelo site) | `rsync` |
| Imagens para IA | `media-ia/` (imagens recebidas pelo bot: `training/pending`, `training/approved/<planta>/<doença>/<estado>`, `test`) | `rsync` |
| Bot do Telegram | Container `bot`, com o token do `.env` | Só pode rodar **em um lugar por vez** (o Telegram derruba o segundo com erro `Conflict`) |
| Domínio e HTTPS | `labfito.vacaria.ifrs.edu.br`. Como o HTTPS é feito ainda **não se sabe** (ver Fase 0) | TI do campus |
| Estações meteorológicas | Enviam relatórios para `/alertas/coletar_dados/`. Se usam o **domínio ou um IP fixo** ainda **não se sabe** (ver Fase 0) | Se for o domínio: nada a fazer. Se for IP: ver Fase 0 |
| Tarefas agendadas, backups e outros serviços do servidor | **Não se sabe** se existem (ver Fase 0) | Recriar na VM nova o que existir |

Ficam **dentro** do banco, e portanto vêm com o dump, sem passo próprio:

- os **modelos matemáticos** (fórmula, constantes, requisitos, estações, modo, regra de acumulação, limite, intervalo
  entre alertas), as **variáveis** das fórmulas, as estações, sensores e tipos de sensor;
- relatórios, leituras, resultados dos modelos, janelas de acumulação e histórico de alertas (com destinatários);
- usuários, perfis, grupos e permissões, pontos de interesse, solicitações e contribuições;
- culturas, doenças, estados das doenças, herbário;
- vínculos do Telegram (`TelegramUser`) e registros das imagens recebidas (`TelegramPhoto`, que aponta para os
  arquivos em `media-ia/`);
- as tabelas e colunas do WhatsApp, desativado mas preservado.

Não precisam ir:

- `static/`: é gerado a partir do código;
- os logs do Django (`/var/log/django/debug.log`): ficam **dentro** do container e se perdem a cada
  `docker compose up --build`. Se for preciso guardar algum, copie antes
  (`docker compose cp labfito:/var/log/django/debug.log ./debug-antigo.log`);
- o Redis e o Celery: não estão no `docker-compose.yaml` e o Celery não funciona hoje (problema 6 de
  `alertas-automaticos.md`, documento interno).

## Fase 0: levantamento no servidor atual

Feita com antecedência, sem tirar nada do ar. Anote as respostas na seção
[Levantamento do servidor atual](#levantamento-do-servidor-atual), no fim deste documento, e faça commit.

### Versão e configuração

```bash
cd <pasta do projeto>
git log -1 --format='%H %ci %s'      # commit em produção
git status                           # alterações locais não commitadas (não deveria haver)
ls -la .env config/local_settings.py docker-compose.override.yml
docker compose ps
docker compose exec labfito python manage.py showmigrations | grep '\[ \]'   # migrações pendentes
docker volume ls                     # nome do volume do banco
docker compose exec db psql --version
du -sh media media-ia
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "${POSTGRES_DB:-$POSTGRES_USER}" -c "SELECT pg_size_pretty(pg_database_size(current_database()));"'
uname -m                             # arquitetura; o docker-compose.yaml pede linux/amd64
```

### HTTPS: como o site chega à internet

O Django roda com `runserver` na porta 8000, sem HTTPS. Algo na frente faz o HTTPS. Descobrir o quê:

```bash
sudo ss -tlnp | grep -E ':(80|443|8000) '      # quem escuta nas portas 80, 443 e 8000
systemctl list-units --type=service | grep -Ei 'nginx|apache|httpd|caddy|traefik'
ls /etc/nginx/sites-enabled/ /etc/apache2/sites-enabled/ 2>/dev/null
sudo certbot certificates 2>/dev/null          # certificados do Let's Encrypt
```

- **Se houver Nginx/Apache no servidor:** copie a configuração do site (`/etc/nginx/sites-enabled/<arquivo>` ou
  equivalente) para reproduzir na VM nova, e anote como o certificado é emitido e renovado.
- **Se nada escutar em 80/443:** o HTTPS é feito por um proxy da TI. Pergunte à TI qual endereço o proxy usa para
  chegar ao servidor (IP e porta 8000?), porque ele terá de apontar para a VM nova.

### Estações: domínio ou IP

Se as estações enviam para o **domínio**, a troca de DNS basta. Se enviam para um **IP fixo**, ao trocar de VM elas
param de chegar, até cada estação ser reconfigurada, ou até a VM nova herdar o IP antigo.

- Confira na configuração do firmware de cada estação qual endereço ela usa.
- Se não houver como olhar o firmware e houver Nginx no servidor, o log de acesso mostra o cabeçalho `Host` das
  requisições a `/alertas/coletar_dados/` (pode ser preciso incluir `$host` no formato do log). Requisições com o IP no
  `Host` indicam firmware configurado por IP.
- **Se alguma estação usa IP:** peça à TI que a VM nova **fique com o mesmo IP** da atual (a troca de IP acontece no
  corte), ou programe a reconfiguração das estações para a janela de corte.

### Tarefas agendadas, backups e outros serviços

```bash
crontab -l; sudo crontab -l
ls /etc/cron.d/ /etc/cron.daily/ /etc/cron.weekly/
systemctl list-timers
systemctl list-units --type=service --state=running
docker ps -a                            # containers de outros sistemas
ls ~ /opt /srv 2>/dev/null              # scripts e outros projetos
```

Tudo o que se referir ao Labfito (backup, limpeza, importação) precisa ser recriado na VM nova. Outros sistemas no
mesmo servidor não fazem parte desta migração, mas a TI precisa saber deles antes de desligar a VM antiga.

### O que pedir à TI do campus

- Uma VM **amd64** (o `docker-compose.yaml` usa `platform: linux/amd64`), Linux com suporte longo (ex.: Ubuntu LTS),
  com acesso SSH para a equipe.
- Disco com folga: pelo menos 3 vezes o tamanho de banco + `media/` + `media-ia/` medido acima, mais ~10 GB para as
  imagens Docker. As imagens de IA tendem a crescer.
- Saída para a internet em HTTPS (443) para `api.telegram.org` (bot), `nominatim.openstreetmap.org` (busca de
  endereços) e o Docker Hub/PyPI (instalação); e FTP para o servidor do CEPADI, se a coleta por FTP for usada.
- Entrada: a porta que o HTTPS usar (80/443 se o HTTPS for na própria VM; ou a 8000 para o proxy da TI).
- **IP:** novo, ou o mesmo da VM atual (obrigatório se alguma estação usa IP; ver acima).
- **DNS:** reduzir o TTL do registro `labfito.vacaria.ifrs.edu.br` para poucos minutos alguns dias antes do corte, e
  trocar o registro (ou o proxy) para a VM nova no dia, na hora combinada.

## Fase 1: preparar a VM nova

```bash
# Docker Engine e o plugin compose (instruções oficiais: https://docs.docker.com/engine/install/)
docker --version && docker compose version

git clone https://github.com/ifrs-alunos/Herbario-Virtual.git labfito
cd labfito
git checkout <commit anotado na Fase 0>
```

- **Use o mesmo commit do servidor atual.** Migração de VM e atualização de versão não devem acontecer juntas: se der
  problema, não se sabe qual das duas causou. Atualize a versão antes (com o servidor atual estável, seguindo
  [atualizacao-producao.md](atualizacao-producao.md)) ou depois, com a VM nova já estável.
- Copie para a pasta do projeto, por canal seguro (`scp` ou `rsync` por SSH; nunca por e-mail ou chat), os arquivos
  `.env`, `config/local_settings.py` e, se existir, `docker-compose.override.yml` do servidor atual.
- Instale e configure o HTTPS conforme o levantamento (Nginx/Apache e certificado na VM, ou nada, se for o proxy da
  TI).

**Imagem Python 3.7.** O `Dockerfile` usa `python:3.7-slim`, versão sem suporte. Se a construção da imagem falhar na
VM nova (imagem base ou pacotes indisponíveis), use a imagem já construída no servidor atual:

```bash
# no servidor atual
docker image ls | grep -i herbario
docker save -o labfito-imagens.tar <imagem do labfito> <imagem do bot>
# copie labfito-imagens.tar para a VM nova e, nela:
docker load -i labfito-imagens.tar
```

## Fase 2: ensaio completo, sem tirar o servidor atual do ar

O ensaio restaura uma cópia dos dados na VM nova e confere tudo **sem trocar o DNS**. As estações continuam mandando
para o servidor atual, e ninguém percebe.

**No `.env` da VM nova, durante o ensaio, deixe `TELEGRAM_BOT_TOKEN=` vazio.** Assim o bot da VM nova não sobe (não
derruba o de produção com `Conflict`), e nenhum alerta sai da VM nova. O token de produção só entra no corte.

### No servidor atual: gerar as cópias

```bash
cd <pasta do projeto>
DATA=$(date +%Y-%m-%d_%H%M)
mkdir -p ~/migracao

# Banco (formato custom do pg_dump, com tudo: dados, sequências, permissões)
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "${POSTGRES_DB:-$POSTGRES_USER}" -Fc' > ~/migracao/labfito-$DATA.dump

# Cópia de segurança dos modelos matemáticos e de tudo de que eles dependem, em JSON legível
docker compose exec -T labfito python manage.py dumpdata --indent 2 \
  herbarium.Region disease.Region disease.Culture disease.Disease disease.DiseaseState \
  alerts.Variable alerts.TypeSensor alerts.Station alerts.Sensor alerts.Requirement \
  alerts.MathModel alerts.Constant alerts.MathModelRequirement \
  > ~/migracao/modelos-$DATA.json

# Resumo dos dados, para comparar depois (ver "Conferência dos dados")
docker compose exec -T labfito python manage.py resumo_dados > ~/migracao/resumo-antigo.txt

sha256sum ~/migracao/* > ~/migracao/SHA256SUMS
```

As imagens (`media/` e `media-ia/`) são copiadas direto para a VM nova, no passo seguinte.

### Copiar para a VM nova

```bash
rsync -avz --progress ~/migracao/ <usuario>@<vm-nova>:~/migracao/
rsync -avz --progress <pasta do projeto>/media/    <usuario>@<vm-nova>:~/labfito/media/
rsync -avz --progress <pasta do projeto>/media-ia/ <usuario>@<vm-nova>:~/labfito/media-ia/
# na VM nova:
cd ~/migracao && sha256sum -c SHA256SUMS
```

### Na VM nova: restaurar e subir

```bash
cd ~/labfito
docker compose up -d db                 # cria o banco vazio com os dados do .env
sleep 10
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "${POSTGRES_DB:-$POSTGRES_USER}" --clean --if-exists --no-owner' \
  < ~/migracao/labfito-<DATA>.dump
docker compose up -d --build            # sobe labfito (e bot, que fica parado sem token)
docker compose exec labfito python manage.py migrate     # deve dizer "No migrations to apply"
docker compose exec labfito python manage.py check
```

Se `migrate` aplicar alguma migração, a VM nova não está no mesmo commit do servidor atual: confira o `git checkout`.

O caminho dump → `pg_restore` → `migrate` → `resumo_dados` foi ensaiado em 30/11/2026 com o banco de desenvolvimento:
o resumo saiu idêntico ao do banco de origem.

Depois rode a [Conferência dos dados](#conferência-dos-dados) e o [Roteiro de testes](#roteiro-de-testes) na VM nova,
acessando-a pelo IP (ex.: `http://<ip-da-vm-nova>:8000`, ou ajustando o `/etc/hosts` da sua máquina para o domínio
apontar para a VM nova durante o teste). Anote o que precisou ser corrigido. O ensaio pode ser repetido quantas vezes
for preciso; para recomeçar, rode de novo o `pg_restore` com `--clean`.

## Fase 3: corte (a migração de fato)

Combine com a TI a hora da troca do DNS (ou do proxy) e avise os usuários. Duração esperada: cerca de 1 hora,
dependendo do tamanho do banco e das imagens.

**Relatórios das estações durante o corte:** entre parar o servidor atual e o DNS apontar para a VM nova, os
relatórios enviados se perdem, a não ser que o firmware reenvie (não se sabe se reenvia: problema 13 de
`alertas-automaticos.md`). Por isso o corte deve ser curto e num horário sem risco de doença (ex.: tempo seco).

1. **Servidor atual: parar o que escreve no banco.** Mantenha o `db` no ar para o dump.
   ```bash
   docker compose stop labfito bot
   ```
   A partir daqui, o site fica fora do ar e o bot para de responder.
2. **Servidor atual: dump final, imagens e configuração** (os mesmos comandos do ensaio, com data nova). O `rsync` das
   imagens só transfere o que mudou desde o ensaio.
3. **VM nova:** colocar no `.env` o `TELEGRAM_BOT_TOKEN` de produção (o mesmo do servidor atual), restaurar o dump
   final com `pg_restore --clean` e subir tudo:
   ```bash
   docker compose up -d --build
   docker compose exec labfito python manage.py migrate
   docker compose logs --tail 50 bot     # "BOT RODANDO E OUVINDO MENSAGENS!" e nenhum "Conflict"
   ```
   **O bot do servidor atual tem de estar parado** antes deste passo.
4. **Conferência rápida** na VM nova, pelo IP: `resumo_dados` igual ao gerado no servidor atual logo antes do dump
   final ([Conferência dos dados](#conferência-dos-dados)) e login no admin.
5. **TI: trocar o DNS** (ou o proxy) para a VM nova. Se alguma estação usa IP fixo, este é o momento da troca de IP ou
   da reconfiguração das estações.
6. **Acompanhar** a chegada dos relatórios na VM nova:
   ```bash
   docker compose logs -f labfito | grep -i "coletar_dados\|Relatório criado"
   ```
   Cada estação ativa deve aparecer no intervalo normal de envio dela.

## Fase 4: conferência depois do corte

- [Roteiro de testes](#roteiro-de-testes) completo.
- Simulação dos modelos em produção (ver abaixo): o resultado na VM nova tem de ser igual ao do servidor atual.
- Durante alguns dias: relatórios chegando de todas as estações, alertas saindo, nenhum erro novo no log.

### Conferência dos dados

O comando `resumo_dados` mostra a quantidade de registros de cada tabela, o último relatório, as variáveis e a
configuração completa de cada modelo matemático (fórmula, constantes, estações, requisitos, regra, limite, modo). Só
lê o banco. Rode nos dois servidores e compare; o `diff` tem de sair vazio:

```bash
docker compose exec -T labfito python manage.py resumo_dados > resumo-novo.txt
diff resumo-antigo.txt resumo-novo.txt
```

O comando faz parte do sistema desde a versão que o introduziu; se o servidor atual estiver numa versão anterior,
atualize-o antes (ver Fase 1: a versão é atualizada antes da migração, não junto).

Simulação dos modelos (para cada modelo em produção, o mesmo período nos dois servidores):

```bash
docker compose exec labfito python manage.py simular_modelo <id> --inicio <AAAA-MM-DD> --fim <AAAA-MM-DD> --csv /code/sim-<id>.csv
# copie os CSVs dos dois servidores para o mesmo lugar e:
diff sim-<id>-antigo.csv sim-<id>-novo.csv    # tem de sair vazio
```

Use um `--fim` anterior ao corte, para os dois servidores terem exatamente os mesmos relatórios no período.

Imagens: a quantidade de arquivos tem de bater, e o admin precisa mostrar as imagens.

```bash
find media -type f | wc -l; find media-ia -type f | wc -l     # nos dois servidores
```

### Roteiro de testes

| # | Teste | Esperado |
|---|---|---|
| 1 | Abrir o site pelo domínio, com HTTPS | Página inicial, cadeado válido |
| 2 | Login no painel e no admin com uma conta de administrador | Entra normalmente |
| 3 | Herbário e fitopatológico: abrir uma planta e uma doença com foto | Fotos aparecem (vêm de `media/`) |
| 4 | Admin → Imagens do Telegram: abrir uma imagem | Pré-visualização aparece (vem de `media-ia/`) |
| 5 | Painel → Modelos Matemáticos | Mesmos modelos, modos e limites; a edição abre com fórmula e constantes |
| 6 | Admin → Variáveis | `t`, `rh`, `rain` e as que tiverem sido criadas |
| 7 | Painel → Histórico de Alertas | Mesmos alertas, com origem |
| 8 | Painel → Pontos de Interesse e o mapa (`/alertas/mapa`) | Pontos e estações aparecem; a busca de endereço funciona (Nominatim) |
| 9 | Telegram: `/ajuda` para o bot de produção | Responde, chamando pelo nome |
| 10 | Telegram: `/stop` e `/start` | Pausa e volta a receber alertas |
| 11 | Relatório de uma estação chega | Aparece no admin (Relatórios) com a hora certa; o modelo grava resultado |
| 12 | `simular_modelo` de cada modelo em produção | Igual ao do servidor atual |

## Recriação dos modelos matemáticos

Os modelos vêm com o banco: com o `pg_restore`, não há nada a recriar. O arquivo `modelos-<DATA>.json` gerado no
ensaio e no corte é uma segunda cópia, em texto, para o caso de o banco não poder ser restaurado ou de um modelo ter
de ser refeito à mão.

**Recriar a partir do JSON, num banco novo e vazio** (só se o dump não puder ser usado):

```bash
docker compose exec labfito python manage.py migrate
docker compose exec labfito python manage.py loaddata /code/modelos-<DATA>.json
```

O `loaddata` grava com os mesmos ids. O JSON leva, além dos modelos, aquilo de que eles dependem: regiões, culturas,
doenças e estados das doenças, estações, sensores, tipos de sensor, variáveis e requisitos. As variáveis `t`, `rh` e
`rain` já existem depois do `migrate` (a migração `alerts/0008` as cria) e são sobrescritas pelas do JSON, com os mesmos
valores.

Ficam de fora, porque dependem dos usuários, que só vêm com o banco: pontos de interesse, vínculos do Telegram,
resultados e histórico dos modelos. Sem o dump, eles se perdem.

Este caminho foi ensaiado em 30/11/2026 num banco vazio: os modelos e variáveis ficaram iguais aos do banco de origem
(comparados com `resumo_dados`) e a simulação rodou.

**Recriar um modelo à mão, pelo painel** (Alertas → Modelos Matemáticos → Adicionar), com os dados do JSON ou da
saída do `resumo_dados`:

1. Se a fórmula usa uma variável que não seja `t`, `rh` ou `rain`, cadastre-a antes em admin → Variáveis, com as mesmas
   métricas.
2. Nome, doença, estações, fórmula (`source_code`) e constantes (`nome=valor;...`).
3. Regra de acumulação, janela, limite, intervalo entre alertas, modo e mensagem.
4. Requisitos, ligados ao modelo no admin (Requisitos dos Modelos).
5. Confira com `simular_modelo` contra o CSV do servidor antigo.

Ao recriar à mão, o modelo ganha outro id e começa sem resultados e sem histórico de alertas: é por isso que a
restauração do banco é sempre o caminho preferido.

## Como voltar atrás

Enquanto o servidor atual não for desligado:

1. VM nova: `docker compose stop bot labfito`.
2. Servidor atual: `docker compose start labfito bot`. Os dados dele estão como estavam no momento do corte.
3. TI: voltar o DNS (ou o proxy) para o servidor atual.

Relatórios e ações dos usuários gravados na VM nova entre o corte e a volta ficam só nela. Se forem importantes, gere
um dump da VM nova antes de desligá-la, para recuperar depois.

## Fase 5: depois da migração

- **Backup na VM nova.** Agende (cron) um dump diário do banco e a cópia de `media/` e `media-ia/` para **fora da VM**
  (outro servidor ou armazenamento da TI), com os comandos do passo 2 de
  [atualizacao-producao.md](atualizacao-producao.md). Teste a restauração de um backup pelo menos uma vez.
- **Recriar** as tarefas agendadas e rotinas encontradas na Fase 0.
- **Manter o servidor antigo desligado, mas sem apagar,** por algumas semanas. Só então peça à TI que o remova, depois
  de um último dump guardado.
- **Atualizar a documentação:** endereço e pasta do projeto na VM nova, como o HTTPS é feito, quem administra; e
  registrar a migração no [histórico de implementações](historico-de-implementacoes.md) e no histórico de implantações
  de [atualizacao-producao.md](atualizacao-producao.md).
- **Trocar senhas que tenham circulado** durante a migração (banco, `SECRET_KEY`). Atenção: trocar a `SECRET_KEY`
  desconecta todos os usuários logados.

## Pontos de atenção conhecidos

- **Python 3.7 e Django 3.2 sem suporte** (item 6 de [sugestoes-e-melhorias.md](sugestoes-e-melhorias.md)): a
  construção da imagem pode falhar no futuro. Ver a alternativa com `docker save`/`docker load` na Fase 1. A migração
  de VM é uma boa oportunidade para planejar a atualização, mas **não** junto com ela.
- **`SECRET_KEY` no `settings.py`:** o repositório, público, tem uma chave padrão no `settings.py`. A chave de
  produção vem do `local_settings.py` e precisa ser a mesma na VM nova (senão as sessões e links de redefinição de
  senha deixam de valer).
- **`pandas` não está instalado:** o comando `import_database_cepadi` não funciona. Se a importação do CEPADI for
  necessária na VM nova, inclua `pandas` no `requirements.txt` antes.
- **Logs dentro do container:** perdem-se a cada recriação. Montar `/var/log/django` num volume seria uma melhoria.
- **Arquitetura:** o `docker-compose.yaml` pede `linux/amd64`. Em VM ARM, os containers rodariam emulados e lentos.

## Como manter este documento

Este roteiro deixa de valer se o sistema mudar sem ele acompanhar. Atualize-o no mesmo commit sempre que houver:

- serviço novo no `docker-compose.yaml`, volume novo, pasta nova de arquivos fora do banco;
- variável nova no `.env` ou no `local_settings.py`;
- integração externa nova (serviço que a VM precisa acessar, ou que acessa a VM);
- tarefa agendada nova (cron, Celery);
- tabela que precise de tratamento especial na cópia (ex.: modelos de IA guardados em arquivo);
- qualquer resposta nova para o [Levantamento do servidor atual](#levantamento-do-servidor-atual).

## Levantamento do servidor atual

A preencher na Fase 0. Situação em 30/11/2026:

| Item | Resposta |
|---|---|
| Commit em produção | Não registrado |
| Pasta do projeto no servidor | Não registrado |
| Como o HTTPS é feito | **Não se sabe** (Nginx/Apache no servidor ou proxy da TI) |
| Estações usam domínio ou IP | **Não se sabe** |
| Tarefas agendadas, backups, outros sistemas no servidor | **Não se sabe** |
| Quem administra a VM e o DNS | TI do campus |
| Tamanho do banco, de `media/` e de `media-ia/` | Não registrado |
| Versão do PostgreSQL | 16 (imagem `postgres:16` do `docker-compose.yaml`) |
| Arquitetura | Não registrado (precisa ser amd64) |
