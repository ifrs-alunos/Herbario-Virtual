from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.views.generic import ListView, CreateView, UpdateView, DeleteView, TemplateView
from django.urls import reverse_lazy
from django.contrib import messages
from django.db import transaction
from alerts.models import Station, Constant, Requirement, AlertHistory
from dashboard.forms.management_forms import StationForm, ConstantForm, RequirementForm
from django.conf import settings

class StationListView(LoginRequiredMixin, PermissionRequiredMixin, ListView):
    model = Station
    template_name = 'dashboard/station_list.html'
    permission_required = 'alerts.view_station'
    context_object_name = 'station_list'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['link'] = 'station_list'
        return context

class StationCreateView(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    model = Station
    form_class = StationForm
    template_name = 'dashboard/station_form.html'
    success_url = reverse_lazy('dashboard:station_list')
    permission_required = 'alerts.add_station'

    def form_valid(self, form):
        messages.success(self.request, "Estação criada com sucesso!")
        return super().form_valid(form)

class StationUpdateView(LoginRequiredMixin, PermissionRequiredMixin, UpdateView):
    model = Station
    form_class = StationForm
    template_name = 'dashboard/station_form.html'
    success_url = reverse_lazy('dashboard:station_list')
    permission_required = 'alerts.change_station'

    def form_valid(self, form):
        messages.success(self.request, "Estação atualizada com sucesso!")
        return super().form_valid(form)

class StationDeleteView(LoginRequiredMixin, PermissionRequiredMixin, DeleteView):
    model = Station
    template_name = 'dashboard/station_confirm_delete.html'
    success_url = reverse_lazy('dashboard:station_list')
    permission_required = 'alerts.delete_station'

    def delete(self, request, *args, **kwargs):
        messages.success(self.request, "Estação excluída com sucesso!")
        return super().delete(request, *args, **kwargs)

class ConstantListView(LoginRequiredMixin, PermissionRequiredMixin, ListView):
    model = Constant
    template_name = 'dashboard/constant_list.html'
    permission_required = 'alerts.view_constant'
    context_object_name = 'constant_list'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['link'] = 'constant_list'
        return context

class ConstantCreateView(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    model = Constant
    form_class = ConstantForm
    template_name = 'dashboard/constant_form.html'
    success_url = reverse_lazy('dashboard:constant_list')
    permission_required = 'alerts.add_constant'

    def form_valid(self, form):
        messages.success(self.request, "Constante criada com sucesso!")
        return super().form_valid(form)

class ConstantUpdateView(LoginRequiredMixin, PermissionRequiredMixin, UpdateView):
    model = Constant
    form_class = ConstantForm
    template_name = 'dashboard/constant_form.html'
    success_url = reverse_lazy('dashboard:constant_list')
    permission_required = 'alerts.change_constant'

    def form_valid(self, form):
        messages.success(self.request, "Constante atualizada com sucesso!")
        return super().form_valid(form)

class ConstantDeleteView(LoginRequiredMixin, PermissionRequiredMixin, DeleteView):
    model = Constant
    template_name = 'dashboard/constant_confirm_delete.html'
    success_url = reverse_lazy('dashboard:constant_list')
    permission_required = 'alerts.delete_constant'

    def delete(self, request, *args, **kwargs):
        messages.success(self.request, "Constante excluída com sucesso!")
        return super().delete(request, *args, **kwargs)

class RequirementListView(LoginRequiredMixin, PermissionRequiredMixin, ListView):
    model = Requirement
    template_name = 'dashboard/requirement_list.html'
    permission_required = 'alerts.view_requirement'
    context_object_name = 'requirement_list'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['link'] = 'requirement_list'
        return context

class RequirementCreateView(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    model = Requirement
    form_class = RequirementForm
    template_name = 'dashboard/requirement_form.html'
    success_url = reverse_lazy('dashboard:requirement_list')
    permission_required = 'alerts.add_requirement'

    def form_valid(self, form):
        messages.success(self.request, "Requisito criado com sucesso!")
        return super().form_valid(form)

class RequirementUpdateView(LoginRequiredMixin, PermissionRequiredMixin, UpdateView):
    model = Requirement
    form_class = RequirementForm
    template_name = 'dashboard/requirement_form.html'
    success_url = reverse_lazy('dashboard:requirement_list')
    permission_required = 'alerts.change_requirement'

    def form_valid(self, form):
        messages.success(self.request, "Requisito atualizado com sucesso!")
        return super().form_valid(form)

class RequirementDeleteView(LoginRequiredMixin, PermissionRequiredMixin, DeleteView):
    model = Requirement
    template_name = 'dashboard/requirement_confirm_delete.html'
    success_url = reverse_lazy('dashboard:requirement_list')
    permission_required = 'alerts.delete_requirement'

    def delete(self, request, *args, **kwargs):
        messages.success(self.request, "Requisito excluído com sucesso!")
        return super().delete(request, *args, **kwargs)

class AlertHistoryListView(LoginRequiredMixin, PermissionRequiredMixin, ListView):
    model = AlertHistory
    template_name = 'dashboard/alert_history.html'
    permission_required = 'alerts.view_alerthistory'
    context_object_name = 'alert_history_list'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['link'] = 'alert_history'
        return context

class TelegramSubscriptionView(LoginRequiredMixin, TemplateView):
    template_name = 'dashboard/telegram_subscription.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['link'] = 'telegram-subscription'
        context['bot_username'] = getattr(settings, 'TELEGRAM_BOT_USERNAME', 'labfito_alertas_bot')
        context['user_subscriptions'] = []
        return context

class ManualAlertView(LoginRequiredMixin, PermissionRequiredMixin, TemplateView):
    """Alerta manual: o administrador escreve a mensagem e escolhe a estação.

    Segue a mesma regra de destinatários do alerta automático (alerts/recipients.py):
    recebe quem tem ponto de interesse no raio da estação escolhida. Com "Todas as
    estações", recebe quem tem ponto de interesse no raio de qualquer estação, e o
    histórico fica sem estação. Ver Docs/alertas-automaticos.md.
    """

    template_name = 'dashboard/manual_alert.html'
    permission_required = 'alerts.add_alerthistory'

    # Valor do <option> "Todas as estações" no formulário
    ALL_STATIONS = 'all'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['link'] = 'manual_alert'
        from alerts.models import MathModel, Station
        # Modelos em teste não entram: o alerta manual vai para usuários reais
        context['math_models'] = MathModel.objects.filter(is_active=True, mode=MathModel.Mode.PRODUCTION)
        context['stations'] = Station.objects.all()
        context['all_stations'] = self.ALL_STATIONS
        return context

    def post(self, request, *args, **kwargs):
        math_model_id = request.POST.get('math_model')
        station_id = request.POST.get('station')
        message = request.POST.get('message')
        value = request.POST.get('value', 0)
        temperature = request.POST.get('temperature', '')
        humidity = request.POST.get('humidity', '')

        try:
            from alerts.models import MathModel, Station, AlertHistory
            from alerts.recipients import telegram_users_near
            from django.utils import timezone

            math_model = MathModel.objects.get(id=math_model_id, mode=MathModel.Mode.PRODUCTION)

            if station_id == self.ALL_STATIONS:
                station = None
                stations = list(Station.objects.all())
                station_name = "todas as estações"
            else:
                station = Station.objects.get(id=station_id)
                stations = [station]
                station_name = station.alias

            disease_name = math_model.disease.name_disease if math_model.disease else "Doença"

            format_data = {
                'value': float(value),
                'station': station_name,
                'disease': disease_name,
                'temp': temperature if temperature else 'N/A',
                't': temperature if temperature else 'N/A',
                'humidity': humidity if humidity else 'N/A',
                'rh': humidity if humidity else 'N/A',
                'rain': '0',
                'model': math_model.name
            }

            try:
                formatted_message = message.format(**format_data)
            except KeyError as e:
                formatted_message = message
                messages.warning(request, f"Variável {e} não encontrada - usando mensagem sem formatação")
            except Exception as e:
                formatted_message = message
                print(f"Erro na formatação: {e}")

            usuarios = telegram_users_near(stations)
            enviados, total = self.send_telegram_alert_directly(formatted_message, usuarios)

            # "Alerta manual" no início de details identifica os manuais anteriores
            # ao campo origin (migração alerts.0004)
            AlertHistory.objects.create(
                math_model=math_model,
                station=station,
                origin=AlertHistory.Origin.MANUAL,
                alert_time=timezone.now(),
                alert_value=float(value),
                alert_message=formatted_message,
                details=(
                    f"Alerta manual - Valor: {value} | Temp: {temperature}°C | Umidade: {humidity}% "
                    f"| Estação: {station_name} | Enviado a {enviados} de {total} usuário(s)"
                ),
                calculated_value=float(value)
            )

            if total == 0:
                messages.warning(
                    request,
                    "Alerta registrado, mas nenhum usuário vinculado ao Telegram tem ponto de interesse "
                    "no raio da estação escolhida — ninguém foi notificado."
                )
            elif enviados:
                messages.success(request, f"Alerta manual enviado para {enviados} de {total} usuários!")
            else:
                messages.warning(request, "Alerta criado, mas houve problemas no envio do Telegram.")

        except Exception as e:
            messages.error(request, f"Erro ao enviar alerta: {str(e)}")

        return redirect('dashboard:manual_alert')

    def send_telegram_alert_directly(self, message, users):
        """Envia o alerta manual a `users`. Retorna (enviados, total)."""
        try:
            from telegram_bot.services import broadcast_alert

            return broadcast_alert(message, users)

        except Exception as e:
            print(f"Erro geral no envio Telegram: {e}")
            return 0, 0