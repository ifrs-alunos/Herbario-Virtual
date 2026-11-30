from django.core.management.base import BaseCommand
from django.db import transaction

from disease.models import Culture, Disease

# Culturas, doenças e estados de exemplo para testar o sistema localmente
CATALOGO = [
    {
        'culture': 'Soja',
        'name_disease': 'Ferrugem asiática',
        'scientific_name_disease': 'Phakopsora pachyrhizi',
        'symptoms_disease': 'Pequenas lesões castanhas a marrom-avermelhadas na face inferior das folhas, '
                            'com pústulas (urédias) que liberam esporos; causa amarelecimento e desfolha precoce.',
        'states': ['doente', 'saudável'],
    },
    {
        'culture': 'Milho',
        'name_disease': 'Cercosporiose',
        'scientific_name_disease': 'Cercospora zeae-maydis',
        'symptoms_disease': 'Lesões retangulares, de cor cinza a parda, delimitadas pelas nervuras das folhas.',
        'states': ['saudável', 'lesões iniciais', 'lesões avançadas'],
    },
    {
        'culture': 'Trigo',
        'name_disease': 'Brusone',
        'scientific_name_disease': 'Pyricularia oryzae',
        'symptoms_disease': 'Espigas esbranquiçadas a partir do ponto de infecção na ráquis, '
                            'com grãos chochos ou ausentes; lesões elípticas nas folhas.',
        'states': ['saudável', 'folha doente', 'espiga doente', 'espiga branqueada'],
    },
]


class Command(BaseCommand):
    help = 'Popula o banco com 3 culturas e 3 doenças de exemplo, com seus estados. Pode rodar mais de uma vez.'

    @transaction.atomic
    def handle(self, *args, **options):
        for item in CATALOGO:
            item = dict(item)
            culture, _ = Culture.objects.get_or_create(name=item.pop('culture'))
            states = item.pop('states')
            disease, created = Disease.objects.get_or_create(
                name_disease=item.pop('name_disease'), culture_disease=culture,
                defaults={**item, 'published_disease': True},
            )
            for state in states:
                disease.add_state(state)

            self.stdout.write('{} {} / {}: {}'.format(
                'Criada' if created else 'Já existia', culture, disease,
                ", ".join(s.name for s in disease.states.all())))
