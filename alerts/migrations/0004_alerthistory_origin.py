from django.db import migrations, models


def marca_alertas_manuais(apps, schema_editor):
    """Os alertas manuais anteriores ao campo são identificados pelo texto que o
    painel grava em details ("Alerta manual - Valor: ...")."""
    AlertHistory = apps.get_model('alerts', 'AlertHistory')
    AlertHistory.objects.filter(details__startswith='Alerta manual').update(origin='manual')


class Migration(migrations.Migration):

    dependencies = [
        ('alerts', '0003_interestpoint'),
    ]

    operations = [
        migrations.AddField(
            model_name='alerthistory',
            name='origin',
            field=models.CharField(
                choices=[('automatic', 'Automático'), ('manual', 'Manual')],
                db_index=True,
                default='automatic',
                help_text='Automático: disparado por um modelo matemático. Manual: enviado pelo painel.',
                max_length=20,
                verbose_name='Origem',
            ),
        ),
        migrations.RunPython(marca_alertas_manuais, migrations.RunPython.noop),
    ]
