import re
import numexpr
from django.db.models import Avg
from django.db.models.functions import TruncHour
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils.timezone import localtime, now
from django.views.generic import CreateView, UpdateView, ListView, DeleteView
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.contrib import messages
from django.db import transaction
import logging
from ..forms import MathModelForm
from ..forms.sensor_human_form import SensorHumanForm
from alerts.models import MathModel, Sensor, Constant, MathModelResult
from django.views.generic import TemplateView
from alerts.models import Station

logger = logging.getLogger(__name__)

class MathModelFormMixin:
    """Mixin para validação de formulários de modelos matemáticos"""
    
    def validate_form(self, form: MathModelForm) -> None:
        """Grava o modelo e troca as constantes pelas do formulário.

        A fórmula e as constantes já foram validadas por MathModelForm.clean.
        Antes, salvar o modelo também apagava todos os resultados dele e tentava
        recalcular os últimos 30 dias com um código que não produzia nada: o
        histórico do modelo se perdia a cada edição. Agora os resultados ficam;
        para ver como o modelo se sai com os dados já gravados, use o comando
        simular_modelo.
        """
        from dashboard.forms.mathmodel_form import parse_constants

        try:
            with transaction.atomic():
                math_model: MathModel = form.save(commit=False)
                math_model.save()

                texto = form.cleaned_data.get('constants') or ''
                if texto.strip():
                    math_model.constant_set.all().delete()
                    for nome, valor in parse_constants(texto).items():
                        Constant.objects.create(name=nome, value=valor, mathmodel=math_model)

                form.save_m2m()

        except Exception as e:
            logger.error(f"Erro ao validar formulário: {e}")
            raise

class SensorListView(LoginRequiredMixin, ListView):
    model = Sensor
    context_object_name = 'sensors'
    template_name = 'dashboard/sensor_list.html'
    paginate_by = 12

    def get_context_data(self, **kwargs):
        data = super().get_context_data(**kwargs)
        data['link'] = 'sensor-list'
        return data

class SensorHumanListView(LoginRequiredMixin, ListView):
    model = Sensor
    context_object_name = 'sensors'
    template_name = 'dashboard/sensor_human_update.html'
    paginate_by = 12

    def get_context_data(self, **kwargs):
        data = super().get_context_data(**kwargs)
        data['link'] = 'sensor-human-update'
        return data

    def get_queryset(self):
        return Sensor.objects.filter(type__metric='human')

@login_required
@permission_required('alerts.add_reading', raise_exception=True)
def create_sensor_human(request, pk):
    """Função que cria um novo sensor humano.

    Grava uma Reading, que dispara o processamento de alertas pelos signals de
    alerts — e pode terminar em mensagem do Telegram para usuários reais. Até
    24/09/2026 não exigia login. A gestão de alertas é restrita a superusuário
    (ver accounts/permissions.py), e alerts.add_reading segue essa regra.
    """
    if request.method == "POST":
        updated_request = request.POST.copy()
        if updated_request.get('choice'):
            updated_request.update({'value': '1', 'sensor': pk})
        form = SensorHumanForm(updated_request)

        if form.is_valid():
            form.save()
            messages.success(request, "Sensor humano criado com sucesso!")
            return redirect('dashboard:sensor_human_update')
    else:
        form = SensorHumanForm()

    context = {
        'form': form,
    }

    return render(request, 'dashboard/sensor_human_add.html', context)

class MathModelListView(LoginRequiredMixin, PermissionRequiredMixin, ListView):
    model = MathModel
    context_object_name = 'mathmodels'
    template_name = 'dashboard/mathmodel_update.html'
    paginate_by = 12
    permission_required = 'alerts.view_mathmodel'

    def get_context_data(self, **kwargs):
        data = super().get_context_data(**kwargs)
        data['link'] = 'mathmodel-update'
        return data

class CreateMathModel(LoginRequiredMixin, PermissionRequiredMixin, CreateView, MathModelFormMixin):
    model = MathModel
    form_class = MathModelForm
    template_name = 'dashboard/mathmodel_create_form.html'
    success_url = reverse_lazy('dashboard:mathmodel_update')
    permission_required = 'alerts.add_mathmodel'

    def form_valid(self, form):
        try:
            response = super().form_valid(form)
            self.validate_form(form)
            messages.success(self.request, "Modelo matemático criado com sucesso!")
            return response
        except Exception as e:
            messages.error(self.request, f"Erro ao criar modelo: {e}")
            return self.form_invalid(form)


class UpdateMathModel(LoginRequiredMixin, PermissionRequiredMixin, UpdateView, MathModelFormMixin):
    model = MathModel
    form_class = MathModelForm
    template_name = 'dashboard/mathmodel_create_form.html'
    success_url = reverse_lazy('dashboard:mathmodel_update')
    permission_required = 'alerts.change_mathmodel'

    def get_queryset(self):
        return MathModel.objects.all()

    def get_initial(self):
        initial = super().get_initial()
        constants = Constant.objects.filter(mathmodel=self.object)
        string_all_constant = ';'.join([f'{constant.name}={constant.value}' for constant in constants])
        initial['constants'] = string_all_constant
        return initial

    def form_valid(self, form):
        try:
            response = super().form_valid(form)
            self.validate_form(form)
            messages.success(self.request, "Modelo matemático atualizado com sucesso!")
            return response
        except Exception as e:
            messages.error(self.request, f"Erro ao atualizar modelo: {e}")
            return self.form_invalid(form)


class DeleteMathModel(LoginRequiredMixin, PermissionRequiredMixin, DeleteView):
    model = MathModel
    template_name = 'dashboard/mathmodel_confirm_delete.html'
    success_url = reverse_lazy('dashboard:mathmodel_update')
    permission_required = 'alerts.delete_mathmodel'

    def get_queryset(self):
        return MathModel.objects.all()
    
    def delete(self, request, *args, **kwargs):
        self.object = self.get_object()
        
        try:
            with transaction.atomic():
                MathModelResult.objects.filter(mathmodel=self.object).delete()
                Constant.objects.filter(mathmodel=self.object).delete()
                
                self.object.stations.clear()
                self.object.requirements.clear()
                
                self.object.delete()
                
                messages.success(self.request, "Modelo matemático excluído com sucesso!")
                return redirect(self.get_success_url())
                
        except Exception as e:
            logger.error(f"Erro ao excluir modelo matemático: {e}")
            messages.error(self.request, f"Erro ao excluir modelo: {e}")
            return redirect(self.get_success_url())
    
class MathModelResultsView(LoginRequiredMixin, ListView):
    """View para ver todos os resultados de um modelo matemático"""
    model = MathModelResult
    template_name = 'dashboard/mathmodel_results.html'
    context_object_name = 'results'
    
    def get_queryset(self):
        mathmodel_id = self.kwargs.get('mathmodel_id')
        station_id = self.kwargs.get('station_id')
        
        queryset = MathModelResult.objects.all()
        
        if mathmodel_id:
            queryset = queryset.filter(mathmodel_id=mathmodel_id)
        if station_id:
            queryset = queryset.filter(station_id=station_id)
            
        return queryset.order_by('-date')
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['mathmodel'] = MathModel.objects.get(id=self.kwargs.get('mathmodel_id'))
        context['station'] = Station.objects.get(id=self.kwargs.get('station_id'))
        return context
    