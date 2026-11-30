import django.db.models.deletion
from django.db import migrations, models
from django.utils.text import slugify


def copiar_estados(apps, schema_editor):
    """Cada item do antigo Disease.states vira uma linha de DiseaseState"""

    Disease = apps.get_model('disease', 'Disease')
    DiseaseState = apps.get_model('disease', 'DiseaseState')

    for disease in Disease.objects.exclude(states_legacy=[]):
        for name in disease.states_legacy:
            name = name.strip()
            if name and slugify(name):
                DiseaseState.objects.get_or_create(disease=disease, slug=slugify(name), defaults={'name': name})


def devolver_estados(apps, schema_editor):
    Disease = apps.get_model('disease', 'Disease')
    DiseaseState = apps.get_model('disease', 'DiseaseState')

    for disease in Disease.objects.all():
        disease.states_legacy = list(
            DiseaseState.objects.filter(disease=disease).order_by('pk').values_list('name', flat=True))
        disease.save(update_fields=['states_legacy'])


class Migration(migrations.Migration):

    dependencies = [
        ('disease', '0005_disease_states'),
    ]

    operations = [
        # Renomeia antes: o related_name de DiseaseState.disease também é "states"
        migrations.RenameField(model_name='disease', old_name='states', new_name='states_legacy'),
        migrations.CreateModel(
            name='DiseaseState',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(help_text='Ex.: doente, saudável', max_length=60, verbose_name='Nome')),
                ('slug', models.SlugField(blank=True, max_length=60, verbose_name='Identificador')),
                ('disease', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='states',
                                              to='disease.disease', verbose_name='Doença')),
            ],
            options={
                'verbose_name': 'Estado da doença',
                'verbose_name_plural': 'Estados da doença',
                'ordering': ['disease', 'pk'],
            },
        ),
        migrations.AddConstraint(
            model_name='diseasestate',
            constraint=models.UniqueConstraint(fields=('disease', 'slug'), name='disease_state_unico_por_doenca'),
        ),
        migrations.RunPython(copiar_estados, devolver_estados),
        migrations.RemoveField(model_name='disease', name='states_legacy'),
    ]
