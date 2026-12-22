"""Constantes de la integración Riego por Balance Hídrico."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "riego"
STORAGE_KEY: Final = "riego_estado"
STORAGE_VERSION: Final = 1

# Cada cuánto se recalcula la ET₀ instantánea y se integra al acumulado.
INTERVALO_ET0_SEGUNDOS: Final = 60

# Evento que dispara la integración en cada hito del ciclo. Permite al
# usuario engancharse con sus propias automatizaciones sin depender del
# servicio de notificación configurado.
EVENTO: Final = "riego_evento"

# ── Claves de configuración: sensores meteorológicos ──────────────────
CONF_SENSOR_TEMP: Final = "sensor_temperatura"
CONF_SENSOR_HUMEDAD: Final = "sensor_humedad"
CONF_SENSOR_RADIACION: Final = "sensor_radiacion"
CONF_SENSOR_ILUMINANCIA: Final = "sensor_iluminancia"
CONF_FACTOR_LUX: Final = "factor_lux"
CONF_SENSOR_VIENTO: Final = "sensor_viento"
CONF_SENSOR_PRESION: Final = "sensor_presion"
CONF_SENSOR_LLUVIA: Final = "sensor_lluvia_24h"
CONF_SENSOR_LLUVIA_TOTAL: Final = "sensor_lluvia_total"
CONF_ALTURA_ANEMOMETRO: Final = "altura_anemometro"
CONF_VIENTO_MINIMO: Final = "viento_minimo"
CONF_FACTOR_RADIACION: Final = "factor_radiacion"

# ── Previsión de lluvia ───────────────────────────────────────────────
CONF_WEATHER: Final = "weather_entity"
CONF_FORECAST_TIPO: Final = "forecast_tipo"
CONF_FORECAST_HORAS: Final = "forecast_horas"
FORECAST_HORARIO: Final = "hourly"
FORECAST_DIARIO: Final = "daily"

# ── Parámetros de lluvia y protecciones ───────────────────────────────
CONF_LLUVIA_MINIMA: Final = "lluvia_minima"
CONF_LLUVIA_CAP: Final = "lluvia_cap"
CONF_LLUVIA_PREVISTA: Final = "lluvia_prevista_umbral"
CONF_PROBABILIDAD_PREVISTA: Final = "lluvia_probabilidad_umbral"
CONF_HORAS_PROBABLES: Final = "lluvia_horas_probables"
CONF_TEMP_HELADA: Final = "temp_helada"
CONF_DEFICIT_MAXIMO: Final = "deficit_maximo"

# ── Planificación del ciclo ───────────────────────────────────────────
CONF_MODO_INICIO: Final = "modo_inicio"
MODO_FIN_AMANECER: Final = "fin_amanecer"
MODO_OFFSET_AMANECER: Final = "offset_amanecer"
MODO_HORA_FIJA: Final = "hora_fija"

CONF_OFFSET_AMANECER: Final = "offset_amanecer_min"
CONF_HORA_FIJA: Final = "hora_fija_valor"
CONF_DESFASE_ZONAS: Final = "desfase_zonas"
CONF_HORA_MINIMA: Final = "hora_minima"
CONF_MARGEN_DURACION: Final = "margen_duracion"

# ── Operación ─────────────────────────────────────────────────────────
CONF_SIMULACION: Final = "simulacion"
CONF_NOTIFY: Final = "notify_entity"
CONF_ZONAS: Final = "zonas"

# ── Claves de cada zona ───────────────────────────────────────────────
Z_ID: Final = "id"
Z_NOMBRE: Final = "nombre"
Z_M2: Final = "m2"
Z_UMBRAL: Final = "umbral"
Z_TECHO: Final = "techo"
Z_KC: Final = "kc"
Z_TOPIC: Final = "topic"
Z_SENSOR_CAUDAL: Final = "sensor_caudal"
Z_SENSOR_VOLUMEN: Final = "sensor_volumen_real"
Z_SENSOR_DURACION: Final = "sensor_duracion_real"
Z_CAUDAL_DEFECTO: Final = "caudal_defecto"
Z_FACTOR: Final = "factor"
Z_RESERVA: Final = "reserva"

# ── Valores por defecto ───────────────────────────────────────────────
# viento_minimo: FAO-56 recomienda acotar u2 a 0,5 m/s para que el término
# aerodinámico no se desplome con viento muy flojo. Por defecto va a 0,0
# para reproducir exactamente el paquete YAML que esta integración
# sustituye; subirlo a 0,5 aumenta la ET₀ en emplazamientos resguardados.
DEFECTO_ALTURA_ANEMOMETRO: Final = 7.0
DEFECTO_VIENTO_MINIMO: Final = 0.0
# Calibración del piranómetro. La estación de este emplazamiento supera el
# máximo teórico de cielo despejado varias horas al día, síntoma habitual de
# los sensores que derivan W/m² de un lux-metro con factor fijo. Se deja a
# 1,0 para no alterar nada sin decisión explícita.
DEFECTO_FACTOR_RADIACION: Final = 1.0
# Luxes por cada W/m². 126,7 es el factor que usan las estaciones Ecowitt /
# Fine Offset y el habitual para luz solar; solo es exacto con el sol alto y
# cielo despejado, así que es configurable.
DEFECTO_FACTOR_LUX: Final = 126.7
DEFECTO_LLUVIA_MINIMA: Final = 2.0
DEFECTO_LLUVIA_CAP: Final = 20.0
DEFECTO_LLUVIA_PREVISTA: Final = 3.0
# Aplazamiento por probabilidad: al menos 3 horas con un 70 % o más. AEMET
# reparte casi siempre la lluvia prevista a 0,1 mm/h, así que la suma de
# milímetros se queda corta incluso antes de un chaparrón; la probabilidad,
# en cambio, sí avisa (§7.23 en DECISIONES.md).
DEFECTO_PROBABILIDAD_PREVISTA: Final = 70
DEFECTO_HORAS_PROBABLES: Final = 3
DEFECTO_TEMP_HELADA: Final = 1.0
DEFECTO_DEFICIT_MAXIMO: Final = 50.0
DEFECTO_FORECAST_HORAS: Final = 24
DEFECTO_OFFSET_AMANECER: Final = -35
DEFECTO_HORA_FIJA: Final = "03:00:00"
DEFECTO_DESFASE_ZONAS: Final = 60
DEFECTO_HORA_MINIMA: Final = "00:00:00"
DEFECTO_MARGEN_DURACION: Final = 15
DEFECTO_CAUDAL: Final = 280.0

# Kc mensual por defecto: cubierta vegetal genérica de porte medio.
DEFECTO_KC: Final = [0.40, 0.40, 0.45, 0.50, 0.55, 0.60,
                     0.60, 0.60, 0.55, 0.50, 0.45, 0.40]

DEFECTO_M2: Final = 50.0
DEFECTO_UMBRAL: Final = 0.5
DEFECTO_TECHO: Final = 800.0
# Coeficiente de ajuste por zona. Multiplica a ETc antes de convertir a
# litros. Sirve para riego localizado (solo se moja una fracción del suelo)
# y para riego deficitario controlado. 1,0 = dosis FAO-56 íntegra.
DEFECTO_FACTOR_ZONA: Final = 1.0
# Reserva de suelo por zona, en mm: la lluvia que el suelo guarda por encima
# del déficit. Con ella el déficit puede bajar hasta -reserva tras una lluvia
# y la ET₀ de los días siguientes se cubre con esa agua en vez de regar
# (§7.30 en DECISIONES.md). 0 = el exceso de lluvia se pierde (lo de antes).
DEFECTO_RESERVA: Final = 0.0

# ── Comprobación de lo que riega cada válvula (§7.28 en DECISIONES.md) ──
# La integración no bloquea el riego por el estado de la válvula: si falta
# agua, la propia válvula se cierra a los 30 min. A cambio, al terminar cada
# riego compara lo pedido con lo que la válvula dice haber dado y devuelve al
# déficit lo que no llegó.
#
# Al cerrar, la válvula publica el volumen final al segundo y su estado a los
# ~33 s: se espera un minuto desde que el caudal vuelve a 0.
ESPERA_COMPROBACION_SEGUNDOS: Final = 60
# Si nunca se ve caudal, se comprueba pasado 1,5 veces lo que debía durar el
# riego más este margen, que cubre la media hora tras la que la válvula se
# cierra sola por falta de agua. Si a esa hora aún pasa agua, se vuelve a
# mirar tras otro margen, hasta este número de veces.
MARGEN_COMPROBACION_MIN: Final = 45
MAX_PRORROGAS_COMPROBACION: Final = 4
# Si el caudal o el volumen no se pueden leer (Zigbee2MQTT parado), se vuelve a
# mirar tras el mismo margen hasta este número de veces: medio día (§7.33).
MAX_ESPERAS_LECTURA: Final = 16
# Diferencia que se da por buena: la válvula cuenta litros enteros. Es la
# misma tolerancia que usa el panel para marcar un riego con ✅.
TOLERANCIA_ENTREGA_PCT: Final = 0.05
TOLERANCIA_ENTREGA_L: Final = 5.0

# ── Cierre de seguridad (§7.32 en DECISIONES.md) ──────────────────────
# Cada cuánto se mira si las válvulas con una orden en marcha han cerrado.
INTERVALO_CIERRE_SEGUNDOS: Final = 60
# La válvula corta el agua un par de segundos después de llegar a la dosis. Si
# pasado este margen sigue corriendo, se le manda cerrar. Mientras no pare se
# le vuelve a mandar, cada vez más espaciado (a los 5 min, a los 10, a los
# 15…), hasta quedarse en una orden cada media hora.
MARGEN_CIERRE_MIN: Final = 5
MAX_ESPERA_CIERRE_MIN: Final = 30
# Regando, el contador de la válvula avanza un litro cada ~12 s. Si pasa agua
# y lleva este rato quieto, no sirve para saber si ha llegado a la dosis, y
# entonces manda el tiempo: 1,5 veces lo que debía durar el riego.
CONTADOR_PARADO_MIN: Final = 10
# El caudal va de 100 en 100 L/h, redondeando hacia abajo: un hilo de agua sale
# como 0, pero el contador lo suma. Si se ha movido en este rato, pasa agua.
AGUA_SIN_CAUDAL_MIN: Final = 2
# Sin agua en la toma, la válvula espera 30 min antes de cerrarse sola: hasta
# entonces el riego puede seguir, y hay que seguir vigilándolo.
ESPERA_SIN_AGUA_MIN: Final = 35

# ── Estación sin datos (§7.33 en DECISIONES.md) ───────────────────────
# Horas de cada hora del día que pesan en su media de ET₀: unos cinco días.
HORAS_PERFIL_ET0: Final = 5.0
# Un hueco más largo que esto se rellena solo con su última semana.
MAX_HUECO_ESTIMADO_DIAS: Final = 7

# Suavizado exponencial del caudal aprendido por zona.
EMA_ALFA: Final = 0.3
CAUDAL_MIN_VALIDO: Final = 50.0
CAUDAL_MAX_VALIDO: Final = 2000.0
VOLUMEN_MIN_MUESTRA: Final = 20.0

# Estados publicados por sensor.<zona>_estado
ESTADO_DESHABILITADA: Final = "deshabilitada"
ESTADO_ACUMULANDO: Final = "acumulando"
ESTADO_LISTA: Final = "lista"
ESTADO_REGANDO: Final = "regando"
