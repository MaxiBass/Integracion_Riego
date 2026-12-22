"""Pruebas de la integración Riego. Se ejecutan sin pytest:

    python3 tests/test_riego.py

Las de ET₀ no necesitan Home Assistant. Las del flujo de configuración y del
coordinador sí; si no está instalado, se saltan indicándolo.
"""

from __future__ import annotations

import asyncio
import json
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

CEST = timezone(timedelta(hours=2))
# Centro de Alicante, aproximado. Este repositorio es público: nunca las
# coordenadas reales de la casa (ver docs/DECISIONES.md §7.26).
LAT, LON, ALT = 38.35, -0.48, 120.0

fallos: list[str] = []


def _modulo_suelto(nombre: str):
    """Carga un módulo de la integración sin ejecutar su __init__.py.

    El paquete importa Home Assistant y voluptuous al cargarse; et0.py y
    const.py no, y así sus pruebas corren con un Python cualquiera.
    """
    import importlib.util

    ruta = RAIZ / "custom_components" / "riego" / f"{nombre}.py"
    spec = importlib.util.spec_from_file_location(f"riego_suelto_{nombre}", ruta)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = modulo  # dataclass lo busca ahí
    spec.loader.exec_module(modulo)
    return modulo


def comprobar(condicion: bool, etiqueta: str) -> None:
    if condicion:
        print(f"  OK    {etiqueta}")
    else:
        print(f"  FALLO {etiqueta}")
        fallos.append(etiqueta)


def casi(a: float, b: float, tol: float = 1e-6) -> bool:
    return abs(a - b) <= tol


# ── ET₀ ───────────────────────────────────────────────────────────────


def test_et0() -> None:
    et0 = _modulo_suelto("et0")

    print("\nET₀ — Penman-Monteith FAO-56 horaria")

    # La constante psicrométrica debe calcularse con la presión en kPa.
    # Este es el error que tenía la plantilla YAML original y que hacía que
    # la ET₀ saliera un ~40 % por debajo de lo real.
    r = et0.calcular(
        temperatura_c=27.0, humedad_pct=50.0, radiacion_wm2=325.15,
        viento_ms=1.072 / 3.6, presion_hpa=1003.3,
        momento=datetime(2026, 9, 13, 18, 2, 50, tzinfo=CEST),
        latitud=LAT, longitud=LON, altitud_m=ALT, offset_utc_horas=2.0,
    )
    comprobar(0.20 <= r.et0 <= 0.22, f"tarde despejada de septiembre = {r.et0:.4f} mm/h (esperado ~0.209)")

    # De noche la ET₀ nunca es negativa, aunque Rn sí lo sea.
    noche = et0.calcular(
        temperatura_c=18.0, humedad_pct=80.0, radiacion_wm2=0.0,
        viento_ms=0.5, presion_hpa=1010.0,
        momento=datetime(2026, 9, 13, 3, 0, tzinfo=CEST),
        latitud=LAT, longitud=LON, altitud_m=ALT, offset_utc_horas=2.0,
    )
    comprobar(noche.et0 >= 0, f"ET₀ nocturna no negativa = {noche.et0:.4f}")
    comprobar(noche.rn < 0, f"Rn nocturna sí negativa = {noche.rn:.4f}")
    comprobar(casi(noche.ra, 0.0), "Ra nocturna = 0")

    # Corrección de viento a 2 m, FAO-56 Ec.47
    comprobar(casi(et0.correccion_viento(2.0), 1.0), "corrección de viento a 2 m = 1.0")
    comprobar(abs(et0.correccion_viento(7.0) - 0.7921) < 1e-3, "corrección 7 m → 2 m ≈ 0.7921")

    # Rso de cielo despejado a mediodía solar en septiembre: ~814 W/m².
    # La tabla del YAML antiguo decía 411, la mitad.
    mediodia = et0.radiacion_extraterrestre_horaria(
        datetime(2026, 9, 13, 14, 0, tzinfo=CEST), LAT, LON, 2.0
    )
    rso_wm2 = (0.75 + 2e-5 * ALT) * mediodia / 0.0036
    comprobar(780 <= rso_wm2 <= 850, f"Rso a mediodía solar = {rso_wm2:.0f} W/m² (la tabla vieja: 411)")

    # Un día real integrado debe caer en la climatología de Alicante.
    Rs = [0, 0, 0, 0, 0, 0, 0, 4.10, 77.11, 256.98, 419.40, 631.65, 729.76,
          875.16, 876.62, 801.06, 659.30, 453.26, 227.95, 50.79, 3.26, 0, 0, 0]
    T = [21.58, 21.48, 21.31, 21.28, 21.14, 21.04, 21.04, 20.70, 21.89, 24.73,
         25.44, 26.36, 26.88, 26.62, 26.85, 26.92, 26.55, 26.13, 25.79, 25.09,
         24.19, 23.26, 22.75, 22.21]
    RH = [77.31, 77.41, 78.38, 77.20, 76.69, 77.46, 78.00, 78.95, 74.77, 64.14,
          57.97, 54.13, 51.95, 51.26, 49.40, 48.60, 52.23, 54.85, 59.91, 64.47,
          69.50, 73.81, 75.44, 76.28]
    W = [1.05, 2.38, 1.98, 2.22, 2.17, 1.64, 2.24, 1.99, 1.79, 3.73, 5.26, 4.25,
         8.04, 11.76, 12.54, 12.93, 10.32, 10.90, 10.99, 9.19, 4.56, 0.46, 0.22, 0.97]
    base = datetime(2026, 9, 12, 0, 30, tzinfo=timezone.utc)
    total = sum(
        et0.calcular(
            temperatura_c=T[i], humedad_pct=RH[i], radiacion_wm2=Rs[i],
            viento_ms=W[i] / 3.6, presion_hpa=1010.0,
            momento=(base + timedelta(hours=i)).astimezone(CEST),
            latitud=LAT, longitud=LON, altitud_m=ALT, offset_utc_horas=2.0,
        ).et0
        for i in range(24)
    )
    comprobar(3.9 <= total <= 5.0, f"día real 12/09 integrado = {total:.2f} mm/día (climatología 3.9-4.5)")

    # Presión estimada desde la altitud, FAO-56 Ec.7
    comprobar(abs(et0.presion_desde_altitud(120.0) - 999.0) < 1.5,
              f"presión estimada a 120 m = {et0.presion_desde_altitud(120.0):.1f} hPa")
    comprobar(abs(et0.presion_desde_altitud(0.0) - 1013.0) < 0.5, "a nivel del mar = 1013 hPa")

    # Elegir la presión relativa en vez de la absoluta mueve la ET₀ muy poco
    # a esta altitud. Respalda lo que se le dijo al usuario.
    comun = dict(
        temperatura_c=27.0, humedad_pct=50.0, radiacion_wm2=325.15,
        viento_ms=1.072 / 3.6,
        momento=datetime(2026, 9, 13, 18, 2, 50, tzinfo=CEST),
        latitud=LAT, longitud=LON, altitud_m=ALT, offset_utc_horas=2.0,
    )
    abs_ = et0.calcular(presion_hpa=1003.4, **comun).et0
    rel_ = et0.calcular(presion_hpa=1017.7, **comun).et0
    desvio = abs(rel_ - abs_) / abs_ * 100
    comprobar(desvio < 0.5, f"absoluta vs relativa a 120 m: {desvio:.2f} % de diferencia (<0.5 %)")


def test_irradiancia_desde_lux() -> None:
    """Un sensor de lux debe poder sustituir al de radiación."""
    et0 = _modulo_suelto("et0")
    DEFECTO_FACTOR_LUX = _modulo_suelto("const").DEFECTO_FACTOR_LUX

    print("\nIrradiancia a partir de iluminancia")

    comun = dict(
        temperatura_c=27.0, humedad_pct=50.0, viento_ms=0.3, presion_hpa=1003.4,
        momento=datetime(2026, 9, 13, 18, 2, 50, tzinfo=CEST),
        latitud=LAT, longitud=LON, altitud_m=ALT, offset_utc_horas=2.0,
    )
    directa = et0.calcular(radiacion_wm2=325.15, **comun).et0
    # 325.15 W/m² son los 41197 lx que publica la propia estación
    desde_lux = et0.calcular(radiacion_wm2=41196.5 / DEFECTO_FACTOR_LUX, **comun).et0
    comprobar(casi(directa, desde_lux, 1e-4),
              f"lux ÷ 126.7 reproduce la radiación ({directa:.4f} vs {desde_lux:.4f} mm/h)")


# ── Flujo de configuración ────────────────────────────────────────────


def test_config_flow() -> None:
    import homeassistant  # noqa: F401  debe importarse antes que probatio/voluptuous
    from probatio import to_field_list
    from unittest.mock import MagicMock

    from homeassistant.helpers import config_validation as cv

    from custom_components.riego.config_flow import RiegoConfigFlow, RiegoOptionsFlow

    print("\nFlujo de configuración")

    def serializable(resultado: dict, etiqueta: str) -> None:
        if not resultado.get("data_schema"):
            comprobar(True, f"{etiqueta} (sin esquema)")
            return
        campos = to_field_list(resultado["data_schema"], custom_serializer=cv.custom_serializer)
        json.dumps(campos)  # es lo que HA envía al frontend
        comprobar(len(campos) > 0, f"{etiqueta}: {len(campos)} campos serializan a JSON")

    # El formulario debe tener EXACTAMENTE estos campos, y los numéricos sus
    # límites correctos. Un descuido editando el esquema dejó una vez el campo
    # "luxes por W/m²" con los límites del factor del piranómetro (0.5-1.5),
    # de modo que el valor por defecto 126.7 se rechazaba por «too large».
    from custom_components.riego.config_flow import esquema_meteo
    from custom_components.riego.const import DEFECTO_FACTOR_LUX, DEFECTO_FACTOR_RADIACION

    campos = {c["name"]: c for c in to_field_list(esquema_meteo({}),
                                                  custom_serializer=cv.custom_serializer)}
    esperados = {"sensor_temperatura", "sensor_humedad", "sensor_radiacion",
                 "sensor_iluminancia", "factor_lux", "sensor_viento", "sensor_presion",
                 "sensor_lluvia_24h", "sensor_lluvia_total", "altura_anemometro",
                 "viento_minimo", "factor_radiacion"}
    comprobar(set(campos) == esperados,
              f"el paso de meteorología tiene los 12 campos esperados (faltan: "
              f"{esperados - set(campos)}, sobran: {set(campos) - esperados})")

    for nombre, defecto in (("factor_lux", DEFECTO_FACTOR_LUX),
                            ("factor_radiacion", DEFECTO_FACTOR_RADIACION),
                            ("altura_anemometro", 7.0), ("viento_minimo", 0.0)):
        num = campos.get(nombre, {}).get("selector", {}).get("number", {})
        dentro = num and num["min"] <= defecto <= num["max"]
        comprobar(bool(dentro),
                  f"{nombre}: el valor por defecto {defecto} cabe en "
                  f"[{num.get('min')}, {num.get('max')}]")

    # Aplazamiento por probabilidad: los dos campos están en el formulario,
    # con su valor por defecto dentro del selector; las horas admiten 0, que
    # desactiva el criterio.
    from custom_components.riego.config_flow import esquema_ciclo, esquema_prevision
    from custom_components.riego.const import (
        DEFECTO_HORAS_PROBABLES, DEFECTO_PROBABILIDAD_PREVISTA,
    )

    prevision = {c["name"]: c for c in to_field_list(esquema_prevision({}),
                                                     custom_serializer=cv.custom_serializer)}
    for nombre, defecto in (("lluvia_probabilidad_umbral", DEFECTO_PROBABILIDAD_PREVISTA),
                            ("lluvia_horas_probables", DEFECTO_HORAS_PROBABLES)):
        num = prevision.get(nombre, {}).get("selector", {}).get("number", {})
        dentro = num and num["min"] <= defecto <= num["max"]
        comprobar(bool(dentro),
                  f"{nombre}: el valor por defecto {defecto} cabe en "
                  f"[{num.get('min')}, {num.get('max')}]")
    horas = prevision.get("lluvia_horas_probables", {}).get("selector", {}).get("number", {})
    comprobar(horas.get("min") == 0, "las horas de lluvia probable admiten 0, que desactiva el criterio")

    # Cada cosa se cambia en un solo sitio (§7.25): la simulación está en el
    # alta, para empezar con ella puesta, pero no en las opciones, donde la
    # taparía su interruptor.
    def nombres(esquema):
        return {c["name"] for c in to_field_list(esquema, custom_serializer=cv.custom_serializer)}
    comprobar("simulacion" in nombres(esquema_ciclo({}, alta=True)), "el alta pregunta por la simulación")
    comprobar("simulacion" not in nombres(esquema_ciclo({})),
              "las opciones no tienen simulación: se cambia con su interruptor")

    # Ningún esquema puede tener un booleano OBLIGATORIO: ha-form considera
    # que un booleano required con valor false está «sin rellenar» y bloquea
    # el botón de envío sin mostrar error. Fue lo que impidió terminar el
    # alta en v0.2.1: la casilla «añadir otra zona», al desmarcarla, dejaba
    # el formulario muerto.
    from custom_components.riego import config_flow as cf_mod

    obligatorios = []
    for nombre, constructor in (("meteo", cf_mod.esquema_meteo),
                                ("prevision", cf_mod.esquema_prevision),
                                ("ciclo", lambda v: cf_mod.esquema_ciclo(v, alta=True)),
                                ("zona", cf_mod.esquema_zona)):
        for campo in to_field_list(constructor({}), custom_serializer=cv.custom_serializer):
            es_bool = campo.get("type") == "boolean" or "boolean" in campo.get("selector", {})
            if es_bool and campo.get("required"):
                obligatorios.append(f"{nombre}.{campo['name']}")
    comprobar(not obligatorios,
              f"ningún esquema tiene booleanos obligatorios (los hay en: {obligatorios})")

    meteo = {"sensor_temperatura": "sensor.t", "sensor_humedad": "sensor.h",
             "sensor_radiacion": "sensor.r", "altura_anemometro": 7.0,
             "viento_minimo": 0.0, "factor_radiacion": 1.0, "factor_lux": 126.7}
    prev = {"forecast_tipo": "hourly", "forecast_horas": 24, "lluvia_prevista_umbral": 3.0,
            "lluvia_minima": 2.0, "lluvia_cap": 20.0, "temp_helada": 1.0}
    ciclo = {"modo_inicio": "fin_amanecer", "offset_amanecer_min": -35,
             "hora_fija_valor": "03:00:00", "hora_minima": "00:00:00",
             "margen_duracion": 15, "desfase_zonas": 60, "deficit_maximo": 50.0,
             "simulacion": True}
    zona = {"nombre": "Frutales", "m2": 140.0, "umbral": 0.5, "techo": 800.0, "factor": 1.0,
            "kc": "0.42,0.42,0.52,0.63,0.74,0.76,0.76,0.76,0.71,0.63,0.50,0.42",
            "topic": "zigbee2mqtt/Riego Frutales/set", "caudal_defecto": 289.0}

    async def recorrido() -> None:
        f = RiegoConfigFlow()
        f.hass = MagicMock()
        f._async_current_entries = lambda **k: []
        serializable(await f.async_step_user(None), "paso user")

        sin_luz = await f.async_step_user({k: v for k, v in meteo.items()
                                           if k != "sensor_radiacion"})
        comprobar(sin_luz.get("errors", {}).get("base") == "falta_irradiancia",
                  "sin radiación ni lux se rechaza")
        solo_lux = dict(meteo); solo_lux.pop("sensor_radiacion")
        solo_lux["sensor_iluminancia"] = "sensor.lux"
        serializable(await f.async_step_user(solo_lux), "solo con sensor de lux")

        serializable(await f.async_step_user(meteo), "paso previsión")
        serializable(await f.async_step_prevision(prev), "paso ciclo")
        serializable(await f.async_step_ciclo(ciclo), "paso zona")
        serializable(await f.async_step_zona(zona), "paso otra")

        malo = await f.async_step_zona(dict(zona, kc="0.4, 0.4"))
        comprobar(malo.get("errors", {}).get("kc") == "kc_invalido", "Kc con 2 valores se rechaza")
        sin_topic = await f.async_step_zona(dict(zona, topic=""))
        comprobar(sin_topic.get("errors", {}).get("topic") == "topic_requerido", "zona sin topic se rechaza")

        # El paso final es un menú, no una casilla: un formulario con una sola
        # casilla desmarcada parecía una pantalla sin acción y la entrada no
        # llegaba a crearse si no se pulsaba «Enviar».
        menu = await f.async_step_otra(None)
        tipo = menu["type"].value if hasattr(menu["type"], "value") else menu["type"]
        comprobar(tipo == "menu", f"el paso final es un menú (es {tipo})")
        comprobar(menu.get("menu_options") == ["zona", "finalizar"],
                  f"el menú ofrece añadir zona o terminar: {menu.get('menu_options')}")

        # Se usa el async_create_entry REAL de Home Assistant, no un doble: el
        # doble ocultaba que este camino no se estaba ejercitando de verdad.
        f.flow_id, f.handler, f.context = "test", "riego", {"source": "user"}
        final = await f.async_step_finalizar(None)
        tipo = final["type"].value if hasattr(final["type"], "value") else final["type"]
        comprobar(tipo == "create_entry", f"terminar crea la entrada (devuelve {tipo})")
        comprobar(final.get("title") == "Riego", "la entrada se titula Riego")
        zonas = final["data"]["zonas"]
        comprobar(zonas[0]["id"] == "frutales", "id de zona derivado del nombre")
        comprobar(zonas[0]["kc"] == [0.42, 0.42, 0.52, 0.63, 0.74, 0.76, 0.76, 0.76,
                                     0.71, 0.63, 0.5, 0.42], "los 12 Kc se parsean a float")

        o = RiegoOptionsFlow()
        o.hass = MagicMock()
        entrada = MagicMock()
        entrada.data = {**meteo, **prev, **ciclo, "zonas": zonas}
        entrada.options = {}
        type(o).config_entry = property(lambda self: entrada)
        serializable(await o.async_step_meteo(None), "opciones meteo")
        serializable(await o.async_step_prevision(None), "opciones previsión")
        serializable(await o.async_step_ciclo(None), "opciones ciclo")
        serializable(await o.async_step_zonas(None), "opciones zonas")
        o._zona_editada = "frutales"
        serializable(await o.async_step_editar_zona(None), "opciones editar zona")

        # Al repintar tras un error, los Kc siguen como se teclearon (§7.35)
        def campo_kc(r):
            return next(k.default() for k in r["data_schema"].schema if str(k) == "kc")

        texto = "0.42, 0.42, 0.52, 0.63, 0.74, 0.76, 0.76, 0.76, 0.71, 0.63, 0.5, 0.42"
        mala = {"nombre": "Prueba", "topic": "", "kc": texto}
        o._zona_editada = None
        r = await o.async_step_editar_zona(dict(mala))
        comprobar(r["errors"] == {"topic": "topic_requerido"} and campo_kc(r) == texto,
                  f"tras un error, los Kc vuelven intactos ({campo_kc(r)[:20]}…)")
        alta = type(f)()
        alta.hass, alta.flow_id, alta.handler, alta.context = o.hass, "a", "riego", {}
        alta._datos = {"zonas": []}
        buena = {**mala, "topic": "z2m/Prueba/set"}
        await alta.async_step_zona(dict(buena))
        r = await alta.async_step_zona(dict(buena))
        comprobar(r.get("errors") == {"nombre": "zona_duplicada"} and len(alta._datos["zonas"]) == 1,
                  "el alta no admite dos zonas con el mismo nombre")

        # Vaciar un sensor opcional en Configurar lo quita. Home Assistant no
        # manda la clave de un campo opcional vacío, y hasta v0.6.0 se
        # conservaba el sensor anterior: era imposible quitar el viento, la
        # presión, la lluvia, la previsión o la notificación (§7.29).
        entrada.data = {**meteo, **prev, **ciclo, "zonas": zonas,
                        "sensor_viento": "sensor.v", "sensor_presion": "sensor.p",
                        "weather_entity": "weather.aemet", "notify_entity": "notify.x"}
        entrada.options = {"sensor_lluvia_total": "sensor.lt"}
        o.flow_id, o.handler, o.context = "o", "x", {"source": "options"}
        sin_viento = {k: v for k, v in meteo.items()} | {"sensor_presion": "sensor.p"}
        r = await o.async_step_meteo(sin_viento)
        datos = r["data"]
        comprobar(datos.get("sensor_viento", "falta") is None
                  and datos.get("sensor_lluvia_total", "falta") is None,
                  "al vaciar el viento y el contador de lluvia se guardan como None")
        comprobar(datos.get("sensor_presion") == "sensor.p" and datos.get("sensor_temperatura") == "sensor.t",
                  "los campos que vienen se guardan tal cual")
        efectivas = {**entrada.data, **datos}
        comprobar(efectivas["sensor_viento"] is None, "y tapan el valor del alta, que vive en entry.data")
        r = await o.async_step_prevision(prev)
        comprobar(r["data"].get("weather_entity", "falta") is None, "se puede quitar la previsión")
        r = await o.async_step_ciclo({k: v for k, v in ciclo.items() if k != "simulacion"})
        comprobar(r["data"].get("notify_entity", "falta") is None, "se puede quitar la notificación")
        comprobar("simulacion" not in r["data"], "el paso de ciclo no toca la simulación")

    asyncio.run(recorrido())


def test_traducciones() -> None:
    """Los JSON deben ser válidos y cubrir todos los pasos y errores."""
    import json

    print("\nFicheros de traducción")
    base = RAIZ / "custom_components" / "riego"
    ficheros = ["strings.json", "translations/es.json", "translations/en.json"]
    cargados = {}
    for nombre in ficheros:
        ruta = base / nombre
        try:
            cargados[nombre] = json.loads(ruta.read_text())
            comprobar(True, f"{nombre} es JSON válido")
        except Exception as err:  # noqa: BLE001
            comprobar(False, f"{nombre} es JSON válido ({err})")
            return

    from custom_components.riego import config_flow as cf

    # Solo los pasos propios: dir() arrastra los de descubrimiento que hereda
    # de ConfigFlow (dhcp, ssdp, zeroconf...), que no llevan texto. Y
    # "finalizar" no pinta pantalla, crea la entrada y punto.
    sin_pantalla = {"finalizar"}
    pasos_config = {n[len("async_step_"):] for n in vars(cf.RiegoConfigFlow)
                    if n.startswith("async_step_")} - sin_pantalla
    pasos_opciones = {n[len("async_step_"):] for n in vars(cf.RiegoOptionsFlow)
                      if n.startswith("async_step_")} - sin_pantalla
    for nombre, d in cargados.items():
        faltan = pasos_config - set(d.get("config", {}).get("step", {}))
        comprobar(not faltan, f"{nombre}: todos los pasos del alta tienen texto (faltan {faltan})")
        faltan = pasos_opciones - set(d.get("options", {}).get("step", {}))
        comprobar(not faltan, f"{nombre}: todos los pasos de opciones tienen texto (faltan {faltan})")

    # Cada campo de cada formulario tiene su etiqueta. Sin ella, HA pinta el
    # nombre interno (lluvia_horas_probables) en lugar del texto.
    from homeassistant.helpers import config_validation as cv
    from probatio import to_field_list

    formularios = {
        ("config", "user"): cf.esquema_meteo, ("config", "prevision"): cf.esquema_prevision,
        ("config", "ciclo"): lambda v: cf.esquema_ciclo(v, alta=True),
        ("config", "zona"): cf.esquema_zona,
        ("options", "meteo"): cf.esquema_meteo, ("options", "prevision"): cf.esquema_prevision,
        ("options", "ciclo"): cf.esquema_ciclo, ("options", "editar_zona"): cf.esquema_zona,
    }
    for nombre, d in cargados.items():
        sin_texto = []
        for (seccion, paso), esquema in formularios.items():
            etiquetas = d[seccion]["step"].get(paso, {}).get("data", {})
            for campo in to_field_list(esquema({}), custom_serializer=cv.custom_serializer):
                if campo["name"] not in etiquetas:
                    sin_texto.append(f"{seccion}.{paso}.{campo['name']}")
        comprobar(not sin_texto, f"{nombre}: todos los campos tienen etiqueta (faltan {sin_texto})")

    # Las tres tienen exactamente las mismas claves: strings.json manda.
    def claves(d, prefijo=""):
        for k, v in d.items():
            if isinstance(v, dict):
                yield from claves(v, f"{prefijo}{k}.")
            else:
                yield f"{prefijo}{k}"

    referencia = set(claves(cargados["strings.json"]))
    for nombre, d in cargados.items():
        propias = set(claves(d))
        comprobar(propias == referencia,
                  f"{nombre}: mismas claves que strings.json (faltan {sorted(referencia - propias)}, "
                  f"sobran {sorted(propias - referencia)})")
    comprobar(cargados["strings.json"] == cargados["translations/es.json"],
              "es.json es copia exacta de strings.json")

    for nombre, d in cargados.items():
        otra = d["config"]["step"]["otra"]
        comprobar(set(otra.get("menu_options", {})) == {"zona", "finalizar"},
                  f"{nombre}: el paso final ofrece las dos opciones del menú")


def test_icono() -> None:
    """El icono de la integración está donde Home Assistant lo busca.

    HA sirve custom_components/<dominio>/brand/ y solo reconoce ocho nombres de
    fichero; cualquier otro lo ignora sin avisar. Un nombre mal escrito
    (icon2x.png, Icon.png) dejaría la integración sin icono sin ningún error
    ni mensaje en el registro, de ahí esta prueba.
    """
    import struct

    print("\nIcono de la integración")
    marca = RAIZ / "custom_components" / "riego" / "brand"
    comprobar(marca.is_dir(), "existe custom_components/riego/brand/")
    if not marca.is_dir():
        return
    nombres = {p.name for p in marca.iterdir()}
    comprobar("icon.png" in nombres, "hay un icon.png")

    try:
        from homeassistant.components.brands.const import ALLOWED_IMAGES
    except ImportError:
        print("  (sin Home Assistant: no se comprueba que los nombres sean de los que HA reconoce)")
    else:
        sobran = sorted(nombres - ALLOWED_IMAGES)
        comprobar(not sobran, f"todos los ficheros de brand/ tienen un nombre que HA reconoce (sobran {sobran})")

    # Tamaños de las guías de marca de HA: 256 px el icono y 512 px el @2x.
    lados = {"icon.png": 256, "icon@2x.png": 512}
    for nombre, lado in lados.items():
        ruta = marca / nombre
        if not ruta.is_file():
            continue
        datos = ruta.read_bytes()
        es_png = datos[:8] == b"\x89PNG\r\n\x1a\n"
        comprobar(es_png, f"{nombre} es un PNG")
        if not es_png:
            continue
        ancho, alto = struct.unpack(">II", datos[16:24])  # cabecera IHDR
        comprobar((ancho, alto) == (lado, lado), f"{nombre} mide {lado}×{lado} (mide {ancho}×{alto})")
        comprobar(datos[25] == 6, f"{nombre} es RGBA, con fondo transparente (tipo de color {datos[25]})")
        comprobar(len(datos) < 100_000, f"{nombre} es ligero ({len(datos) // 1024} KB; HA lo sirve en cada petición)")


# ── Coordinador ───────────────────────────────────────────────────────


def test_coordinador() -> None:
    """Ejecuta _coordinador() con el reloj de Home Assistant fijado.

    Las cifras esperadas (308 L en Frutales = 3,10 mm × Kc 0,71 × 140 m²) son
    de septiembre, y el escenario está anclado al 14/09/2026. coordinador.kc()
    lee el mes de dt_util.now(), así que sin fijarlo los tests dependían del
    día en que se ejecutaban: pasaban hasta el 30/09 y fallaron siete a partir
    del 1/10, cuando el Kc de Frutales baja de 0,71 a 0,63.
    """
    from unittest.mock import patch

    from custom_components.riego import coordinator as mod

    with patch.object(mod.dt_util, "now",
                      return_value=datetime(2026, 9, 14, 12, 0, tzinfo=CEST)):
        _coordinador()


def _coordinador() -> None:
    from unittest.mock import AsyncMock, MagicMock, patch

    from homeassistant.core import State

    from custom_components.riego import coordinator as mod
    from custom_components.riego.coordinator import RiegoCoordinator

    print("\nCoordinador — ciclo de riego")

    ZONAS = [
        {"id": "frutales", "nombre": "Frutales", "m2": 140.0, "umbral": 0.5, "techo": 800.0,
         "factor": 1.0, "kc": [0.42, 0.42, 0.52, 0.63, 0.74, 0.76, 0.76, 0.76, 0.71, 0.63, 0.50, 0.42],
         "topic": "z2m/Frutales/set", "sensor_volumen_real": "sensor.f_volumen",
         "sensor_caudal": "sensor.f_caudal", "caudal_defecto": 289.0},
        {"id": "aptenia", "nombre": "Aptenia", "m2": 80.0, "umbral": 0.5, "techo": 450.0,
         "factor": 1.0, "kc": [0.32, 0.32, 0.40, 0.52, 0.62, 0.68, 0.68, 0.65, 0.55, 0.44, 0.36, 0.32],
         "topic": "z2m/Aptenia/set", "caudal_defecto": 286.0},
    ]

    class Estados:
        def __init__(self) -> None:
            self._d: dict[str, State] = {}

        def set(self, eid: str, valor, attrs=None) -> None:
            self._d[eid] = State(eid, str(valor), attrs or {})

        def get(self, eid: str):
            return self._d.get(eid)

    def construir(simulacion: bool = False, **extra):
        hass = MagicMock()
        hass.states = Estados()
        hass.config.latitude, hass.config.longitude, hass.config.elevation = LAT, LON, ALT
        hass.services.async_call = AsyncMock(return_value={})
        hass.bus.async_fire = MagicMock()

        entrada = MagicMock()
        entrada.entry_id = "test"
        entrada.data = {
            "sensor_temperatura": "sensor.temp", "sensor_humedad": "sensor.hum",
            "sensor_radiacion": "sensor.rad", "sensor_lluvia_24h": "sensor.lluvia",
            "zonas": ZONAS, "desfase_zonas": 0, "simulacion": simulacion,
            "lluvia_minima": 2.0, "lluvia_cap": 20.0, "temp_helada": 1.0,
            "deficit_maximo": 50.0, "modo_inicio": "fin_amanecer",
            "margen_duracion": 15, "hora_minima": "00:00:00",
            "notify_entity": "notify.prueba", **extra,
        }
        entrada.options = {}

        def tarea(_hass, coro, nombre=None, eager_start=True):
            return asyncio.get_running_loop().create_task(coro)

        entrada.async_create_background_task = tarea
        entrada.async_create_task = tarea

        with patch.object(mod, "async_track_time_interval"), \
             patch.object(mod, "async_track_state_change_event"), \
             patch.object(mod, "async_track_point_in_utc_time"), \
             patch.object(mod, "get_astral_event_next",
                          return_value=datetime(2026, 9, 14, 5, 50, tzinfo=timezone.utc)):
            c = RiegoCoordinator(hass, entrada)
        c._store = MagicMock()
        c._store.async_load = AsyncMock(return_value={})
        c._store.async_save = AsyncMock()
        c.async_refresh = AsyncMock()
        c._estado = {"et0_acumulada": 0.0, "et0_periodo_anterior": 0.0, "et0_previa": 0.0,
                     "ultima_integracion": None, "aplazado_lluvia": False,
                     "lluvia_acumulada": 0.0, "ultimo_ciclo": None, "zonas": {},
                     "entregas": {}, "cierres": {}, "simulacion": simulacion,
                     "et0_perfil": {}, "estacion_avisada": False}
        # Sin temporizadores reales sobre un hass simulado; la programación de
        # las comprobaciones se prueba aparte.
        c._programar_comprobacion = MagicMock()
        for z in ZONAS:
            c.runtime(z["id"]).update({"deficit": 0.0, "litros_hoy": 0.0, "litros_temporada": 0.0})

        hass.states.set("sensor.temp", 22.0)
        hass.states.set("sensor.hum", 55)
        hass.states.set("sensor.rad", 0.0)
        hass.states.set("sensor.lluvia", 0.0)
        hass.states.set("sensor.f_caudal", 0.0)
        hass.states.set("sensor.f_volumen", 0)
        return c, hass

    publicados: list[tuple[str, dict]] = []

    async def fake_publish(hass, topic, payload, **kw):
        publicados.append((topic, json.loads(payload)))

    # 1. Ciclo normal: ET₀ acumulada de 3.1 mm en septiembre
    c, hass = construir()
    c._estado["et0_acumulada"] = 3.10
    publicados.clear()
    with patch.object(mod.mqtt, "async_publish", side_effect=fake_publish), \
         patch.object(mod, "get_astral_event_next",
                      return_value=datetime(2026, 9, 14, 5, 50, tzinfo=timezone.utc)):
        resumen = asyncio.run(c.ejecutar_ciclo())

    frutales = next(p for t, p in publicados if "Frutales" in t)
    litros_f = frutales["cyclic_quantitative_irrigation"]["irrigation_capacity"]
    comprobar(litros_f == 308, f"Frutales: 3.10 × 0.71 × 140 m² = {litros_f} L (esperado 308)")
    comprobar(casi(c.deficit("frutales"), 0.0, 0.01), "déficit de Frutales queda a 0 tras regar")
    aptenia = next(p for t, p in publicados if "Aptenia" in t)
    # 3.10 × 0.55 = 1.705 → el déficit se redondea a 1.71 mm antes de pasar a
    # litros, así que salen 137 y no 136. Es exactamente lo que la instalación
    # real envió a esta zona el 13/09/2026.
    comprobar(aptenia["cyclic_quantitative_irrigation"]["irrigation_capacity"] == 137,
              "Aptenia: 3.10 × 0.55 × 80 m² = 137 L (igual que la instalación real)")
    comprobar(casi(c._estado["et0_acumulada"], 0.0), "el acumulado de ET₀ se pone a cero")
    comprobar(c._estado["et0_periodo_anterior"] == 3.10, "se guarda la ET₀ del periodo")

    # 2. El techo recorta y el resto del déficit queda pendiente
    c, hass = construir()
    c._estado["et0_acumulada"] = 9.0          # 9 × 0.71 × 140 = 894 L, techo 800
    publicados.clear()
    with patch.object(mod.mqtt, "async_publish", side_effect=fake_publish):
        asyncio.run(c.ejecutar_ciclo())
    litros = next(p for t, p in publicados if "Frutales" in t)["cyclic_quantitative_irrigation"]["irrigation_capacity"]
    comprobar(litros == 800, f"el techo recorta a {litros} L")
    comprobar(c.deficit("frutales") > 0.6,
              f"queda déficit pendiente tras el recorte: {c.deficit('frutales')} mm")

    # 3. Helada: no se riega y el déficit se conserva
    c, hass = construir()
    c._estado["et0_acumulada"] = 3.10
    hass.states.set("sensor.temp", -2.0)
    publicados.clear()
    with patch.object(mod.mqtt, "async_publish", side_effect=fake_publish):
        resumen = asyncio.run(c.ejecutar_ciclo())
    comprobar(resumen["resultado"] == "helada", "con −2 °C el ciclo se detiene por helada")
    comprobar(not publicados, "no se publica nada con helada")
    comprobar(c.deficit("frutales") > 2.0, "el déficit se conserva tras la helada")

    # 4. El estado de la válvula ya no bloquea el riego: la válvula se protege
    # sola (se cierra a los 30 min si falta agua) y bloquear por la fuga dejó
    # Cipreses cuatro días sin regar (§7.27). A cambio, se comprueba lo que de
    # verdad regó cada válvula y se devuelve al déficit lo que no llegó (§7.28).
    from types import SimpleNamespace

    def regar_frutales():
        c, hass = construir()
        hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
        c._estado["et0_acumulada"] = 3.10        # 3.10 × 0.71 × 140 = 308 L
        publicados.clear()
        with patch.object(mod.mqtt, "async_publish", side_effect=fake_publish):
            asyncio.run(c.ejecutar_ciclo())
        return c, hass

    def avisos_de(hass):
        return [ll.args[2]["message"] for ll in hass.services.async_call.call_args_list
                if ll.args[:2] == ("notify", "send_message")]

    c, hass = regar_frutales()
    entrega = c._estado["entregas"].get("frutales")
    comprobar(entrega is not None and entrega["pedidos"] == 308.0,
              "tras enviar 308 L a Frutales queda pendiente comprobarlo")
    comprobar("aptenia" not in c._estado["entregas"],
              "una zona sin sensores de caudal y volumen no se comprueba")
    comprobar(c._programar_comprobacion.called, "se programa la comprobación de respaldo")
    comprobar(c.runtime("frutales")["litros_temporada"] == 0.0
              and c.runtime("aptenia")["litros_temporada"] == 137.0,
              "la zona que se comprueba suma a la temporada al terminar; la otra, al enviar")

    # 4a. Entrega completa
    entrega["caudal_visto"] = True
    hass.states.set("sensor.f_volumen", 308)
    asyncio.run(c._comprobar_entrega("frutales"))
    rt = c.runtime("frutales")
    comprobar(casi(c.deficit("frutales"), 0.0, 0.01) and rt["litros_temporada"] == 308.0
              and rt["entrega"]["entregados"] == 308.0,
              "si la válvula da lo pedido, el déficit no cambia y la temporada suma 308 L")
    comprobar("frutales" not in c._estado["entregas"], "la entrega comprobada sale de pendientes")
    comprobar(not any("ha dado" in a for a in avisos_de(hass)), "sin aviso cuando todo cuadra")

    # 4b. Falta de agua: no pasa agua en ningún momento
    c, hass = regar_frutales()
    asyncio.run(c._comprobar_entrega("frutales"))
    rt = c.runtime("frutales")
    comprobar(casi(c.deficit("frutales"), 2.2, 0.01),
              f"sin agua se devuelven los 2.2 mm al déficit (queda {c.deficit('frutales')} mm)")
    comprobar(rt["litros_hoy"] == 0.0 and rt["litros_temporada"] == 0.0
              and rt.get("ultimo_riego") is None,
              "ni el último ciclo, ni la temporada, ni el último riego cuentan ese riego")
    comprobar(any("0 de 308 L" in a for a in avisos_de(hass)), "se avisa de lo que no llegó")

    # 4c. Riego a medias
    c, hass = regar_frutales()
    c._estado["entregas"]["frutales"]["caudal_visto"] = True
    hass.states.set("sensor.f_volumen", 150)
    c._programar_comprobacion.reset_mock()
    asyncio.run(c._comprobar_entrega("frutales"))
    entrega = c._estado["entregas"].get("frutales")
    comprobar(entrega is not None and casi(c.deficit("frutales"), 0.0, 0.01)
              and c._programar_comprobacion.called and not any("ha dado" in a for a in avisos_de(hass)),
              "si el agua se corta a media dosis, no se cierra la cuenta todavía")
    entrega["parada"] = (mod.dt_util.utcnow() - timedelta(minutes=36)).isoformat()
    asyncio.run(c._comprobar_entrega("frutales"))
    comprobar(casi(c.deficit("frutales"), 158 / 140, 0.01)
              and c.runtime("frutales")["litros_temporada"] == 150.0,
              "si da 150 de 308 L, vuelven al déficit los 158 L que faltan y la temporada suma 150")

    # 4d. Dentro de la tolerancia: la válvula cuenta litros enteros
    c, hass = regar_frutales()
    c._estado["entregas"]["frutales"]["caudal_visto"] = True
    hass.states.set("sensor.f_volumen", 300)
    asyncio.run(c._comprobar_entrega("frutales"))
    comprobar(casi(c.deficit("frutales"), 0.0, 0.01), "8 L de 308 entran en la tolerancia del 5 %")

    # 4e. Aún pasa agua: se vuelve a mirar más tarde
    c, hass = regar_frutales()
    c._estado["entregas"]["frutales"]["caudal_visto"] = True
    hass.states.set("sensor.f_caudal", 280.0)
    asyncio.run(c._comprobar_entrega("frutales"))
    comprobar(c._estado["entregas"]["frutales"]["prorrogas"] == 1,
              "si aún pasa agua, la comprobación se aplaza")

    # 4f. Home Assistant se reinició y no vio el riego: no se toca el déficit
    c, hass = regar_frutales()
    c._retomar_comprobaciones()
    asyncio.run(c._comprobar_entrega("frutales"))
    comprobar(casi(c.deficit("frutales"), 0.0, 0.01)
              and c.runtime("frutales")["litros_temporada"] == 308.0,
              "tras un reinicio sin ver el agua se da por regado, como antes de v0.6.0")

    # 4g. El ciclo siguiente resuelve antes lo pendiente
    c, hass = regar_frutales()                   # no llega el agua
    c._estado["et0_acumulada"] = 3.10
    publicados.clear()
    with patch.object(mod.mqtt, "async_publish", side_effect=fake_publish):
        asyncio.run(c.ejecutar_ciclo())
    litros = next(p for t, p in publicados if "Frutales" in t)["cyclic_quantitative_irrigation"]["irrigation_capacity"]
    comprobar(litros == 616, f"el ciclo siguiente repone lo que no llegó más lo de hoy: {litros} L (esperado 616)")

    # 4h. El caudal marca el final del riego
    c, hass = regar_frutales()
    with patch.object(mod, "async_track_state_change_event") as seguir:
        c._suscribir_entregas()
    entidades, al_cambiar = seguir.call_args.args[1], seguir.call_args.args[2]
    comprobar(entidades == ["sensor.f_caudal"], "se vigila el caudal de las zonas con sensores")

    def evento(viejo, nuevo):
        return SimpleNamespace(data={
            "entity_id": "sensor.f_caudal",
            "old_state": State("sensor.f_caudal", str(viejo)),
            "new_state": State("sensor.f_caudal", str(nuevo)),
        })

    c._programar_comprobacion.reset_mock()
    al_cambiar(evento(0.0, 280.0))
    comprobar(c._estado["entregas"]["frutales"]["caudal_visto"], "al pasar agua se apunta que hubo caudal")
    al_cambiar(evento(280.0, "unavailable"))
    comprobar(not c._programar_comprobacion.called,
              "un caudal no disponible no se toma por el final del riego")
    al_cambiar(evento(280.0, 0.0))
    cuando = c._programar_comprobacion.call_args.args[1] if c._programar_comprobacion.called else None
    segundos = (cuando - mod.dt_util.utcnow()).total_seconds() if cuando else -1
    comprobar(50 < segundos <= 60, f"al volver el caudal a 0 se comprueba al cabo de un minuto ({segundos:.0f} s)")

    comprobar(c._estado["entregas"]["frutales"]["parada"] is not None, "y se apunta cuándo paró el agua")
    al_cambiar(evento(0.0, 280.0))
    comprobar(c._estado["entregas"]["frutales"]["parada"] is None,
              "si el agua vuelve, la espera de media hora empieza de nuevo")

    # 4h bis. La válvula no se puede leer (§7.33): no es lo mismo que no regar
    c, hass = regar_frutales()
    c._estado["entregas"]["frutales"]["caudal_visto"] = True
    hass.states.set("sensor.f_volumen", "unavailable")
    c._programar_comprobacion.reset_mock()
    asyncio.run(c._comprobar_entrega("frutales"))
    comprobar("frutales" in c._estado["entregas"] and casi(c.deficit("frutales"), 0.0, 0.01)
              and c._programar_comprobacion.called and not avisos_de(hass),
              "si el volumen no se puede leer, se vuelve a mirar más tarde y no se devuelve nada")
    hass.states.set("sensor.f_volumen", 308)
    asyncio.run(c._comprobar_entrega("frutales"))
    comprobar(c.runtime("frutales")["entrega"]["entregados"] == 308.0 and casi(c.deficit("frutales"), 0.0, 0.01),
              "cuando vuelve la lectura, se cuentan los litros de verdad")

    c, hass = regar_frutales()
    c._estado["entregas"]["frutales"]["caudal_visto"] = True
    hass.states.set("sensor.f_volumen", "unavailable")
    for _ in range(mod.MAX_ESPERAS_LECTURA + 1):
        asyncio.run(c._comprobar_entrega("frutales"))
    comprobar("frutales" not in c._estado["entregas"] and casi(c.deficit("frutales"), 0.0, 0.01)
              and c.runtime("frutales")["litros_temporada"] == 308.0
              and sum("no he podido leer" in a for a in avisos_de(hass)) == 1,
              "si no vuelve en medio día, se da por regado y se avisa una vez")

    c, hass = regar_frutales()
    c._estado["entregas"]["frutales"]["caudal_visto"] = True
    hass.states.set("sensor.f_volumen", "unavailable")
    asyncio.run(c._comprobar_entrega("frutales", cerrar=True))
    comprobar("frutales" not in c._estado["entregas"] and casi(c.deficit("frutales"), 0.0, 0.01),
              "si toca otra orden y sigue sin leerse, tampoco se riega dos veces")

    c, hass = regar_frutales()
    with patch.object(mod, "async_track_state_change_event") as seguir:
        c._suscribir_entregas()
    seguir.call_args.args[2](evento(0.0, "unavailable"))
    hass.states.set("sensor.f_volumen", 308)
    asyncio.run(c._comprobar_entrega("frutales"))
    comprobar(c.runtime("frutales")["entrega"]["entregados"] == 308.0,
              "si el caudal se perdió pero el contador se movió, manda el contador")

    # 4i. La comprobación programada se ejecuta
    c, hass = construir()
    with patch.object(mod, "async_track_point_in_utc_time") as programar:
        RiegoCoordinator._programar_comprobacion(c, "frutales", mod.dt_util.utcnow())
    c._comprobar_entrega = AsyncMock()

    def ejecutar_ya(_hass, coro, nombre=None):
        asyncio.run(coro)
        return SimpleNamespace(done=lambda: True)

    c.entry.async_create_background_task = ejecutar_ya
    programar.call_args.args[1](None)
    comprobar(c._comprobar_entrega.await_count == 1, "al llegar la hora se comprueba la entrega")

    # 5. Modo simulación: se calcula todo pero no se abre ninguna válvula
    c, hass = construir(simulacion=True)
    c._estado["et0_acumulada"] = 3.10
    publicados.clear()
    with patch.object(mod.mqtt, "async_publish", side_effect=fake_publish):
        resumen = asyncio.run(c.ejecutar_ciclo())
    comprobar(not publicados, "en simulación no se publica MQTT")
    comprobar(resumen["zonas"]["frutales"]["litros"] == 308, "en simulación sí se calculan los litros")
    comprobar(casi(c.deficit("frutales"), 0.0, 0.01), "en simulación el déficit también se descuenta")

    # El aviso de Telegram se rechazaba entero por los guiones bajos de
    # "sin_riego": Telegram los lee como marca de cursiva y con un número
    # impar devuelve "can't find end of the entity".
    avisos = [ll for ll in hass.services.async_call.call_args_list
              if ll.args[:2] == ("notify", "send_message")]
    comprobar(bool(avisos), "en simulación se manda el aviso")
    if avisos:
        texto = avisos[-1].args[2]["message"]
        malos = [ch for ch in "_*`[]" if ch in texto]
        comprobar(not malos,
                  f"el aviso no lleva marcas de Markdown (lleva: {malos})")
        comprobar("sin riego" in texto or "simulado" in texto,
                  "el aviso usa etiquetas legibles")

    # 5b. La irradiancia puede venir de un sensor de lux
    c, hass = construir()
    hass.states.set("sensor.rad", 325.15)
    con_radiacion = c._et0_instantanea().et0
    c, hass = construir(sensor_radiacion=None, sensor_iluminancia="sensor.lux",
                        factor_lux=126.7)
    hass.states.set("sensor.lux", 325.15 * 126.7)
    con_lux = c._et0_instantanea().et0
    comprobar(casi(con_radiacion, con_lux, 1e-6),
              f"el coordinador acepta lux igual que W/m² ({con_lux:.4f} mm/h)")

    # 5c. Sin sensor de presión se estima desde la altitud
    c, hass = construir(sensor_presion="sensor.presion")
    hass.states.set("sensor.presion", 1003.4)
    hass.states.set("sensor.rad", 325.15)
    con_sensor = c._et0_instantanea().et0
    c, hass = construir()  # sin sensor_presion configurado
    hass.states.set("sensor.rad", 325.15)
    sin_sensor = c._et0_instantanea().et0
    comprobar(abs(con_sensor - sin_sensor) / con_sensor < 0.01,
              "sin barómetro, la estimación por altitud queda dentro del 1 %")

    # 6. Lluvia efectiva: por debajo del mínimo no cuenta; por encima, se descuenta
    c, hass = construir()
    hass.states.set("sensor.lluvia", 1.0)
    comprobar(c._lluvia_efectiva() == 0.0, "1 mm < mínimo de 2 mm → lluvia efectiva 0")
    hass.states.set("sensor.lluvia", 50.0)
    comprobar(c._lluvia_efectiva() == 20.0, "50 mm se capan a 20 mm")

    # 6b. Contador de lluvia total: se mide lo que sube entre un ciclo y el
    # siguiente. Las lecturas son las reales del 06/10/2026: el sensor de 24 h
    # dio 5,59 mm en el ciclo del 07/10, pero entre ciclos cayeron 8,41.
    c, hass = construir(sensor_lluvia_total="sensor.lluvia_total")
    c._estado["ultimo_ciclo"] = datetime(2026, 10, 6, 4, 56, tzinfo=timezone.utc).isoformat()
    hass.states.set("sensor.lluvia_total", 266.09)
    c._integrar_lluvia()
    comprobar(c._estado["lluvia_total_previa"] == 266.09 and c._estado["lluvia_acumulada"] == 0.0,
              "la primera lectura del contador solo fija la referencia")
    for valor in (267.11, "unavailable", 270.21, "unknown", 274.5):
        hass.states.set("sensor.lluvia_total", valor)
        c._integrar_lluvia()
    comprobar(casi(c._estado["lluvia_acumulada"], 8.41, 1e-9),
              f"suma lo que sube y se salta los unavailable: {c._estado['lluvia_acumulada']:.2f} mm (esperado 8.41)")

    # Se configuró después del último ciclo: lo acumulado no cubre el periodo
    # entero, así que hasta el próximo ciclo manda el sensor de 24 h.
    hass.states.set("sensor.lluvia", 5.59)
    comprobar(c._lluvia_periodo() == (5.59, "24 h"),
              f"con el periodo a medias se usa aún el sensor de 24 h: {c._lluvia_periodo()}")
    c._estado["et0_acumulada"] = 1.45
    publicados.clear()
    with patch.object(mod.mqtt, "async_publish", side_effect=fake_publish):
        resumen = asyncio.run(c.ejecutar_ciclo())
    comprobar(resumen["fuente_lluvia"] == "24 h" and resumen["lluvia_efectiva"] == 5.59,
              "ese primer ciclo descuenta la lluvia del sensor de 24 h")
    comprobar(c._estado["lluvia_acumulada"] == 0.0, "el ciclo pone a cero la lluvia acumulada")
    # El sensor de 24 h seguirá marcando 5,59 mm durante horas, pero esa
    # lluvia ya se descontó: el panel la restaba otra vez en la proyección.
    comprobar(c._lluvia_periodo() == (0.0, "contador") and c._lluvia_efectiva() == 0.0,
              "tras el ciclo manda el contador y la lluvia ya descontada no cuenta dos veces")

    hass.states.set("sensor.lluvia_total", 280.0)
    c._integrar_lluvia()
    hass.states.set("sensor.lluvia_total", 281.0)  # sin minuto de por medio
    c._estado["et0_acumulada"] = 3.10
    publicados.clear()
    with patch.object(mod.mqtt, "async_publish", side_effect=fake_publish):
        resumen = asyncio.run(c.ejecutar_ciclo())
    comprobar(resumen["fuente_lluvia"] == "contador" and casi(resumen["lluvia_efectiva"], 6.5),
              f"el ciclo usa el contador hasta el último minuto: {resumen['lluvia_efectiva']} mm (esperado 6.5)")
    comprobar(not publicados, "6.5 mm cubren los 3.10 × 0.71 = 2.2 mm del periodo: no se riega")

    # Puesta a cero del contador y ruido de lectura
    c, hass = construir(sensor_lluvia_total="sensor.lluvia_total")
    for valor in (300.0, 301.0, 0.4, 0.38, 0.4, 1.0):
        hass.states.set("sensor.lluvia_total", valor)
        c._integrar_lluvia()
    # +1 · puesta a cero: +0.4 · 0.38 es ruido · vuelve a 0.4: +0 · +0.6
    comprobar(casi(c._estado["lluvia_acumulada"], 2.0, 1e-9),
              f"si el contador se pone a cero cuenta lo nuevo, y una bajada pequeña no "
              f"cuenta dos veces: {c._estado['lluvia_acumulada']:.2f} mm (esperado 2.0)")
    c.entry.data["sensor_lluvia_total"] = "sensor.otro"
    hass.states.set("sensor.otro", 50.0)
    c._integrar_lluvia()
    comprobar(c._estado["lluvia_total_previa"] == 50.0 and c._estado["lluvia_acumulada"] == 0.0,
              "al cambiar de contador se toma referencia nueva en vez de restar dos contadores")

    # La lluvia se integra cada minuto aunque la ET₀ no se pueda calcular
    c, hass = construir(sensor_lluvia_total="sensor.lluvia_total")
    hass.states.set("sensor.temp", "unavailable")
    for valor in (10.0, 12.5):
        hass.states.set("sensor.lluvia_total", valor)
        asyncio.run(c._tick(None))
    comprobar(casi(c._estado["lluvia_acumulada"], 2.5, 1e-9),
              "la lluvia se integra aunque falte la temperatura para la ET₀")

    # 6c. Aplazamiento por lluvia prevista: por cantidad o por probabilidad
    def horaria(prob, mm=0.1, desde=6, horas=6):
        return {"weather.aemet": {"forecast": [
            {"precipitation": mm if desde <= i < desde + horas else 0.0,
             "precipitation_probability": prob if desde <= i < desde + horas else 0}
            for i in range(48)
        ]}}

    def con_prevision(respuesta, **extra):
        c, hass = construir(weather_entity="weather.aemet", **extra)
        hass.states.set("weather.aemet", "rainy")
        hass.services.async_call = AsyncMock(
            side_effect=lambda *a, **k: respuesta if a[:2] == ("weather", "get_forecasts") else None
        )
        c._estado["et0_acumulada"] = 3.10
        return c, hass

    def ciclo(c):
        publicados.clear()
        with patch.object(mod.mqtt, "async_publish", side_effect=fake_publish):
            return asyncio.run(c.ejecutar_ciclo())

    def ultimo_aviso(hass) -> str:
        avisos = [ll.args[2]["message"] for ll in hass.services.async_call.call_args_list
                  if ll.args[:2] == ("notify", "send_message")]
        return avisos[-1] if avisos else ""

    # La previsión de AEMET para el 08/10: 6 h al 75 %, a 0,1 mm/h
    c, hass = con_prevision(horaria(75))
    r = ciclo(c)
    comprobar(r["resultado"] == "aplazado_lluvia",
              f"6 h al 75 % aplazan aunque solo se prevean {r.get('lluvia_prevista')} mm")
    comprobar(not publicados and c.deficit("frutales") > 2.0,
              "al aplazar no se abre ninguna válvula y el déficit se conserva")
    comprobar(r.get("horas_lluvia_probable") == 6 and r.get("probabilidad_lluvia_max") == 75,
              "el resumen del ciclo recoge las horas probables y la probabilidad máxima")
    aviso = ultimo_aviso(hass)
    comprobar("probabilidad" in aviso and "75 %" in aviso, f"el aviso dice por qué se aplaza: {aviso!r}")
    r = ciclo(c)
    comprobar(r["resultado"] == "completado" and bool(publicados),
              "al día siguiente riega aunque siga la previsión: se aplaza un día como máximo")

    for etiqueta, respuesta, extra in (
        ("probabilidad del 60 %, por debajo del umbral", horaria(60), {}),
        ("solo 2 h al 75 %", horaria(75, horas=2), {}),
        ("criterio desactivado con 0 horas", horaria(75), {"lluvia_horas_probables": 0}),
        ("lluvia probable fuera del horizonte de 24 h", horaria(75, desde=24), {}),
        ("previsión sin probabilidad", horaria(None), {}),
    ):
        c, hass = con_prevision(respuesta, **extra)
        r = ciclo(c)
        comprobar(r["resultado"] == "completado", f"no aplaza: {etiqueta}")

    c, hass = con_prevision(horaria(40, mm=1.0))
    r = ciclo(c)
    comprobar(r["resultado"] == "aplazado_lluvia" and "6.0 mm previstos" in ultimo_aviso(hass),
              "la cantidad sigue aplazando por sí sola: 6 mm previstos al 40 %")

    # La probabilidad que cuenta se cambia en «Configurar»
    c, hass = con_prevision(horaria(75), lluvia_probabilidad_umbral=80)
    comprobar(ciclo(c)["resultado"] == "completado", "con el umbral al 80 %, 6 h al 75 % ya no aplazan")
    c, hass = con_prevision(horaria(75), lluvia_probabilidad_umbral=75)
    comprobar(ciclo(c)["resultado"] == "aplazado_lluvia", "con el umbral al 75 %, sí")

    diaria = {"weather.aemet": {"forecast": [{"precipitation_probability": 80},
                                             {"precipitation_probability": 0}]}}
    c, hass = con_prevision(diaria, forecast_tipo="daily")
    r = ciclo(c)
    comprobar(r["resultado"] == "aplazado_lluvia" and r.get("horas_lluvia_probable") == 24,
              "con previsión diaria, un día al 80 % cuenta como 24 h probables")

    # 6d. Saltar el próximo riego. Hasta v0.4.0 el servicio marcaba «ya
    # aplazado», que el ciclo lee como «regar pase lo que pase»: regaba igual.
    def programado(c):
        publicados.clear()
        with patch.object(mod.mqtt, "async_publish", side_effect=fake_publish):
            return asyncio.run(c.ejecutar_ciclo(programado=True))

    c, hass = construir()
    c._estado["et0_acumulada"] = 3.10
    asyncio.run(c.set_saltar_proximo(True))
    r = programado(c)
    comprobar(r["resultado"] == "saltado" and not publicados,
              "con «Saltar el próximo riego» el ciclo programado no riega")
    comprobar(casi(c.deficit("frutales"), 2.2, 0.01),
              f"el déficit del periodo se suma y se conserva: {c.deficit('frutales')} mm")
    comprobar(not c._estado["saltar_proximo"], "el interruptor se apaga solo tras ese ciclo")
    comprobar(not c._estado["aplazado_lluvia"], "saltar no se hace pasar por un aplazamiento por lluvia")
    avisos = [ll.args[2]["message"] for ll in hass.services.async_call.call_args_list
              if ll.args[:2] == ("notify", "send_message")]
    comprobar(bool(avisos) and "saltado" in avisos[-1], "se avisa del salto")
    r = programado(c)
    comprobar(r["resultado"] == "completado" and bool(publicados), "el ciclo siguiente riega")

    c, hass = construir()
    c._estado["et0_acumulada"] = 3.10
    asyncio.run(c.set_saltar_proximo(True))
    publicados.clear()
    with patch.object(mod.mqtt, "async_publish", side_effect=fake_publish):
        r = asyncio.run(c.ejecutar_ciclo())  # a mano
    comprobar(r["resultado"] == "completado" and c._estado["saltar_proximo"],
              "un ciclo lanzado a mano riega y deja el salto pendiente para el programado")

    # 6d bis. En un día en que nadie llega al umbral no se gasta nada (§7.35)
    c, hass = con_prevision(horaria(75, mm=1.0))
    c._estado["et0_acumulada"] = 0.5
    asyncio.run(c.set_saltar_proximo(True))
    r = programado(c)
    comprobar(r["resultado"] == "completado" and not publicados and c._estado["saltar_proximo"],
              "si no tocaba regar, «Saltar el próximo riego» sigue pendiente")
    comprobar(not c._estado["aplazado_lluvia"] and r.get("lluvia_prevista") == 6.0,
              "ni se gasta el aplazamiento, y la previsión queda en el resumen")
    c._estado["et0_acumulada"] = 3.10
    comprobar(programado(c)["resultado"] == "saltado", "se salta cuando de verdad tocaba")
    c._estado["et0_acumulada"] = 0.1
    comprobar(programado(c)["resultado"] == "aplazado_lluvia", "y al siguiente aún puede aplazar por lluvia")
    c, hass = construir()
    c._estado["et0_acumulada"] = 0.5
    hass.states.set("sensor.temp", -3.0)
    r = programado(c)
    comprobar(r["resultado"] == "completado" and not ultimo_aviso(hass), "sin riego que posponer no se avisa de helada")

    # Una fuente sin probabilidad se dice una vez, no en cada ciclo
    solo_mm = {"weather.aemet": {"forecast": [{"precipitation": 0.0}] * 48}}
    c, hass = con_prevision(solo_mm)
    with patch.object(mod._LOGGER, "warning") as aviso_log:
        ciclo(c); ciclo(c)
    dichos = [x for x in aviso_log.call_args_list if "no da probabilidad" in x.args[0]]
    comprobar(len(dichos) == 1, f"previsión sin probabilidad: un aviso en el registro ({len(dichos)})")

    comprobar(str(c._acotar_deficit("frutales", -0.001)) == "0.0", "el déficit no sale como -0.0")

    # 6e. Ajustes tocados con los antiguos number (hasta v0.4): pasan a la
    # configuración al arrancar, para que quitar los controles no cambie en
    # silencio la dosis. Lo que no se tocó se queda como estaba.
    c, hass = construir()
    entrada = c.entry
    hass.config_entries.async_update_entry = MagicMock(
        side_effect=lambda e, options: setattr(e, "options", options)
    )
    c.runtime("frutales").update({"m2": 150.0, "factor": 0.9, "umbral": None})
    c.runtime("aptenia")["habilitada"] = False
    comprobar(c._migrar_ajustes_de_zona(), "hay ajustes que migrar")
    frutales = next(z for z in entrada.options["zonas"] if z["id"] == "frutales")
    aptenia = next(z for z in entrada.options["zonas"] if z["id"] == "aptenia")
    comprobar(frutales["m2"] == 150.0 and frutales["factor"] == 0.9 and frutales["umbral"] == 0.5,
              "la superficie y el coeficiente tocados pasan a la configuración; el umbral no")
    comprobar(aptenia == next(z for z in ZONAS if z["id"] == "aptenia"),
              "una zona sin ajustes tocados queda igual")
    comprobar(not any(k in c.runtime("frutales") for k in ("m2", "factor", "umbral")),
              "el almacén ya no guarda ajustes de zona")
    comprobar(c.runtime("aptenia").get("habilitada") is False and not c.habilitada("aptenia"),
              "el interruptor de zona habilitada sigue en el almacén")
    c.runtime("frutales")["deficit"] = 2.0
    comprobar(c.volumen_objetivo("frutales") == 300, "la dosis usa la superficie migrada: 2 mm × 150 m² = 300 L")
    comprobar(not c._migrar_ajustes_de_zona(), "la migración solo ocurre una vez")

    # 7. Hora de inicio: terminar al amanecer
    c, hass = construir()
    for z in ZONAS:
        c.runtime(z["id"])["deficit"] = 2.2
    amanecer = datetime(2026, 9, 14, 5, 50, tzinfo=timezone.utc)
    inicio = c._hora_inicio(amanecer)
    minutos = (amanecer - inicio).total_seconds() / 60
    # Frutales: 2.2 × 140 = 308 L a 289 L/h = 64 min, + 15 de margen
    comprobar(75 <= minutos <= 85, f"arranque {minutos:.0f} min antes del amanecer (esperado ~79)")

    c, hass = construir()  # sin déficit no hay riego: ventana mínima
    inicio = c._hora_inicio(amanecer)
    comprobar((amanecer - inicio).total_seconds() / 60 <= 21,
              "sin nada que regar, el ciclo se pega al amanecer")

    # 8. No se programa un segundo ciclo para el mismo amanecer
    c, hass = construir()
    c._estado["ultimo_ciclo_programado"] = datetime(2026, 9, 14, 4, 30, tzinfo=timezone.utc).isoformat()
    with patch.object(mod, "get_astral_event_next", return_value=amanecer), \
         patch.object(mod, "async_track_point_in_utc_time") as track, \
         patch.object(mod.dt_util, "utcnow",
                      return_value=datetime(2026, 9, 14, 4, 35, tzinfo=timezone.utc)):
        c._planificar()
    comprobar(c._proximo is not None and c._proximo > amanecer,
              "tras regar, el próximo ciclo estimado ya es el del amanecer siguiente")

    # 8a. Hora fija: una vez al día, por reloj (§7.35)
    def proximo_fijo(hora, ahora, hecho=None):
        c, hass = construir(modo_inicio="hora_fija", hora_fija_valor=hora)
        c._estado["ultimo_ciclo_programado"] = hecho.isoformat() if hecho else None
        salida = amanecer if ahora < amanecer else amanecer + timedelta(days=1)
        with patch.object(mod, "get_astral_event_next", return_value=salida), \
             patch.object(mod, "async_track_point_in_utc_time") as track, \
             patch.object(mod.dt_util, "utcnow", return_value=ahora):
            c._planificar()
        comprobar(track.call_args_list[0].args[2] == c._proximo, f"(hora fija {hora}: programado)")
        return c._proximo

    def utc(dia, h, m=0):
        return datetime(2026, 9, dia, h, m, tzinfo=timezone.utc)

    def fija(dia, h, m=0):  # hora local → UTC
        return mod.dt_util.as_utc(datetime(2026, 9, dia, h, m, tzinfo=mod.dt_util.get_default_time_zone()))

    hecho = fija(14, 10, 30)
    comprobar(proximo_fijo("10:30:00", hecho + timedelta(minutes=1), hecho) == fija(15, 10, 30),
              "hora fija tras el amanecer: al acabar, el siguiente es mañana, no dentro de un minuto")
    comprobar(proximo_fijo("20:00:00", fija(14, 15), fija(13, 20)) == fija(14, 20),
              "hora fija muy anterior al amanecer: a su hora, no 8 h antes del amanecer")
    ahora = fija(14, 2)
    comprobar(proximo_fijo("20:00:00", ahora, fija(12, 20)) == ahora + timedelta(minutes=1),
              "si se perdió por estar parado y aún es de noche, se recupera")
    ahora = fija(14, 13)
    comprobar(proximo_fijo("10:30:00", ahora, fija(13, 10, 30)) == fija(15, 10, 30), "a pleno sol, no")

    # 8b. Un ciclo lanzado a mano NO marca el amanecer como cumplido
    c, hass = construir()
    c._estado["et0_acumulada"] = 3.10
    with patch.object(mod.mqtt, "async_publish", side_effect=fake_publish):
        asyncio.run(c.ejecutar_ciclo())          # manual: programado=False
    with patch.object(mod, "get_astral_event_next", return_value=amanecer), \
         patch.object(mod, "async_track_point_in_utc_time"), \
         patch.object(mod.dt_util, "utcnow",
                      return_value=datetime(2026, 9, 13, 20, 0, tzinfo=timezone.utc)):
        c._planificar()
    comprobar(c._proximo is not None,
              "un ciclo manual no cancela el ciclo programado del amanecer")

    # 10. Recargar la entrada con un ciclo en curso (§7.29). Hasta v0.6.0 el
    # ciclo viejo seguía vivo tras la recarga: publicaba en MQTT y guardaba en
    # el mismo almacén que el coordinador nuevo.
    async def recargar_durmiendo():
        c, hass = construir(desfase_zonas=60)
        c._estado["et0_acumulada"] = 3.10
        c._planificar = MagicMock()
        dormido = asyncio.Event()

        async def dormir(_segundos):
            dormido.set()
            await asyncio.sleep(3600)

        c._dormir = dormir
        publicados.clear()
        with patch.object(mod.mqtt, "async_publish", side_effect=fake_publish):
            disparo = asyncio.create_task(c._disparar_ciclo(None))
            await asyncio.wait_for(dormido.wait(), 5)
            await asyncio.wait_for(c.async_parar(), 5)
            await asyncio.wait_for(disparo, 5)
            despues = await c.ejecutar_ciclo()
        return c, despues

    c, despues = asyncio.run(recargar_durmiendo())
    comprobar([t for t, _ in publicados] == ["z2m/Frutales/set"],
              f"al recargar entre zonas no se publica nada más: {[t for t, _ in publicados]}")
    comprobar(c._tarea_ciclo is None and not c._ciclo_en_curso, "la tarea del ciclo ha terminado")
    guardado = c._store.async_save.call_args.args[0]
    comprobar(casi(guardado["zonas"]["frutales"]["deficit"], 0.0, 0.01)
              and guardado["zonas"]["frutales"]["litros_hoy"] == 308.0
              and "frutales" in guardado["entregas"],
              "lo último guardado lleva Frutales regada y su entrega pendiente de comprobar")
    comprobar(casi(guardado["zonas"]["aptenia"]["deficit"], 1.71, 0.01),
              "Aptenia, sin regar, conserva su déficit para el coordinador nuevo")
    comprobar(guardado.get("ultimo_ciclo_programado") is None,
              "el amanecer no queda cumplido: si aún es de noche, el ciclo se repite y riega lo que falta")
    comprobar(not c._planificar.called, "el coordinador parado no vuelve a planificar")
    comprobar(despues == {"resultado": "cancelado"} and len(publicados) == 1,
              "un coordinador parado ya no ejecuta ciclos")

    # 10b. Recargar justo mientras se publica: el envío y su apunte terminan
    async def recargar_publicando():
        c, hass = construir()
        c._estado["et0_acumulada"] = 3.10
        en_envio, soltar = asyncio.Event(), asyncio.Event()

        async def publicar_lento(hass_, topic, payload, **kw):
            en_envio.set()
            await soltar.wait()
            publicados.append((topic, json.loads(payload)))

        publicados.clear()
        with patch.object(mod.mqtt, "async_publish", side_effect=publicar_lento):
            ciclo = asyncio.create_task(c.ejecutar_ciclo())
            await asyncio.wait_for(en_envio.wait(), 5)
            parar = asyncio.create_task(c.async_parar())
            await asyncio.sleep(0.05)
            esperando = not parar.done()
            soltar.set()
            await asyncio.wait_for(parar, 5)
            resultado = await asyncio.wait_for(ciclo, 5)
        return c, esperando, resultado

    c, esperando, resultado = asyncio.run(recargar_publicando())
    comprobar(esperando, "async_parar espera a que termine el envío que estaba saliendo")
    comprobar(resultado["resultado"] == "cancelado", "quien lanzó el ciclo recibe «cancelado»")
    comprobar(len(publicados) == 1 and casi(c.deficit("frutales"), 0.0, 0.01)
              and "frutales" in c._estado["entregas"],
              "la orden que salió queda apuntada: déficit descontado y entrega pendiente")
    comprobar(c.deficit("aptenia") > 1.0, "la zona siguiente no se riega ni se descuenta")

    # 11. Si MQTT falla, esa zona conserva el déficit y el ciclo sigue
    from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

    async def publish_falla_frutales(hass_, topic, payload, **kw):
        if "Frutales" in topic:
            raise HomeAssistantError("MQTT no conectado")
        publicados.append((topic, json.loads(payload)))

    c, hass = construir()
    c._estado["et0_acumulada"] = 3.10
    publicados.clear()
    with patch.object(mod.mqtt, "async_publish", side_effect=publish_falla_frutales):
        r = asyncio.run(c.ejecutar_ciclo())
    comprobar(r["zonas"]["frutales"]["resultado"] == "error_envio"
              and casi(c.deficit("frutales"), 2.2, 0.01)
              and "frutales" not in c._estado["entregas"]
              and "frutales" not in c._estado["cierres"],
              "si no se puede publicar, Frutales conserva los 2.2 mm y no queda nada pendiente")
    comprobar([t for t, _ in publicados] == ["z2m/Aptenia/set"], "la zona siguiente se riega igual")
    comprobar(any("no se pudo enviar" in a for a in avisos_de(hass)), "se avisa del envío fallido")

    # 12. Riego anterior aún abierto al empezar un ciclo: se cierra con lo que
    # lleve antes de que la orden nueva ponga a 0 el volumen de la válvula.
    c, hass = regar_frutales()
    c._estado["entregas"]["frutales"]["caudal_visto"] = True
    hass.states.set("sensor.f_caudal", 280.0)
    hass.states.set("sensor.f_volumen", 200)
    c._estado["et0_acumulada"] = 3.10
    publicados.clear()
    with patch.object(mod.mqtt, "async_publish", side_effect=fake_publish):
        asyncio.run(c.ejecutar_ciclo())
    rt = c.runtime("frutales")
    comprobar(rt["litros_temporada"] == 200.0,
              f"los 200 L que ya había dado suman a la temporada ({rt['litros_temporada']})")
    comprobar(c._estado["entregas"]["frutales"]["prorrogas"] == 0,
              "la entrega pendiente es la nueva, no la anterior prorrogada")
    comprobar(casi(c.deficit("frutales"), 108 / 140, 0.01),
              f"los 108 L que no llegó a dar vuelven al déficit ({c.deficit('frutales')} mm)")

    # 13. Previsión no disponible: aviso de una línea, sin llamar al servicio
    c, hass = construir(weather_entity="weather.aemet")
    hass.states.set("weather.aemet", "unavailable")
    c._estado["et0_acumulada"] = 3.10
    with patch.object(mod.mqtt, "async_publish", side_effect=fake_publish), \
         patch.object(mod._LOGGER, "warning") as aviso:
        r = asyncio.run(c.ejecutar_ciclo())
    llamadas = [ll.args[:2] for ll in hass.services.async_call.call_args_list]
    comprobar(("weather", "get_forecasts") not in llamadas and r["resultado"] == "completado",
              "con la previsión en unavailable no se consulta y se riega igual")
    comprobar(any("no está disponible" in ll.args[0] and "exc_info" not in ll.kwargs
                  for ll in aviso.call_args_list),
              "el aviso es de una línea, sin traza")

    # 14. Unidades leídas de unit_of_measurement
    def et0_con(**sensores):
        c, hass = construir(sensor_viento="sensor.v", sensor_presion="sensor.p")
        hass.states.set("sensor.rad", 325.15)
        for eid, (valor, unidad) in sensores.items():
            hass.states.set(eid, valor, {"unit_of_measurement": unidad} if unidad else {})
        return c, c._et0_instantanea()

    base = et0_con(**{"sensor.v": (3.6, "km/h"), "sensor.p": (1003.4, "hPa")})[1].et0
    for etiqueta, sensores in (
        ("viento en m/s", {"sensor.v": (1.0, "m/s"), "sensor.p": (1003.4, "hPa")}),
        ("viento sin unidad (km/h, como siempre)", {"sensor.v": (3.6, None), "sensor.p": (1003.4, "hPa")}),
        ("presión en kPa", {"sensor.v": (3.6, "km/h"), "sensor.p": (100.34, "kPa")}),
        ("presión en inHg", {"sensor.v": (3.6, "km/h"), "sensor.p": (29.6302, "inHg")}),
        ("temperatura en °F", {"sensor.v": (3.6, "km/h"), "sensor.p": (1003.4, "hPa"),
                               "sensor.temp": (71.6, "°F")}),
    ):
        otro = et0_con(**sensores)[1].et0
        comprobar(casi(base, otro, 1e-4), f"{etiqueta}: misma ET₀ ({otro:.5f} vs {base:.5f})")

    # Viento caído: como sin anemómetro, y el aviso sale una vez, no cada minuto
    c, hass = construir(sensor_presion="sensor.p")
    hass.states.set("sensor.rad", 325.15)
    hass.states.set("sensor.p", 1003.4, {"unit_of_measurement": "hPa"})
    sin_sensor = c._et0_instantanea().et0
    c.entry.data["sensor_viento"] = "sensor.v"
    hass.states.set("sensor.v", "unavailable", {"unit_of_measurement": "km/h"})
    with patch.object(mod._LOGGER, "warning") as aviso:
        caido = [c._et0_instantanea().et0 for _ in range(3)][-1]
    comprobar(casi(caido, sin_sensor, 1e-4), "con el viento en unavailable se calcula como sin anemómetro")
    comprobar(aviso.call_count == 1, f"y se avisa una sola vez ({aviso.call_count})")
    c, _ = et0_con(**{"sensor.v": (5, "furlongs/fortnight"), "sensor.p": (1003.4, "hPa")})
    comprobar(c._et0_instantanea() is not None, "una unidad desconocida no tumba el cálculo")

    # 15. Huecos de más de 3 h: se descartan y se avisa
    c, hass = construir()
    hass.states.set("sensor.rad", 325.15)
    c._estado["et0_previa"] = 0.2
    c._estado["ultima_integracion"] = (mod.dt_util.utcnow() - timedelta(hours=5)).isoformat()
    with patch.object(mod._LOGGER, "warning") as aviso:
        c._integrar_et0()
    comprobar(c._estado["et0_acumulada"] == 0.0 and aviso.called,
              "un hueco de 5 h no se integra y queda un aviso en el registro")

    # 16. El tick guarda en diferido; los hitos del ciclo, en el acto
    c, hass = construir()
    asyncio.run(c._tick(None))
    comprobar(c._store.async_delay_save.called and not c._store.async_save.called,
              "el tick de cada minuto no escribe en disco en el acto")

    # 17. Dos ciclos el mismo día con el sensor de 24 h: la lluvia se resta una vez
    c, hass = construir()
    hass.states.set("sensor.lluvia", 5.59)
    c._estado["et0_acumulada"] = 3.10
    with patch.object(mod.mqtt, "async_publish", side_effect=fake_publish):
        primero = asyncio.run(c.ejecutar_ciclo())
        c._estado["et0_acumulada"] = 3.10
        segundo = asyncio.run(c.ejecutar_ciclo())
    comprobar(primero["lluvia_efectiva"] == 5.59 and segundo["lluvia_efectiva"] == 0.0,
              f"el segundo ciclo no vuelve a restar la misma lluvia "
              f"({primero['lluvia_efectiva']} y {segundo['lluvia_efectiva']} mm)")
    hass.states.set("sensor.lluvia", 8.59)
    comprobar(c._lluvia_periodo() == (3.0, "24 h"), "sí cuenta lo que llueve después del ciclo")

    # 18. Zonas borradas: su estado sale del almacén al arrancar
    c, hass = construir()
    c.runtime("cipreses").update({"deficit": 3.0, "litros_temporada": 900.0})
    c._estado["entregas"]["cipreses"] = {"pedidos": 100.0}
    c._estado["cierres"]["cipreses"] = {"pedidos": 100}
    comprobar(c._olvidar_zonas_borradas() and "cipreses" not in c._estado["zonas"]
              and "cipreses" not in c._estado["entregas"]
              and "cipreses" not in c._estado["cierres"],
              "el déficit, los litros, la entrega y el cierre de una zona borrada se olvidan")
    comprobar(set(c._estado["zonas"]) == {"frutales", "aptenia"}, "las demás zonas siguen")

    # 19. Errores de servicio que ve el usuario: ServiceValidationError
    c, hass = construir()
    try:
        asyncio.run(c.regar_zona("no_existe", 10))
        lanzado = None
    except Exception as err:  # noqa: BLE001
        lanzado = err
    comprobar(isinstance(lanzado, ServiceValidationError), f"zona desconocida → ServiceValidationError ({lanzado!r})")

    # 9. Volumen 0 si la zona está deshabilitada o no llega al umbral
    c, hass = construir()
    c.runtime("frutales")["deficit"] = 0.3
    comprobar(c.volumen_objetivo("frutales") == 0, "déficit por debajo del umbral → 0 L")
    c.runtime("frutales")["deficit"] = 2.0
    c.runtime("frutales")["habilitada"] = False
    comprobar(c.volumen_objetivo("frutales") == 0, "zona deshabilitada → 0 L")

    # 20. Reserva de suelo (§7.30): tras una lluvia grande el déficit baja de 0
    # hasta -reserva, y los días siguientes la ET₀ se cubre con esa agua en vez
    # de regar. Sin reserva (Aptenia) todo sigue como antes: se recorta a 0.
    c, hass = construir(zonas=[{**ZONAS[0], "reserva": 10.0}, ZONAS[1]])
    c._estado["et0_acumulada"] = 2.0
    hass.states.set("sensor.lluvia", 13.0)
    publicados.clear()
    with patch.object(mod.mqtt, "async_publish", side_effect=fake_publish), \
         patch.object(mod, "get_astral_event_next",
                      return_value=datetime(2026, 9, 14, 5, 50, tzinfo=timezone.utc)):
        asyncio.run(c.ejecutar_ciclo())
    comprobar(not publicados, "con 13 mm de lluvia no riega ninguna zona")
    comprobar(casi(c.deficit("frutales"), -10.0, 0.01),
              f"Frutales guarda la reserva: {c.deficit('frutales')} mm (esperado -10: 1.42 - 13 recortado)")
    comprobar(casi(c.deficit("aptenia"), 0.0, 0.01),
              f"Aptenia, sin reserva, se queda en 0 como antes ({c.deficit('aptenia')} mm)")
    comprobar(c.volumen_objetivo("frutales") == 0 and c.volumen_objetivo("aptenia") == 0,
              "con el suelo lleno no hay volumen objetivo")
    comprobar(c._deficit_proyectado("frutales") == -10.0 and c._deficit_proyectado("aptenia") == 0.0,
              "la proyección respeta el mismo suelo que el balance")
    # Al día siguiente, 3 mm de ET₀ (2.13 mm de ETc) salen de la reserva: sin riego.
    hass.states.set("sensor.lluvia", 0.0)
    c._estado["et0_acumulada"] = 3.0
    publicados.clear()
    with patch.object(mod.mqtt, "async_publish", side_effect=fake_publish), \
         patch.object(mod, "get_astral_event_next",
                      return_value=datetime(2026, 9, 15, 5, 50, tzinfo=timezone.utc)):
        asyncio.run(c.ejecutar_ciclo())
    comprobar([t for t, _ in publicados] == ["z2m/Aptenia/set"],
              f"solo riega Aptenia, que no tiene reserva: {[t for t, _ in publicados]}")
    comprobar(casi(c.deficit("frutales"), -7.87, 0.01),
              f"la ETc de Frutales sale de la reserva sin regar: {c.deficit('frutales')} mm (esperado -7.87)")
    aptenia = next(p for t, p in publicados if "Aptenia" in t)
    comprobar(aptenia["cyclic_quantitative_irrigation"]["irrigation_capacity"] == 132
              and casi(c.deficit("aptenia"), 0.0, 0.01),
              "Aptenia riega sus 3 × 0.55 × 80 = 132 L y vuelve a 0, como siempre")
    # ajustar_deficit respeta el mismo suelo: ni por debajo de -reserva ni de 0 sin ella
    asyncio.run(c.ajustar_deficit("frutales", -50.0, False))
    asyncio.run(c.ajustar_deficit("aptenia", -5.0, False))
    comprobar(casi(c.deficit("frutales"), -10.0, 0.01) and casi(c.deficit("aptenia"), 0.0, 0.01),
              f"ajustar_deficit se acota a -reserva / 0: {c.deficit('frutales')} / {c.deficit('aptenia')}")
    comprobar(c.reserva("frutales") == 10.0 and c.reserva("aptenia") == 0.0,
              "la reserva se lee de la zona y vale 0 si no está configurada")

    # 21. Cierre de seguridad (§7.32): si la válvula no cierra al llegar a la
    # dosis, se le manda cerrar. Los márgenes salen de riegos reales: el agua
    # para un par de segundos después de la dosis y el contador avanza un litro
    # cada ~12 s.
    def vigilar(agua, minutos, previo=0, falla_mqtt=False, ciclo=False):
        """Manda 308 L a Frutales y pasa el tiempo minuto a minuto.

        `agua(m, cortes)` da el caudal y el contador que ve Home Assistant en
        el minuto m; `cortes` son los minutos en que se ha mandado cerrar. A
        300 L/h (5 L por minuto) la dosis se cumple en el minuto 62.
        """
        c, hass = construir()
        hass.states.set("sensor.f_volumen", previo)
        inicio = datetime(2026, 9, 14, 4, 0, tzinfo=timezone.utc)
        ahora = [0]
        cortes: list[int] = []

        async def publicar(_hass, topic, payload, **kw):
            if json.loads(payload) == {"state": "OFF"} and topic == "z2m/Frutales/set":
                cortes.append(ahora[0])
                if falla_mqtt:
                    raise HomeAssistantError("MQTT no responde")

        async def correr():
            if ciclo:
                c._estado["et0_acumulada"] = 3.10
                await c.ejecutar_ciclo()
            else:
                await c.regar_zona("frutales", 308)
            for ahora[0] in range(1, minutos + 1):
                caudal, volumen = agua(ahora[0], cortes)
                hass.states.set("sensor.f_caudal", caudal)
                hass.states.set("sensor.f_volumen", volumen)
                await c._vigilar_cierres()

        with patch.object(mod.mqtt, "async_publish", side_effect=publicar), \
             patch.object(mod.dt_util, "utcnow",
                          side_effect=lambda: inicio + timedelta(minutes=ahora[0])), \
             patch.object(mod, "get_astral_event_next", return_value=inicio + timedelta(hours=2)):
            asyncio.run(correr())
        return c, hass, cortes, [a for a in avisos_de(hass) if a[0] in "🚨✅"]

    def normal(m, _cortes):
        # El primer minuto el contador tiene aún los 463 L del riego anterior.
        return (0, 463) if m == 1 else (300, 5 * m) if m < 62 else (0, 308)

    c, hass, cortes, avisos = vigilar(normal, 70, previo=463)
    comprobar(not cortes and not avisos and not c._estado["cierres"],
              "un riego normal acaba sin orden de cerrar, sin avisos y sin nada pendiente")

    def contador_viejo(m, _cortes):
        # Había un riego a mano en marcha: aún suma un litro antes de ponerse a 0.
        return (300, 464) if m == 1 else normal(m, None)

    _c, _hass, cortes, _avisos = vigilar(contador_viejo, 70, previo=463)
    comprobar(not cortes, "lo que marcaba el contador antes de ponerse a 0 no cuenta como dosis dada")

    def abierta(m, cortes):
        return (0, 463) if m == 1 else (300, 5 * m) if not cortes else (0, 5 * cortes[0])

    c, hass, cortes, avisos = vigilar(abierta, 80, previo=463)
    comprobar(cortes == [67], f"si no cierra, se le manda cerrar a los 5 min de la dosis: {cortes}")
    comprobar(len(avisos) == 2 and "335 L de los 308" in avisos[0] and "ya no pasa agua" in avisos[1],
              f"avisa de que no ha cerrado y de que ya no pasa agua: {avisos}")
    comprobar(not c._estado["cierres"], "al parar el agua deja de vigilarla")
    eventos = [ll.args[1] for ll in hass.bus.async_fire.call_args_list
               if ll.args[1].get("tipo") == "valvula_no_cierra"]
    comprobar(eventos == [{"tipo": "valvula_no_cierra", "zona": "frutales", "pedidos": 308,
                           "entregados": 335.0, "ordenes": 1}],
              f"dispara riego_evento con lo que ha pasado: {eventos}")

    _c, _hass, cortes, avisos = vigilar(lambda m, _: (300, 5 * m), 210)
    comprobar([b - a for a, b in zip(cortes, cortes[1:])] == [5, 10, 15, 20, 25, 30, 30],
              f"si no obedece, insiste cada vez más espaciado: {cortes}")
    comprobar(len(avisos) == 2 and "Cierra la llave de paso" in avisos[1],
              "pide cerrar la llave de paso una sola vez")

    _c, _hass, cortes, avisos = vigilar(lambda m, _: (300, 5 * m), 72, falla_mqtt=True)
    comprobar(cortes == [67, 72] and "No he podido mandarle cerrar" in avisos[0],
              f"si MQTT falla lo dice y lo vuelve a intentar: {cortes}")

    def parado(m, cortes):
        return (0 if cortes else 300, min(5 * m, 120))

    c, hass, cortes, avisos = vigilar(parado, 100, ciclo=True)
    comprobar(cortes == [96] and "su contador no se mueve de 120 L (pedidos: 308)" in avisos[0],
              f"con el contador parado manda el tiempo, 1,5 veces lo que debía durar: {cortes} {avisos}")
    c._estado["entregas"]["frutales"]["caudal_visto"] = True
    asyncio.run(c._comprobar_entrega("frutales"))
    comprobar(casi(c.deficit("frutales"), 0.0, 0.01),
              "y no se devuelve al déficit lo que el contador dejó de contar")

    # La válvula cierra a su hora, pero se pierde su último mensaje de caudal.
    _c, _hass, cortes, avisos = vigilar(lambda m, _: (300, min(5 * m, 308)), 80)
    comprobar(cortes[0] == 67 and "no se mueve de 308 L" in avisos[0] and "congelado" in avisos[1],
              f"si solo lo dice el caudal, cierra por si acaso y el aviso lo cuenta: {avisos}")

    _c, _hass, cortes, _avisos = vigilar(lambda m, _: (100, 1.6 * m) if m < 193 else (0, 308), 200)
    comprobar(not cortes, "un riego a un tercio de caudal no se corta mientras el contador avance")

    def hilo(m, cortes):
        # Cierra a medias: menos de 100 L/h sale como caudal 0.
        return (300, 5 * m) if m < 62 else (0, 308 + (m if not cortes else cortes[0]) - 62)

    _c, _hass, cortes, _avisos = vigilar(hilo, 80)
    comprobar(cortes == [67], f"un hilo de agua que el caudal no ve también cuenta: {cortes}")

    def sin_lectura(m, _cortes):
        return (300, 5 * m) if m < 30 else ("unavailable", "unavailable") if m < 200 else (0, 308)

    c, _hass, cortes, _avisos = vigilar(sin_lectura, 199)
    comprobar(not cortes and "frutales" in c._estado["cierres"],
              "sin lecturas no manda nada ni la da por cerrada")
    c, _hass, cortes, _avisos = vigilar(sin_lectura, 205)
    comprobar(not cortes and not c._estado["cierres"], "al volver las lecturas ve que cerró")

    def sin_agua(m, _cortes):
        return (300, 5 * m) if m < 30 else (0, 145)

    c, _hass, _cortes, _avisos = vigilar(sin_agua, 60)
    comprobar("frutales" in c._estado["cierres"],
              "si falta el agua a media dosis sigue vigilando: puede volver")
    c, _hass, _cortes, _avisos = vigilar(sin_agua, 70)
    comprobar(not c._estado["cierres"], "hasta que la válvula se cierra sola a los 30 min")

    def a_mano(m, _cortes):
        return normal(m, None) if m < 75 else (300, 308 + 5 * (m - 75))

    _c, _hass, cortes, _avisos = vigilar(a_mano, 200)
    comprobar(not cortes, "una válvula que se abre a mano después no se toca")

    c, hass = regar_frutales()
    comprobar(c._estado["cierres"]["frutales"]["pedidos"] == 308 and "aptenia" not in c._estado["cierres"],
              "el ciclo también apunta el cierre; una zona sin sensores de la válvula, no")
    c, hass = construir(simulacion=True)
    asyncio.run(c.regar_zona("frutales", 308))
    comprobar(not c._estado["cierres"], "en simulación no hay nada que cerrar")

    # Al arrancar sigue con lo que quedó pendiente, y cada minuto lo mira.
    c, hass = construir()
    pendiente = {"pedidos": 308, "enviada": "2026-09-14T04:00:00+00:00", "ordenes": 1,
                 "agua_desde": "2026-09-14T04:01:00+00:00", "dosis_desde": "2026-09-14T05:02:00+00:00"}
    c._store.async_load = AsyncMock(return_value={"cierres": {"frutales": dict(pendiente)}})
    c._retomar_comprobaciones = c._suscribir_entregas = c._planificar = MagicMock()
    with patch.object(mod, "async_track_time_interval") as cada:
        asyncio.run(c.async_iniciar())
    comprobar(c._estado["cierres"]["frutales"] == {**pendiente, "agua_desde": None, "dosis_desde": None},
              "tras un reinicio sigue pendiente y las cuentas de tiempo empiezan de nuevo")
    comprobar(c._al_vigilar_cierres in [ll.args[1] for ll in cada.call_args_list],
              "la vigilancia corre con su propio temporizador")


def test_estacion_sin_datos() -> None:
    """La estación calla: se riega con la media de los últimos días y se avisa (§7.33)."""
    print("\nEstación sin datos")
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock, patch

    from custom_components.riego import coordinator as mod

    def nuevo(perfil=None):
        c = mod.RiegoCoordinator.__new__(mod.RiegoCoordinator)
        c._estado = {"et0_acumulada": 0.0, "et0_previa": 0.0, "ultima_integracion": None,
                     "et0_perfil": perfil if perfil is not None else {}, "estacion_avisada": False}
        c._muda_desde = None
        c._integrar_lluvia = c._guardar_diferido = MagicMock()
        c.async_refresh, c._guardar, c._avisar = AsyncMock(), AsyncMock(), AsyncMock()
        return c

    async def pasar(c, desde, minutos, et0):
        """Los ticks de cada minuto; `et0` da mm/h según la hora, o None sin datos."""
        for m in range(minutos):
            t = desde + timedelta(minutes=m)
            valor = et0(t)
            c._et0_instantanea = lambda v=valor: None if v is None else SimpleNamespace(et0=v)
            with patch.object(mod.dt_util, "utcnow", return_value=t):
                await c._tick(t)
        return desde + timedelta(minutes=minutos)

    dia = 24 * 60
    sol = lambda t: 0.5 if 8 <= mod.dt_util.as_local(t).hour < 20 else 0.0  # 6 mm al día
    muda = lambda _t: None

    async def principal():
        c = nuevo()
        t = await pasar(c, datetime(2026, 7, 1, tzinfo=timezone.utc), 3 * dia, sol)
        comprobar(casi(c._estado["et0_acumulada"], 18.0, 0.05) and len(c._estado["et0_perfil"]) == 24,
                  f"con la estación viva suma lo de siempre ({c._estado['et0_acumulada']:.2f} mm en 3 días) "
                  "y aprende la media de cada hora")
        c._avisar.assert_not_awaited()
        antes = c._estado["et0_acumulada"]
        t = await pasar(c, t, 2 * dia, muda)
        estimado = c._estado["et0_acumulada"] - antes
        comprobar(11.0 < estimado <= 12.05, f"dos días muda cuentan como dos días normales ({estimado:.2f} de 12 mm)")
        comprobar(c._avisar.await_count == 1 and "media de los últimos días" in c._avisar.await_args.args[0],
                  "y se avisa una sola vez, diciendo cómo se calcula")
        perfil = {k: list(v) for k, v in c._estado["et0_perfil"].items()}
        t = await pasar(c, t, 1, sol)
        comprobar(c._avisar.await_count == 2 and "vuelve a dar datos" in c._avisar.await_args.args[0],
                  "al volver también se avisa")
        comprobar(all(casi(perfil[k][0], c._estado["et0_perfil"][k][0], 0.01) for k in perfil),
                  "lo estimado no entra en la media")
        await pasar(c, t, 2 * 60, muda)
        comprobar(c._avisar.await_count == 2, "un corte de dos horas no avisa")

        # Home Assistant parado 10 h: el mismo relleno, sin aviso
        c = nuevo({str(h): [0.2, 5.0] for h in range(24)})
        inicio = datetime(2026, 7, 5, 8, 0, tzinfo=timezone.utc)
        c._estado["ultima_integracion"] = (inicio - timedelta(hours=10)).isoformat()
        await pasar(c, inicio, 1, sol)
        comprobar(casi(c._estado["et0_acumulada"], 2.0, 1e-6), "diez horas con Home Assistant parado también se rellenan")
        c._avisar.assert_not_awaited()

        # Meses parado: como mucho una semana
        c = nuevo({str(h): [0.2, 5.0] for h in range(24)})
        c._estado["ultima_integracion"] = (inicio - timedelta(days=60)).isoformat()
        await pasar(c, inicio, 1, sol)
        comprobar(casi(c._estado["et0_acumulada"], 0.2 * 24 * 7, 1e-6), "un hueco de meses cuenta como mucho una semana")

        # Recién instalada: sin media no se inventa nada, pero se avisa
        c = nuevo({"8": [0.5, 1.0]})
        t = await pasar(c, inicio, 1, sol)
        await pasar(c, t, 5 * 60, muda)
        comprobar(c._estado["et0_acumulada"] == 0.0 and c._avisar.await_count == 1
                  and "puede quedarse corto" in c._avisar.await_args.args[0],
                  "sin la media de todas las horas no se estima, y el aviso lo dice")

        # Reinicio de Home Assistant con la estación aún muda: no repite el aviso
        c._muda_desde = None
        c._avisar.reset_mock()
        await pasar(c, inicio + timedelta(hours=6), 4 * 60, muda)
        c._avisar.assert_not_awaited()

    asyncio.run(principal())


def test_guardado() -> None:
    """Con el almacén de verdad: escribe aunque no dejen de pedírselo (§7.34)."""
    print("\nGuardado en disco")
    import asyncio
    import tempfile
    from unittest.mock import patch

    from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.storage import Store

    from custom_components.riego import coordinator as mod

    async def principal(carpeta):
        hass = HomeAssistant(carpeta)
        c = mod.RiegoCoordinator.__new__(mod.RiegoCoordinator)
        c._store, c._estado = Store(hass, 1, "riego"), {"et0_acumulada": 0.0}
        c._guardado_pedido = False
        fichero = Path(carpeta) / ".storage" / "riego"

        def en_disco():
            return json.loads(fichero.read_text())["data"]["et0_acumulada"] if fichero.exists() else None

        async def cambiar(veces):
            for _ in range(veces):
                c._estado["et0_acumulada"] += 1.0
                c._guardar_diferido()
                await asyncio.sleep(0.05)

        with patch.object(mod, "RETRASO_GUARDADO_SEGUNDOS", 0.4):
            await cambiar(4)
            comprobar(en_disco() is None, "no escribe en cada cambio")
            await cambiar(12)
            primera = en_disco()
            comprobar(primera is not None, f"pero escribe aunque los cambios no paren (va por {primera})")
            await cambiar(12)
            comprobar((en_disco() or 0) > (primera or 0), "y sigue escribiendo con lo último")

        # A partir de aquí el retraso es el de verdad: 5 minutos
        c._estado["et0_acumulada"] = 100.0
        await c._guardar()
        comprobar(en_disco() == 100.0, "los hitos del ciclo se guardan en el acto")
        c._estado["et0_acumulada"] = 101.0
        c._guardar_diferido()
        comprobar(en_disco() == 100.0, "un cambio justo después espera su turno")
        hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
        await hass.async_block_till_done()
        comprobar(en_disco() == 101.0, "y al parar Home Assistant se escribe también")

    with tempfile.TemporaryDirectory() as carpeta:
        asyncio.run(principal(carpeta))


def test_entidades_retiradas() -> None:
    """Las entidades retiradas se borran del registro al arrancar.

    Los number en v0.5.0 y binary_sensor.<zona>_bloqueada en v0.6.0.
    """
    from types import SimpleNamespace
    from unittest.mock import MagicMock, patch

    import custom_components.riego as integracion

    print("\nEntidades retiradas")
    registro = MagicMock()
    entradas = [SimpleNamespace(entity_id=e, domain=e.split(".")[0], unique_id=u) for e, u in (
        ("number.zona_frutales_superficie", "x_frutales_superficie"),
        ("number.zona_frutales_coeficiente_de_ajuste", "x_frutales_factor"),
        ("binary_sensor.zona_frutales_bloqueada", "x_frutales_bloqueada"),
        ("binary_sensor.zona_frutales_regando", "x_frutales_regando"),
        ("sensor.zona_frutales_deficit_acumulado", "x_frutales_deficit"),
        ("switch.zona_frutales_habilitada", "x_frutales_habilitada"),
    )]
    with patch.object(integracion.er, "async_get", return_value=registro), \
         patch.object(integracion.er, "async_entries_for_config_entry", return_value=entradas):
        integracion._borrar_entidades_retiradas(MagicMock(), MagicMock(entry_id="x"))
    borradas = sorted(ll.args[0] for ll in registro.async_remove.call_args_list)
    comprobar(borradas == ["binary_sensor.zona_frutales_bloqueada",
                           "number.zona_frutales_coeficiente_de_ajuste",
                           "number.zona_frutales_superficie"],
              f"se borran los number y el sensor de zona bloqueada, y nada más: {borradas}")
    comprobar("number" not in [p.value for p in integracion.PLATFORMS], "la plataforma number ya no se carga")


def test_arranque() -> None:
    """Servicios, runtime_data, una sola entrada y limpieza de zonas borradas."""
    from types import SimpleNamespace
    from unittest.mock import MagicMock, patch

    import custom_components.riego as integracion
    from homeassistant.exceptions import ServiceValidationError

    print("\nArranque y servicios")
    raiz = RAIZ / "custom_components" / "riego"
    manifest = json.loads((raiz / "manifest.json").read_text())
    comprobar(manifest.get("single_config_entry") is True and manifest.get("iot_class") == "local_push",
              "manifest: una sola entrada e iot_class local_push")
    hacs = json.loads((RAIZ / "hacs.json").read_text())
    comprobar(hacs.get("homeassistant") == "2026.9.0", "hacs.json pide HA 2026.9.0 (via_device_id)")
    comprobar("async_setup" in vars(integracion), "los servicios se registran en async_setup")

    hass = MagicMock()
    asyncio.run(integracion.async_setup(hass, {}))
    registrados = sorted(ll.args[1] for ll in hass.services.async_register.call_args_list)
    comprobar(registrados == sorted([integracion.SERVICIO_EJECUTAR, integracion.SERVICIO_REGAR,
                                     integracion.SERVICIO_DEFICIT, integracion.SERVICIO_SALTAR,
                                     integracion.SERVICIO_TEMPORADA]),
              f"async_setup registra los cinco servicios: {registrados}")

    hass.config_entries.async_loaded_entries = MagicMock(return_value=[])
    try:
        integracion._coordinador(hass)
        error = None
    except Exception as err:  # noqa: BLE001
        error = err
    comprobar(isinstance(error, ServiceValidationError), "sin entrada cargada, ServiceValidationError")
    coordinador = SimpleNamespace(zonas=[{"id": "frutales", "nombre": "Frutales"}])
    hass.config_entries.async_loaded_entries = MagicMock(
        return_value=[SimpleNamespace(runtime_data=coordinador)])
    comprobar(integracion._coordinador(hass) is coordinador, "el coordinador sale de entry.runtime_data")
    comprobar(integracion._resolver_zona(coordinador, " frutales ") == "frutales", "zona por nombre")
    try:
        integracion._resolver_zona(coordinador, "cipreses")
        error = None
    except Exception as err:  # noqa: BLE001
        error = err
    comprobar(isinstance(error, ServiceValidationError), "zona desconocida → ServiceValidationError")
    try:
        integracion.ESQUEMA_DEFICIT({"zona": "x", "valor": 60})
        acepta = True
    except Exception:  # noqa: BLE001
        acepta = False
    comprobar(not acepta, "ajustar_deficit rechaza 60 mm, como el selector de services.yaml (±50)")

    # Al borrar una zona en Configurar, su dispositivo y sus entidades se van
    entrada = SimpleNamespace(entry_id="x", data={"zonas": [{"id": "frutales"}]}, options={})
    dispositivos = [
        SimpleNamespace(id="d1", name="Balance Hídrico", identifiers={("riego", "sistema")}),
        SimpleNamespace(id="d2", name="Zona Frutales", identifiers={("riego", "zona_frutales")}),
        SimpleNamespace(id="d3", name="Zona Cipreses", identifiers={("riego", "zona_cipreses")}),
    ]
    reg_disp, reg_ent = MagicMock(), MagicMock()
    with patch.object(integracion.dr, "async_get", return_value=reg_disp), \
         patch.object(integracion.dr, "async_entries_for_config_entry", return_value=dispositivos), \
         patch.object(integracion.er, "async_get", return_value=reg_ent), \
         patch.object(integracion.er, "async_entries_for_device",
                      side_effect=lambda r, did, **k: [SimpleNamespace(entity_id=f"sensor.{did}")]):
        integracion._borrar_zonas_eliminadas(MagicMock(), entrada)
    comprobar([ll.args[0] for ll in reg_disp.async_remove_device.call_args_list] == ["d3"],
              "solo se retira el dispositivo de la zona borrada")
    comprobar([ll.args[0] for ll in reg_ent.async_remove.call_args_list] == ["sensor.d3"],
              "y sus entidades")


def test_device_info() -> None:
    """DeviceInfo es una dataclass desde HA 2026.12: nada de tratarla como dict."""
    import ast
    from unittest.mock import patch

    from homeassistant.helpers import device_registry as dr

    from custom_components.riego.entity import info_sistema, info_zona

    print("\nDeviceInfo (dataclass desde HA 2026.12, DECISIONES §7.31)")

    def leer(info, campo):
        # Atributo en la dataclass; clave en el TypedDict de HA < 2026.12.
        return info.get(campo) if isinstance(info, dict) else getattr(info, campo)

    aviso = "_report_deprecated_mapping_use"
    avisos: list[str] = []
    parche = (patch.object(dr, aviso, side_effect=avisos.append)
              if hasattr(dr, aviso) else patch.object(dr, "DeviceInfo", dr.DeviceInfo))
    with parche:
        sistema = info_sistema()
        con_padre = info_zona("frutales", "Frutales", "abc123")
        sin_padre = info_zona("frutales", "Frutales", None)
    comprobar(avisos == [], f"crear los DeviceInfo no usa el acceso de diccionario obsoleto: {avisos}")
    comprobar(leer(con_padre, "via_device_id") == "abc123", "la zona cuelga del sistema con via_device_id")
    comprobar(leer(con_padre, "identifiers") == {("riego", "zona_frutales")}
              and leer(con_padre, "name") == "Zona Frutales", "identificadores y nombre de la zona")
    comprobar(leer(sin_padre, "via_device_id") in (None, getattr(dr, "Undefined", None)),
              "sin id de sistema, la zona no declara padre")
    comprobar(leer(sistema, "identifiers") == {("riego", "sistema")}, "identificadores del sistema")

    # Y que nadie lo reintroduzca: ningún módulo escribe ni lee por clave, ni
    # desempaqueta, una variable que venga de DeviceInfo / info_zona / info_sistema.
    sospechosos: list[str] = []
    for fichero in sorted((RAIZ / "custom_components" / "riego").glob("*.py")):
        arbol = ast.parse(fichero.read_text())
        nombres: set[str] = set()
        for nodo in ast.walk(arbol):
            if (isinstance(nodo, ast.Assign) and isinstance(nodo.value, ast.Call)
                    and getattr(nodo.value.func, "id", getattr(nodo.value.func, "attr", ""))
                    in ("DeviceInfo", "info_zona", "info_sistema")):
                nombres |= {o.id for o in nodo.targets if isinstance(o, ast.Name)}

        def es_info(n) -> bool:
            return ((isinstance(n, ast.Name) and n.id in nombres)
                    or (isinstance(n, ast.Attribute) and n.attr in ("device_info", "_attr_device_info")))

        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.Subscript) and es_info(nodo.value):
                sospechosos.append(f"{fichero.name}:{nodo.lineno} [...]")
            elif (isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute)
                  and nodo.func.attr in ("keys", "items", "values", "get", "update", "pop", "setdefault")
                  and es_info(nodo.func.value)):
                sospechosos.append(f"{fichero.name}:{nodo.lineno} .{nodo.func.attr}()")
            elif isinstance(nodo, ast.keyword) and nodo.arg is None and es_info(nodo.value):
                sospechosos.append(f"{fichero.name}:{nodo.value.lineno} **")
            elif (isinstance(nodo, ast.Dict)
                  and any(k is None and es_info(v) for k, v in zip(nodo.keys, nodo.values))):
                sospechosos.append(f"{fichero.name}:{nodo.lineno} {{**}}")
    comprobar(sospechosos == [], f"ningún módulo trata un DeviceInfo como diccionario: {sospechosos}")


if __name__ == "__main__":
    test_et0()
    test_irradiancia_desde_lux()
    test_icono()
    try:
        test_traducciones()
        test_config_flow()
        test_coordinador()
        test_estacion_sin_datos()
        test_guardado()
        test_entidades_retiradas()
        test_arranque()
        test_device_info()
    except ImportError as err:
        print(f"\n  (saltadas las pruebas que necesitan Home Assistant: {err})")

    print()
    if fallos:
        print(f"{len(fallos)} FALLOS:")
        for f in fallos:
            print("  -", f)
        sys.exit(1)
    print("Todo correcto.")
