from django import forms
from django.utils.text import slugify

from disease.models import Culture, Disease, DiseaseState


class AIModelApprovalForm(forms.Form):
    """Categorização de uma imagem de treino ao aprová-la: planta, doença e estado.

    A planta é a cultura da doença (Culture). O estado pode ser um dos
    DiseaseState da doença ou um novo, digitado na hora, que passa a pertencer
    àquela doença.
    """

    culture = forms.ModelChoiceField(queryset=Culture.objects.all(), label="Planta")
    disease = forms.ModelChoiceField(queryset=Disease.objects.select_related('culture_disease'), label="Doença")
    state = forms.ModelChoiceField(queryset=DiseaseState.objects.all(), required=False, label="Estado")
    new_state = forms.CharField(max_length=60, required=False, label="Novo estado")

    def clean(self):
        data = super().clean()
        culture, disease = data.get('culture'), data.get('disease')
        state = data.get('state')
        new_state = (data.get('new_state') or '').strip()

        if culture and disease and disease.culture_disease_id != culture.pk:
            raise forms.ValidationError(
                "A doença \"{}\" não é da planta \"{}\".".format(disease, culture))

        if state and new_state:
            raise forms.ValidationError("Escolha um estado existente ou digite um novo, não os dois.")
        if not state and not new_state:
            raise forms.ValidationError("Informe o estado da planta na imagem.")

        if new_state and not slugify(new_state):
            raise forms.ValidationError("O estado \"{}\" precisa ter letras ou números.".format(new_state))

        if state and disease and state.disease_id != disease.pk:
            raise forms.ValidationError(
                "O estado \"{}\" não pertence à doença \"{}\".".format(state, disease))

        data['state'], data['new_state'] = state, new_state
        return data

    def get_state(self):
        """O DiseaseState escolhido, ou o digitado, já criado para a doença.

        Chamar dentro de uma transação: a doença é travada para que dois
        administradores criando o mesmo estado ao mesmo tempo não esbarrem na
        restrição de unicidade.
        """

        if self.cleaned_data['state']:
            return self.cleaned_data['state']

        disease = Disease.objects.select_for_update().get(pk=self.cleaned_data['disease'].pk)
        return disease.add_state(self.cleaned_data['new_state'])
