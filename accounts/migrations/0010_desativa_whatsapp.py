from django.db import migrations


WHATSAPP_COLUMNS = ["whatsapp_enabled", "whatsapp_verified", "whatsapp_opt_in"]

# Nada é apagado: as tabelas do whatsapp_messages e as colunas whatsapp_* do perfil
# ficam no banco com os dados que tiverem, só sem uso. Tudo com IF EXISTS /
# to_regclass: o banco de produção veio de um histórico de migrações anterior ao
# 0001_initial atual (ver o 0009), e num banco novo essas tabelas nem existem.
SQL = """
-- 1. Colunas whatsapp_* do perfil: NOT NULL e sem default no banco. Sem o campo
--    no modelo, o Django não as preenche e todo INSERT em accounts_profile falharia.
DO $$
DECLARE
    coluna text;
BEGIN
    FOREACH coluna IN ARRAY ARRAY['whatsapp_enabled', 'whatsapp_verified', 'whatsapp_opt_in'] LOOP
        IF EXISTS (SELECT 1 FROM information_schema.columns
                    WHERE table_name = 'accounts_profile' AND column_name = coluna) THEN
            EXECUTE format('ALTER TABLE accounts_profile ALTER COLUMN %I SET DEFAULT false', coluna);
        END IF;
    END LOOP;
END $$;

-- 2. Chaves estrangeiras das tabelas do whatsapp_messages: o on_delete dos modelos
--    era feito pelo Django, que não conhece mais o app. Sem isto, apagar um usuário,
--    perfil ou doença citado nessas tabelas falharia. Passa a regra para o banco,
--    igual à dos modelos: Message.sender e Message.disease são SET_NULL; o resto
--    (Message.receiver, MessageConfirmation.profile, TelegramSubscription.user)
--    é CASCADE.
DO $$
DECLARE
    r record;
BEGIN
    FOR r IN
        SELECT c.conname,
               c.conrelid::regclass  AS tabela,
               a.attname             AS coluna,
               c.confrelid::regclass AS alvo,
               af.attname            AS coluna_alvo
          FROM pg_constraint c
          JOIN pg_attribute a  ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
          JOIN pg_attribute af ON af.attrelid = c.confrelid AND af.attnum = c.confkey[1]
         WHERE c.contype = 'f'
           AND c.conrelid::regclass::text LIKE 'whatsapp\\_messages\\_%'
    LOOP
        EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', r.tabela, r.conname);
        EXECUTE format(
            'ALTER TABLE %s ADD CONSTRAINT %I FOREIGN KEY (%I) REFERENCES %s (%I) '
            'ON DELETE %s DEFERRABLE INITIALLY DEFERRED',
            r.tabela, r.conname, r.coluna, r.alvo, r.coluna_alvo,
            CASE WHEN r.tabela::text = 'whatsapp_messages_message'
                       AND r.coluna IN ('sender_id', 'disease_id')
                 THEN 'SET NULL' ELSE 'CASCADE' END
        );
    END LOOP;
END $$;
"""

REVERSE_SQL = """
DO $$
DECLARE
    coluna text;
BEGIN
    FOREACH coluna IN ARRAY ARRAY['whatsapp_enabled', 'whatsapp_verified', 'whatsapp_opt_in'] LOOP
        IF EXISTS (SELECT 1 FROM information_schema.columns
                    WHERE table_name = 'accounts_profile' AND column_name = coluna) THEN
            EXECUTE format('ALTER TABLE accounts_profile ALTER COLUMN %I DROP DEFAULT', coluna);
        END IF;
    END LOOP;
END $$;
"""


class Migration(migrations.Migration):
    """Desativa o WhatsApp sem apagar nada.

    Os alertas saem só pelo Telegram. O app whatsapp_messages saiu do
    INSTALLED_APPS e das URLs, mas o código continua no repositório e os dados
    continuam no banco: as tabelas do app e as colunas whatsapp_* do perfil.
    Para reativar, ver whatsapp_messages/__init__.py.

    No estado do Django os três campos saem do Profile; no banco, as colunas
    ganham DEFAULT false e as chaves estrangeiras das tabelas do app passam a
    aplicar o on_delete sozinhas (ver SQL). O reverso tira os defaults; as
    chaves estrangeiras ficam como estão, porque também valem com o app ativo.
    """

    dependencies = [
        ('accounts', '0009_contribuition_profile_id'),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunSQL(SQL, REVERSE_SQL)],
            state_operations=[
                migrations.RemoveField(model_name='profile', name=coluna)
                for coluna in WHATSAPP_COLUMNS
            ],
        ),
    ]
