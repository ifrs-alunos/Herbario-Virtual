import json
import logging
from datetime import datetime
import requests
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
from django.views import View

logger = logging.getLogger('django')

@method_decorator(csrf_exempt, name="dispatch")
class ReportView(View):
    """Recebe o relatório de uma estação, grava as leituras e processa os modelos matemáticos.

    O processamento (acumulado, disparo e envio dos alertas) fica em
    Report.processar_relatorio_imediato; ver Docs/alertas-automaticos.md.
    """
    
    def post(self, request):
        try:
            dados = json.loads(request.body.decode("utf-8"))
            logger.info(f"📥 Dados recebidos: {dados}")

            estacao = self._obter_estacao(dados.get("chipid"))
            relatorio = self._criar_relatorio(estacao, dados)
            self._processar_leituras(dados.get("readings", []), relatorio)

            # Único ponto de processamento do relatório, depois de todas as
            # leituras gravadas. Antes um signal de Reading processava de novo
            # numa thread, e o acumulado dos modelos era somado duas vezes.
            relatorio.processar_relatorio_imediato()

            return JsonResponse({"status": "sucesso", "relatorio_id": relatorio.id}, status=200)

        except Exception as e:
            logger.error(f"❌ Erro inesperado: {str(e)}")
            return JsonResponse({"erro": "Falha no processamento"}, status=500)

    def _obter_estacao(self, chipid):
        from alerts.models import Station
        if not chipid:
            raise ValueError("ID do chip não fornecido")
        try:
            return Station.objects.get(station_id=chipid)
        except Station.DoesNotExist:
            logger.error(f"❌ Estação com chipid {chipid} não encontrada")
            raise ValueError(f"Estação {chipid} não encontrada")

    def _criar_relatorio(self, estacao, dados):
        from alerts.models import Report
        try:
            relatorio = Report(station=estacao)
            
            # Sempre com fuso: o relatório segue em memória para o processamento
            # dos modelos, e as regras de janela comparam esta hora com horas
            # gravadas no banco (que têm fuso). Hora sem fuso vale como hora de
            # Brasília (TIME_ZONE), como o Django já fazia ao gravar.
            from django.utils import timezone

            if dados.get("time"):
                try:
                    hora = datetime.fromisoformat(dados.get("time").replace('Z', '+00:00'))
                    if timezone.is_naive(hora):
                        hora = timezone.make_aware(hora)
                    relatorio.time = hora
                except ValueError:
                    logger.warning("⚠️ Formato de data inválido, usando data atual")
                    relatorio.time = timezone.now()
            else:
                relatorio.time = timezone.now()
                
            relatorio.save()
            logger.info(f"✅ Relatório criado: ID {relatorio.id}")
            return relatorio
            
        except Exception as e:
            logger.error(f"❌ Erro ao criar relatório: {e}")
            raise

    def _processar_leituras(self, leituras, relatorio):
        from alerts.models import Reading, TypeSensor
        sensores_processados = []
        
        logger.info(f"🔍 Processando {len(leituras)} leituras")
        
        for leitura in leituras:
            try:
                sensor_name = leitura.get("sensor_name")
                sensor_value = leitura.get("value")
                
                if not sensor_name or sensor_value is None:
                    logger.warning(f"⚠️ Leitura inválida: {leitura}")
                    continue

                # Valor que não é número (texto) é descartado antes de criar o sensor.
                # NaN e infinito, que chegam quando o sensor falha (comum no DHT11),
                # são GRAVADOS, por decisão da equipe (30/11/2026): registram que o
                # sensor falhou naquele momento. Os gráficos e os modelos os ignoram na
                # leitura (alerts/charts.py e Report.get_sensor_data). Ver Docs/graficos.md.
                try:
                    float(sensor_value)
                except (TypeError, ValueError):
                    logger.warning(f"⚠️ Leitura descartada, valor não numérico: {leitura}")
                    continue

                try:
                    tipo_sensor = TypeSensor.objects.get(name=sensor_name)
                    sensor = relatorio.station.sensor_set.get(type=tipo_sensor)
                except (TypeSensor.DoesNotExist, Exception):
                    logger.warning(f"⚠️ Sensor {sensor_name} não encontrado, criando...")
                    tipo_sensor, created = TypeSensor.objects.get_or_create(
                        name=sensor_name,
                        defaults={'metric': 'C' if 'temp' in sensor_name.lower() else 
                                 '%' if 'hum' in sensor_name.lower() else 'mm'}
                    )
                    sensor, created = relatorio.station.sensor_set.get_or_create(
                        type=tipo_sensor,
                        defaults={'name': f"{relatorio.station.alias} - {sensor_name}"}
                    )

                reading = Reading.objects.create(
                    sensor=sensor,
                    value=float(sensor_value),
                    report=relatorio,
                    time=relatorio.time
                )
                
                sensores_processados.append(sensor)
                logger.info(f"✅ Leitura processada: {sensor_name} = {sensor_value}")
                
            except Exception as e:
                logger.error(f"❌ Erro ao processar leitura {leitura}: {str(e)}")
                
        return sensores_processados


class LastReport(View):
    """Obtém o último relatório de uma estação"""
    
    def get(self, request, station_chip_id):
        try:
            from alerts.models import Station, Report
            
            estacao = Station.objects.get(station_id=station_chip_id)
            ultimo_relatorio = Report.objects.filter(station=estacao).order_by("-time").first()
            
            if not ultimo_relatorio:
                return JsonResponse({"erro": "Nenhum relatório encontrado"}, status=404)
                
            return JsonResponse({
                "hora": ultimo_relatorio.time.isoformat() if ultimo_relatorio.time else None,
                "estacao": estacao.alias,
                "temperatura": ultimo_relatorio.temperatura,
                "umidade": ultimo_relatorio.umidade,
                "tempo_chuva": ultimo_relatorio.tempo_chuva,
                "risk_alert": ultimo_relatorio.risk_alert
            })
            
        except Station.DoesNotExist:
            return JsonResponse({"erro": "Estação não encontrada"}, status=404)
        except Exception as e:
            return JsonResponse({"erro": str(e)}, status=400)