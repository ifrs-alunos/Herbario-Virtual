import os
import posixpath

from django.core.management.base import BaseCommand
from django.db import transaction

from telegram_bot.models import TelegramPhoto
from telegram_bot.services import training_approved_dir


class Command(BaseCommand):
    help = (
        "Move as imagens de treino já aprovadas para "
        "media-ia/training/approved/<planta>/<doenca>/<estado>/, conforme a "
        "categorização gravada no banco. Pode ser rodado mais de uma vez."
    )

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help="Só mostra o que seria movido")

    def handle(self, *args, dry_run=False, **options):
        movidas = ja_no_lugar = sem_categoria = sem_arquivo = 0

        photos = (
            TelegramPhoto.objects.approved()
            .exclude(image='')
            .select_related('disease__culture_disease', 'disease_state')
        )

        for photo in photos:
            if photo.disease is None or photo.disease_state is None:
                # Doença ou estado apagados depois da aprovação (SET_NULL)
                sem_categoria += 1
                self.stdout.write(self.style.WARNING(
                    "#{}: sem doença ou estado, fica em {}".format(photo.pk, photo.image.name)
                ))
                continue

            storage = photo.image.storage
            origem = photo.image.name
            pasta = training_approved_dir(photo.disease, photo.disease_state)

            if posixpath.dirname(origem) == pasta:
                ja_no_lugar += 1
                continue

            if not storage.exists(origem):
                sem_arquivo += 1
                self.stdout.write(self.style.WARNING("#{}: arquivo {} não existe".format(photo.pk, origem)))
                continue

            destino = storage.get_available_name(posixpath.join(pasta, posixpath.basename(origem)))
            self.stdout.write("#{}: {} -> {}".format(photo.pk, origem, destino))
            movidas += 1

            if dry_run:
                continue

            os.makedirs(os.path.dirname(storage.path(destino)), exist_ok=True)
            os.replace(storage.path(origem), storage.path(destino))
            try:
                with transaction.atomic():
                    TelegramPhoto.objects.filter(pk=photo.pk).update(image=destino)
            except Exception:
                # O banco não aceitou: devolve o arquivo para onde o registro aponta
                os.replace(storage.path(destino), storage.path(origem))
                raise

        self.stdout.write(self.style.SUCCESS(
            "{}{} movida(s), {} já no lugar, {} sem categoria, {} sem arquivo".format(
                "[simulação] " if dry_run else "", movidas, ja_no_lugar, sem_categoria, sem_arquivo,
            )
        ))
