"""App DESATIVADO em 05/11/2026 — código e dados mantidos, sem uso.

Os alertas do Labfito saem só pelo Telegram (app telegram_bot). Este app não está
em INSTALLED_APPS nem nas URLs, e nada fora dele o importa.

Além do envio por WhatsApp (Twilio), ele guardava a primeira versão do vínculo
com o Telegram — MessageConfirmation (código de confirmação) e
TelegramSubscription —, substituída por telegram_bot.TelegramUser, que se vincula
pelo Profile.telegram_username.

Nada foi apagado do banco. accounts/migrations/0010_desativa_whatsapp.py só:
  - tira os campos whatsapp_enabled, whatsapp_verified e whatsapp_opt_in do
    modelo Profile, e dá DEFAULT false às colunas, que continuam em
    accounts_profile com os valores que tinham;
  - passa para o banco o on_delete das chaves estrangeiras das tabelas
    whatsapp_messages_*, igual ao dos modelos, que antes o Django aplicava. Assim, apagar um usuário, perfil ou doença citado
    nessas tabelas continua funcionando com o app desligado.
As tabelas do app, os registros em django_migrations, os content types e as
permissões ficam como estavam.

Para reativar:
  1. volte "whatsapp_messages" ao INSTALLED_APPS e o include de
     whatsapp_messages.urls ao config/urls.py;
  2. descomente os campos whatsapp_* do Profile (accounts/models/profile.py) e
     crie uma migração que os devolva só ao estado do Django — as colunas já
     existem no banco:
         migrations.SeparateDatabaseAndState(state_operations=[
             migrations.AddField('profile', 'whatsapp_enabled',
                                 models.BooleanField(default=False, ...)),
             ...
         ])
  3. rode `python manage.py migrate` — as tabelas do app já existem e as
     migrações dele continuam registradas, então nada é recriado;
  4. religue o disparo em alerts/views/report.py (_disparar_alertas).
"""
