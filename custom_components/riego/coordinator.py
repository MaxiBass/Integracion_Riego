"""Coordinador del ciclo de riego por balance hídrico."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, time, timedelta
from typing import Any

from homeassistant.components import mqtt
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfPressure, UnitOfSpeed, UnitOfTemperature
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.helpers.sun import get_astral_event_next
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import (
    PressureConverter,
    SpeedConverter,
    TemperatureConverter,
)

from . import et0 as et0_mod
from .const import (
    AGUA_SIN_CAUDAL_MIN,
    CAUDAL_MAX_VALIDO,
    CAUDAL_MIN_VALIDO,
    CONF_ALTURA_ANEMOMETRO,
    CONF_DEFICIT_MAXIMO,
    CONF_DESFASE_ZONAS,
    CONF_FACTOR_LUX,
    CONF_FACTOR_RADIACION,
    CONF_FORECAST_HORAS,
    CONF_FORECAST_TIPO,
    CONF_HORA_FIJA,
    CONF_HORA_MINIMA,
    CONF_HORAS_PROBABLES,
    CONF_LLUVIA_CAP,
    CONF_LLUVIA_MINIMA,
    CONF_LLUVIA_PREVISTA,
    CONF_MARGEN_DURACION,
    CONF_MODO_INICIO,
    CONF_NOTIFY,
    CONF_OFFSET_AMANECER,
    CONF_PROBABILIDAD_PREVISTA,
    CONF_SENSOR_HUMEDAD,
    CONF_SENSOR_ILUMINANCIA,
    CONF_SENSOR_LLUVIA,
    CONF_SENSOR_LLUVIA_TOTAL,
    CONF_SENSOR_PRESION,
    CONF_SENSOR_RADIACION,
    CONF_SENSOR_TEMP,
    CONF_SENSOR_VIENTO,
    CONF_SIMULACION,
    CONF_TEMP_HELADA,
    CONF_VIENTO_MINIMO,
    CONF_WEATHER,
    CONF_ZONAS,
    CONTADOR_PARADO_MIN,
    DEFECTO_ALTURA_ANEMOMETRO,
    DEFECTO_CAUDAL,
    DEFECTO_DEFICIT_MAXIMO,
    DEFECTO_DESFASE_ZONAS,
    DEFECTO_FACTOR_LUX,
    DEFECTO_FACTOR_RADIACION,
    DEFECTO_FACTOR_ZONA,
    DEFECTO_FORECAST_HORAS,
    DEFECTO_HORA_FIJA,
    DEFECTO_HORA_MINIMA,
    DEFECTO_HORAS_PROBABLES,
    DEFECTO_KC,
    DEFECTO_LLUVIA_CAP,
    DEFECTO_LLUVIA_MINIMA,
    DEFECTO_LLUVIA_PREVISTA,
    DEFECTO_M2,
    DEFECTO_MARGEN_DURACION,
    DEFECTO_OFFSET_AMANECER,
    DEFECTO_PROBABILIDAD_PREVISTA,
    DEFECTO_RESERVA,
    DEFECTO_TECHO,
    DEFECTO_TEMP_HELADA,
    DEFECTO_UMBRAL,
    DEFECTO_VIENTO_MINIMO,
    DOMAIN,
    EMA_ALFA,
    ESPERA_COMPROBACION_SEGUNDOS,
    ESPERA_SIN_AGUA_MIN,
    ESTADO_ACUMULANDO,
    ESTADO_DESHABILITADA,
    ESTADO_LISTA,
    ESTADO_REGANDO,
    EVENTO,
    FORECAST_HORARIO,
    HORAS_PERFIL_ET0,
    INTERVALO_CIERRE_SEGUNDOS,
    INTERVALO_ET0_SEGUNDOS,
    MARGEN_CIERRE_MIN,
    MARGEN_COMPROBACION_MIN,
    MAX_ESPERA_CIERRE_MIN,
    MAX_ESPERAS_LECTURA,
    MAX_HUECO_ESTIMADO_DIAS,
    MAX_PRORROGAS_COMPROBACION,
    MODO_FIN_AMANECER,
    MODO_HORA_FIJA,
    MODO_OFFSET_AMANECER,
    STORAGE_KEY,
    STORAGE_VERSION,
    TOLERANCIA_ENTREGA_L,
    TOLERANCIA_ENTREGA_PCT,
    VOLUMEN_MIN_MUESTRA,
    Z_CAUDAL_DEFECTO,
    Z_FACTOR,
    Z_ID,
    Z_KC,
    Z_M2,
    Z_NOMBRE,
    Z_RESERVA,
    Z_SENSOR_CAUDAL,
    Z_SENSOR_DURACION,
    Z_SENSOR_VOLUMEN,
    Z_TECHO,
    Z_TOPIC,
    Z_UMBRAL,
)

_LOGGER = logging.getLogger(__name__)

# Etiquetas legibles de cada resultado. Además de leerse mejor, evitan los
# guiones bajos: Telegram interpreta "_" como marca de cursiva y rechaza el
# mensaje entero si quedan desparejados ("can't find end of the entity").
ETIQUETAS = {
    "sin_riego": "sin riego",
    "regado": "regado",
    "simulado": "simulado",
    "helada": "helada",
    "aplazado_lluvia": "aplazado por lluvia",
    "saltado": "saltado a petición",
    "completado": "completado",
    "ya_en_curso": "ya en curso",
    "error_envio": "no se pudo enviar la orden",
    "cancelado": "interrumpido",
}

NO_DISPONIBLE = ("unknown", "unavailable", "", None)


def _sin_marcas(texto: str) -> str:
    """Neutraliza los caracteres que Telegram trata como Markdown."""
    for caracter, reemplazo in (("_", " "), ("*", ""), ("`", "'"), ("[", "("), ("]", ")")):
        texto = texto.replace(caracter, reemplazo)
    return texto

# Cuánto antes del amanecer se planifica el ciclo del día siguiente.
VENTANA_PLANIFICACION = timedelta(hours=8)
# Margen hacia atrás desde el amanecer dentro del cual un ciclo ya ejecutado
# se considera el de ese amanecer. Menos de 24 h para no confundirlo con el
# del día anterior.
VENTANA_CICLO_CUMPLIDO = timedelta(hours=18)
# Con hora fija, un ciclo perdido se recupera si faltan menos horas que estas
# para el amanecer: de noche sí, a pleno sol no.
VENTANA_RECUPERAR_HORA_FIJA = timedelta(hours=12)
# Una bajada del contador de lluvia por debajo del 90 % de la lectura anterior
# se toma como puesta a cero (cambio de año, reinicio de la estación); una
# bajada menor, como ruido de lectura. Es el mismo criterio que aplica Home
# Assistant a los sensores total_increasing.
CAIDA_REINICIO_CONTADOR = 0.9
# Huecos de integración de la ET₀ por encima de esto (estación sin datos, HA
# parado) no se rellenan con la última lectura, sino con la media de cada hora
# de los últimos días (§7.33). Es también lo que se espera antes de avisar.
HUECO_MAXIMO_INTEGRACION = timedelta(hours=3)
# Retraso del guardado del almacén en el tick de cada minuto (§7.29). Los hitos
# del ciclo y los servicios guardan en el acto; al parar HA, el almacén escribe
# lo pendiente antes de cerrar.
RETRASO_GUARDADO_SEGUNDOS = 300


def _num(estado: State | None, defecto: float = 0.0) -> float:
    """Lee un estado como float, devolviendo `defecto` si no es numérico."""
    if estado is None or estado.state in ("unknown", "unavailable", "", None):
        return defecto
    try:
        return float(estado.state)
    except (TypeError, ValueError):
        return defecto


def _hace(marca: str | None, ahora: datetime) -> timedelta:
    """Tiempo pasado desde una marca del almacén; cero si no la hay."""
    momento = dt_util.parse_datetime(marca or "")
    return ahora - momento if momento else timedelta(0)


def _flotante(valor: Any) -> float | None:
    """Convierte a float un valor de la previsión, o None si no es numérico."""
    if valor is None:
        return None
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


class RiegoCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Mantiene el balance hídrico, la ET₀ acumulada y ejecuta el ciclo."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass, _LOGGER, name=DOMAIN, update_interval=None, config_entry=entry
        )
        self.entry = entry
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._estado: dict[str, Any] = {}
        self._cancelar_ciclo = None
        self._cancelar_planificador = None
        self._desuscriptores: list[Any] = []
        self._avisado_sin_probabilidad = False  # una vez por arranque
        self._ciclo_en_curso = False
        # Tarea del ciclo en marcha y, dentro de ella, la del riego de la zona
        # que se está enviando, que no se interrumpe (§7.29).
        self._tarea_ciclo: asyncio.Task | None = None
        self._tarea_zona: asyncio.Task | None = None
        # Tareas de comprobación de entregas lanzadas por los temporizadores
        self._tareas: set[asyncio.Task] = set()
        # Tras async_parar no se planifica ni se programa nada más
        self._parado = False
        # Problemas de sensores ya avisados, para no repetir el aviso cada minuto
        self._avisados: set[str] = set()
        # Hay un guardado aplazado que aún no se ha escrito
        self._guardado_pedido = False
        # Desde cuándo la estación no da datos, visto en esta ejecución
        self._muda_desde: datetime | None = None
        self._proximo: datetime | None = None
        # Comprobaciones de entrega programadas, por zona
        self._comprobaciones: dict[str, Any] = {}
        # Id de registro del dispositivo "Balance Hídrico". Lo rellena
        # async_setup_entry: las zonas lo necesitan para declararse como
        # dispositivos hijos suyos.
        self.id_dispositivo_sistema: str | None = None

    # ── Acceso a la configuración ─────────────────────────────────────

    @property
    def opciones(self) -> dict[str, Any]:
        return {**self.entry.data, **self.entry.options}

    @property
    def zonas(self) -> list[dict[str, Any]]:
        return list(self.opciones.get(CONF_ZONAS, []))

    def zona(self, zid: str) -> dict[str, Any] | None:
        return next((z for z in self.zonas if z[Z_ID] == zid), None)

    def _opt(self, clave: str, defecto: Any) -> Any:
        valor = self.opciones.get(clave)
        return defecto if valor is None else valor

    # ── Ajustes e interruptores ───────────────────────────────────────
    #
    # Cada cosa se cambia en un solo sitio (§7.25 en DECISIONES.md). Los
    # ajustes —superficie, umbral, techo, coeficiente, probabilidad— solo en
    # «Configurar». Los interruptores de uso diario —simulación, zona
    # habilitada, saltar el próximo riego— solo con su switch, y su estado
    # vive en el almacén.

    def runtime(self, zid: str) -> dict[str, Any]:
        return self._estado["zonas"].setdefault(zid, {})

    def valor_zona(self, zid: str, clave: str, defecto: Any) -> Any:
        cfg = self.zona(zid) or {}
        valor = cfg.get(clave)
        return defecto if valor is None else valor

    def _migrar_ajustes_de_zona(self) -> bool:
        """Pasa a «Configurar» los ajustes que se tocaron con los antiguos number.

        Hasta v0.4 la superficie, el umbral, el techo y el coeficiente tenían
        un control en vivo cuyo valor, guardado en el almacén, tapaba al de
        «Configurar». Sin esta migración, quitar esos controles cambiaría en
        silencio la dosis de una zona.
        """
        claves = (Z_M2, Z_UMBRAL, Z_TECHO, Z_FACTOR)
        zonas, cambiadas = [], []
        for zona in self.zonas:
            rt = self.runtime(zona[Z_ID])
            tocados = {k: rt.pop(k) for k in claves if rt.get(k) is not None}
            for k in claves:
                rt.pop(k, None)
            if tocados:
                cambiadas.append(f"{zona.get(Z_NOMBRE, zona[Z_ID])} {tocados}")
            zonas.append({**zona, **tocados})
        if cambiadas:
            self.hass.config_entries.async_update_entry(
                self.entry, options={**self.entry.options, CONF_ZONAS: zonas}
            )
            _LOGGER.info("Ajustes de zona llevados a la configuración: %s", "; ".join(cambiadas))
        return bool(cambiadas)

    @property
    def simulacion(self) -> bool:
        valor = self._estado.get(CONF_SIMULACION)
        if valor is None:
            return bool(self._opt(CONF_SIMULACION, True))
        return bool(valor)

    async def set_simulacion(self, valor: bool) -> None:
        self._estado[CONF_SIMULACION] = valor
        await self._guardar()
        await self.async_refresh()

    def habilitada(self, zid: str) -> bool:
        return bool(self.runtime(zid).get("habilitada", True))

    async def set_habilitada(self, zid: str, valor: bool) -> None:
        self.runtime(zid)["habilitada"] = valor
        await self._guardar()
        await self.async_refresh()

    async def set_saltar_proximo(self, valor: bool) -> None:
        """Marca o desmarca el próximo ciclo programado para que no riegue."""
        self._estado["saltar_proximo"] = valor
        await self._guardar()
        await self.async_refresh()

    # ── Arranque y parada ─────────────────────────────────────────────

    async def async_iniciar(self) -> None:
        guardado = await self._store.async_load() or {}
        self._estado = {
            "et0_acumulada": guardado.get("et0_acumulada", 0.0),
            "et0_periodo_anterior": guardado.get("et0_periodo_anterior", 0.0),
            "et0_previa": guardado.get("et0_previa", 0.0),
            "ultima_integracion": guardado.get("ultima_integracion"),
            # ET₀ media de cada hora del día, para cuando falten datos (§7.33):
            # {"13": [mm/h, horas que ha contado]}
            "et0_perfil": guardado.get("et0_perfil", {}),
            # Ya se ha avisado de que la estación no da datos
            "estacion_avisada": guardado.get("estacion_avisada", False),
            "lluvia_acumulada": guardado.get("lluvia_acumulada", 0.0),
            "lluvia_total_previa": guardado.get("lluvia_total_previa"),
            "lluvia_total_entidad": guardado.get("lluvia_total_entidad"),
            "lluvia_total_desde": guardado.get("lluvia_total_desde"),
            "lluvia_24h_descontada": guardado.get("lluvia_24h_descontada"),
            "aplazado_lluvia": guardado.get("aplazado_lluvia", False),
            "saltar_proximo": guardado.get("saltar_proximo", False),
            # Riegos enviados cuya entrega aún no se ha comprobado (§7.28)
            "entregas": guardado.get("entregas", {}),
            # Órdenes de riego cuya válvula aún no se ha visto cerrar (§7.32)
            "cierres": guardado.get("cierres", {}),
            "ultimo_ciclo": guardado.get("ultimo_ciclo"),
            "ultimo_ciclo_programado": guardado.get("ultimo_ciclo_programado"),
            "zonas": guardado.get("zonas", {}),
            CONF_SIMULACION: guardado.get(CONF_SIMULACION),
        }

        cambiado = self._migrar_ajustes_de_zona()
        cambiado |= self._olvidar_zonas_borradas()
        if cambiado:
            await self._guardar()
        for z in self.zonas:
            self.runtime(z[Z_ID]).setdefault("deficit", 0.0)
            self.runtime(z[Z_ID]).setdefault("litros_hoy", 0.0)
            self.runtime(z[Z_ID]).setdefault("litros_temporada", 0.0)

        self._desuscriptores.append(
            async_track_time_interval(
                self.hass,
                self._tick,
                timedelta(seconds=INTERVALO_ET0_SEGUNDOS),
            )
        )
        self._desuscriptores.append(
            async_track_time_interval(
                self.hass,
                self._al_vigilar_cierres,
                timedelta(seconds=INTERVALO_CIERRE_SEGUNDOS),
            )
        )
        self._suscribir_caudales()
        self._suscribir_entregas()
        self._retomar_comprobaciones()
        for cierre in self._estado["cierres"].values():
            # Con Home Assistant parado no se ha visto si seguía pasando agua:
            # las cuentas de tiempo empiezan de nuevo.
            cierre["agua_desde"] = cierre["dosis_desde"] = None
        # Recoge en el acto la lluvia caída con Home Assistant parado.
        self._integrar_lluvia()
        self._planificar()
        await self.async_refresh()

    def _olvidar_zonas_borradas(self) -> bool:
        """Quita del almacén el estado de las zonas que ya no están configuradas.

        Sin esto, el déficit y los litros de una zona borrada se quedaban en el
        almacén para siempre, y reaparecían si se creaba otra con el mismo nombre.
        """
        vigentes = {z[Z_ID] for z in self.zonas}
        borradas = [zid for zid in self._estado["zonas"] if zid not in vigentes]
        for zid in borradas:
            del self._estado["zonas"][zid]
            self._estado["entregas"].pop(zid, None)
            self._estado["cierres"].pop(zid, None)
        if borradas:
            _LOGGER.info("Se olvida el estado de las zonas borradas: %s", ", ".join(borradas))
        return bool(borradas)

    async def async_parar(self) -> None:
        """Para todo antes de descargar la entrada (también al recargarla).

        El ciclo en curso se cancela y se espera a que termine: si siguiera
        vivo, publicaría en MQTT y guardaría en el mismo almacén que el
        coordinador nuevo de la recarga (§7.29).
        """
        self._parado = True
        for cancelar in self._desuscriptores:
            cancelar()
        self._desuscriptores.clear()
        for cancelar in (self._cancelar_ciclo, self._cancelar_planificador):
            if cancelar:
                cancelar()
        for cancelar in self._comprobaciones.values():
            cancelar()
        self._comprobaciones.clear()
        self._cancelar_ciclo = None
        self._cancelar_planificador = None

        pendientes = [t for t in (self._tarea_ciclo, *self._tareas) if t and not t.done()]
        for tarea in pendientes:
            tarea.cancel()
        # La zona que se estaba enviando termina su envío y su apunte.
        if self._tarea_zona and not self._tarea_zona.done():
            pendientes.append(self._tarea_zona)
        if pendientes:
            await asyncio.gather(*pendientes, return_exceptions=True)
        self._ciclo_en_curso = False
        await self._guardar()

    async def _guardar(self) -> None:
        """Guarda el estado en el acto. Para los hitos del ciclo y los servicios."""
        self._guardado_pedido = False  # esta escritura anula la que esperaba
        await self._store.async_save(self._estado)

    @callback
    def _guardar_diferido(self) -> None:
        """Guarda el estado al cabo de unos minutos, para lo que cambia a menudo.

        Un solo guardado pendiente cada vez: `async_delay_save` aplaza el que
        ya hubiera, y con el tick de cada minuto no llegaba a vencer (§7.34).
        """
        if self._guardado_pedido:
            return
        self._guardado_pedido = True
        self._store.async_delay_save(self._datos_guardado, RETRASO_GUARDADO_SEGUNDOS)

    @callback
    def _datos_guardado(self) -> dict[str, Any]:
        """Lo que se escribe, con los datos de ese momento. Lo llama el Store."""
        self._guardado_pedido = False
        return self._estado

    @callback
    def _lanzar(self, coro, nombre: str) -> None:
        """Lanza una tarea ligada a la entrada, que async_parar cancela."""
        if self._parado:
            coro.close()
            return
        tarea = self.entry.async_create_background_task(self.hass, coro, nombre)
        if not tarea.done():
            self._tareas.add(tarea)
            tarea.add_done_callback(self._tareas.discard)

    def _avisar_una_vez(self, clave: str, mensaje: str, *args: Any) -> None:
        """WARNING la primera vez que aparece un problema de sensor."""
        if clave not in self._avisados:
            self._avisados.add(clave)
            _LOGGER.warning(mensaje, *args)

    def _resuelto(self, clave: str, mensaje: str, *args: Any) -> None:
        if clave in self._avisados:
            self._avisados.discard(clave)
            _LOGGER.info(mensaje, *args)

    # ── ET₀: cálculo instantáneo e integración ────────────────────────

    def _et0_instantanea(self) -> et0_mod.ResultadoET0 | None:
        op = self.opciones
        obtener = self.hass.states.get

        temp = obtener(op[CONF_SENSOR_TEMP])
        hum = obtener(op[CONF_SENSOR_HUMEDAD])
        if temp is None or hum is None:
            return None
        if any(s.state in ("unknown", "unavailable") for s in (temp, hum)):
            return None

        # Radiación: directa en W/m², o derivada de un sensor de iluminancia.
        radiacion: float | None = None
        if (ent := op.get(CONF_SENSOR_RADIACION)) and (estado := obtener(ent)):
            if estado.state not in ("unknown", "unavailable"):
                radiacion = _num(estado, 0.0)
        if radiacion is None and (ent := op.get(CONF_SENSOR_ILUMINANCIA)):
            if (estado := obtener(ent)) and estado.state not in ("unknown", "unavailable"):
                factor = float(self._opt(CONF_FACTOR_LUX, DEFECTO_FACTOR_LUX))
                radiacion = _num(estado, 0.0) / max(factor, 1.0)
        if radiacion is None:
            return None

        temperatura = self._leer_con_unidad(
            temp, TemperatureConverter, UnitOfTemperature.CELSIUS, UnitOfTemperature.CELSIUS
        )
        if temperatura is None:
            return None

        # Viento: sin sensor, o con el sensor caído, cuenta 0 m/s y el cálculo
        # aplica el viento mínimo configurado.
        viento_ms = 0.0
        if ent := op.get(CONF_SENSOR_VIENTO):
            estado_viento = obtener(ent)
            leido = self._leer_con_unidad(
                estado_viento,
                SpeedConverter,
                UnitOfSpeed.METERS_PER_SECOND,
                # Sin unidad se mantiene lo de siempre: km/h, como Ecowitt
                UnitOfSpeed.KILOMETERS_PER_HOUR,
            )
            if estado_viento is None or estado_viento.state in NO_DISPONIBLE:
                self._avisar_una_vez(
                    f"no_disponible:{ent}",
                    "El sensor de viento %s no está disponible; se calcula la ET₀ "
                    "como sin anemómetro, con el viento mínimo configurado",
                    ent,
                )
            elif leido is not None:
                self._resuelto(f"no_disponible:{ent}", "El sensor de viento %s vuelve a dar datos", ent)
                viento_ms = max(leido, 0.0)

        # Presión ABSOLUTA del emplazamiento, no la reducida a nivel del mar.
        # Sin sensor se estima a partir de la altitud (FAO-56 Ec.7).
        presion = et0_mod.presion_desde_altitud(float(self.hass.config.elevation or 0))
        if (ent := op.get(CONF_SENSOR_PRESION)) and (estado := obtener(ent)):
            if estado.state not in NO_DISPONIBLE:
                if estado.attributes.get("unit_of_measurement"):
                    leida = self._leer_con_unidad(estado, PressureConverter, UnitOfPressure.HPA, None)
                else:
                    # Sin unidad declarada se distingue kPa de hPa por la cifra.
                    leida = _num(estado, presion)
                    leida = leida * 10.0 if leida < 200 else leida
                if leida is not None:
                    presion = leida

        ahora = dt_util.now()
        offset = ahora.utcoffset() or timedelta(0)
        factor_rad = float(self._opt(CONF_FACTOR_RADIACION, DEFECTO_FACTOR_RADIACION))

        return et0_mod.calcular(
            temperatura_c=temperatura,
            humedad_pct=_num(hum, 50.0),
            radiacion_wm2=radiacion * factor_rad,
            viento_ms=viento_ms,
            presion_hpa=presion,
            momento=ahora,
            latitud=self.hass.config.latitude,
            longitud=self.hass.config.longitude,
            altitud_m=float(self.hass.config.elevation or 0),
            offset_utc_horas=offset.total_seconds() / 3600.0,
            altura_anemometro_m=float(
                self._opt(CONF_ALTURA_ANEMOMETRO, DEFECTO_ALTURA_ANEMOMETRO)
            ),
            viento_minimo_ms=float(
                self._opt(CONF_VIENTO_MINIMO, DEFECTO_VIENTO_MINIMO)
            ),
        )

    def _leer_con_unidad(
        self,
        estado: State | None,
        conversor: Any,
        destino: str,
        sin_unidad: str | None,
    ) -> float | None:
        """Lee un sensor y lo pasa a `destino` según su unit_of_measurement.

        Sin unidad declarada se supone `sin_unidad`; si eso es None, o la unidad
        no es de las que el conversor conoce, se avisa y se devuelve None.
        """
        if estado is None or estado.state in NO_DISPONIBLE:
            return None
        try:
            valor = float(estado.state)
        except (TypeError, ValueError):
            return None
        unidad = estado.attributes.get("unit_of_measurement") or sin_unidad
        if unidad not in conversor.VALID_UNITS:
            self._avisar_una_vez(
                f"unidad:{estado.entity_id}",
                "%s está en «%s», que no es una unidad de %s conocida; no se usa",
                estado.entity_id,
                unidad,
                conversor.UNIT_CLASS,
            )
            return None
        return conversor.convert(valor, unidad, destino)

    async def _tick(self, _ahora: datetime) -> None:
        """Integra la ET₀ y la lluvia del periodo. Corre cada minuto."""
        self._integrar_lluvia()
        hay_datos = self._integrar_et0()
        self._guardar_diferido()
        await self._vigilar_estacion(hay_datos)
        await self.async_refresh()

    def _integrar_et0(self) -> bool:
        """Suma la ET₀ instantánea al acumulado (Riemann por la izquierda).

        Un hueco de más de HUECO_MAXIMO_INTEGRACION (la estación sin datos o
        Home Assistant parado) se rellena con la media de cada hora de los
        últimos días (§7.33). Devuelve False si la estación no da datos.
        """
        resultado = self._et0_instantanea()
        ahora = dt_util.utcnow()
        anterior = dt_util.parse_datetime(self._estado.get("ultima_integracion") or "")
        hueco = ahora - anterior if anterior else timedelta(0)

        if hueco >= HUECO_MAXIMO_INTEGRACION:
            horas = hueco.total_seconds() / 3600
            estimada = self._et0_estimada(
                max(anterior, ahora - timedelta(days=MAX_HUECO_ESTIMADO_DIAS)), ahora
            )
            if estimada is not None:
                self._estado["et0_acumulada"] += estimada
                self._estado["ultima_integracion"] = ahora.isoformat()
                self._estado["et0_previa"] = self._et0_media(ahora) or 0.0
                _LOGGER.info(
                    "%.1f h sin datos para la ET₀: se cuentan %.2f mm, la media de los "
                    "últimos días a esas horas",
                    horas,
                    estimada,
                )
            elif resultado is not None:
                _LOGGER.warning(
                    "Se descartan %.1f h de ET₀ sin integrar (Home Assistant parado o "
                    "sensores sin datos): el déficit de este periodo saldrá por debajo",
                    horas,
                )

        if resultado is None:
            return False
        if timedelta(0) < hueco < HUECO_MAXIMO_INTEGRACION:
            horas = hueco.total_seconds() / 3600
            self._estado["et0_acumulada"] += self._estado["et0_previa"] * horas
            # Tras un corte, una sola lectura no pesa como si fuera todo el hueco.
            self._aprender_et0(ahora, resultado.et0, min(horas, 0.25))
        self._estado["ultima_integracion"] = ahora.isoformat()
        self._estado["et0_previa"] = resultado.et0
        return True

    # ── Estación sin datos (§7.33) ────────────────────────────────────

    def _aprender_et0(self, momento: datetime, et0: float, horas: float) -> None:
        """Actualiza la ET₀ media de esta hora del día."""
        perfil = self._estado["et0_perfil"]
        clave = str(dt_util.as_local(momento).hour)
        media, contadas = perfil.get(clave, (0.0, 0.0))
        contadas = min(contadas + horas, HORAS_PERFIL_ET0)
        perfil[clave] = [media + (et0 - media) * min(horas / contadas, 1.0), contadas]

    def _et0_media(self, momento: datetime) -> float | None:
        apunte = self._estado["et0_perfil"].get(str(dt_util.as_local(momento).hour))
        return apunte[0] if apunte else None

    def _et0_estimada(self, desde: datetime, hasta: datetime) -> float | None:
        """mm entre dos momentos según la media de cada hora.

        None si falta la media de alguna: recién instalada, el primer día.
        """
        total = 0.0
        while desde < hasta:
            media = self._et0_media(desde)
            if media is None:
                return None
            en_punto = desde.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
            fin = min(en_punto, hasta)
            total += media * (fin - desde).total_seconds() / 3600
            desde = fin
        return total

    async def _vigilar_estacion(self, hay_datos: bool) -> None:
        """Avisa una vez si la estación lleva horas sin dar datos, y al volver."""
        if hay_datos:
            self._muda_desde = None
            if self._estado["estacion_avisada"]:
                self._estado["estacion_avisada"] = False
                await self._avisar("✅ La estación meteorológica vuelve a dar datos para el riego.")
                await self._guardar()
            return
        ahora = dt_util.utcnow()
        self._muda_desde = self._muda_desde or ahora
        if (
            self._estado["estacion_avisada"]
            or ahora - self._muda_desde < HUECO_MAXIMO_INTEGRACION
        ):
            return
        self._estado["estacion_avisada"] = True
        if len(self._estado["et0_perfil"]) == 24:
            detalle = (
                "Mientras tanto calculo el riego con la media de los últimos días. "
                "Si la lluvia sale de la misma estación, tampoco la veo."
            )
        else:
            detalle = (
                "Aún no tengo la media de otros días, así que ese tiempo no cuenta "
                "para el riego: puede quedarse corto o no regar."
            )
        await self._avisar(
            f"⚠️ La estación lleva {HUECO_MAXIMO_INTEGRACION.total_seconds() / 3600:.0f} h sin "
            f"dar temperatura, humedad o radiación. {detalle}"
        )
        await self._guardar()

    # ── Lluvia ────────────────────────────────────────────────────────
    #
    # Con un contador de lluvia total configurado, la lluvia se mide igual que
    # la ET₀: se acumula lo que sube el contador entre un ciclo y el siguiente
    # y el ciclo lo pone a cero. El sensor de 24 h no sirve para eso: su
    # ventana no coincide con el periodo entre ciclos, que dura más o menos de
    # 24 h según la hora de arranque, y la estación descarta la lluvia por
    # horas enteras y una hora antes de tiempo (§7.23 en DECISIONES.md).

    def _integrar_lluvia(self) -> None:
        """Suma al periodo en curso lo que ha subido el contador de lluvia."""
        ent = self.opciones.get(CONF_SENSOR_LLUVIA_TOTAL)
        if not ent:
            return
        estado = self.hass.states.get(ent)
        if estado is None or estado.state in ("unknown", "unavailable", ""):
            return
        try:
            actual = float(estado.state)
        except (TypeError, ValueError):
            return

        previa = self._estado.get("lluvia_total_previa")
        if previa is None or self._estado.get("lluvia_total_entidad") != ent:
            # Primera lectura de este contador: solo fija la referencia.
            self._estado["lluvia_total_entidad"] = ent
            self._estado["lluvia_total_desde"] = dt_util.utcnow().isoformat()
            self._estado["lluvia_acumulada"] = 0.0
        elif actual >= previa:
            self._estado["lluvia_acumulada"] += actual - previa
        elif actual < previa * CAIDA_REINICIO_CONTADOR:
            # Puesta a cero: todo lo que marca ahora es lluvia nueva.
            self._estado["lluvia_acumulada"] += actual
        else:
            # Ruido de lectura. Se conserva la referencia para no contar dos
            # veces la lluvia cuando el contador recupere su valor.
            return
        self._estado["lluvia_total_previa"] = actual

    def _periodo_medido(self) -> bool:
        """¿Lleva el contador midiendo desde el último ciclo, o desde antes?

        Si se configuró después del último ciclo, lo acumulado no cubre el
        periodo entero y falta la lluvia caída entre el ciclo y el alta.
        """
        desde = self._estado.get("lluvia_total_desde")
        if not desde:
            return False
        ultimo = self._estado.get("ultimo_ciclo")
        return not ultimo or dt_util.parse_datetime(desde) <= dt_util.parse_datetime(ultimo)

    def _lluvia_periodo(self) -> tuple[float, str]:
        """Lluvia caída en el periodo en curso, en mm, y de dónde sale.

        Mientras el contador no lleve un periodo entero medido se sigue usando
        el sensor de 24 h, si lo hay, como antes de existir el contador.
        """
        contador = self.opciones.get(CONF_SENSOR_LLUVIA_TOTAL)
        sensor_24h = self.opciones.get(CONF_SENSOR_LLUVIA)
        if contador and (self._periodo_medido() or not sensor_24h):
            return float(self._estado.get("lluvia_acumulada") or 0.0), "contador"
        if sensor_24h:
            bruto = _num(self.hass.states.get(sensor_24h), 0.0)
            # Si hubo otro ciclo hace menos de 24 h, parte de lo que marca el
            # sensor ya se descontó en él: solo cuenta lo que haya subido desde
            # entonces. Sin esto, dos ciclos el mismo día restaban dos veces la
            # misma lluvia (§7.29).
            ultimo = dt_util.parse_datetime(self._estado.get("ultimo_ciclo") or "")
            descontada = self._estado.get("lluvia_24h_descontada")
            if (
                descontada is not None
                and ultimo is not None
                and dt_util.utcnow() - ultimo < timedelta(hours=24)
            ):
                bruto = max(bruto - float(descontada), 0.0)
            return bruto, "24 h"
        return 0.0, "sin sensor"

    def _lluvia_efectiva(self) -> float:
        bruto, _fuente = self._lluvia_periodo()
        minima = float(self._opt(CONF_LLUVIA_MINIMA, DEFECTO_LLUVIA_MINIMA))
        cap = float(self._opt(CONF_LLUVIA_CAP, DEFECTO_LLUVIA_CAP))
        return 0.0 if bruto < minima else round(min(bruto, cap), 2)

    async def _lluvia_prevista(self) -> dict[str, Any]:
        """Lluvia prevista en el horizonte configurado.

        Devuelve los milímetros sumados (`mm`), las horas con probabilidad de
        lluvia igual o superior al umbral (`horas_probables`) y la probabilidad
        más alta (`probabilidad_max`). Con previsión diaria, cada día probable
        cuenta como 24 h. `sin_probabilidad`: hay previsión, pero su fuente no
        da ese dato (Open-Meteo, por ejemplo).
        """
        vacia = {"mm": 0.0, "horas_probables": 0, "probabilidad_max": 0, "sin_probabilidad": False}
        entidad = self.opciones.get(CONF_WEATHER)
        if not entidad:
            return vacia
        tipo = self._opt(CONF_FORECAST_TIPO, FORECAST_HORARIO)
        horas = int(self._opt(CONF_FORECAST_HORAS, DEFECTO_FORECAST_HORAS))
        estado = self.hass.states.get(entidad)
        if estado is None or estado.state in NO_DISPONIBLE:
            # Pasa con AEMET de vez en cuando: un aviso de una línea y se riega
            # sin previsión, como dice §4.5.
            _LOGGER.warning(
                "La previsión %s no está disponible (%s); el ciclo sigue sin ella",
                entidad,
                estado.state if estado else "no existe",
            )
            return vacia
        try:
            respuesta = await self.hass.services.async_call(
                "weather",
                "get_forecasts",
                {"entity_id": entidad, "type": tipo},
                blocking=True,
                return_response=True,
            )
        except HomeAssistantError as err:
            _LOGGER.warning("No se pudo consultar la previsión de %s: %s", entidad, err)
            return vacia
        except Exception:  # noqa: BLE001 - la previsión nunca debe tumbar el ciclo
            _LOGGER.warning("No se pudo consultar la previsión de %s", entidad, exc_info=True)
            return vacia

        prevision = (respuesta or {}).get(entidad, {}).get("forecast", [])
        if not prevision:
            return vacia

        horario = tipo == FORECAST_HORARIO
        tramos = horas if horario else max(1, round(horas / 24))
        umbral = float(self._opt(CONF_PROBABILIDAD_PREVISTA, DEFECTO_PROBABILIDAD_PREVISTA))
        total, probables, maxima = 0.0, 0, 0.0
        sin_probabilidad = True
        for tramo in prevision[:tramos]:
            if (mm := _flotante(tramo.get("precipitation"))) is not None:
                total += mm
            if (prob := _flotante(tramo.get("precipitation_probability"))) is not None:
                sin_probabilidad = False
                maxima = max(maxima, prob)
                if prob >= umbral:
                    probables += 1 if horario else 24
        return {
            "mm": round(total, 2),
            "horas_probables": probables,
            "probabilidad_max": round(maxima),
            "sin_probabilidad": sin_probabilidad,
        }

    # ── Caudal aprendido por zona ─────────────────────────────────────

    def caudal(self, zid: str) -> float:
        cfg = self.zona(zid) or {}
        defecto = float(cfg.get(Z_CAUDAL_DEFECTO) or DEFECTO_CAUDAL)
        return float(self.runtime(zid).get("caudal") or defecto)

    def _suscribir_caudales(self) -> None:
        vigilados: dict[str, str] = {}
        for z in self.zonas:
            if ent := z.get(Z_SENSOR_DURACION):
                vigilados[ent] = z[Z_ID]
        if not vigilados:
            return

        @callback
        def _al_cambiar(evento) -> None:
            zid = vigilados.get(evento.data["entity_id"])
            if zid:
                self._actualizar_caudal(zid)

        self._desuscriptores.append(
            async_track_state_change_event(self.hass, list(vigilados), _al_cambiar)
        )

    @callback
    def _actualizar_caudal(self, zid: str) -> None:
        """Deriva L/h del volumen y la duración que reporta la electroválvula."""
        cfg = self.zona(zid) or {}
        ent_vol, ent_dur = cfg.get(Z_SENSOR_VOLUMEN), cfg.get(Z_SENSOR_DURACION)
        if not ent_vol or not ent_dur:
            return
        litros = _num(self.hass.states.get(ent_vol), 0.0)
        segundos = _num(self.hass.states.get(ent_dur), 0.0)
        if litros < VOLUMEN_MIN_MUESTRA or segundos <= 0:
            return
        muestra = litros / (segundos / 3600.0)
        if not CAUDAL_MIN_VALIDO <= muestra <= CAUDAL_MAX_VALIDO:
            return
        previo = self.runtime(zid).get("caudal")
        nuevo = muestra if previo is None else (1 - EMA_ALFA) * previo + EMA_ALFA * muestra
        self.runtime(zid)["caudal"] = round(nuevo, 1)
        self._guardar_diferido()

    # ── Cálculo de volúmenes ──────────────────────────────────────────

    def kc(self, zid: str) -> float:
        cfg = self.zona(zid) or {}
        tabla = cfg.get(Z_KC) or DEFECTO_KC
        try:
            return float(tabla[dt_util.now().month - 1])
        except (IndexError, TypeError, ValueError):
            return 0.5

    def deficit(self, zid: str) -> float:
        return float(self.runtime(zid).get("deficit", 0.0))

    def reserva(self, zid: str) -> float:
        """Lluvia que el suelo guarda por encima del déficit, en mm (§7.30)."""
        return max(float(self.valor_zona(zid, Z_RESERVA, DEFECTO_RESERVA)), 0.0)

    def _acotar_deficit(self, zid: str, valor: float) -> float:
        """Entre -reserva (suelo lleno tras la lluvia) y el déficit máximo."""
        maximo = float(self._opt(CONF_DEFICIT_MAXIMO, DEFECTO_DEFICIT_MAXIMO))
        # «+ 0.0»: un cero negativo se enseñaba como «-0.0».
        return round(min(max(valor, -self.reserva(zid)), maximo), 2) + 0.0

    def volumen_objetivo(self, zid: str, deficit: float | None = None) -> int:
        """Litros a enviar a la zona, 0 si no toca regar."""
        if not self.habilitada(zid):
            return 0
        d = self.deficit(zid) if deficit is None else deficit
        umbral = float(self.valor_zona(zid, Z_UMBRAL, DEFECTO_UMBRAL))
        if d < umbral:
            return 0
        m2 = float(self.valor_zona(zid, Z_M2, DEFECTO_M2))
        techo = float(self.valor_zona(zid, Z_TECHO, DEFECTO_TECHO))
        return int(round(min(d * m2, techo)))

    def _deficit_proyectado(self, zid: str) -> float:
        """Déficit estimado en el momento del ciclo, para planificar la hora."""
        factor = float(self.valor_zona(zid, Z_FACTOR, DEFECTO_FACTOR_ZONA))
        bruto = (
            self.deficit(zid)
            + self._estado["et0_acumulada"] * self.kc(zid) * factor
            - self._lluvia_efectiva()
        )
        return self._acotar_deficit(zid, bruto)

    def duracion_estimada(self, zid: str, litros: int | None = None) -> timedelta:
        vol = self.volumen_objetivo(zid) if litros is None else litros
        if vol <= 0:
            return timedelta(0)
        return timedelta(hours=vol / max(self.caudal(zid), 1.0))

    # ── Planificación de la hora de inicio ────────────────────────────

    def _hora_inicio(self, amanecer: datetime) -> datetime:
        modo = self._opt(CONF_MODO_INICIO, MODO_FIN_AMANECER)
        desfase = timedelta(seconds=int(self._opt(CONF_DESFASE_ZONAS, DEFECTO_DESFASE_ZONAS)))

        if modo == MODO_OFFSET_AMANECER:
            minutos = int(self._opt(CONF_OFFSET_AMANECER, DEFECTO_OFFSET_AMANECER))
            return amanecer + timedelta(minutes=minutos)

        # fin_amanecer: se estima cuánto dura el ciclo y se retrocede desde el
        # amanecer, de modo que el suelo quede recargado justo cuando la
        # planta empieza a transpirar.
        total = timedelta(0)
        for indice, z in enumerate(self.zonas):
            zid = z[Z_ID]
            litros = self.volumen_objetivo(zid, self._deficit_proyectado(zid))
            if litros <= 0:
                continue
            fin_zona = indice * desfase + self.duracion_estimada(zid, litros)
            total = max(total, fin_zona)

        margen = timedelta(minutes=int(self._opt(CONF_MARGEN_DURACION, DEFECTO_MARGEN_DURACION)))
        total = max(total + margen, timedelta(minutes=5))

        inicio = amanecer - total
        # Nunca antes de la hora mínima configurada de esa misma noche
        limite_crudo = dt_util.parse_time(self._opt(CONF_HORA_MINIMA, DEFECTO_HORA_MINIMA))
        if limite_crudo:
            local_amanecer = dt_util.as_local(amanecer)
            limite = local_amanecer.replace(
                hour=limite_crudo.hour,
                minute=limite_crudo.minute,
                second=0,
                microsecond=0,
            )
            if limite > local_amanecer:
                limite -= timedelta(days=1)
            inicio = max(inicio, dt_util.as_utc(limite))
        return inicio

    def _inicio_hora_fija(self, ahora: datetime, amanecer: datetime) -> datetime:
        """El próximo inicio a hora fija, por reloj y no por amaneceres (§7.35).

        Si el de hoy se perdió porque Home Assistant estaba parado, se hace
        ahora solo si aún es de noche o falta poco para ella.
        """
        hora = dt_util.parse_time(self._opt(CONF_HORA_FIJA, DEFECTO_HORA_FIJA)) or time(3, 0)
        local = dt_util.as_local(ahora)
        ultimo = local.replace(
            hour=hora.hour, minute=hora.minute, second=hora.second, microsecond=0
        )
        if ultimo > local:
            ultimo -= timedelta(days=1)  # la última vez que tocaba
        hecho = dt_util.parse_datetime(self._estado.get("ultimo_ciclo_programado") or "")
        cumplido = hecho is not None and hecho >= dt_util.as_utc(ultimo)
        if not cumplido and amanecer - ahora <= VENTANA_RECUPERAR_HORA_FIJA:
            return ahora + timedelta(minutes=1)
        return dt_util.as_utc(ultimo + timedelta(days=1))

    @callback
    def _planificar(self) -> None:
        """Programa el planificador y, si procede, el ciclo de esta noche."""
        if self._parado:
            return
        if self._cancelar_planificador:
            self._cancelar_planificador()
            self._cancelar_planificador = None
        if self._cancelar_ciclo:
            self._cancelar_ciclo()
            self._cancelar_ciclo = None

        amanecer = get_astral_event_next(self.hass, "sunrise")
        if isinstance(amanecer, float):
            amanecer = dt_util.utc_from_timestamp(amanecer)

        ahora = dt_util.utcnow()

        # ¿Ya se ejecutó el ciclo que corresponde a este amanecer? Sin esta
        # comprobación, replanificar justo después de regar volvería a
        # programar un segundo ciclo antes del mismo amanecer.
        ya_ejecutado = False
        if marca := self._estado.get("ultimo_ciclo_programado"):
            if (ultimo := dt_util.parse_datetime(marca)) is not None:
                ya_ejecutado = ultimo > amanecer - VENTANA_CICLO_CUMPLIDO

        self._proximo = None
        if self._opt(CONF_MODO_INICIO, MODO_FIN_AMANECER) == MODO_HORA_FIJA:
            self._proximo = self._inicio_hora_fija(ahora, amanecer)
            self._cancelar_ciclo = async_track_point_in_utc_time(
                self.hass, self._disparar_ciclo, self._proximo
            )
        elif not ya_ejecutado:
            inicio = self._hora_inicio(amanecer)
            if inicio <= ahora < amanecer:
                # HA arrancó dentro de la ventana y el ciclo no llegó a
                # ejecutarse: se lanza cuanto antes, aún de noche.
                inicio = ahora + timedelta(minutes=1)
            if inicio > ahora:
                self._proximo = inicio
                self._cancelar_ciclo = async_track_point_in_utc_time(
                    self.hass, self._disparar_ciclo, inicio
                )
        else:
            # Ya se regó para este amanecer. Se estima el del día siguiente
            # para que el sensor no quede en «desconocido» durante horas; el
            # planificador lo afinará al entrar en la ventana, con el déficit
            # real de ese momento.
            self._proximo = self._hora_inicio(amanecer + timedelta(days=1))

        # Replanificación al entrar en la ventana del amanecer siguiente, para
        # recalcular la hora de arranque con los volúmenes ya actualizados.
        punto = amanecer - VENTANA_PLANIFICACION
        if punto <= ahora:
            punto = amanecer + timedelta(days=1) - VENTANA_PLANIFICACION
        self._cancelar_planificador = async_track_point_in_utc_time(
            self.hass, self._replanificar, punto
        )

    async def _replanificar(self, _ahora: datetime) -> None:
        self._planificar()
        await self.async_refresh()

    async def _disparar_ciclo(self, _ahora: datetime) -> None:
        self._cancelar_ciclo = None
        try:
            await self.ejecutar_ciclo(programado=True)
        finally:
            if not self._parado:
                self._planificar()
                await self.async_refresh()

    # ── Ejecución del ciclo ───────────────────────────────────────────

    async def ejecutar_ciclo(
        self, forzar_simulacion: bool | None = None, programado: bool = False
    ) -> dict[str, Any]:
        """Aplica el balance hídrico y riega las zonas que lo pidan.

        `programado` distingue el ciclo que dispara el planificador del que se
        lanza a mano con el servicio. Solo el primero marca el amanecer como
        cumplido: si un ciclo manual lo marcara, el ciclo real de esa
        madrugada se saltaría sin avisar.

        El ciclo corre en su propia tarea, ligada a la entrada, para que
        async_parar pueda cancelarlo al recargar (§7.29). Quien lo lanza solo
        espera el resultado: si lo cancelan a él, el ciclo sigue.
        """
        if self._parado:
            return {"resultado": "cancelado"}
        if self._ciclo_en_curso:
            _LOGGER.warning("Ciclo de riego ya en curso; se ignora la nueva ejecución")
            return {"resultado": "ya_en_curso"}
        self._ciclo_en_curso = True
        tarea = self.entry.async_create_background_task(
            self.hass, self._ciclo_en_tarea(forzar_simulacion, programado), "riego_ciclo"
        )
        self._tarea_ciclo = tarea
        try:
            return await asyncio.shield(tarea)
        except asyncio.CancelledError:
            if tarea.cancelled():
                return {"resultado": "cancelado"}
            raise

    async def _ciclo_en_tarea(
        self, forzar_simulacion: bool | None, programado: bool
    ) -> dict[str, Any]:
        try:
            return await self._ejecutar_ciclo(forzar_simulacion, programado)
        except asyncio.CancelledError:
            _LOGGER.warning("Ciclo de riego interrumpido por una recarga o parada de Home Assistant")
            # Al recargar, async_parar guarda en el acto; al parar HA, el
            # almacén escribe lo pendiente antes de cerrar.
            self._guardar_diferido()
            raise
        finally:
            self._ciclo_en_curso = False
            self._tarea_ciclo = None

    async def _ejecutar_ciclo(
        self, forzar_simulacion: bool | None = None, programado: bool = False
    ) -> dict[str, Any]:
        simulacion = self.simulacion if forzar_simulacion is None else forzar_simulacion
        resumen: dict[str, Any] = {"simulacion": simulacion, "zonas": {}}

        # 0. Si quedó algún riego sin comprobar, se comprueba ahora: lo que no
        # llegó tiene que estar en el déficit antes de calcular el de hoy.
        for zid in list(self._estado["entregas"]):
            await self._comprobar_entrega(zid)

        # 1. ET₀ y lluvia del periodo al déficit de cada zona
        marca_previa = self._estado.get("ultimo_ciclo_programado")
        await self._aplicar_balance(resumen, programado)

        # 2-4. Salto a petición, helada o lluvia prevista: no se riega
        if motivo := await self._motivo_para_no_regar(resumen, programado):
            resumen["resultado"] = motivo
            self._emitir("ciclo_omitido", resumen)
            await self.async_refresh()
            return resumen

        # 5. Riego zona a zona, con desfase fijo entre ellas
        await self._regar_zonas(resumen, simulacion, programado, marca_previa)
        resumen.setdefault("resultado", "simulado" if simulacion else "completado")
        self._emitir("ciclo_completado", resumen)

        if simulacion:
            lineas = [
                f"· {(self.zona(z) or {}).get(Z_NOMBRE, z)}: {d['litros']} L "
                f"({ETIQUETAS.get(d['resultado'], d['resultado'])})"
                for z, d in resumen["zonas"].items()
            ]
            await self._avisar(
                "🧪 SIMULACIÓN de riego (no se ha enviado nada a las válvulas)\n"
                f"ET₀ del periodo: {resumen['et0_periodo']} mm · "
                f"lluvia efectiva: {resumen['lluvia_efectiva']} mm\n" + "\n".join(lineas)
            )

        await self.async_refresh()
        return resumen

    async def _aplicar_balance(self, resumen: dict[str, Any], programado: bool) -> None:
        """Suma la ET₀ del periodo y resta la lluvia en el déficit de cada zona."""
        self._integrar_lluvia()  # la lluvia hasta este mismo minuto
        et0_periodo = float(self._estado["et0_acumulada"])
        lluvia_bruta, fuente_lluvia = self._lluvia_periodo()
        lluvia = self._lluvia_efectiva()

        for z in self.zonas:
            zid = z[Z_ID]
            factor = float(self.valor_zona(zid, Z_FACTOR, DEFECTO_FACTOR_ZONA))
            nuevo = self.deficit(zid) + et0_periodo * self.kc(zid) * factor - lluvia
            self.runtime(zid)["deficit"] = self._acotar_deficit(zid, nuevo)
            self.runtime(zid)["litros_hoy"] = 0.0

        # Lo que marca el sensor de 24 h ya está descontado: un segundo ciclo
        # antes de 24 h solo restará lo que suba desde ahora.
        sensor_24h = self.opciones.get(CONF_SENSOR_LLUVIA)
        self._estado["lluvia_24h_descontada"] = (
            _num(self.hass.states.get(sensor_24h), 0.0)
            if fuente_lluvia == "24 h" and sensor_24h
            else None
        )
        self._estado["et0_periodo_anterior"] = round(et0_periodo, 2)
        self._estado["et0_acumulada"] = 0.0
        self._estado["lluvia_acumulada"] = 0.0
        self._estado["ultimo_ciclo"] = dt_util.utcnow().isoformat()
        if programado:
            self._estado["ultimo_ciclo_programado"] = self._estado["ultimo_ciclo"]
        await self._guardar()

        resumen["et0_periodo"] = round(et0_periodo, 2)
        resumen["lluvia_efectiva"] = lluvia
        resumen["lluvia_medida"] = round(lluvia_bruta, 2)
        resumen["fuente_lluvia"] = fuente_lluvia

    async def _motivo_para_no_regar(
        self, resumen: dict[str, Any], programado: bool
    ) -> str | None:
        """Salto a petición, helada o lluvia prevista. El déficit se conserva.

        Si ninguna zona llega a su umbral no hay riego que parar: ni el salto
        ni el aplazamiento (que dura un día como mucho) se gastan (§7.35).
        """
        toca = any(self.volumen_objetivo(z[Z_ID]) > 0 for z in self.zonas)
        if not toca:
            await self._prevision_al_resumen(resumen)  # para el registro
            self._estado["aplazado_lluvia"] = False
            await self._guardar()
            return None

        # Riego saltado a petición. Solo cuenta el ciclo programado: uno lanzado
        # a mano es una orden explícita de regar y deja el salto pendiente.
        if programado and self._estado.get("saltar_proximo"):
            self._estado["saltar_proximo"] = False
            await self._guardar()
            await self._avisar(
                "⏭️ Riego saltado a petición. "
                "Los déficits se conservan para el próximo ciclo."
            )
            return "saltado"

        # Protección por helada
        temp = self._temperatura_c()
        umbral_helada = float(self._opt(CONF_TEMP_HELADA, DEFECTO_TEMP_HELADA))
        if temp is not None and temp < umbral_helada:
            await self._avisar(
                f"❄️ Riego pospuesto por helada. Temperatura {temp:g} °C. "
                "Los déficits se conservan para el próximo ciclo."
            )
            return "helada"

        # Aplazamiento por lluvia prevista, como máximo un día. Aplaza tanto la
        # cantidad prevista como la probabilidad sostenida: con AEMET la
        # cantidad casi nunca llega al umbral aunque luego llueva.
        prevista = await self._prevision_al_resumen(resumen)
        umbral_prevista = float(self._opt(CONF_LLUVIA_PREVISTA, DEFECTO_LLUVIA_PREVISTA))
        umbral_prob = float(self._opt(CONF_PROBABILIDAD_PREVISTA, DEFECTO_PROBABILIDAD_PREVISTA))
        horas_min = int(self._opt(CONF_HORAS_PROBABLES, DEFECTO_HORAS_PROBABLES))
        por_cantidad = prevista["mm"] >= umbral_prevista
        por_probabilidad = 0 < horas_min <= prevista["horas_probables"]
        if (por_cantidad or por_probabilidad) and not self._estado.get("aplazado_lluvia"):
            self._estado["aplazado_lluvia"] = True
            await self._guardar()
            if por_cantidad:
                motivo = f"{prevista['mm']} mm previstos"
            else:
                motivo = (
                    f"{prevista['horas_probables']} h con probabilidad de lluvia de "
                    f"{umbral_prob:g} % o más (hasta {prevista['probabilidad_max']} %; "
                    f"{prevista['mm']} mm previstos)"
                )
            await self._avisar(
                f"🌧 Riego aplazado 24 h: {motivo}. "
                "Los déficits se conservan; si no llueve, mañana se riega."
            )
            return "aplazado_lluvia"

        self._estado["aplazado_lluvia"] = False
        await self._guardar()
        return None

    async def _prevision_al_resumen(self, resumen: dict[str, Any]) -> dict[str, Any]:
        prevista = await self._lluvia_prevista()
        resumen["lluvia_prevista"] = prevista["mm"]
        resumen["horas_lluvia_probable"] = prevista["horas_probables"]
        resumen["probabilidad_lluvia_max"] = prevista["probabilidad_max"]
        horas_min = int(self._opt(CONF_HORAS_PROBABLES, DEFECTO_HORAS_PROBABLES))
        if prevista["sin_probabilidad"] and horas_min > 0 and not self._avisado_sin_probabilidad:
            self._avisado_sin_probabilidad = True
            _LOGGER.warning(
                "La previsión %s no da probabilidad de lluvia: el riego solo se aplaza "
                "por los milímetros previstos (%g mm o más)",
                self.opciones.get(CONF_WEATHER),
                float(self._opt(CONF_LLUVIA_PREVISTA, DEFECTO_LLUVIA_PREVISTA)),
            )
        return prevista

    def _temperatura_c(self) -> float | None:
        return self._leer_con_unidad(
            self.hass.states.get(self.opciones[CONF_SENSOR_TEMP]),
            TemperatureConverter,
            UnitOfTemperature.CELSIUS,
            UnitOfTemperature.CELSIUS,
        )

    async def _regar_zonas(
        self,
        resumen: dict[str, Any],
        simulacion: bool,
        programado: bool,
        marca_previa: str | None,
    ) -> None:
        """Riega zona a zona. Una zona empezada se termina aunque cancelen el ciclo."""
        desfase = int(self._opt(CONF_DESFASE_ZONAS, DEFECTO_DESFASE_ZONAS))
        primera = True
        en_curso: str | None = None
        try:
            for z in self.zonas:
                zid = z[Z_ID]
                litros = self.volumen_objetivo(zid)
                if litros <= 0:
                    resumen["zonas"][zid] = {
                        "litros": litros,
                        "deficit_previo": self.deficit(zid),
                        "resultado": "sin_riego",
                    }
                    continue

                if not primera and desfase > 0:
                    await self._dormir(desfase)
                primera = False

                # El envío y su apunte van en una tarea aparte y protegida: si
                # cancelan el ciclo justo al publicar, la orden puede haber
                # salido ya, y entonces tiene que quedar apuntada (§7.29).
                en_curso = zid
                self._tarea_zona = self.entry.async_create_task(
                    self.hass,
                    self._regar_zona_del_ciclo(z, litros, simulacion),
                    f"riego_zona_{zid}",
                )
                resumen["zonas"][zid] = await asyncio.shield(self._tarea_zona)
                en_curso = None
        except asyncio.CancelledError:
            quedan = [
                z.get(Z_NOMBRE, z[Z_ID])
                for z in self.zonas
                if z[Z_ID] not in resumen["zonas"]
                and z[Z_ID] != en_curso
                and self.volumen_objetivo(z[Z_ID]) > 0
            ]
            if quedan:
                _LOGGER.warning(
                    "Quedan sin regar en este ciclo: %s. Su déficit se conserva",
                    ", ".join(quedan),
                )
                if programado:
                    # El amanecer no queda cumplido: si aún es de noche al volver
                    # a arrancar, el ciclo se repite enseguida y riega lo que
                    # falta (lo ya regado tiene el déficit a cero).
                    self._estado["ultimo_ciclo_programado"] = marca_previa
            raise

    async def _regar_zona_del_ciclo(
        self, z: dict[str, Any], litros: int, simulacion: bool
    ) -> dict[str, Any]:
        """Envía la dosis de una zona y la descuenta del déficit."""
        zid = z[Z_ID]
        nombre = z.get(Z_NOMBRE, zid)
        detalle: dict[str, Any] = {"litros": litros, "deficit_previo": self.deficit(zid)}

        if not simulacion:
            if zid in self._estado["entregas"]:
                # El riego anterior aún está abierto (sigue pasando agua). La orden
                # nueva pone el volumen de la válvula a 0, así que se cierra antes
                # con lo que lleve: si no, sus litros no llegarían a la temporada.
                await self._comprobar_entrega(zid, cerrar=True)
            try:
                enviado = await self._enviar(z, litros)
            except HomeAssistantError as err:
                _LOGGER.warning("No se pudo enviar el riego de %s: %s", nombre, err)
                enviado = False
            if not enviado:
                detalle["resultado"] = "error_envio"
                await self._avisar(
                    f"⚠️ {nombre}: no se pudo enviar la orden de riego ({litros} L). "
                    "El déficit se conserva para el próximo ciclo."
                )
                return detalle

        m2 = float(self.valor_zona(zid, Z_M2, DEFECTO_M2))
        rt = self.runtime(zid)
        comprobada = not simulacion and self._registrar_entrega(
            zid, litros, m2, rt.get("ultimo_riego")
        )
        rt["deficit"] = self._acotar_deficit(zid, self.deficit(zid) - litros / max(m2, 1.0))
        rt["litros_hoy"] = float(litros)
        if not comprobada:
            # Si se va a comprobar, se suma al terminar lo que de verdad llegó.
            rt["litros_temporada"] = round(float(rt.get("litros_temporada", 0.0)) + litros, 1)
        rt["ultimo_riego"] = dt_util.utcnow().isoformat()
        await self._guardar()
        detalle["resultado"] = "simulado" if simulacion else "regado"
        detalle["deficit_posterior"] = rt["deficit"]
        return detalle

    async def _dormir(self, segundos: int) -> None:
        await asyncio.sleep(segundos)

    # ── Comprobación de lo entregado (§7.28) ──────────────────────────
    #
    # La integración no bloquea el riego por el estado de la válvula: si falta
    # agua, la propia válvula se cierra a los 30 min, y la marca de fuga solo
    # se reevalúa al cerrar, así que bloquear por ella era un bloqueo sin
    # salida (§7.27). A cambio, tras cada riego del ciclo se compara lo pedido
    # con lo que la válvula dice haber dado y se devuelve al déficit lo que no
    # llegó. El volumen de la válvula vuelve a 0 al empezar cada programa por
    # volumen y cuenta litro a litro hasta cerrar.

    def _sensores_entrega(self, zid: str) -> tuple[str | None, str | None]:
        cfg = self.zona(zid) or {}
        return cfg.get(Z_SENSOR_CAUDAL), cfg.get(Z_SENSOR_VOLUMEN)

    def _leer_valvula(self, entity_id: str | None) -> float | None:
        """Caudal o volumen de una válvula; None si ahora no se puede leer."""
        return _flotante(getattr(self.hass.states.get(entity_id or ""), "state", None))

    def _registrar_entrega(
        self, zid: str, litros: int, m2: float, ultimo_riego_previo: str | None
    ) -> bool:
        """Apunta un riego recién enviado para comprobarlo cuando termine.

        Devuelve False si la zona no tiene sensores con los que comprobarlo.
        """
        caudal, volumen = self._sensores_entrega(zid)
        if not caudal or not volumen:
            return False  # sin caudal y volumen de la válvula no hay qué comparar
        ahora = dt_util.utcnow()
        limite = (
            ahora
            + self.duracion_estimada(zid, litros) * 1.5
            + timedelta(minutes=MARGEN_COMPROBACION_MIN)
        )
        self._estado["entregas"][zid] = {
            "pedidos": float(litros),
            "m2": m2,
            "enviada": ahora.isoformat(),
            "limite": limite.isoformat(),
            "ultimo_riego_previo": ultimo_riego_previo,
            # Se ha visto pasar agua desde el envío
            "caudal_visto": False,
            # Cuándo dejó de pasar, si ha pasado
            "parada": None,
            # Lo que marcaba el contador al enviarlo: aún es el riego anterior
            "volumen_previo": self._leer_valvula(volumen),
            # El caudal se ha podido leer todo el tiempo desde el envío: solo
            # así «no se vio caudal» significa «no pasó agua».
            "vigilada": self._leer_valvula(caudal) is not None,
            "prorrogas": 0,
            "esperas": 0,
        }
        self._programar_comprobacion(zid, limite)
        return True

    def _programar_comprobacion(self, zid: str, cuando: datetime) -> None:
        if self._parado:
            return
        if cancelar := self._comprobaciones.pop(zid, None):
            cancelar()

        @callback
        def _disparar(_ahora: datetime) -> None:
            self._comprobaciones.pop(zid, None)
            self._lanzar(self._comprobar_entrega(zid), f"riego_comprobar_{zid}")

        self._comprobaciones[zid] = async_track_point_in_utc_time(self.hass, _disparar, cuando)

    def _retomar_comprobaciones(self) -> None:
        """Tras un arranque, vuelve a programar las comprobaciones pendientes.

        Con Home Assistant parado se ha podido perder el paso del agua, así que
        esas entregas ya no se pueden dar por vacías solo porque no se vea caudal.
        """
        pronto = dt_util.utcnow() + timedelta(minutes=2)
        for zid, entrega in self._estado["entregas"].items():
            entrega["vigilada"] = False
            limite = dt_util.parse_datetime(entrega.get("limite") or "") or pronto
            self._programar_comprobacion(zid, max(limite, pronto))

    def _suscribir_entregas(self) -> None:
        vigilados: dict[str, str] = {}
        for z in self.zonas:
            caudal, volumen = self._sensores_entrega(z[Z_ID])
            if caudal and volumen:
                vigilados[caudal] = z[Z_ID]
        if not vigilados:
            return

        @callback
        def _al_cambiar(evento) -> None:
            zid = vigilados.get(evento.data["entity_id"])
            entrega = self._estado["entregas"].get(zid) if zid else None
            nuevo = evento.data.get("new_state")
            if entrega is None:
                return
            if nuevo is None or nuevo.state in ("unknown", "unavailable", ""):
                entrega["vigilada"] = False  # puede pasar agua sin que se vea
                return
            if _num(nuevo, 0.0) > 0:
                entrega["parada"] = None
                if not entrega["caudal_visto"]:
                    entrega["caudal_visto"] = True
                    self._guardar_diferido()
            elif entrega["caudal_visto"] and _num(evento.data.get("old_state"), 0.0) > 0:
                # Ha dejado de pasar agua: el volumen final y el estado de la
                # válvula llegan en el medio minuto siguiente.
                entrega["parada"] = dt_util.utcnow().isoformat()
                self._programar_comprobacion(
                    zid, dt_util.utcnow() + timedelta(seconds=ESPERA_COMPROBACION_SEGUNDOS)
                )

        self._desuscriptores.append(
            async_track_state_change_event(self.hass, list(vigilados), _al_cambiar)
        )

    async def _comprobar_entrega(self, zid: str, cerrar: bool = False) -> None:
        """Compara lo pedido con lo regado y devuelve al déficit lo que falte.

        Con `cerrar`, la comprobación se hace ya aunque siga pasando agua: es lo
        que toca cuando va a salir otra orden a la misma válvula (§7.29).
        """
        entrega = self._estado["entregas"].get(zid)
        if entrega is None:
            return
        caudal, volumen = map(self._leer_valvula, self._sensores_entrega(zid))
        if (
            not cerrar
            and (caudal is None or volumen is None)
            and entrega.get("esperas", 0) < MAX_ESPERAS_LECTURA
        ):
            # No se puede leer la válvula, que no es lo mismo que no haber
            # regado: se vuelve a mirar más tarde (§7.33).
            entrega["esperas"] = entrega.get("esperas", 0) + 1
            entrega["vigilada"] = False
            await self._guardar()
            self._programar_comprobacion(
                zid, dt_util.utcnow() + timedelta(minutes=MARGEN_COMPROBACION_MIN)
            )
            return
        if (
            not cerrar
            and (caudal or 0.0) > 0
            and entrega["prorrogas"] < MAX_PRORROGAS_COMPROBACION
        ):
            # Aún pasa agua: se vuelve a mirar más tarde.
            entrega["prorrogas"] += 1
            await self._guardar()
            self._programar_comprobacion(
                zid, dt_util.utcnow() + timedelta(minutes=MARGEN_COMPROBACION_MIN)
            )
            return

        pedidos = float(entrega["pedidos"])
        tolerancia = max(pedidos * TOLERANCIA_ENTREGA_PCT, TOLERANCIA_ENTREGA_L)
        if (
            not cerrar
            and entrega["caudal_visto"]
            and not entrega.get("contador_parado")
            and not caudal
            and volumen is not None
            and pedidos - volumen > tolerancia
        ):
            # Se ha cortado el agua a media dosis. Si vuelve antes de media
            # hora, la válvula sigue donde estaba: aún no se cierra la cuenta.
            entrega["parada"] = entrega.get("parada") or dt_util.utcnow().isoformat()
            fin_espera = dt_util.parse_datetime(entrega["parada"]) + timedelta(
                minutes=ESPERA_SIN_AGUA_MIN
            )
            if dt_util.utcnow() < fin_espera:
                await self._guardar()
                self._programar_comprobacion(zid, fin_espera)
                return

        del self._estado["entregas"][zid]
        if cancelar := self._comprobaciones.pop(zid, None):
            cancelar()

        rt = self.runtime(zid)
        # «Litros de la temporada» es total_increasing: nunca se le resta. En
        # las zonas que se comprueban se le suma aquí lo que de verdad se dio.
        temporada = float(rt.get("litros_temporada", 0.0))
        if entrega.get("contador_parado"):
            # Pasó agua de sobra sin que la válvula la contara (§7.32): fiarse
            # de su contador sería regar otra vez lo mismo mañana.
            entregados = pedidos
        elif volumen is not None and (
            entrega["caudal_visto"]
            # El contador se ha movido: la válvula empezó aunque no se viera agua
            or (entrega.get("volumen_previo") is not None and volumen != entrega["volumen_previo"])
        ):
            entregados = max(volumen, 0.0)
        elif volumen is not None and entrega["vigilada"]:
            entregados = 0.0  # no pasó agua en ningún momento
        else:
            _LOGGER.info(
                "Riego de %s sin comprobar: Home Assistant se reinició o no podía leer "
                "la válvula; se da por regado",
                zid,
            )
            if volumen is None:
                nombre = (self.zona(zid) or {}).get(Z_NOMBRE, zid)
                await self._avisar(
                    f"⚠️ {nombre}: no he podido leer la válvula para comprobar el riego de "
                    f"{pedidos:.0f} L. Lo doy por hecho: mira que haya regado."
                )
            rt["litros_temporada"] = round(temporada + pedidos, 1)
            await self._guardar()
            await self.async_refresh()
            return

        rt["litros_temporada"] = round(temporada + entregados, 1)
        rt["entrega"] = {
            "pedidos": pedidos,
            "entregados": entregados,
            "comprobada": dt_util.utcnow().isoformat(),
        }
        falta = pedidos - entregados
        if falta > tolerancia:
            devuelto = falta / max(float(entrega["m2"]), 1.0)
            rt["deficit"] = self._acotar_deficit(zid, self.deficit(zid) + devuelto)
            rt["litros_hoy"] = entregados
            if entregados <= tolerancia:
                rt["ultimo_riego"] = entrega.get("ultimo_riego_previo")
            nombre = (self.zona(zid) or {}).get(Z_NOMBRE, zid)
            await self._avisar(
                f"⚠️ {nombre}: la válvula ha dado {entregados:.0f} de {pedidos:.0f} L. "
                f"Se devuelven {devuelto:.2f} mm al déficit para el próximo ciclo. "
                "Mira el estado de la válvula: puede faltar agua en la toma."
            )
            self._emitir(
                "entrega_incompleta",
                {
                    "zona": zid,
                    "pedidos": pedidos,
                    "entregados": entregados,
                    "deficit_devuelto_mm": round(devuelto, 2),
                },
            )
        await self._guardar()
        await self.async_refresh()

    # ── Cierre de seguridad (§7.32) ───────────────────────────────────
    #
    # La válvula cierra sola al llegar a la dosis. Si no lo hace (motor
    # atascado, contador parado, programa perdido), la integración le manda
    # cerrar, avisa y lo repite hasta que deja de pasar agua. Vigila todo lo
    # que envía ella, sea del ciclo o de `riego.regar_zona`; una válvula
    # abierta a mano no la toca. Solo mira el caudal y el contador de litros:
    # el interruptor y el estado de la válvula pueden mentir (§7.22).

    def _apuntar_cierre(self, zid: str, litros: int) -> None:
        """Apunta una orden recién enviada, para ver después que cierra."""
        caudal, volumen = self._sensores_entrega(zid)
        if not caudal or not volumen:
            return  # sin caudal y volumen no se sabe si ha cerrado
        ahora = dt_util.utcnow()
        self._estado["cierres"][zid] = {
            "pedidos": int(litros),
            "enviada": ahora.isoformat(),
            # A esta hora ya debería haber acabado, aunque fuera con poco caudal
            "limite": (ahora + self.duracion_estimada(zid, litros) * 1.5).isoformat(),
            # Lo que marca el contador y cuándo se le vio moverse. Recién
            # enviada la orden tiene aún el total del riego anterior.
            "litros": _num(self.hass.states.get(volumen), 0.0),
            "movido": None,
            # Desde cuándo pasa agua sin parar, hasta cuándo se vio pasar, y
            # desde cuándo pasa con la dosis ya dada
            "agua_desde": None,
            "agua_hasta": None,
            "dosis_desde": None,
            # Veces que se le ha mandado cerrar, y cuándo la última
            "ordenes": 0,
            "ultima_orden": None,
        }

    @callback
    def _al_vigilar_cierres(self, _ahora: datetime) -> None:
        if self._estado["cierres"]:
            self._lanzar(self._vigilar_cierres(), "riego_vigilar_cierres")

    async def _vigilar_cierres(self) -> None:
        for zid in list(self._estado["cierres"]):
            await self._vigilar_cierre(zid)

    async def _vigilar_cierre(self, zid: str) -> None:
        """Mira si la válvula ha cerrado; si no, le manda cerrar."""
        cierre = self._estado["cierres"][zid]
        ent_caudal, ent_volumen = self._sensores_entrega(zid)
        caudal = self.hass.states.get(ent_caudal or "")
        if caudal is None or caudal.state in NO_DISPONIBLE:
            return  # no se sabe si pasa agua: se vuelve a mirar en un minuto

        ahora = dt_util.utcnow()
        litros = _num(self.hass.states.get(ent_volumen or ""), cierre["litros"])
        if litros != cierre["litros"]:
            cierre["litros"], cierre["movido"] = litros, ahora.isoformat()
        contando = cierre["movido"] is not None
        dosis_dada = contando and litros >= cierre["pedidos"]
        avanza = contando and (
            _hace(cierre["movido"], ahora) < timedelta(minutes=AGUA_SIN_CAUDAL_MIN)
        )

        if not avanza and _num(caudal, 0.0) <= 0:
            cierre["agua_desde"] = cierre["dosis_desde"] = None
            sin_agua = _hace(cierre["agua_hasta"] or cierre["enviada"], ahora)
            if (
                dosis_dada
                or cierre["ordenes"]
                or sin_agua >= timedelta(minutes=ESPERA_SIN_AGUA_MIN)
            ):
                await self._dar_por_cerrada(zid, dosis_dada)
            return

        marca = ahora.isoformat()
        cierre["agua_hasta"] = marca
        cierre["agua_desde"] = cierre["agua_desde"] or marca
        cierre["dosis_desde"] = (cierre["dosis_desde"] or marca) if dosis_dada else None

        if cierre["ordenes"]:
            espera = min(MARGEN_CIERRE_MIN * cierre["ordenes"], MAX_ESPERA_CIERRE_MIN)
            if _hace(cierre["ultima_orden"], ahora) >= timedelta(minutes=espera):
                await self._mandar_cerrar(zid, dosis_dada, avanza)
        elif dosis_dada:
            if _hace(cierre["dosis_desde"], ahora) >= timedelta(minutes=MARGEN_CIERRE_MIN):
                await self._mandar_cerrar(zid, dosis_dada, avanza)
        elif _hace(cierre["limite"], ahora) > timedelta(0):
            # Tarda de más. Si el contador avanza, es que riega despacio; si
            # lleva un rato quieto pasando agua, ya no sirve para saberlo.
            quieto = _hace(cierre["agua_desde"], ahora)
            if contando:
                quieto = min(quieto, _hace(cierre["movido"], ahora))
            if quieto >= timedelta(minutes=CONTADOR_PARADO_MIN):
                if entrega := self._estado["entregas"].get(zid):
                    entrega["contador_parado"] = True
                await self._mandar_cerrar(zid, dosis_dada, avanza)

    async def _mandar_cerrar(self, zid: str, dosis_dada: bool, avanza: bool) -> None:
        """Publica la orden de cerrar. Avisa las dos primeras veces.

        Si el contador no avanza, lo único que dice que pasa agua es el caudal,
        que podría haberse quedado con la última lectura: se cierra igual, pero
        el aviso lo cuenta.
        """
        cierre = self._estado["cierres"][zid]
        zona = self.zona(zid) or {}
        nombre = zona.get(Z_NOMBRE, zid)
        cierre["ordenes"] += 1
        cierre["ultima_orden"] = dt_util.utcnow().isoformat()
        hecho = "Le he mandado cerrar."
        try:
            await mqtt.async_publish(self.hass, zona[Z_TOPIC], json.dumps({"state": "OFF"}))
        except HomeAssistantError as err:
            _LOGGER.warning("No se pudo mandar cerrar la válvula de %s: %s", nombre, err)
            hecho = "No he podido mandarle cerrar: cierra la llave de paso."
        # Primero el aviso y después el disco: si justo ahora se recarga la
        # integración, async_parar ya guarda, pero el aviso se perdería.
        _LOGGER.warning(
            "La válvula de %s no ha cerrado (%.0f L de %s); orden de cerrar número %s",
            nombre,
            cierre["litros"],
            cierre["pedidos"],
            cierre["ordenes"],
        )
        self._emitir(
            "valvula_no_cierra",
            {
                "zona": zid,
                "pedidos": cierre["pedidos"],
                "entregados": cierre["litros"] if dosis_dada else None,
                "ordenes": cierre["ordenes"],
            },
        )
        if cierre["ordenes"] == 1:
            detalle = (
                f"Ha dado {cierre['litros']:.0f} L de los {cierre['pedidos']} pedidos "
                "y sigue pasando agua."
                if avanza
                else "El caudal sigue marcando agua, pero su contador no se mueve de "
                f"{cierre['litros']:.0f} L (pedidos: {cierre['pedidos']})."
            )
            await self._avisar(f"🚨 {nombre}: la válvula no ha cerrado. {detalle} {hecho}")
        elif cierre["ordenes"] == 2:
            cuenta = (
                f" ({cierre['litros']:.0f} L)"
                if avanza
                else ", o su caudal se ha quedado congelado"
            )
            await self._avisar(
                f"🚨 {nombre}: la válvula sigue sin cerrar{cuenta}. Cierra la llave de "
                "paso. Seguiré mandándole cerrar."
            )
        await self._guardar()

    async def _dar_por_cerrada(self, zid: str, dosis_dada: bool) -> None:
        """Deja de vigilar una válvula; si hubo que mandarle cerrar, lo cuenta."""
        cierre = self._estado["cierres"].pop(zid)
        if cierre["ordenes"]:
            nombre = (self.zona(zid) or {}).get(Z_NOMBRE, zid)
            cuenta = (
                f" Ha dado {cierre['litros']:.0f} L de los {cierre['pedidos']} pedidos."
                if dosis_dada
                else ""
            )
            await self._avisar(f"✅ {nombre}: ya no pasa agua.{cuenta}")
        await self._guardar()

    async def _enviar(self, zona: dict[str, Any], litros: int) -> bool:
        """Publica la orden de riego volumétrico en el topic de la zona.

        La electroválvula ejecuta la dosis de forma autónoma: si Home Assistant
        se reinicia o Zigbee se cae a mitad de riego, la válvula termina y
        cierra sola. Por eso no se espera confirmación, pero la orden queda
        apuntada para mandarle cerrar si no lo hace (§7.32).

        Devuelve False si la zona no tiene topic; si MQTT falla, lanza
        HomeAssistantError.
        """
        topic = zona.get(Z_TOPIC)
        if not topic:
            _LOGGER.error("La zona %s no tiene topic MQTT configurado", zona.get(Z_NOMBRE))
            return False
        payload = json.dumps(
            {
                "cyclic_quantitative_irrigation": {
                    "total_number": 1,
                    "irrigation_capacity": int(litros),
                    "irrigation_interval": 0,
                }
            }
        )
        await mqtt.async_publish(self.hass, topic, payload)
        self._apuntar_cierre(zona[Z_ID], litros)
        _LOGGER.info("Riego %s: %s L enviados a %s", zona.get(Z_NOMBRE), litros, topic)
        return True

    # ── Servicios auxiliares ──────────────────────────────────────────

    async def regar_zona(self, zid: str, litros: int) -> None:
        zona = self.zona(zid)
        if zona is None:
            raise ServiceValidationError(f"Zona desconocida: {zid}")
        if self.simulacion:
            await self._avisar(f"🧪 SIMULACIÓN: {zona.get(Z_NOMBRE)} habría recibido {litros} L")
            return
        if zid in self._estado["entregas"]:
            # Igual que en el ciclo: la orden nueva pone a 0 el volumen.
            await self._comprobar_entrega(zid, cerrar=True)
        if not await self._enviar(zona, litros):
            raise ServiceValidationError(
                f"La zona {zona.get(Z_NOMBRE)} no tiene topic MQTT configurado"
            )
        rt = self.runtime(zid)
        rt["litros_hoy"] = float(rt.get("litros_hoy", 0.0)) + litros
        rt["litros_temporada"] = round(float(rt.get("litros_temporada", 0.0)) + litros, 1)
        rt["ultimo_riego"] = dt_util.utcnow().isoformat()
        await self._guardar()
        await self.async_refresh()

    async def ajustar_deficit(self, zid: str, valor: float, relativo: bool) -> None:
        actual = self.deficit(zid)
        nuevo = actual + valor if relativo else valor
        self.runtime(zid)["deficit"] = self._acotar_deficit(zid, nuevo)
        await self._guardar()
        await self.async_refresh()
        self._planificar()

    async def reiniciar_temporada(self) -> None:
        for z in self.zonas:
            self.runtime(z[Z_ID])["litros_temporada"] = 0.0
        await self._guardar()
        await self.async_refresh()

    # ── Avisos ────────────────────────────────────────────────────────

    def _emitir(self, tipo: str, datos: dict[str, Any]) -> None:
        self.hass.bus.async_fire(EVENTO, {"tipo": tipo, **datos})

    async def _avisar(self, mensaje: str) -> None:
        mensaje = _sin_marcas(mensaje)
        _LOGGER.info("Riego: %s", mensaje)
        destino = self.opciones.get(CONF_NOTIFY)
        if not destino:
            return
        try:
            await self.hass.services.async_call(
                "notify",
                "send_message",
                {"entity_id": destino, "message": mensaje},
                blocking=False,
            )
        except Exception:  # noqa: BLE001 - un fallo de aviso no debe parar el riego
            _LOGGER.warning("No se pudo notificar a %s", destino, exc_info=True)

    # ── Datos para las entidades ──────────────────────────────────────

    async def _async_update_data(self) -> dict[str, Any]:
        resultado = self._et0_instantanea()
        amanecer = get_astral_event_next(self.hass, "sunrise")
        if isinstance(amanecer, float):
            amanecer = dt_util.utc_from_timestamp(amanecer)

        zonas: dict[str, Any] = {}
        for z in self.zonas:
            zid = z[Z_ID]
            deficit = self.deficit(zid)
            umbral = float(self.valor_zona(zid, Z_UMBRAL, DEFECTO_UMBRAL))
            litros = self.volumen_objetivo(zid)

            if not self.habilitada(zid):
                estado = ESTADO_DESHABILITADA
            elif self._regando(zid):
                estado = ESTADO_REGANDO
            elif deficit >= umbral:
                estado = ESTADO_LISTA
            else:
                estado = ESTADO_ACUMULANDO

            zonas[zid] = {
                "nombre": z.get(Z_NOMBRE, zid),
                "deficit": round(deficit, 2),
                "falta": round(max(umbral - deficit, 0.0), 2),
                "umbral": umbral,
                "volumen": litros,
                "kc": round(self.kc(zid), 3),
                "m2": float(self.valor_zona(zid, Z_M2, DEFECTO_M2)),
                "techo": float(self.valor_zona(zid, Z_TECHO, DEFECTO_TECHO)),
                "factor": float(self.valor_zona(zid, Z_FACTOR, DEFECTO_FACTOR_ZONA)),
                "reserva": self.reserva(zid),
                "habilitada": self.habilitada(zid),
                "estado": estado,
                "caudal": self.caudal(zid),
                "duracion_min": round(
                    self.duracion_estimada(zid, litros).total_seconds() / 60, 1
                ),
                "litros_hoy": float(self.runtime(zid).get("litros_hoy", 0.0)),
                "litros_temporada": float(self.runtime(zid).get("litros_temporada", 0.0)),
                "ultimo_riego": self.runtime(zid).get("ultimo_riego"),
                "entrega": self.runtime(zid).get("entrega") or {},
            }

        lluvia_medida, lluvia_fuente = self._lluvia_periodo()
        return {
            "et0_instantanea": round(resultado.et0, 3) if resultado else None,
            "et0_detalle": {
                "ra_mj_h": round(resultado.ra, 3),
                "rso_mj_h": round(resultado.rso, 3),
                "rn_mj_h": round(resultado.rn, 3),
                "f_cd": round(resultado.f_cd, 3),
                "u2_ms": round(resultado.u2, 3),
                "termino_radiativo": round(resultado.termino_radiativo, 4),
                "termino_aerodinamico": round(resultado.termino_aerodinamico, 4),
            }
            if resultado
            else {},
            "et0_acumulada": round(self._estado["et0_acumulada"], 3),
            "et0_periodo_anterior": self._estado["et0_periodo_anterior"],
            "lluvia_efectiva": self._lluvia_efectiva(),
            "lluvia_medida": round(lluvia_medida, 2),
            "lluvia_fuente": lluvia_fuente,
            "aplazado_lluvia": bool(self._estado.get("aplazado_lluvia")),
            "saltar_proximo": bool(self._estado.get("saltar_proximo")),
            "simulacion": self.simulacion,
            "proximo_ciclo": self._proximo,
            "ultimo_ciclo": self._estado.get("ultimo_ciclo"),
            "amanecer": amanecer,
            "zonas": zonas,
        }

    def _regando(self, zid: str) -> bool:
        cfg = self.zona(zid) or {}
        ent = cfg.get(Z_SENSOR_CAUDAL)
        if not ent:
            return False
        return _num(self.hass.states.get(ent), 0.0) > 0
