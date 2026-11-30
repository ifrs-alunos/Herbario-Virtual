from django.contrib.auth.models import Group, Permission, User
from django.db import IntegrityError, connection, transaction
from django.test import TestCase

from accounts.forms import ProfileForm, UserForm, UserUpdateForm
from accounts.models import Contribuition, Profile, normalize_telegram_username
from accounts.permissions import (
    ADMIN_PERMISSIONS,
    CONTRIBUTOR_PERMISSIONS,
    DEFAULT_GROUPS,
    GROUP_PERMISSIONS,
    ensure_default_groups,
)


DADOS_VALIDOS = {
    'username': 'novo',
    'email': 'novo@exemplo.com',
    'password1': 'SenhaForte!2026',
    'password2': 'SenhaForte!2026',
}


class UniqueEmailFormTests(TestCase):
    """O e-mail identifica a conta na recuperação de senha, então precisa ser único"""

    def setUp(self):
        self.existente = User.objects.create_user('ana', 'ana@exemplo.com', 'x')

    def test_rejeita_email_ja_usado(self):
        form = UserForm(dict(DADOS_VALIDOS, email='ana@exemplo.com'))

        self.assertFalse(form.is_valid())
        self.assertIn('email', form.errors)

    def test_rejeita_email_ja_usado_com_outro_case(self):
        form = UserForm(dict(DADOS_VALIDOS, email='ANA@Exemplo.COM'))

        self.assertFalse(form.is_valid())
        self.assertIn('email', form.errors)

    def test_aceita_email_livre(self):
        form = UserForm(DADOS_VALIDOS)

        self.assertTrue(form.is_valid(), form.errors)

    def test_edicao_aceita_o_proprio_email(self):
        form = UserUpdateForm(
            {'username': 'ana', 'email': 'ana@exemplo.com'}, instance=self.existente
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_edicao_rejeita_email_de_outra_conta(self):
        User.objects.create_user('bia', 'bia@exemplo.com', 'x')

        form = UserUpdateForm(
            {'username': 'ana', 'email': 'bia@exemplo.com'}, instance=self.existente
        )

        self.assertFalse(form.is_valid())
        self.assertIn('email', form.errors)

    def test_dashboard_e_accounts_usam_a_mesma_classe(self):
        """Trava a divergência: create_user importa o UserForm de dashboard.forms"""
        from dashboard.forms import UserForm as DashboardUserForm
        from dashboard.forms import ProfileForm as DashboardProfileForm
        from accounts.forms import ProfileForm

        self.assertIs(DashboardUserForm, UserForm)
        self.assertIs(DashboardProfileForm, ProfileForm)


class UniqueEmailDatabaseTests(TestCase):
    """Garantia de banco, além da validação de formulário"""

    def test_banco_rejeita_email_duplicado_ignorando_case(self):
        User.objects.create_user('ana', 'ana@exemplo.com', 'x')

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user('bia', 'ANA@EXEMPLO.COM', 'x')

    def test_banco_permite_varias_contas_sem_email(self):
        """O índice é parcial de propósito: createsuperuser pode não ter e-mail"""
        with transaction.atomic():
            User.objects.create_user('sem1', '', 'x')
            User.objects.create_user('sem2', '', 'x')

        self.assertEqual(User.objects.filter(email='').count(), 2)


DADOS_PERFIL = {
    'name': 'Ana Silva',
    'institution': 'IFRS',
    'role': 'Pesquisadora',
    'cpf': '12345678901',
    'rg': '1234567890',
}


class TelegramUsernameFormTests(TestCase):
    """O @ do Telegram é a chave do vínculo com o bot: opcional, mas único"""

    def setUp(self):
        self.ana = User.objects.create_user('ana', 'ana@exemplo.com', 'x')
        self.perfil_ana = Profile.objects.get(user=self.ana)

    def form(self, telegram_username, instance=None):
        dados = dict(DADOS_PERFIL, telegram_username=telegram_username)
        return ProfileForm(dados, instance=instance)

    def test_campo_em_branco_e_aceito(self):
        form = self.form('')

        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.cleaned_data['telegram_username'])

    def test_normaliza_arroba_e_maiusculas(self):
        form = self.form('@Ana_TG')

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['telegram_username'], 'ana_tg')

    def test_aceita_o_link_do_perfil(self):
        form = self.form('https://t.me/Ana_TG')

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['telegram_username'], 'ana_tg')

    def test_rejeita_formato_invalido(self):
        form = self.form('ana silva!')

        self.assertFalse(form.is_valid())
        self.assertIn('telegram_username', form.errors)

    def test_rejeita_arroba_ja_usado_por_outra_conta(self):
        self.perfil_ana.telegram_username = 'ana_tg'
        self.perfil_ana.save()

        bia = User.objects.create_user('bia', 'bia@exemplo.com', 'x')
        form = self.form('@ANA_TG', instance=Profile.objects.get(user=bia))

        self.assertFalse(form.is_valid())
        self.assertIn('telegram_username', form.errors)

    def test_edicao_aceita_o_proprio_arroba(self):
        self.perfil_ana.telegram_username = 'ana_tg'
        self.perfil_ana.save()

        form = self.form('ana_tg', instance=self.perfil_ana)

        self.assertTrue(form.is_valid(), form.errors)

    def test_save_normaliza_fora_do_formulario(self):
        """Admin e shell também precisam gravar a forma canônica"""
        self.perfil_ana.telegram_username = '  @Ana_TG '
        self.perfil_ana.save()
        self.perfil_ana.refresh_from_db()

        self.assertEqual(self.perfil_ana.telegram_username, 'ana_tg')

    def test_vazio_vira_null_para_nao_colidir_no_unique(self):
        bia = User.objects.create_user('bia', 'bia@exemplo.com', 'x')
        perfil_bia = Profile.objects.get(user=bia)

        for perfil in (self.perfil_ana, perfil_bia):
            perfil.telegram_username = ''
            perfil.save()

        self.assertEqual(Profile.objects.filter(telegram_username__isnull=True).count(), 2)

    def test_banco_rejeita_arroba_duplicado(self):
        self.perfil_ana.telegram_username = 'ana_tg'
        self.perfil_ana.save()

        bia = User.objects.create_user('bia', 'bia@exemplo.com', 'x')
        perfil_bia = Profile.objects.get(user=bia)
        perfil_bia.telegram_username = '@ANA_TG'

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                perfil_bia.save()

    def test_normalize_de_valores_vazios(self):
        for valor in ('', '   ', '@', None):
            self.assertIsNone(normalize_telegram_username(valor))


def permissoes_do_grupo(nome):
    """Permissões de um grupo no formato "app_label.codename", como em GROUP_PERMISSIONS"""

    grupo = Group.objects.get(name=nome)

    return {
        '{}.{}'.format(p.content_type.app_label, p.codename)
        for p in grupo.permissions.select_related('content_type')
    }


class DefaultGroupsTests(TestCase):
    """Os três grupos padrão do sistema"""

    def test_os_tres_grupos_existem(self):
        nomes = set(Group.objects.values_list('name', flat=True))

        self.assertTrue({'common_users', 'contributors', 'admins'}.issubset(nomes))

    def test_common_users_pode_solicitar_contribuicao(self):
        grupo = Group.objects.get(name='common_users')
        codenames = set(grupo.permissions.values_list('codename', flat=True))

        self.assertIn('add_solicitation', codenames)
        self.assertIn('view_solicitation', codenames)

    def test_cada_grupo_tem_exatamente_o_que_o_dicionario_declara(self):
        """Num banco novo, o post_migrate deixa cada grupo com o dicionário.

        Pega tanto permissão faltando quanto permissão sobrando: num banco novo
        não há nada concedido à mão, então qualquer sobra veio do código.
        """

        for nome, esperado in GROUP_PERMISSIONS.items():
            with self.subTest(grupo=nome):
                self.assertEqual(permissoes_do_grupo(nome), set(esperado))

    def test_contribuidor_pode_enviar_planta_doenca_e_foto(self):
        codenames = permissoes_do_grupo('contributors')

        self.assertIn('herbarium.add_photo', codenames)
        self.assertIn('disease.add_photodisease', codenames)
        self.assertIn('herbarium.add_plant', codenames)
        self.assertIn('disease.add_disease', codenames)

    def test_contribuidor_nao_aprova_nem_pede_de_novo(self):
        codenames = permissoes_do_grupo('contributors')

        self.assertNotIn('herbarium.approve_photo', codenames)
        self.assertNotIn('disease.approve_photodisease', codenames)
        # Quem já é contribuidor não solicita de novo
        self.assertNotIn('accounts.add_solicitation', codenames)

    def test_administrador_aprova_fotos_dos_dois_herbarios(self):
        codenames = permissoes_do_grupo('admins')

        self.assertIn('herbarium.approve_photo', codenames)
        self.assertIn('disease.approve_photodisease', codenames)

    def test_administrador_tem_tudo_que_o_contribuidor_tem(self):
        self.assertTrue(
            permissoes_do_grupo('contributors').issubset(permissoes_do_grupo('admins'))
        )

    def test_gestao_de_alertas_continua_fora_dos_grupos(self):
        """Decisão registrada em accounts/permissions.py: alerts.* é só superusuário"""

        for nome in DEFAULT_GROUPS:
            with self.subTest(grupo=nome):
                self.assertFalse(
                    any(c.startswith('alerts.') for c in permissoes_do_grupo(nome))
                )


class EnsureDefaultGroupsTests(TestCase):
    """O receiver que sincroniza os grupos com GROUP_PERMISSIONS"""

    def test_e_idempotente(self):
        antes = {nome: permissoes_do_grupo(nome) for nome in DEFAULT_GROUPS}

        ensure_default_groups()
        ensure_default_groups()

        for nome in DEFAULT_GROUPS:
            with self.subTest(grupo=nome):
                self.assertEqual(permissoes_do_grupo(nome), antes[nome])

    def test_preserva_permissao_concedida_por_fora(self):
        """O deploy não pode tirar de um grupo o que foi dado pelo /admin/"""

        extra = Permission.objects.get(
            content_type__app_label='core', codename='change_highlight'
        )
        Group.objects.get(name='admins').permissions.add(extra)

        ensure_default_groups()

        self.assertIn('core.change_highlight', permissoes_do_grupo('admins'))
        self.assertTrue(set(ADMIN_PERMISSIONS).issubset(permissoes_do_grupo('admins')))

    def test_repoe_permissao_removida_por_fora(self):
        grupo = Group.objects.get(name='contributors')
        grupo.permissions.clear()

        ensure_default_groups()

        self.assertEqual(permissoes_do_grupo('contributors'), set(CONTRIBUTOR_PERMISSIONS))


class ProfilePhoneOptionalTests(TestCase):
    """Telefone opcional no perfil, como declara o modelo"""

    def test_dados_pessoais_cria_perfil_sem_telefone(self):
        """Usuário sem perfil abre "Dados pessoais" e ganha um perfil em branco"""

        user = User.objects.create_user(username='semperfil', password='SenhaForte!2026')
        Profile.objects.filter(user=user).delete()
        self.client.force_login(user)

        resposta = self.client.get('/painel/perfil/')

        self.assertEqual(resposta.status_code, 200)
        self.assertIsNone(Profile.objects.get(user=user).phone)

    def test_varios_perfis_sem_telefone_nao_colidem_no_unique(self):
        for nome in ('sem_telefone_1', 'sem_telefone_2'):
            User.objects.create_user(username=nome)

        self.assertEqual(
            Profile.objects.filter(
                user__username__startswith='sem_telefone_', phone=None
            ).count(),
            2,
        )

    def test_migracao_libera_coluna_herdada_como_not_null(self):
        """Reproduz o banco de produção, onde a coluna tinha ficado NOT NULL"""

        import importlib

        migracao = importlib.import_module(
            'accounts.migrations.0008_profile_phone_permite_nulo'
        ).Migration
        with connection.cursor() as cursor:
            cursor.execute('ALTER TABLE "accounts_profile" ALTER COLUMN "phone" SET NOT NULL;')
            cursor.execute(migracao.operations[0].sql)

        user = User.objects.create_user(username='depois_da_migracao')

        self.assertIsNone(Profile.objects.get(user=user).phone)


class ContribuitionProfileColumnTests(TestCase):
    """Migração 0009: coluna profile_id que faltava em produção"""

    def _sql(self):
        import importlib

        return importlib.import_module(
            'accounts.migrations.0009_contribuition_profile_id'
        ).SQL

    def test_migracao_recria_coluna_ausente(self):
        """Reproduz o banco de produção, onde a tabela só tinha a coluna id"""

        with connection.cursor() as cursor:
            cursor.execute('ALTER TABLE "accounts_contribuition" DROP COLUMN "profile_id";')
            cursor.execute(self._sql())

        perfil = User.objects.create_user(username='contribuidor').profile
        Contribuition.objects.create(profile=perfil)

        self.assertEqual(Contribuition.objects.filter(profile=perfil).count(), 1)

    def test_migracao_nao_muda_banco_ja_correto(self):
        with connection.cursor() as cursor:
            cursor.execute(self._sql())
            cursor.execute(self._sql())

        perfil = User.objects.create_user(username='contribuidor2').profile
        Contribuition.objects.create(profile=perfil)

        self.assertEqual(Contribuition.objects.filter(profile=perfil).count(), 1)


class DesativaWhatsappMigrationTests(TestCase):
    """Migração 0010: o WhatsApp é desligado sem apagar nada do banco"""

    def _sql(self):
        import importlib

        return importlib.import_module('accounts.migrations.0010_desativa_whatsapp').SQL

    def _tabelas(self):
        return set(connection.introspection.table_names())

    def _defaults_do_perfil(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT column_name, column_default FROM information_schema.columns "
                "WHERE table_name = 'accounts_profile' AND column_name LIKE 'whatsapp%%'"
            )
            return dict(cursor.fetchall())

    def _contar(self, tabela):
        with connection.cursor() as cursor:
            cursor.execute('SELECT count(*) FROM "{}"'.format(tabela))
            return cursor.fetchone()[0]

    def test_banco_novo_mantem_as_colunas_com_default(self):
        self.assertEqual(self._defaults_do_perfil(), {
            'whatsapp_enabled': 'false', 'whatsapp_verified': 'false', 'whatsapp_opt_in': 'false',
        })
        # Sem o default, o INSERT do perfil falharia: o modelo não manda mais as colunas
        self.assertTrue(User.objects.create_user(username='sem_whatsapp').profile.pk)

    def test_preserva_dados_e_aplica_o_on_delete_no_banco(self):
        """Reproduz produção: tabelas com dados e chaves sem regra de exclusão"""

        ana = User.objects.create_user(username='ana_wa')
        bia = User.objects.create_user(username='bia_wa')

        with connection.cursor() as cursor:
            # O TestCase roda tudo numa transação só, e o PostgreSQL não aceita
            # ALTER TABLE com checagens adiadas pendentes (dos usuários criados
            # acima). Na migração de verdade isso não acontece.
            cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
            # Produção: colunas sem default no banco
            for coluna in ('whatsapp_enabled', 'whatsapp_verified', 'whatsapp_opt_in'):
                cursor.execute('ALTER TABLE accounts_profile ALTER COLUMN "{}" DROP DEFAULT'.format(coluna))
            cursor.execute(
                'CREATE TABLE "whatsapp_messages_message" ('
                ' id serial PRIMARY KEY,'
                ' receiver_id integer NOT NULL REFERENCES auth_user (id) DEFERRABLE INITIALLY DEFERRED,'
                ' sender_id integer NULL REFERENCES accounts_profile (id) DEFERRABLE INITIALLY DEFERRED);'
            )
            cursor.execute(
                'CREATE TABLE "whatsapp_messages_messageconfirmation" ('
                ' id serial PRIMARY KEY,'
                ' profile_id integer NOT NULL REFERENCES accounts_profile (id) DEFERRABLE INITIALLY DEFERRED);'
            )
            # Opcional no banco, mas CASCADE no modelo: a regra segue o modelo
            cursor.execute(
                'CREATE TABLE "whatsapp_messages_telegramsubscription" ('
                ' id serial PRIMARY KEY,'
                ' user_id integer NULL REFERENCES auth_user (id) DEFERRABLE INITIALLY DEFERRED);'
            )
            cursor.execute('INSERT INTO whatsapp_messages_telegramsubscription (user_id) VALUES (%s)', [ana.pk])
            cursor.execute(
                'INSERT INTO whatsapp_messages_message (receiver_id, sender_id) VALUES (%s, %s)',
                [ana.pk, bia.profile.pk],
            )
            cursor.execute(
                'INSERT INTO whatsapp_messages_messageconfirmation (profile_id) VALUES (%s)',
                [ana.profile.pk],
            )

            cursor.execute(self._sql())
            # Rodar de novo não pode falhar nem mudar nada
            cursor.execute(self._sql())

        # Nada foi apagado
        self.assertIn('whatsapp_messages_message', self._tabelas())
        self.assertEqual(self._contar('whatsapp_messages_message'), 1)
        self.assertEqual(self._contar('whatsapp_messages_messageconfirmation'), 1)
        self.assertEqual(self._contar('whatsapp_messages_telegramsubscription'), 1)
        self.assertEqual(set(self._defaults_do_perfil().values()), {'false'})

        # Coluna opcional: apagar quem enviou só esvazia a referência
        bia.delete()
        with connection.cursor() as cursor:
            cursor.execute('SELECT sender_id FROM whatsapp_messages_message')
            self.assertIsNone(cursor.fetchone()[0])

        # Coluna obrigatória: apagar o usuário leva junto o que é dele
        ana.delete()
        self.assertEqual(self._contar('whatsapp_messages_message'), 0)
        self.assertEqual(self._contar('whatsapp_messages_messageconfirmation'), 0)
        self.assertEqual(self._contar('whatsapp_messages_telegramsubscription'), 0)

        self.assertTrue(User.objects.create_user(username='depois_do_whatsapp').profile.pk)
