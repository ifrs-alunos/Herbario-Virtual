import django.db.models.deletion
from django.db import migrations, models
from django.utils.text import slugify


def ligar_estados(apps, schema_editor):
    """O texto antigo vira o DiseaseState de mesmo slug na doença da foto (criado se faltar)"""

    TelegramPhoto = apps.get_model('telegram_bot', 'TelegramPhoto')
    DiseaseState = apps.get_model('disease', 'DiseaseState')

    for photo in TelegramPhoto.objects.exclude(disease_state_legacy='').filter(disease__isnull=False):
        name = photo.disease_state_legacy.strip()
        if not slugify(name):
            continue
        photo.disease_state, _ = DiseaseState.objects.get_or_create(
            disease_id=photo.disease_id, slug=slugify(name), defaults={'name': name})
        photo.save(update_fields=['disease_state'])


def desligar_estados(apps, schema_editor):
    TelegramPhoto = apps.get_model('telegram_bot', 'TelegramPhoto')

    for photo in TelegramPhoto.objects.filter(disease_state__isnull=False).select_related('disease_state'):
        photo.disease_state_legacy = photo.disease_state.name
        photo.save(update_fields=['disease_state_legacy'])


class Migration(migrations.Migration):

    dependencies = [
        ('disease', '0006_diseasestate'),
        ('telegram_bot', '0008_telegramphoto_review_status'),
    ]

    operations = [
        migrations.RenameField(model_name='telegramphoto', old_name='disease_state', new_name='disease_state_legacy'),
        migrations.AddField(
            model_name='telegramphoto',
            name='disease_state',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                    related_name='telegram_photos', to='disease.diseasestate',
                                    verbose_name='Estado'),
        ),
        migrations.RunPython(ligar_estados, desligar_estados),
        migrations.RemoveField(model_name='telegramphoto', name='disease_state_legacy'),
    ]
