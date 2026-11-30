from django.db import models
from django.utils.text import slugify

from disease.models.disease import Disease


class DiseaseState(models.Model):
    """Estado em que a planta pode aparecer nas imagens de treino do modelo de IA.

    Cada doença tem os seus, sem limite de quantidade: a ferrugem asiática da
    soja, por exemplo, tem "doente" e "saudável". Um estado pertence a uma única
    doença. Quem aprova uma imagem escolhe um deles (ver
    telegram_bot.services.approve_training_photo).

    Não confundir com State, que é a unidade federativa.
    """

    disease = models.ForeignKey(Disease, on_delete=models.CASCADE, related_name='states', verbose_name="Doença")
    name = models.CharField('Nome', max_length=60, help_text='Ex.: doente, saudável')
    # Único dentro da doença: "Doente", "doente" e "doênte" são o mesmo estado
    slug = models.SlugField('Identificador', max_length=60, blank=True)

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = 'Estado da doença'
        verbose_name_plural = 'Estados da doença'
        ordering = ['disease', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['disease', 'slug'], name='disease_state_unico_por_doenca'),
        ]
