from django import forms
from django.forms import Select
from django.utils.text import slugify

from disease.models import Disease


class DiseaseForm(forms.ModelForm):
	# Os estados são um modelo à parte (DiseaseState), mas no formulário seguem
	# como uma lista separada por vírgulas. Ao salvar, os da lista que faltam são
	# criados e os que saíram dela são apagados.
	states = forms.CharField(
		label='Estados da doença', required=False,
		help_text='Separados por vírgula. Ex.: doente, saudável',
	)

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		if self.instance.pk:
			self.fields['states'].initial = ", ".join(state.name for state in self.instance.states.all())

	def clean_states(self):
		names = {}
		for name in self.cleaned_data['states'].split(','):
			name = name.strip()
			if not name:
				continue
			if not slugify(name):
				raise forms.ValidationError('O estado "{}" precisa ter letras ou números.'.format(name))
			# "Doente" e "doente" são o mesmo estado: fica o primeiro
			names.setdefault(slugify(name), name)

		return names

	def save(self, commit=True):
		disease = super().save(commit)
		if commit:
			self.save_states(disease)
		return disease

	def save_states(self, disease):
		names = self.cleaned_data['states']
		disease.states.exclude(slug__in=names).delete()
		for slug, name in names.items():
			disease.states.get_or_create(slug=slug, defaults={'name': name})

	class Meta:
		model = Disease
		exclude = ['published_disease']
		widgets = {
			'culture_disease': Select(attrs={'class': 'form-select'}),
		}
