# Decisiones — Riego por Balance Hídrico

Historial de por qué esta integración es como es. Escrito tras revisar el
sistema de riego que ya funcionaba en el HA de casa (paquete YAML
`packages/riego/` + una automatización maestra), del que esta integración es
el sustituto.

Fecha de la revisión: **13 de septiembre de 2026**. HA 2026.9.2.

---

## 1. Punto de partida

Tres zonas regadas por goteo con electroválvulas **SONOFF SWV** (Zigbee,
vía Zigbee2MQTT), dosificadas por volumen con
`cyclic_quantitative_irrigation`:

| Zona | Superficie | Kc septiembre | Techo | Caudal medido |
|---|---|---|---|---|
| Frutales | 140 m² | 0,71 | 500 L | 289 L/h |
| Aptenia | 80 m² | 0,55 | 350 L | 286 L/h |
| Cipreses | 45 m² | 0,44 | 250 L | 278 L/h |

El sistema YAML calculaba ET₀ horaria por Penman-Monteith, la integraba con
`integration` + `utility_meter`, acumulaba déficit por zona y regaba al
amanecer −35 min. **Funcionaba**: la reconstrucción de agosto cuadra litro a
litro con lo que realmente se regó.

---

## 2. Hallazgos de la revisión

### 2.1 Error de unidades en la constante psicrométrica (el importante)

FAO-56 Ec. 8 es `γ = 0,665·10⁻³ · P` **con P en kPa**. La plantilla pasaba
`sensor.estacion_meteorologica_absolute_pressure`, que está en **hPa**, así
que `γ` salía 10× de más.

El efecto no es un factor limpio, porque `γ` aparece en dos sitios con signos
opuestos: infla el término aerodinámico ×10 y el denominador ×3,3. Medido
sobre un día real completo (12/09/2026, con las medias horarias de la
estación):

| | mm/día |
|---|---|
| Fórmula del YAML (réplica) | 3,15 |
| **Registrado por HA ese día** | **3,10** ← la réplica es fiel |
| Fórmula corregida | **4,45** |

**La ET₀ estaba subestimada un ~40 % ese día.** El valor corregido cae justo
en la climatología de Alicante para septiembre (3,9–4,5 mm/día), que es la
mejor confirmación de que el arreglo es correcto.

**Matiz importante, comprobado después (16/09/2026):** el error **no es un
factor constante**, y decir «la ET₀ salía un 40 % baja» es una simplificación
incorrecta. `γ` aparece en dos sitios con efectos opuestos: multiplica por 10
el término aerodinámico y por ~3,3 el denominador. Con viento flojo manda el
denominador y la fórmula vieja **subestima**; con viento fuerte manda el
término aerodinámico y **sobrestima**.

Verificado integrando días reales completos con las medias horarias de la
estación:

| Día | Viento | Vieja | Corregida | Factor |
|---|---|---|---|---|
| 12/09/2026 | flojo | 3,15 | 4,45 | ×1,41 |
| 15/09/2026 | flojo | 2,58 | 4,34 | ×1,68 |
| 20/08/2026 | con rachas nocturnas de 30 km/h | 4,68 | 4,52 | **×0,97** |

Es decir, el sistema antiguo no regaba «poco»: regaba de forma **errática**,
de menos los días calmados y de más los ventosos. Al pasar a riego real, el
aumento será notable en días de calma y casi nulo en días de viento.

Consecuencia práctica: el jardín llevaba tiempo recibiendo en torno al 70 %
de la dosis FAO-56. Ver §4.3 sobre qué hacer con eso.

### 2.2 Tabla `Rso` incorrecta

La radiación de cielo despejado estaba codificada como una tabla mensual en
W/m² con valores aproximadamente la mitad del máximo horario real
(septiembre: 411 en la tabla frente a 814 W/m² a mediodía solar). Eso satura
`Rs/Rso` a 1,0 buena parte del día y sobrestima la pérdida de onda larga.

Cuantificado sobre una hora típica de agosto el efecto es **~2 % de ET₀**, no
es la causa de nada. Se sustituye igualmente por Ra calculada
astronómicamente (FAO-56 Ec. 28-33) porque es gratis y porque elimina una
tabla atada a una latitud concreta.

### 2.3 El piranómetro lee alto

El 12/09 la radiación medida superó el máximo teórico de cielo despejado
durante **8 horas**. Típico de los sensores que derivan W/m² de un lux-metro
con factor fijo. Se añade `factor_radiacion` (por defecto 1,0, sin cambiar
nada) para poder calibrarlo cuando haya una referencia con la que comparar.

### 2.4 El techo de seguridad estaba racionando

Reconstrucción de agosto para Frutales:

| Día | Volumen debido | Regado | Recorte |
|---|---|---|---|
| 18/08 | 510 L | 500 | −10 |
| 20/08 | — | 0 (aplazado) | pendiente |
| 21/08 | 957 L | 500 | −457 |
| 22/08 | 843 L | 500 | −343 |
| 23/08 | 702 L | 500 | −202 |
| 24/08 | 472 L | 472 ✓ | recuperado |

Cuatro días seguidos recortando en plena ola de calor, y eso **con la ET₀
subestimada**. Un techo de seguridad debe estar por encima del máximo
legítimo; si recorta de forma habitual es racionamiento, no protección.

### 2.5 Una zona bloqueada pasa desapercibida durante días

Cipreses no regó el 11 ni el 12 de septiembre: la válvula reportaba
`water_leakage` desde el día 9. La protección hizo lo correcto (saltar y
conservar el déficit), pero solo avisaba una vez por ciclo y no había forma
de ver «llevas 3 días sin regar esta zona». De ahí
`binary_sensor.<zona>_bloqueada` y el estado explícito por zona. *Superado
en v0.6.0: el estado de la válvula ya no bloquea el riego (§7.27, §7.28).*

### 2.6 Solapamiento entre zonas: no es un problema

Se midió el caudal de Frutales sola (200–300 L/h) y con las tres abiertas
(200–300 L/h). **No hay caída de presión por solapamiento.** Se descartó
rediseñar el sistema a riego estrictamente secuencial: no aportaría nada
hidráulico.

### 2.7 Otros, menores

- Los sensores `irrigation_start_time` de las válvulas no comparten base de
  tiempo: Frutales reporta en UTC y las otras dos en hora local. No se usan.
- La vigilancia de caudal alto se salvaba por 14 s: el pico de apertura
  (1.300–1.400 L/h) dura ~26 s y el disparador exige 40 s.
- `daily_irrigation_volume` no tenía `state_class`, así que no había
  estadísticas a largo plazo de litros.

---

## 3. Por qué integración y no add-on

Un add-on es un contenedor Docker aparte: se justifica cuando hace falta un
proceso externo, dependencias pesadas o hablar con una API de terceros. Aquí
todo vive dentro de Home Assistant — estados, MQTT, servicios, almacenamiento
— así que un add-on solo añadiría un canal extra, latencia y un punto de
fallo. Integración.

---

## 4. Decisiones de diseño

### 4.1 La hora de inicio se calcula hacia atrás desde el amanecer

El arranque del sistema anterior (amanecer −35 min) era correcto: la franja
04:00–08:00 es la óptima para goteo. El problema era que **el final derivaba
con la dosis**: en agosto, con 500 L a 290 L/h, Frutales cerraba hacia las
08:25.

Modo por defecto `fin_amanecer`: se estima la duración de cada zona
(`litros ÷ caudal aprendido`), se calcula `max(i·desfase + duración_i)` y se
arranca a esa distancia del amanecer. El suelo queda recargado justo cuando
la planta empieza a transpirar. Se mantienen `offset_amanecer` y `hora_fija`
como alternativas configurables.

### 4.2 Dispara y olvida, con desfase de 1 minuto

Se descartó esperar confirmación de fin de riego. `cyclic_quantitative_irrigation`
lo ejecuta la válvula de forma **autónoma**: si HA se reinicia o Zigbee se cae
a mitad de riego, la válvula termina su dosis y cierra sola. Depender de que
HA espere sería *menos* robusto, no más.

El desfase entre zonas es configurable (por defecto 60 s) y no pretende
secuenciar: solo escalona la apertura.

Desde v0.9.0 la integración sigue sin esperar a la válvula, pero sí mira que
cierre, y si no lo hace se lo manda (§7.32).

### 4.3 Coeficiente de ajuste por zona — decidido: 1,0

Arreglar §2.1 hace que la ET₀ suba ~40 %, y con ella los litros. Frutales en
septiembre pasaría de ~308 a ~435 L/día.

**No se ha tomado esa decisión por el usuario.** La integración expone
`number.zona_<x>_coeficiente_de_ajuste`, que multiplica a ETc antes de
convertir a litros, con dos usos legítimos:

- **Riego localizado.** Con goteo solo se moja una fracción del suelo; aplicar
  ETc sobre la superficie completa de la parcela sobrestima si la cubierta
  vegetal no es total. FAO-56 contempla un coeficiente de localización.
- **Riego deficitario controlado**, que es de hecho lo que el sistema llevaba
  haciendo sin saberlo.

Valor por defecto **1,0** (dosis FAO íntegra). Poner **0,70** reproduce
aproximadamente el riego actual. La decisión se toma tras comparar en modo
simulación, no antes.

**Resuelto antes del corte del 16/09/2026: coeficiente 1,0 en las tres zonas**
—dosis FAO-56 íntegra—, decisión de Maxi tras comparar en simulación. Queda
por revisar en abril/mayo de 2027 con una temporada completa, y por comprobar
con pala a 25–30 cm en el borde del bulbo húmedo de Frutales, 24 h después de
un riego. El texto de arriba se deja como estaba para que conste el
razonamiento; la cifra «~40 %» de su primer párrafo es la simplificación que
§2.1 corrige (el error de γ no es un factor constante).

*Superado en v0.5.0 (§7.25): `number.zona_<x>_coeficiente_de_ajuste` ya no
existe; el coeficiente se cambia en Configurar, en la zona. La decisión de
dejarlo en 1,0 sigue en pie.*

### 4.4 El riego manual NO descuenta del déficit

Decisión explícita del usuario. Consecuencia asumida: si se riega a mano, el
ciclo siguiente vuelve a regar encima. El servicio `riego.ajustar_deficit`
permite corregirlo a mano cuando interese.

### 4.5 Fuente de previsión intercambiable

`weather_entity` + `forecast_tipo` (horaria/diaria) + horizonte, todo en el
flujo de opciones. No hay ninguna referencia a AEMET en el código. Si la
consulta falla, se registra un aviso y el ciclo continúa: la previsión nunca
debe impedir un riego.

### 4.6 Estado en `.storage`, no en 26 `input_number`

El déficit, los litros de temporada, el caudal aprendido y la bandera de
aplazamiento viven en el almacén de la integración. La configuración solo
**siembra** los valores iniciales; a partir de ahí la fuente de verdad son
las entidades `number`/`switch`, para que ajustar un parámetro desde el panel
no obligue a recargar la entrada de configuración.

*Superado en v0.5.0 (§7.25): los ajustes (superficie, umbral, techo,
coeficiente…) viven solo en la configuración y se cambian en Configurar, que
recarga la entrada. En el almacén quedan el estado (déficit, litros, caudal
aprendido, entregas pendientes) y los interruptores (simulación, zona
habilitada, saltar el próximo riego).*

### 4.7 Panel por estrategia, no autogenerado

De las cuatro vías estudiadas para que la integración cree el panel:

1. **Estrategia de Lovelace** ← elegida. La integración sirve un módulo JS y
   el panel se construye solo a partir de las entidades.
2. Panel propio en la barra lateral: mucho más trabajo.
3. Escribir directamente en el almacenamiento de Lovelace: **descartada**, no
   es API pública y se rompe entre versiones.
4. Generar YAML para pegar a mano: queda como respaldo.

La creación del panel **no** es automática: hay que crearlo una vez y elegir
la estrategia (tres clics, ver README). Se prefirió eso a tocar APIs
privadas. La estrategia usa solo tarjetas nativas, para no depender de
mushroom, apexcharts ni mini-graph-card.

### 4.8 Modo simulación por defecto

La integración arranca con `switch.balance_hidrico_modo_simulacion` en ON:
calcula todo el ciclo, avisa por Telegram de lo que habría regado y **no
envía nada a las válvulas**. Es la forma prevista de rodarla en paralelo con
el sistema antiguo antes de cambiar.

---

## 5. Cómo pausar el sistema actual

El único elemento que manda agua a las válvulas es la automatización
**«Riego — Ciclo diario al amanecer»** (`automation.riego_ciclo_diario_al_amanecer`).
El resto del paquete YAML (plantillas, helpers, sensores) solo calcula: es
inerte y puede convivir sin riesgo.

Para pausar:

```yaml
action: automation.turn_off
target:
  entity_id: automation.riego_ciclo_diario_al_amanecer
```

Para volver atrás, `automation.turn_on` sobre la misma entidad. El déficit
del sistema antiguo sigue en `input_number.deficit_*` intacto.

Las dos automatizaciones de notificación (`Notificaciones Riego Telegram 1` y
`Vigilancia de caudal anómalo`) conviene **dejarlas encendidas** durante la
convivencia: vigilan el hardware, no mandan agua, y sirven de red de
seguridad independiente.

Cuidado con `number.riego_*_litros`: son entidades MQTT del paquete antiguo
que publican en el mismo topic. No se borran, pero no hay que tocarlas.

### Orden recomendado

1. Instalar la integración con **modo simulación ON** y la automatización
   antigua **encendida**. Ambos sistemas calculan; solo riega el viejo.
2. Sembrar el déficit inicial de cada zona con `riego.ajustar_deficit`, con
   los valores de `input_number.deficit_*`.
3. Dejar correr 3–5 días. Comparar la ET₀ de los dos y los litros que cada
   sistema propone. Aquí es donde se decide el coeficiente de §4.3.
4. Cuando cuadre: apagar la automatización antigua y apagar el modo
   simulación, **en ese orden**.
5. Tras una temporada estable, retirar `packages/riego/` y el panel viejo.

---

## 6. Limitaciones conocidas

- La duración estimada usa el caudal aprendido por EMA. Con la instalación
  recién puesta usa `caudal_defecto` hasta que hay una muestra real.
- Con `fin_amanecer`, la planificación ocurre 8 h antes del amanecer usando
  el déficit *proyectado*. Si llueve entre la planificación y el ciclo, la
  hora de arranque queda algo desplazada. El riego en sí sí usa los valores
  del momento.
- El aplazamiento por lluvia es de un día como máximo, igual que el sistema
  anterior: si al día siguiente sigue dando lluvia, riega igual. Desde v0.4.0
  aplaza también por probabilidad (§7.23), que con AEMET es lo que de verdad
  avisa.
- La API de estrategias de Lovelace no está congelada; si una actualización
  de HA la rompe, el panel se puede rehacer a mano con tarjetas normales.
- La comprobación de lo regado (§7.28) se fía del contador de litros de la
  propia válvula: si contara litros que no pasan, no se notaría. Tampoco se
  comprueba un riego cuyo paso de agua coincida entero con Home Assistant
  parado (se da por regado, como antes), ni las dosis manuales de
  `riego.regar_zona`, que no tocan el déficit.
- El cierre de seguridad (§7.32) solo funciona en las zonas con sensor de
  caudal y de volumen, y depende de que la válvula obedezca: si el motor está
  atascado, lo único que puede hacer es avisar.
- La cobertura de `tests/test_riego.py` es de comportamiento, no exhaustiva:
  cubre ET₀, los dos flujos de configuración y las ramas del ciclo, pero no
  las entidades ni la estrategia de panel.


---

## 7. Incidencias posteriores

### 7.1 `400: Bad Request` al abrir el flujo de configuración (v0.1.0)

Primer intento de instalación: la integración aparecía en la lista, pero al
pulsarla el frontend devolvía *«No se pudo cargar el flujo de configuración:
400: Bad Request»*.

Se descartó por razonamiento que fuera un fallo de importación (eso habría
dado 404, no 400) y que fueran las dependencias (`mqtt` estaba cargado con
500 entidades). El log en memoria de HA no tenía ninguna entrada de `riego`,
y el fichero de log en disco está desactivado en esta instalación, así que
no había traza que leer.

Se reprodujo instalando Home Assistant 2026.9.2 en un entorno aislado y
construyendo el formulario igual que lo hace el frontend:

```
probatio.error.MultipleInvalid: expected str at 'unit_of_measurement'
```

`NumberSelectorConfig` rechaza `unit_of_measurement=None`. El ayudante
`_numero()` lo pasaba siempre, así que cualquier campo numérico **sin
unidad** —`factor_radiacion` y el coeficiente de ajuste por zona— reventaba
al construir el primer paso. Arreglado en v0.1.1 incluyendo la clave solo
cuando hay unidad.

De aquí salieron dos cosas más:

- `tests/test_riego.py`, que recorre los dos flujos completos y serializa
  cada esquema con `probatio.to_field_list`, que es exactamente lo que HA
  manda al navegador. Este fallo se habría detectado antes de instalar.
- El coordinador ahora pasa `config_entry` explícitamente a
  `DataUpdateCoordinator`, como recomienda HA.

Nota para futuras versiones: HA 2026.9 ya no usa `voluptuous_serialize` para
los esquemas de los flujos, usa `to_field_list` de **probatio**, que sustituye
a `voluptuous`. Al probar hay que importar `homeassistant` **antes** que nada
que importe `voluptuous`, o las referencias no se resuelven.

---

## 8. La estación meteorológica (Ecowitt vía MQTT)

Inventario de lo que publica `sensor.estacion_meteorologica_raw_data` y qué
usa la integración:

| Campo Ecowitt | Entidad | Uso en ET₀ |
|---|---|---|
| `tempf` | Outdoor Temperature (°C) | **Temperatura** |
| `humidity` | Humidity (%) | **Humedad relativa** |
| `solarradiation` | Solar Radiation (W/m²) | **Radiación** |
| `baromabsin` | Absolute Pressure (hPa) | **Presión** |
| `baromrelin` | Relative Pressure (hPa) | no usar |
| `windspeedmph` | Wind Speed (km/h) | **Viento** |
| `yearlyrainin` | Total Rain (mm) | **Lluvia efectiva**: contador entre ciclos (§7.23) |
| `last24hrainin` | 24h Rain (mm) | respaldo de la lluvia hasta completar un periodo con el contador |
| `vpd` | Vapour Pressure Deficit (kPa) | no usado; la integración calcula es−ea |
| `uv`, `winddir`, `dewpoint`, lluvias varias, interiores | — | no usados |

### 8.1 Humedad: relativa

`humidity` es humedad **relativa** en % (entero 0-100), que es la que pide
FAO-56. La absoluta iría en g/m³ y la estación no la publica.

### 8.2 Presión: la absoluta

FAO-56 Ec. 8 necesita la presión **real del emplazamiento**, no la reducida
a nivel del mar. En Ecowitt eso es `baromabsin`.

En esta instalación concreta ambas marcan lo mismo (1003,4 hPa) porque el
offset de presión relativa nunca se configuró en la consola. Aunque
divergieran, a 120 m de altitud la diferencia en ET₀ es del **0,28 %**
(hay una prueba que lo comprueba). La elección importa poco aquí, pero la
correcta es la absoluta.

Desde v0.2.0 el sensor de presión es **opcional**: sin él se estima a partir
de la altitud configurada en Home Assistant (FAO-56 Ec. 7), que a 120 m da
998,9 hPa frente a los 1003,4 medidos — dentro del 1 % en ET₀.

### 8.3 Iluminancia como alternativa a la radiación

Desde v0.2.0 se puede alimentar la ET₀ con un sensor de **lux** en lugar de
uno de W/m², con factor de conversión configurable (126,7 por defecto, que
es el que usan Ecowitt y Fine Offset).

Aviso importante para esta instalación: `sensor.estacion_meteorologica_solar_lux`
**no es una medida independiente**, se calcula como
`solarradiation × 126.7`. Dividirlo otra vez por 126,7 devuelve exactamente
el valor de partida, así que aquí da igual cuál se elija. La opción existe
para estaciones que solo publican lux.

Esto también explica por qué el piranómetro supera el máximo teórico de
cielo despejado (§2.3): el hardware mide luz y deriva W/m² con un factor
fijo, cuando la eficacia luminosa real de la radiación solar varía con la
altura del sol y la nubosidad.

### 8.4 Bug de precedencia en la conversión de viento

En `packages/meteorologia/estacion.yaml`:

```jinja
{{ mph | float * 1.60934 | round(1) }}
```

El filtro `round(1)` se aplica a la constante, no al producto, así que
multiplica por **1,6** en vez de 1,60934 y el `round` nunca actúa. El viento
sale un **0,58 % bajo**. Afecta a Wind Speed, Wind Gust y Max Daily Gust. El
paréntesis correcto es `{{ (mph | float * 1.60934) | round(1) }}`.

Impacto en ET₀: despreciable (el término aerodinámico es una fracción
pequeña del total).

**Corregido el 13/09/2026** a petición del usuario, directamente sobre el HA
en producción. Como el fichero está en un subdirectorio, el backup
automático de la herramienta **no lo cubre** (solo respalda los YAML de
primer nivel), así que antes de escribir se reconstruyó el original en local
y se validó comparando el conjunto de `unique_id` del fichero contra las
entidades vivas de HA: coincidencia exacta, sin sobras ni faltas. El diff
aplicado fue de exactamente tres líneas.

Verificación posterior a `template.reload`: 35 entidades antes y después,
ninguna en `unavailable` ni `unknown`, y las tres de viento pasando a
2,91 mph → 4,7 km/h (antes 4,656), 5,82 → 9,4 y 13,65 → 22,0. El resto de
sensores del paquete, sin cambios.

Efecto secundario buscado: ahora el `round(1)` sí se aplica, así que las tres
entidades publican un decimal en lugar de la ristra de decimales que salía
del producto sin redondear.


### 7.2 `Value 126.7 is too large` y el factor del piranómetro desaparecido (v0.2.0)

Al editar `esquema_meteo` para añadir la entrada por lux se usó una
sustitución de texto sobre `"    CONF_FACTOR_RADIACION,\n"` con la intención
de tocar solo la lista de imports. Esa cadena también es un subconjunto de
la línea indentada a 16 espacios dentro de la función, así que el campo
quedó como:

```python
vol.Required(
    CONF_FACTOR_LUX,
    CONF_FACTOR_RADIACION,      # <- pasa a ser el argumento `msg`
    default=...,
): _numero(0.5, 1.5, 0.01),
```

Es Python válido y voluptuous válido: el segundo posicional de un `Marker`
es `msg`. Resultado: el campo «luxes por W/m²» heredó los límites del factor
del piranómetro (0,5–1,5) y rechazaba su propio valor por defecto de 126,7,
mientras que `factor_radiacion` desaparecía del formulario.

La prueba existente no lo detectó porque solo comprobaba que el esquema
serializara a JSON. Ahora se verifica además **el conjunto exacto de campos
del paso** y que **el valor por defecto de cada campo numérico caiga dentro
de su propio rango**, que es lo que habría cazado este fallo y el de §7.1 de
una sola vez.

Lección aplicable a este repo: editar Python con sustituciones de texto sin
anclar la indentación completa es frágil. Si hay que hacerlo, incluir en el
patrón la indentación real de la línea.

### 7.3 El alta no llegaba a crearse (v0.2.1)

El usuario rellenó los cuatro pasos y las tres zonas, pero no aparecía
ninguna integración. Comprobado en su HA: **no existía ninguna entrada de
configuración de `riego`**, y no había ni un solo error de la integración en
el log. Es decir, el flujo no falló: nunca llegó a `async_create_entry`.

La primera hipótesis —que el usuario hubiera cerrado el diálogo sin pulsar
«Enviar»— **era falsa**. Él confirmó que sí pulsaba Enviar y que no ocurría
nada. La causa real:

`vol.Required("añadir_otra", default=False)` con un `bool` crudo se
serializa como `{"type": "boolean", "required": true}`. Cuando la casilla
está **marcada**, `ha-form` la da por rellena y el envío funciona — por eso
sí se podían encadenar zonas. Cuando se **desmarca**, el valor `false` se
interpreta como campo obligatorio sin rellenar y el envío queda **bloqueado
sin mostrar ningún error**: se pulsa Enviar y no pasa nada.

Es decir, el único camino que creaba la integración era justo el único que
el formulario impedía recorrer.

Sustituido por un menú de dos opciones explícitas —«➕ Añadir otra zona» y
«✅ Terminar y crear la integración»—, que no tiene campos y por tanto no
puede quedar bloqueado.

**La misma trampa estaba en un segundo sitio**: `simulacion`, en el paso de
planificación del ciclo, también era un booleano obligatorio. Arrancando en
`true` no daba problema, pero habría bloqueado el envío justo al intentar
desmarcarlo en Opciones → Ciclo, que es precisamente el gesto de pasar de
simulación a riego real. Cambiado a `vol.Optional`, y añadida una prueba que
prohíbe booleanos obligatorios en cualquier esquema.

Por qué las pruebas no lo detectaron: el recorrido del flujo sustituía
`async_create_entry` por un doble, así que verificaba los datos que se le
pasaban pero no que ese camino se recorriera de verdad ni que la pantalla
anterior fuese usable. Ahora la prueba usa el `async_create_entry` real de
Home Assistant (con `flow_id`, `handler` y `context` puestos como hace el
gestor de flujos) y comprueba que el paso previo es un menú con las dos
opciones.

Se añadió además una prueba de los ficheros de traducción: valida el JSON y
que todo paso propio que pinta pantalla tenga su texto en los tres ficheros.
Salió de que, al editar los JSON con un heredoc, un `\n` se coló como texto
literal detrás del objeto y los dejó inválidos sin que nada lo avisara.

### 7.4 Un ciclo manual cancelaba el programado (v0.2.3)

Detectado al verificar el alta recién creada. La guarda que impide programar
dos ciclos para el mismo amanecer (§4.1) se apoyaba en `ultimo_ciclo`, que
se escribe en **cualquier** ejecución, también en la del servicio
`riego.ejecutar_ciclo`. Consecuencia: lanzar un ciclo a mano por la tarde
—lo natural para ver números durante la fase de simulación— marcaba el
amanecer siguiente como cumplido y el ciclo real se saltaba sin avisar.

Desde v0.2.4 la guarda usa `ultimo_ciclo_programado`, que solo escribe el
planificador. `ultimo_ciclo` se mantiene para el sensor «Último ciclo», que
sí debe reflejar también las ejecuciones manuales.

No hay riesgo de doble riego: el ciclo manual pone a cero el acumulado de
ET₀, así que el programado de esa madrugada encuentra un déficit nuevo de
casi cero y no envía nada.


### 7.5 Dos defectos de la estrategia de panel (v0.2.4)

Al crear el panel en la instalación real, la estrategia generó bien las
cuatro secciones pero con dos fallos visibles:

- **Una tarjeta «Error de configuración» por zona.** El tile del interruptor
  declaraba `features: [{type: "switch-toggle"}]`. Esa característica no
  existe en Home Assistant; para un switch es `toggle`.
- **La sección «Ajustes» vacía.** La tarjeta `entities` con los cuatro
  `number` sí se generaba con su contenido —comprobado ejecutando
  `ll-strategy-dashboard-riego.generate()` en la propia página—. Se atribuyó
  a que una tarjeta `entities` se colapsa dentro de una vista `sections`.
  **Ese diagnóstico era erróneo**: lo que fallaba era el renderizado completo
  del frontend por caché obsoleta (§7.8). Verificado el 16/09: una tarjeta
  `entities` funciona perfectamente dentro de una vista de secciones, y de
  hecho es la única forma de teclear un número en lugar de arrastrar.

Añadido de paso: los tiles muestran ahora el nombre sin el prefijo del
dispositivo. Con `has_entity_name`, el `friendly_name` es «Zona Frutales
Déficit acumulado», que en una columna estrecha se trunca y no se lee.

No hay forma de probar esto sin un navegador: la estrategia solo se ejecuta
en el frontend. Se verificó abriendo el panel y comparando antes y después.

### 7.6 Los avisos de Telegram no llegaban nunca (v0.3.0)

Encontrado revisando el log tras el primer ciclo real:

```
telegram.error.BadRequest: Can't parse entities:
can't find end of the entity starting at byte offset 198
```

El resumen de simulación incluye el resultado de cada zona en crudo:
`sin_riego`. Telegram interpreta `_` como marca de cursiva, y tres guiones
bajos —número impar— dejan la marca sin cerrar, así que **rechaza el mensaje
entero**. Ningún aviso llegó desde la puesta en marcha.

Corregido en dos capas: un diccionario de etiquetas legibles («sin riego» en
vez de `sin_riego`) y un saneado final que neutraliza `_ * ` [ ]` en
cualquier mensaje, venga de donde venga. Hay prueba que falla si un aviso
vuelve a contener esos caracteres.

### 7.7 «Próximo ciclo» se quedaba en desconocido tras regar

Una vez ejecutado el ciclo del día, la guarda de §7.4 impide reprogramar y
`_proximo` quedaba a `None`, de modo que el sensor mostraba «desconocido»
hasta que el planificador entraba en la ventana del amanecer siguiente, unas
veinte horas después. Ahora, cuando el ciclo ya está hecho, se estima el del
día siguiente; el planificador lo afina luego con el déficit real.

Detalle de proceso: el primer intento de este arreglo **no se aplicó** —la
sustitución de texto buscaba un `else:` que no existía y no falló, solo no
hizo nada—. Lo detectó la prueba. Desde entonces toda edición por sustitución
lleva un `assert` de que el patrón aparece.

### 7.8 Falsa alarma: los paneles en blanco

Tras un reinicio, **todos** los paneles Lovelace de la instalación aparecían
vacíos, incluidos los que no tienen nada que ver con esta integración. Se
verificó que las configuraciones estaban intactas (`lovelace/config` devolvía
las vistas correctas) y que `hui-panel-view` y `hui-sections-view` no
llegaban a definirse: el navegador conservaba un `app.js` cacheado por el
service worker que apuntaba a *chunks* de la versión anterior de Home
Assistant. Se resolvió desregistrando el service worker y vaciando las cachés
del navegador. No tenía relación con la integración.

Sí salió de ahí un fallo propio: `riego-strategy.js` registraba la **misma
clase** con dos nombres de custom element. El segundo `define()` lanza
«this constructor has already been used with this registry» y aborta el
módulo. Cada alias necesita su propia subclase.

### 7.9 `via_device` obsoleto en el registro de dispositivos

Home Assistant 2026.9 avisa en cada arranque de que la integración usa
`via_device` —la tupla `(dominio, identificador)`— para enlazar cada zona con
el dispositivo de sistema. Deja de funcionar en **2027.8**. El sustituto es
`via_device_id`, que es el **id de registro** del dispositivo padre, una
cadena, no una tupla.

Eso obliga a que el dispositivo «Balance Hídrico» exista **antes** de que se
creen las entidades de zona, cosa que antes no estaba garantizada: lo creaba
la primera entidad de sistema que se añadiera. Ahora se crea explícitamente
en `async_setup_entry`, antes de reenviar a las plataformas, y su id se
guarda en `coordinador.id_dispositivo_sistema`.

Si por lo que sea ese id no estuviera disponible, `info_zona` omite la clave
en lugar de enlazar mal: la zona aparecería como dispositivo suelto, que es
un fallo cosmético y no una excepción.


### 7.10 Los techos de seguridad aguantan el pico de verano

Los techos (800 / 450 / 350 L) se fijaron con datos de septiembre, con la
duda de si se quedarían cortos en agosto y volverían a racionar en silencio
como hacía el sistema antiguo (§2.4). Comprobado con las medias horarias
reales del 20/08/2026, el día más caluroso del registro (36,1 °C):

| Zona | ETc | Litros | Techo | Margen |
|---|---|---|---|---|
| Frutales | 3,44 mm | 481 L | 800 | 40 % |
| Aptenia | 2,94 mm | 235 L | 450 | 48 % |
| Cipreses | 2,13 mm | 96 L | 350 | 73 % |

Incluso forzando un día de pico climatológico de 6 mm/día —más de lo que ha
registrado esta estación— Frutales pediría unos 640 L, todavía por debajo de
los 800. **Los techos protegen sin racionar**, que es justo lo que se buscaba.

Nota metodológica: la ET₀ que guarda el sistema antiguo corresponde al
periodo amanecer−35 min → amanecer−35 min, no al día natural, así que los
4,68 mm calculados aquí para el 20/08 no son directamente comparables con
los 5,54 que registró ese día su `input_number`.


### 7.11 `style: "box"` no existe en la característica numeric-input

Los cuatro ajustes por zona se pintaban como **deslizables** pese a pedir una
caja. Los valores válidos de `style` en la característica `numeric-input` son
`buttons` y `slider`, no `box`:

```js
getStubConfig(){ return { type:"numeric-input", style:"buttons" } }
```

Al pasar un valor desconocido, HA cae al deslizable. Con rangos amplios eso
es inservible: un umbral de 0,5 sobre un recorrido de 0,1 a 30 deja el
tirador pegado al extremo izquierdo.

Solución en dos capas:

- **Panel**: botones −/+ para Umbral y Coeficiente (pasos de 0,1 y 0,05, dos
  o tres toques), y tarjeta `entities` para Superficie y Techo, donde el
  valor se teclea.
- **Integración**: rangos ajustados a lo verosímil (superficie 1–2000 m²,
  umbral 0,1–15 mm, techo 50–2000 L) para que el deslizable siga siendo
  usable donde HA lo imponga, como en la ventana de detalle del móvil.


### 7.12 La rejilla de una sección es de 12 × `column_span`, no de 12

Al montar la vista Resumen, los medidores y las gráficas salían diminutos
pese a pedir `columns: 4` y `columns: 6`, anchuras que en una tarjeta normal
dan un tercio y la mitad.

La causa: dentro de una vista de secciones, la rejilla de cada sección no
tiene 12 columnas fijas, sino **12 por cada columna de la vista que la
sección ocupa**. Con `column_span: 3` la rejilla es de 36, así que
`columns: 4` es un noveno del ancho y no un tercio.

```yaml
sections:
  - type: grid
    column_span: 3      # la rejilla de esta sección tiene 36 columnas
    cards:
      - type: gauge
        grid_options: { columns: 12 }   # un tercio del ancho
```

`columns: "full"` no se ve afectado: ocupa siempre la sección entera. Los
anchos usados son 12 para los tres medidores, 18 para las dos gráficas de
demanda y 6 para las seis tarjetas de válvula.

La prueba `tests/test_estrategia.mjs` comprueba que ninguna tarjeta pida más
columnas de las que tiene su sección.


### 7.13 El panel, en dos vistas complementarias

Una sola vista con las cuatro secciones obligaba a bajar por 63 tarjetas
para responder «¿riega mañana y cuánto?». Ahora son dos:

- **Resumen** — cabecera con el estado del próximo ciclo en texto (aplazado,
  simulación o litros previstos), tabla de las tres zonas, medidores de
  volumen previsto sobre el techo, barras de agua aplicada por día y por mes,
  ET₀ y lluvia diarias, y la curva de ET₀ instantánea de 48 h.
- **Detalle** — una sección por zona con todos los números, los ajustes y,
  al final, el histórico y el estado de la válvula.

Dos elecciones de datos que importan:

- Las barras de litros salen de `litros de la temporada`, que es
  `total_increasing`, con `stat_types: [change]` y `period: day`. Al ser
  estadística de largo plazo **no la purga el recorder**, a diferencia del
  histórico de estados. Un `history-graph` del déficit no sirve para esto.
- La ET₀ diaria sale de `ET₀ del periodo anterior` con `stat_types: [max]`,
  no de la acumulada: la acumulada se reinicia a mitad de la madrugada, así
  que su máximo diario no cubre un periodo completo.


### 7.14 Falsa alarma: los litros del 15 y el 16 de septiembre son simulados

Al revisar el primer ciclo con el sistema nuevo, los números no cuadraban:
la integración apuntaba 433 L a Frutales el 16/09 y la válvula solo declaraba
239 L. Las tres zonas mostraban la misma proporción, en torno al 55 %, lo que
parecía un truncamiento en algún punto entre la integración y el dispositivo.

No lo era. El historial lo aclara:

| | 15/09 | 16/09 | 17/09 |
|:--|:--|:--|:--|
| Modo simulación | activo | activo hasta 15:33 | apagado |
| Automatización antigua | activa | activa hasta 15:33 | apagada |
| Riego real de la válvula | 07:07 | 07:08 | ninguno |
| Orden de la integración | 05:57 | 05:59 | aplazada |

Las 07:07–07:08 son exactamente amanecer−35 min: **regó el sistema antiguo**.
La integración estaba en simulación y no llegó a publicar nada por MQTT. El
primer ciclo real del sistema nuevo será el primero que no se aplace.

La consecuencia que sí importa: en simulación el coordinador **sí** suma los
litros a `litros_temporada` y **sí** consume el déficit, aunque no salga agua.
Los 873 L de Frutales, 386 de Aptenia y 174 de Cipreses que acumula la
temporada son, por tanto, agua que nunca pasó por un gotero, y las dos
primeras barras del gráfico de litros por día son simuladas.

Es discutible que la simulación toque los contadores. A favor: mantiene el
déficit realista día a día, que es lo que se quería observar durante la
prueba. En contra: contamina el total de la temporada y su estadística de
largo plazo. Queda como decisión abierta; el servicio de reinicio de
temporada permite dejar los contadores a cero cuando se quiera.


### 7.15 El primer ciclo real: pedido y entregado coinciden al litro

18/09/2026, 05:15. Primer ciclo que el sistema nuevo ejecuta de verdad —los
del 15 y 16 fueron simulados (§7.14) y el del 17 se aplazó por lluvia
prevista que luego no cayó.

| Zona | Pedido | Entregado | Tiempo | Caudal |
|:--|--:|--:|--:|--:|
| Frutales | 655 L | 655 L | 139 min | 283 L/h |
| Aptenia | 290 L | 290 L | 60 min | 290 L/h |
| Cipreses | 130 L | 130 L | 28 min | 278 L/h |
| **Total** | | **1075 L** | **227 min** | |

Los caudales medidos coinciden con los aprendidos (291,6 / 294,3 / 282,5
L/h), y ninguna zona tocó su techo pese a acumular dos periodos por el
aplazamiento: Frutales pidió 655 de 800.

Esto cierra definitivamente la falsa alarma de §7.14: la válvula ejecuta la
dosis volumétrica que se le manda, sin truncarla.

Un detalle del gráfico de caudal: al abrir, las válvulas declaran un pico
instantáneo de más de 1.300 L/h que aplasta la escala. El `history-graph`
del panel fija `max_y_axis: 400` con `fit_y_data: false` para que se vean
las mesetas reales de ~280 L/h en lugar de una línea pegada al cero.


### 7.16 «Último riego» en el panel, y lo que la estrategia no puede saber

El Resumen lleva ahora una sección con lo aplicado en el último ciclo: total,
hora, y una tabla por zona con litros, tiempo, caudal medio y una marca de
verificación que compara lo que pidió la integración con lo que declara la
válvula.

Esa última columna **solo existe en el panel montado a mano**. La estrategia
descubre entidades filtrando por `platform === "riego"`, y el volumen que
confirma la válvula pertenece a Zigbee2MQTT. La versión que genera la
estrategia se queda en zona, litros y hora, que sale de sus propios sensores.

Para cerrar esa brecha habría que dejar configurar por zona la entidad de
volumen de la válvula y publicar un sensor «litros entregados» propio. No
está hecho.

La tabla se ancla al sensor «último ciclo» y solo cuenta una zona si su
«último riego» cae dentro de la hora siguiente al ciclo. Sin ese anclaje, una
zona que no regó hoy mostraría los litros de su último riego, de otro día,
como si fueran de este ciclo.


### 7.17 Los vigilantes de Telegram avisaban de un riego normal

Las dos automatizaciones de vigilancia sobrevivieron al corte del 16/09 sin
revisarse, y sus umbrales seguían calibrados para el sistema antiguo. El
ciclo del 18/09 —perfectamente normal— disparó **dos alertas falsas** en
Frutales:

- `numeric_state above 505` sobre el volumen en tiempo real. Los 505 venían
  del techo antiguo de Frutales, que eran 500 L. El techo actual son 800 y
  ese día se aplicaron 655, así que el contador cruzó el umbral mientras
  regaba con normalidad.
- `switch.riego_frutales to "on" for 2 h`. La válvula estuvo abierta 2 h 19
  min (03:15→05:35 UTC), que es lo que tarda en soltar 655 L a 283 L/h.

Y un tercer fallo, este independiente de los techos: el disparador de estado
llevaba `not_from: [unknown, unavailable]` pero no `not_to`. Filtra el estado
de origen, no el de destino, así que **cada reinicio de Home Assistant**
mandaba «⚠️ Estado: unavailable» por cada válvula. Ocurrió el 19/09 a las
12:19 y a las 12:29.

Umbrales nuevos, derivados del techo de cada zona y del caudal aprendido
(~285 L/h), en lugar de un único número para las tres:

| Zona | Techo | Volumen avisa | Tiempo máximo real | Tiempo avisa |
|:--|--:|--:|--:|--:|
| Frutales | 800 L | 850 L | 2 h 49 | 3 h 15 |
| Aptenia | 450 L | 500 L | 1 h 32 | 2 h 00 |
| Cipreses | 350 L | 400 L | 1 h 14 | 1 h 45 |

**Si cambias un techo en la integración, hay que revisar el umbral de esa
zona en la automatización.** Es un acoplamiento incómodo pero explícito: la
alternativa, leer el `number.zona_*_techo_de_seguridad` desde el disparador,
no es posible en un `numeric_state` con umbral dinámico sin recurrir a una
plantilla por zona.

En el vigilante de caudal la banda 150–450 L/h estaba bien —los tres caudales
rondan los 285— y los 40 s de anomalía sostenida ya absorbían el pico de
apertura de más de 1.300 L/h. El único cambio real: el aviso de caudal bajo
exigía antes nada, y ahora exige que la válvula esté abierta. Un caudal con
la válvula cerrada no es una obstrucción sino una válvula que no cierra, y
ahora tiene su propio mensaje.


### 7.18 El déficit por zona solo se recalcula una vez al día — el panel mentía en vivo

Maxi, 22/09: *«en el panel de riego veo absurdo lo de próximo ciclo, siempre
pone sin riego pendiente y con todo a 0»*.

No era un fallo del riego. `sensor.zona_*_deficit_acumulado` y
`volumen_objetivo` solo se recalculan dentro de `_ejecutar_ciclo`, una vez al
día, sobre amanecer −35 min. El resto de las 24 horas se quedan congelados
en lo que quedó justo después del último riego.

Con el umbral configurado —0,5 mm en las tres zonas, que es `DEFECTO_UMBRAL`
sin más, prácticamente «cualquier déficit medible dispara»— y una ET₀ diaria
de 3-4 mm con el factor en 1,0, el sistema riega **todos los días** y el
déficit vuelve a ~0 nada más regar. Eso no es un error: es exactamente lo
esperable en goteo con reposición íntegra (§4.2, §7 de la decisión del
coeficiente). Pero significa que la tabla por zona se queda mostrando 0 mm /
0 L durante prácticamente toda la jornada, mientras
`sensor.balance_hidrico_et0_acumulada_del_periodo` —ese sí en vivo, se toca
en cada refresco del coordinador— va subiendo por detrás sin que el panel lo
refleje en la previsión por zona.

Comprobado en directo el 22/09 a las 22:12: déficit por zona = 0,0 mm en las
tres, «Sin riego pendiente» en la cabecera, y sin embargo la ET₀ acumulada
del periodo marcaba 3,96 mm. Recalculando a mano con la misma fórmula que usa
el coordinador (`deficit + et0_periodo × Kc × factor − lluvia`, capado a
[0, techo]): Frutales 394 L, Aptenia 174 L, Cipreses 79 L — el riego que de
hecho se aplicó horas después.

**Solución: la sección «Previsto para el próximo ciclo» ya no muestra el
volumen congelado.** Es una plantilla markdown que recalcula la proyección
en vivo con los mismos datos que verá el ciclo real: el déficit almacenado
más `et0_acumulada_del_periodo` (en vivo) por Kc y factor (leídos de los
atributos `kc_mes`/`factor_zona` que ya expone `deficit_acumulado`, sin
duplicar el cálculo en el frontend) menos la lluvia efectiva, con una barra
de progreso de texto sobre el techo de cada zona.

Se retiraron los tres `gauge` que apuntaban a `volumen_objetivo` —esa
entidad sigue existiendo y sigue siendo correcta para lo que es: el volumen
que *se aplicó* en el último ciclo ejecutado, no una previsión en vivo—.
Usarla en un medidor bajo el título «Previsto» era el origen exacto de la
confusión: parecía una previsión y era una foto fija de ayer.

No se ha tocado el coordinador. El déficit sigue —y debe seguir— recalculándose
solo una vez al día: es el momento en que la válvula realmente decide, y
recalcularlo en cada refresco (cada minuto) no cambiaría cuándo riega, solo
complicaría el código para mover el problema del panel al backend. El punto
correcto para arreglar esto era la vista, no el dato.


### 7.19 v0.3.6 dejó la mitad del panel sin arreglar, y el arreglo tenía un bug propio

Maxi, tras desplegar v0.3.6: *«sigo viendo todo a 0»*.

Dos fallos, uno detrás de otro:

**1. Arreglé solo la mitad del panel.** §7.18 sustituyó los tres `gauge` de
la sección «Previsto para el próximo ciclo» por una proyección en vivo, pero
la **cabecera** de encima —el titular grande y la tabla Zona/Estado/Déficit/
Previsto, que es literalmente donde sale el texto «Sin riego pendiente» que
Maxi citó en la queja original— seguía sumando `volumen_objetivo`
(congelado) exactamente igual que antes. Con el umbral en 0,5 mm esa suma
es 0 casi todo el día, así que la cabecera seguía anunciando «sin riego
pendiente» justo encima de una sección que ya decía 648 L. Un panel
contradiciéndose a sí mismo.

Arreglado con la misma fórmula de §7.18 (`deficit + et0_acumulada × Kc ×
factor − lluvia`, capada a [0, techo]) aplicada también al titular y a la
tabla, que ahora muestra «Déficit + hoy» en vez de «Déficit» a secas, para
dejar claro que es una proyección y no el valor congelado del último ciclo.

**2. El primer intento de arreglo tenía un bug de `.replace()`.** Los
marcadores `SENSOR_ET0_ACUM` y `SENSOR_LLUVIA` pasan a usarse **dos veces**
en la plantilla de la cabecera —una para la proyección en vivo, otra en la
línea informativa de siempre—, y `vistaResumen()` los sustituía con
`String.prototype.replace()`, que solo reemplaza la **primera** ocurrencia.
La segunda se quedaba como el literal `SENSOR_ET0_ACUM` sin sustituir, y
`states('SENSOR_ET0_ACUM')` en Home Assistant simplemente no existe →
plantilla vacía → 0. Lo cazó `tests/test_estrategia.mjs` al añadir la
comprobación (nueva, §5d) de que no quede ningún marcador `SENSOR_*` sin
sustituir en la cabecera. Cambiados los ocho `.replace()` de la cadena a
`.replaceAll()`.

Lección para el propio proceso: verificar en el navegador *cada* sección que
se toca, no solo la que se acaba de escribir. El 22/09 comprobé visualmente
la sección «Previsto» y la di por buena sin bajar a mirar si la cabecera —a
la que no había tocado ese día, pero que comparte el mismo problema de raíz—
seguía diciendo lo contrario tres líneas más arriba.


### 7.20 Siete pruebas del coordinador dependían del mes en que se ejecutaban

El 05/10 la suite dio 7 fallos que el 22/09 no daba, sin ningún cambio de
código en medio: «Frutales: 3.10 × 0.71 × 140 m² = 273 L (esperado 308)», más
los del techo, la helada, la zona bloqueada y la simulación.

La cifra delataba la causa: 273 L = 3,10 × **0,63** × 140, y 0,63 es el Kc de
octubre de Frutales (0,71 el de septiembre). `coordinador.kc()` lee el mes de
`dt_util.now()`, que las pruebas no fijaban, mientras que los valores
esperados estaban escritos con el Kc de septiembre. Pasaban hasta el 30/09 y
fallaron desde el 01/10.

No era un defecto del riego —usar el Kc del mes en curso es el comportamiento
correcto— sino de la prueba, y se habría repetido cada vez que cambiase el Kc.

`test_coordinador()` envuelve ahora el cuerpo (`_coordinador()`) con
`dt_util.now` fijado al 14/09/2026 a mediodía, la misma fecha en que está
anclado el amanecer simulado. Comprobado ejecutándolas el 05/10: 7 fallos
antes y 91 pruebas en verde después, con el reloj real en octubre.

Lección: una prueba que usa `dt_util.now()` indirectamente (aquí, vía `kc()`)
necesita el reloj fijado igual que lo necesita `utcnow`; y un «todo en verde»
no vale para el día siguiente si el resultado depende de la fecha.


### 7.21 Icono de la integración: carpeta `brand/` dentro de la propia integración

El icono que HA muestra en *Ajustes → Dispositivos y servicios* ya no sale del
repositorio `home-assistant/brands` para las integraciones propias: HA 2026.x
sirve `custom_components/<dominio>/brand/` (`components/brands`; la integración
«tiene marca» si existe esa carpeta). Verificado leyendo el código de HA 2026.9.

- Solo reconoce ocho nombres (`icon.png`, `logo.png`, sus `@2x` y las cuatro
  variantes `dark_*`). **Cualquier otro lo ignora sin avisar**, de ahí que
  `tests/test_riego.py::test_icono` cruce los nombres con `ALLOWED_IMAGES`, la
  lista de la propia HA, en lugar de duplicarla y que se desincronice.
- Con `icon.png` basta: HA tiene una cadena de reemplazos (`logo.png` →
  `icon.png`, `icon@2x.png` → `icon.png`, `dark_icon.png` → `icon.png`…).
  Pasando la carpeta por el resolvedor real de HA, las ocho peticiones
  posibles se atienden desde ella y ninguna cae al CDN. Se entregan
  `icon.png` (256×256) e `icon@2x.png` (512×512). Los `logo` usan el icono
  como reemplazo; una versión apaisada con el nombre queda como mejora opcional.
- Diseño: una gota de agua con un brote blanco sobre fondo transparente. El
  azul se ve igual de bien en tema claro y en oscuro, así que no hay variantes
  `dark_*`; sigue legible a 24 px.
- Se genera con `tools/generar_icono.py` (Pillow) en vez de guardar solo el PNG:
  así se puede retocar la forma sin perder el original. Dibuja a 2048 px y
  reduce con LANCZOS para que los bordes salgan suaves sin librerías de SVG.
- HA guarda en `hass.data` la lista de integraciones propias la primera vez que
  la necesita y no la reescanea: el icono aparece tras actualizar desde HACS
  **y reiniciar**, no antes.


### 7.22 El interruptor de la válvula puede mentir: falsa alarma del 27/09

El 27/09 a las 16:30 el vigilante de Telegram avisó de que la válvula de
Aptenia llevaba más de 2 h abierta. No era cierto: el caudal estuvo a 0 todo el
tiempo. Cronología (hora local), reconstruida con el historial y el registro:

- 06:25 — el ciclo abre Aptenia: `switch.riego_aptenia` y
  `binary_sensor.riego_aptenia_valve_work_state` pasan a `on`.
- 06:57 — termina el riego; la válvula se cierra sola y `valve_work_state`
  pasa a `off`. **El interruptor no**: Zigbee2MQTT no publicó el cierre y HA lo
  siguió viendo en `on`.
- 14:29 — reinicio. Zigbee2MQTT republica el estado que tenía guardado, `on`, y
  arranca de cero la cuenta de 2 h del vigilante.
- 16:30:16 — salta el aviso. El desfase de exactamente 2 h con el regreso del
  `on` tras el reinicio, coincidente al microsegundo, es lo que lo delató.
- 16:30:46 — la válvula informa por fin `off`; el registro no muestra ningún
  usuario detrás.

En los ocho días siguientes no se ha repetido: interruptor y `valve_work_state`
se encienden y apagan con cada riego. Pero ya se sabe que puede pasar.

**La integración no se dejó engañar**: `coordinator._regando()` mira el caudal,
no el interruptor, y la zona siguió en «acumulando» todo el día. El que se fiaba
del interruptor era el vigilante, en dos sitios, y ambos se han cambiado:

- **«Válvula abierta demasiado tiempo»** pasa a ser «**pasa agua** demasiado
  tiempo»: `sensor.riego_*_flow` por encima de 1 L/h sostenido durante el mismo
  tiempo de §7.17 (3 h 15 / 2 h / 1 h 45). Además de no fiarse del interruptor,
  así detecta una válvula atascada aunque ella misma no lo sepa, que con el
  interruptor era invisible: a caudal normal (~285 L/h) tampoco lo cazaba el
  vigilante de caudal, cuya banda es 150–450.
- **«Obstrucción» frente a «válvula que no cierra»** en el vigilante de caudal
  ya no pregunta al interruptor sino a `valve_work_state`. Ahí no sirve el
  caudal: es justo lo que se quiere clasificar.

`valve_work_state` se eligió con datos, no por intuición: siguió exactamente
cada riego de Aptenia (revisado del 27/09 al 05/10) y de Frutales (del 28/09
al 05/10), incluido el del 01/10,
cuando HA se reinició en mitad del riego de Frutales (07:28) y la válvula
siguió sola hasta cerrarse a las 07:35 —buena prueba, de paso, del diseño
«dispara y olvida» de §4.2—.

### 7.23 La lluvia: medida entre ciclos y aplazamiento por probabilidad (v0.4.0)

El 07/10, al repasar cómo había tratado el sistema la lluvia de esa semana,
salieron dos defectos. Ninguno había costado agua todavía, pero los dos iban a
repetirse. Horas en hora local.

**Regaba justo antes de llover.** El 06/10 el ciclo de las 06:56 regó
239/95/50 L, y a las 07:17 empezó a llover: 8,41 mm hasta las 12:22. AEMET
daba una probabilidad alta, pero repartía la cantidad a 0,1 mm por hora:
unos 0,7 mm en 24 h, lejos de los 3 mm del umbral. No fue un caso raro: AEMET
publica así las cantidades horarias, y la previsión del 08/10 vuelve a ser
6 h al 75 % con 0,1 mm/h (0,6 mm). Con esta fuente, sumar milímetros casi
nunca aplaza; la probabilidad sí avisa.

Regla nueva: se aplaza si la cantidad prevista llega al umbral (3 mm, como
antes) **o** si en el horizonte hay al menos 3 horas con una probabilidad del
70 % o más. Las dos cifras se ajustan en Configurar (§7.25); con 0 horas el
criterio de probabilidad queda desactivado. AEMET da la probabilidad por tramos de 6 h
(00–06, 06–12, 12–18 y 18–24), así que en la práctica basta un tramo al 70 %
o más. Con previsión diaria, cada día probable cuenta como 24 h.

Equivocarse aplazando sale barato, y ya ha pasado: el 17/09 se aplazó por
lluvia que no cayó (§7.15). El déficit se conserva y el aplazamiento sigue
limitado a un día: si al día siguiente la previsión sigue igual, se riega. En
pleno verano sí hay un coste. Hay que reponer dos días de golpe, y el techo
de la zona puede no llegar (800 L son 5,7 mm en Frutales), así que el resto
queda para el ciclo siguiente.

**La lluvia se medía con una ventana que no casa con el periodo.** El ciclo
descontaba lo que marcaba `sensor.estacion_meteorologica_24h_rain` en ese
momento. En el ciclo del 07/10 marcaba 5,59 mm, pero entre los dos ciclos
cayeron 8,41 (el contador total pasó de 266,09 a 274,50). Faltan 2,82 mm, por
dos motivos:

- **El periodo entre ciclos no dura 24 h.** La hora de arranque se mueve con
  lo que haya que regar: del 06/10 a las 06:56 al 07/10 a las 07:46 pasaron
  24 h 50 min. Los primeros 50 min no caben en la ventana de 24 h, y ahí cayó
  1,02 mm. Cuando el periodo es más corto pasa lo contrario: la ventana se
  solapa con la del ciclo anterior y una misma lluvia se descuenta dos veces.
- **La estación descarta la lluvia por horas enteras, y una hora antes de
  tiempo.** El 07/10 a las 07:01 el sensor bajó de 8,41 a 5,59 mm: soltó de
  golpe la lluvia de las 07:17 a las 08:00 del día anterior, con 1,80 mm que
  aún estaban dentro de las 24 h.

Además, el panel contaba dos veces la misma lluvia. Tras el ciclo, el sensor
de 24 h sigue marcando una lluvia que ya se ha descontado, y la proyección en
vivo (§7.18) la restaba otra vez. El 03/10 restó los 6,81 mm del día 2 hasta
las 18:00, y el 07/10 restó los 5,59 mm hasta las 08:00.

Solución: un sensor opcional nuevo, el **contador de lluvia total**
(`sensor.estacion_meteorologica_total_rain`). La lluvia pasa a medirse igual
que la ET₀: cada minuto se suma lo que ha subido el contador, el ciclo lo
descuenta y lo pone a cero. Detalles:

- Las lecturas `unavailable` o `unknown` se saltan. La lluvia caída con HA
  parado se recoge en la primera lectura tras el arranque, porque se resta
  del último valor guardado.
- Si el contador baja más de un 10 %, se toma como puesta a cero y lo que
  marca es lluvia nueva. Es el mismo criterio que aplica HA a los
  `total_increasing`. Una bajada menor se toma como ruido: se ignora, y la
  referencia no se mueve, para no contar dos veces la lluvia cuando el
  contador se recupere. En esta estación el contador «total» es en realidad
  el anual (`yearlyrainin`; el total y el anual valen lo mismo), así que se
  pondrá a cero cada 1 de enero.
- La primera lectura solo fija la referencia. Si el contador se configura
  después del último ciclo, lo acumulado no cubre el periodo entero; ese
  primer ciclo sigue usando el sensor de 24 h, y a partir del siguiente se
  usa el contador. Así el cambio no pierde lluvia.
- La lluvia mínima (2 mm) y el tope (20 mm) se siguen aplicando, ahora a la
  lluvia del periodo.

`sensor.balance_hidrico_lluvia_efectiva` cambia de significado: ahora es la
lluvia efectiva del periodo en curso y vuelve a 0 en cada ciclo, como la ET₀
acumulada. Lleva dos atributos nuevos: `lluvia_medida_mm` (antes de aplicar
el mínimo y el tope) y `fuente` (`contador` o `24 h`). La proyección del
panel acierta sin tocar la estrategia. La gráfica diaria «Lluvia efectiva»
(máximo del día) mantiene un efecto que ya tenía: la lluvia de una tarde
aparece también al día siguiente, hasta el ciclo.

El evento `riego_evento` del ciclo lleva campos nuevos: `lluvia_medida`,
`fuente_lluvia`, `horas_lluvia_probable` y `probabilidad_lluvia_max`.

### 7.24 «Saltar el próximo riego» no saltaba nada; la probabilidad pasa a control (v0.4.1)

Maxi pidió poder cambiar el 70 % de §7.23 sin entrar en Configurar. Al repasar
qué otros ajustes merecía la pena tener a mano salió un fallo que venía de la
primera versión.

**`riego.saltar_dia` no saltaba el riego.** Su descripción decía que el
próximo ciclo solo acumularía déficit. En realidad encendía `aplazado_lluvia`,
la marca que impide aplazar por lluvia dos días seguidos, y el ciclo la lee
como «ayer ya se aplazó: hoy se riega pase lo que pase». Así que el ciclo
siguiente regaba normal: en una prueba con 3 mm de ET₀ envió 294 L. De paso
anulaba un posible aplazamiento por lluvia de ese día y dejaba el panel en
«Ciclo aplazado por lluvia prevista». Ninguna prueba cubría el servicio.

Ahora hay un interruptor **«Saltar el próximo riego»**
(`switch.balance_hidrico_saltar_el_proximo_riego`), en el dispositivo Balance
Hídrico y bajo la cabecera del Resumen del panel automático, con una marca
propia:

- Es un interruptor y no un botón para que se vea si hay un salto pendiente y
  se pueda deshacer. Se apaga solo después del ciclo saltado.
- El ciclo saltado suma la ET₀ y la lluvia del periodo como cualquier otro; el
  déficit se conserva, se avisa por Telegram y el ciclo siguiente riega.
- Solo afecta al ciclo programado. Un `riego.ejecutar_ciclo` lanzado a mano es
  una orden explícita de regar: riega y deja el salto pendiente.
- No toca `aplazado_lluvia`: saltar no cuenta como aplazamiento por lluvia.
- `riego.saltar_dia` sigue existiendo y ahora enciende este interruptor.

La probabilidad pasó además a ser un control en vivo
(`number.balance_hidrico_probabilidad_de_lluvia`) y salió de Configurar. Duró
poco: se deshizo el mismo día, antes de publicarse, con la decisión de §7.25.

### 7.25 Cada ajuste se cambia en un solo sitio: «Configurar» (v0.5.0)

Al poner la probabilidad como control (§7.24) salió a la luz un defecto de
diseño que venía de la primera versión. La superficie, el umbral, el techo y
el coeficiente de cada zona se podían cambiar en dos sitios: en Configurar →
Zonas y con su `number` en el panel. El `number` guardaba su valor en el
almacén, y `valor_zona()` lo prefería siempre; así que, en cuanto se tocaba
uno, el mismo campo de Configurar dejaba de aplicarse sin ningún aviso. Con
el modo simulación pasaba igual entre su interruptor y la casilla del paso
«Planificación del ciclo».

Maxi decidió que los ajustes se cambien **solo en Configurar** y que el panel
solo los muestre. Queda así:

- **Ajustes, solo en Configurar.** Por zona: superficie, umbral, techo,
  coeficiente y Kc. Del sistema: todo lo de previsión, incluida la
  probabilidad (vuelve al paso «Previsión de lluvia y protecciones»).
  Guardar recarga la integración en un par de segundos, sin perder nada: el
  déficit y los acumulados están en el almacén.
- **Interruptores, solo con su switch.** Simulación, zona habilitada y saltar
  el próximo riego son estados de uso diario, no ajustes, y su valor vive en
  el almacén. La simulación sigue en el alta, para empezar con ella puesta,
  pero sale de las opciones.
- **Se retiran los `number`.** Los 12 de zona y el de probabilidad. La
  integración borra del registro, al arrancar, cualquier entidad `number`
  suya: si no, quedarían para siempre como «ya no las proporciona la
  integración».
- **El panel muestra los ajustes como atributos** del sensor de déficit de
  cada zona: `superficie_m2` y `techo_l` (nuevos), junto a `umbral_mm` y
  `factor_zona`. La cabecera y «Previsto» proyectan con ellos, y el Detalle
  los enseña en una tarjeta de solo lectura.

**Migración.** Si algún ajuste se había tocado con su `number`, al arrancar
se copia a la configuración antes de borrarlo del almacén. Sin eso, quitar los
controles podía cambiar en silencio la dosis de una zona. En esta
instalación no había ninguno: el 07/10 el almacén no guardaba ningún ajuste
de zona, y los doce `number` valían lo mismo que Configurar (140/80/45 m²,
umbral 0,5 mm, techos 800/450/350 L, coeficiente 1,0).

**El panel de Maxi no es el automático.** `riego-balance` es una copia fija,
retocada a mano (baterías, válvulas, lluvia diaria del contador), no la
estrategia. Los cambios de la estrategia no le llegan solos: hay que
editarlo aparte cuando cambian las entidades. Leía la superficie y el umbral
de los `number`, así que se actualiza a mano a la vez que se instala v0.5.0.

### 7.26 Datos personales: las coordenadas de la casa estaban en las pruebas (13/10/2026)

Una revisión de seguridad de todos los repositorios encontró en
`tests/test_riego.py` las coordenadas exactas de Home Assistant (las de la
casa, con unos 10 m de precisión; no se repiten aquí), publicadas desde la
v0.1.1 (13/09/2026). Este repositorio es público porque HACS no lee privados,
así que cualquiera podía ver dónde está la casa, y cruzarlo con lo que
cuentan los repos del videoportero y de las matrículas.

**Arreglo**: las pruebas usan el centro de Alicante, aproximado (`38.35,
-0.48`). La ET₀ solo depende de la posición por la geometría solar, y unos
pocos kilómetros no la mueven: con HA 2026.10.1 pasan las 140 comprobaciones,
igual que antes, y solo cambia el cuarto decimal de tres valores
(0,2090 → 0,2089 mm/h; 0,2165 → 0,2166 mm/h). La integración no cambia (lee
la ubicación de `hass.config`), así que no se sube la versión.

**Historial reescrito el mismo día**, a petición de Maxi: primero se cambió
solo la última versión (commit `35ad78b`, ya publicado), y luego se reescribió
el historial con `git filter-branch` para que ningún commit las contenga. En
cada uno de los 24 commits que tenían el fichero cambió solo esa línea.
Comprobado commit a commit: mismos autores, fechas y mensajes, nada más
distinto, y el árbol final idéntico al de `35ad78b`. El único mensaje tocado es
el de aquel commit, que citaba el hash de la v0.1.1 (ahora `ab289ce`); este
commit lo sustituye. Se publicó con un push forzado.

Cómo se hizo, por si hay que repetirlo: la reescritura se preparó en una
copia aparte (Claude Code no puede reescribir el repo de trabajo); Maxi la
trajo con `git fetch` + `git reset --hard`, y forzó el push desde GitHub
Desktop (Repository → Force Push). El git de la terminal no tiene
credenciales de GitHub: pide usuario. **No pulsar «Pull origin»** en ese
momento: mezclaría el historial viejo con el limpio. Después se limpió el
repo local (`git reflog expire --expire=now --all` y `git gc --prune=now`) y
se comprobó que no queda ningún objeto con las coordenadas.

Consecuencias:

- **Todos los hashes desde la v0.1.1 cambiaron.** Equivalencias:

  ```
  d847329 → ab289ce  v0.1.1: arreglar el 400 al abrir el flujo de configuración
  069331c → 0af444b  v0.2.0: presión opcional y entrada de irradiancia por lux
  62adddb → 62effb8  v0.2.1: reparar el campo de factor de lux y el del piranómet
  1a4cf5e → 2c77897  Documentar la corrección del bug de viento en el paquete de 
  1e59ac3 → f907def  v0.2.2: el paso final del alta es un menú, no una casilla
  68cf63e → a9331a4  v0.2.3: ningún booleano obligatorio en los formularios
  fc810cc → 1829c41  v0.2.4: un ciclo manual ya no cancela el programado
  2d20032 → 0543106  v0.3.0: arreglar la estrategia de panel
  6e9831a → 14b587d  v0.3.1: los avisos de Telegram no llegaban, y arreglos del p
  8951d30 → 7f2828d  v0.3.2: migrar via_device a via_device_id
  0ec8fc4 → ea770ac  Corregir la caracterización del bug de ET₀ y validar los tec
  c3067b6 → 7adaa75  v0.3.3: rangos usables en los ajustes por zona
  7a00177 → 7eb9f15  v0.3.4: el panel, en dos vistas complementarias
  0db1eb2 → 02fd0d0  v0.3.5: sección «Último riego» en el Resumen
  e62aaa5 → 03b9462  Recalibrar los vigilantes de Telegram a los techos nuevos
  70b9bd1 → 9fd8542  v0.3.6: "Previsto para el próximo ciclo" pasa a ser una proy
  04cb7e9 → 623ad98  v0.3.7: la cabecera del Resumen también pasa a ser una proye
  edd161f → aa0a990  Tests: fijar el reloj del coordinador; fallaban desde el 1 d
  f442339 → ff71d4d  v0.3.8: icono de la integración (una gota con un brote)
  44ec86b → fc8cbde  Docs: CLAUDE.md al día tras el corte y el borrado del sistem
  00c5126 → e47cfcc  Docs: el interruptor de la válvula puede mentir (falsa alarm
  d5c1591 → a207258  v0.4.0: lluvia medida entre ciclos y aplazamiento por probab
  b261015 → 351c476  v0.4.1: «Saltar el próximo riego» y probabilidad de lluvia e
  412f3ab → d169dd3  v0.5.0: cada ajuste se cambia en un solo sitio, «Configurar»
  ```

- **HACS** sigue el repo por commit: verá el commit nuevo como una
  actualización, pero los ficheros instalados son idénticos (las pruebas no se
  instalan). Se puede actualizar sin reiniciar.
- **GitHub sigue enseñando los commits viejos** a quien tenga su hash (y el
  registro de actividad del repo enlaza el push forzado) hasta que su soporte
  los purgue. Justo después del push la API y raw.githubusercontent seguían
  sirviendo el commit viejo de la v0.1.1 con las coordenadas. Ticket abierto
  el 13/10/2026 (Repositorios → Funciones del repositorio, con el primer
  commit cambiado y el antiguo extremo de la rama); pendiente de respuesta.
  **No usar la opción «Eliminaciones»** del formulario: borra el repo entero. Y no se puede retirar lo que alguien ya
  hubiera copiado (el 13/10 el repo no tenía forks ni estrellas).

**Regla**: en este repositorio no entran datos reales que identifiquen la
casa ni a nadie (coordenadas, IPs públicas, nombres, matrículas, ids de
dispositivos). Los datos meteorológicos reales del 12/09 que usa la prueba
de ET₀ sí pueden quedarse: no dicen dónde está nadie.

### 7.27 La marca de fuga de la válvula, y por qué bloquear por ella no tenía salida

Cipreses no regó del 10/10 al 13/10. El 09/10, a los 33 s de cerrar tras regar
126 L, su válvula pasó a informar `water_leakage`, y la integración la bloqueó
como hacía con cualquier estado de fallo. No había fuga: el caudal marcaba 0 y
Maxi no vio que goteara. El 13/10 la abrió y cerró a mano, y a los 33 s
volvió a `normal_state`.

El historial muestra siempre el mismo patrón:

| Fecha | Qué pasó | Estado 33 s después |
|:--|:--|:--|
| 23/09 | Cierre tras regar | `water_leakage` (37 h) |
| 24/09 | Apertura y cierre a mano | `normal_state` |
| 09/10 | Cierre tras regar | `water_leakage` (4 días) |
| 13/10 | Apertura y cierre a mano | `normal_state` |

La documentación de Zigbee2MQTT no explica cómo se detecta la fuga ni cómo se
borra; solo dice que el dato es de solo lectura. Una reseña la describe como
un hilillo de agua que pasa con la válvula cerrada. Lo que se deduce de los
datos: la válvula comprueba si gotea unos 30 s después de cada cierre, y el
resultado se queda hasta el cierre siguiente. Con ese funcionamiento,
bloquear el riego por fuga era un callejón sin salida. La integración no
abría la válvula, la válvula no se volvía a cerrar y la marca no se borraba
nunca. Además, bloquear no protegía de nada: no cierra la válvula, y si de
verdad gotea cerrada, regar no lo empeora.

La primera respuesta (v0.5.1, que no llegó a publicarse) fue que la fuga
solo avisara y se regara igual, y que la falta de agua siguiera bloqueando. Maxi
señaló que la falta de agua tiene el mismo problema y que la válvula ya se
protege sola. La solución final está en §7.28: sin bloqueos, y comprobando
después lo que riega cada válvula.

Ya pasó en septiembre (§2.5): entonces se resolvió con
`binary_sensor.<zona>_bloqueada`, para que se viera, pero el bloqueo seguía.

De paso se vio que `real_time_irrigation_volume` acumula entre aperturas
manuales: tras la prueba del 13/10 marcaba 142 L (126 + 16). Es la incidencia
[Koenkk/zigbee2mqtt#32918](https://github.com/Koenkk/zigbee2mqtt/issues/32918).
Un programa de riego por volumen sí lo pone a cero (Frutales y Aptenia
coinciden con su último ciclo), así que a la integración no le afecta. Solo
movió un poco el caudal aprendido de Cipreses (274 → 278,5 L/h).

### 7.28 Sin bloqueos: la válvula se protege sola y la integración comprueba lo que riega (v0.6.0)

Después de §7.27, Maxi preguntó si la falta de agua (`water_shortage`) no
tendría el mismo problema que la fuga, con la válvula ya configurada para
cerrarse sola si no llega agua. Lo tiene:

- **La falta de agua solo se puede detectar con la válvula abierta**: es «no
  pasa agua estando abierta». Si su marca dura hasta la apertura siguiente,
  como la de fuga, bloquear el riego por ella lleva al mismo callejón sin
  salida. No hay datos para confirmarlo: entre el 13/09 y el 13/10 ninguna
  de las tres válvulas informó nunca de falta de agua.
- **La válvula ya se protege sola.** Las tres tienen
  `auto_close_when_water_shortage` encendido (firmware 4100, la 1.0.4, la
  mínima que lo admite): si no llega agua, se cierran a los 30 min.
- **Lo único que protegía el bloqueo era el déficit.** La integración manda
  la dosis y se olvida (§4.2): pone el déficit a cero al enviar. Si no llegaba
  agua, la necesidad de ese día se perdía.

Decisión de Maxi: quitar los bloqueos y todo lo que sea redundante, y
comprobar después de cada riego lo que de verdad se regó.

**Qué se ha quitado:**

- El bloqueo del riego por `current_device_status`, con cualquier valor.
- `binary_sensor.<zona>_bloqueada` y el estado `bloqueada` de
  `sensor.<zona>_estado`. La integración los borra del registro al arrancar.
- El aviso de fuga de v0.5.1. La automatización «Notificaciones Riego
  Telegram 1» ya avisa de cada cambio de estado de la válvula: fuga, falta de
  agua y vuelta a normal.
- El campo «Sensor de estado de la válvula» de cada zona, que solo servía
  para bloquear. En las zonas ya configuradas el valor sigue guardado, pero no
  se usa.

**La comprobación.** Así informa una válvula de un riego, con datos de
Frutales del 12/10 (263 L pedidos):

| Hora | Qué publica la válvula |
|:--|:--|
| 06:57:12 | El volumen del riego vuelve a 0 (traía 245 L del día anterior) |
| 06:57:15 | Caudal 1.300 L/h (pico de apertura), luego 200–300 L/h |
| 06:57–07:52 | El volumen sube litro a litro, cada ~12 s |
| 07:52:26 | Volumen 263 L, lo pedido |
| 07:52:27 | Caudal 0 |
| ~33 s después | Estado de la válvula (normal o fuga, §7.27) |

Con eso:

- Al enviar un riego del ciclo, la integración lo apunta como pendiente de
  comprobar: litros pedidos, superficie y la fecha del último riego anterior.
  Solo en las zonas con sensor de caudal y de volumen, y nunca en simulación.
- Cuando el caudal vuelve a 0 después de haber pasado agua, la comprobación se
  hace un minuto después. Un caudal `unavailable` no cuenta como final.
- Si no se ve pasar agua en ningún momento, se comprueba igualmente al cabo de
  1,5 veces la duración estimada más 45 min, que cubre la media hora tras la
  que la válvula se cierra sola. Si a esa hora aún pasa agua, se aplaza otros
  45 min, hasta 4 veces.
- **Lo regado** es el volumen que da la válvula si se vio pasar agua, y 0 si
  Home Assistant estuvo en marcha todo el tiempo y no pasó nada. Si se reinició
  entre medias y no llegó a ver el agua, no se puede saber: se da por regado,
  como antes, y queda en el registro.
- Si falta más de un 5 % (mínimo 5 L), que es la misma tolerancia con la que
  el panel marca ✅, pasa esto:
  - vuelve al déficit lo que falta, en mm (litros ÷ m²), con el tope de déficit
    máximo;
  - «Litros del último ciclo» pasa a lo regado;
  - si no llegó nada, «Último riego» vuelve a la fecha anterior;
  - llega un aviso por la entidad de notificación de la integración;
  - y se dispara `riego_evento` con tipo `entrega_incompleta`.
- **«Litros de la temporada» no puede bajar**: es `total_increasing`, y HA
  toma una bajada como un contador puesto a cero, lo que estropea las
  estadísticas. Por eso, en las zonas que se comprueban, ya no se suman los
  litros pedidos al enviar, sino los regados al comprobar.
- Si un ciclo empieza con alguna comprobación pendiente, la hace primero (paso
  0). Así lo que no llegó entra en el cálculo de ese mismo ciclo.
- Las comprobaciones pendientes se guardan en el almacén, y tras un reinicio se
  vuelven a programar.
- «Litros del último ciclo» lleva dos atributos nuevos: `pedidos_l` y
  `entregados_l`.

**Quién avisa de qué**, para que nada se repita:

| Situación | Quién avisa |
|:--|:--|
| La válvula marca fuga o falta de agua, o vuelve a normal | «Notificaciones Riego Telegram 1» |
| Un riego no llega entero | La integración (su entidad de notificación) |
| La válvula no cierra al llegar a la dosis (desde v0.9.0) | La integración, que además le manda cerrar (§7.32) |
| Pasa agua con la válvula parada, o el caudal se sale de 150–450 L/h | «Vigilancia de caudal anómalo» |
| Pasa agua demasiado tiempo, o el volumen supera el techo | «Notificaciones Riego Telegram 1» |

Fuera del repositorio se cambió lo que dependía del bloqueo. En el panel
`riego-balance` se quitaron la línea «⛔ bloqueada» de la cabecera y los
recuadros «Bloqueada» del Detalle. Y los textos de fuga y falta de agua de
«Notificaciones Riego Telegram 1» ahora explican qué pasa con el riego.

### 7.29 Revisión del 08/11/2026: recargas, sensores que no se podían quitar y robustez (v0.7.0)

El 08/11/2026 se revisaron las siete integraciones propias (código, documentos
y comportamiento en casa). En esta salieron dos fallos que podían estropear el
balance y una lista de cosas a medio hacer. Todo lo de abajo tiene prueba en
`tests/test_riego.py`; lo de la recarga se comprobó además con un Home
Assistant 2026.11 real del venv (alta, recarga a mitad de ciclo y descarga).

**1. Recargar con un ciclo en curso dejaba dos coordinadores vivos.**
Cualquier cambio en Configurar recarga la entrada. `async_parar` cancelaba los
temporizadores, pero no el ciclo que ya corría, que puede pasarse un minuto
dormido entre zona y zona. El ciclo viejo seguía: publicaba en MQTT las zonas
que le quedaban y guardaba su estado en el mismo almacén que el coordinador
nuevo, que ya había cargado el suyo. El que guardara el último ganaba: déficit
o litros duplicados o perdidos. Ahora:

- El ciclo corre en su propia tarea (`entry.async_create_background_task`), y
  `async_parar` la cancela y **espera** a que termine antes de guardar. La
  descarga no sigue hasta entonces, así que el coordinador nuevo lee el estado
  bueno.
- El envío de cada zona y su apunte (déficit descontado, entrega pendiente,
  último riego) van juntos en una tarea protegida: si la cancelación llega
  justo mientras se publica, la orden puede haber salido ya, y entonces tiene
  que quedar apuntada. `async_parar` espera también a esa tarea. La válvula no
  se queda abierta: ejecuta la dosis por volumen y se cierra sola (§4.2).
- Las zonas que quedaban por regar conservan su déficit, y el amanecer **no**
  queda marcado como cumplido. Si al volver a arrancar aún es de noche, el
  planificador repite el ciclo al minuto: lo ya regado tiene el déficit a cero
  y no vuelve a regar, y la ET₀ del periodo es casi nula. Si ya ha amanecido,
  se riega en el ciclo siguiente.
- Un coordinador parado no vuelve a planificar ni a programar comprobaciones,
  y las comprobaciones de entrega lanzadas por temporizador también se cancelan
  (siguen apuntadas en el almacén; el coordinador nuevo las retoma).
- Quien lanzó el ciclo con `riego.ejecutar_ciclo` recibe
  `{"resultado": "cancelado"}`. Si a él lo cancelan (un script parado), el
  ciclo sigue: es de la integración, no de quien lo pidió.

**2. No se podía quitar un sensor opcional.** Home Assistant no manda la clave
de un campo opcional vacío, y el flujo de opciones guardaba
`{**opciones, **cambios}`: el sensor anterior seguía ahí. Era imposible quitar
el viento, la presión, la lluvia, la previsión o la notificación. Ahora las
claves `vol.Optional` del paso que no vengan se guardan como `None`, que tapa
también el valor del alta (vive en `entry.data`). En las zonas no pasaba: se
guarda la zona entera tal como llega.

**Lo demás:**

- **Previsión no disponible.** Con `weather.aemet` en `unavailable`, la llamada
  a `get_forecasts` lanzaba y quedaba un WARNING con la traza entera (pasó el
  08/11 a las 06:59). Ahora se mira antes el estado y se deja un aviso de una
  línea; el ciclo sigue sin previsión, como dice §4.5.
- **MQTT que falla.** `mqtt.async_publish` puede lanzar `HomeAssistantError`, y
  cortaba el ciclo a medias. Ahora, si una zona no se puede enviar (o no tiene
  topic), no se le descuenta el déficit ni se apunta la entrega, llega un aviso
  por la notificación de la integración, la zona sale como `error_envio` en el
  resumen y el ciclo sigue con las demás.
- **Unidades.** Se leen de `unit_of_measurement` con los conversores de Home
  Assistant (`SpeedConverter`, `PressureConverter`, `TemperatureConverter`).
  Antes solo se convertía el viento en km/h, la presión se adivinaba («menos de
  200 es kPa») y los °F no se comprobaban. Sin unidad declarada se mantiene lo
  de antes: viento en km/h, temperatura en °C y la regla de la presión. Una
  unidad desconocida deja un aviso y ese dato no se usa. La helada también usa
  la temperatura convertida.
- **Viento no disponible.** Contaba como 0 m/s sin decir nada. Ahora se trata
  como sin anemómetro (manda el viento mínimo configurado, que es lo mismo que
  daba 0 m/s) y queda un WARNING, una sola vez hasta que el sensor vuelve.
- **Huecos de ET₀.** Los huecos de más de 3 h se siguen descartando, pero ahora
  queda un WARNING con las horas perdidas: el déficit de ese periodo sale por
  debajo y conviene saberlo.
- **Guardado.** El tick de cada minuto escribía el almacén en disco cada minuto.
  Ahora guarda con `async_delay_save` a 5 min, igual que el caudal aprendido y
  la marca de caudal visto; los hitos del ciclo, los servicios y los
  interruptores guardan en el acto, y al parar HA el almacén escribe lo
  pendiente. Si HA se cae de golpe se pierden como mucho 5 min de ET₀
  (centésimas de mm). **No era así hasta la v0.10.1** (§7.34).
- **Riego anterior aún abierto.** Si al enviar una zona su entrega anterior
  seguía pendiente porque aún pasaba agua (un ciclo a mano, o el ciclo repetido
  tras una recarga), la nueva la sobrescribía y esos litros no llegaban nunca a
  la temporada. La orden nueva pone a 0 el volumen de la válvula y reemplaza el
  programa en curso, así que ahora la entrega anterior se cierra justo antes con
  lo que lleve: suma a la temporada y lo que no llegó a dar vuelve al déficit.
  `riego.regar_zona` hace lo mismo.
- **Doble resta de lluvia.** Con el sensor de 24 h, dos ciclos el mismo día
  restaban dos veces la misma lluvia. Ahora se guarda lo que marcaba en el
  ciclo y, si el anterior fue hace menos de 24 h, solo cuenta lo que haya subido
  desde entonces. Como la ventana del sensor se desliza, puede quedarse algo
  corto: peca de regar, no de dejar sin agua. El panel deja también de restar en
  la proyección la lluvia ya descontada. Con el contador de lluvia no pasaba.
- **Zonas borradas.** Al borrar una zona, sus entidades y su dispositivo se
  quedaban en el registro («ya no las proporciona la integración») y su
  déficit, litros y entrega pendiente, en el almacén. Ahora, al arrancar, se
  retiran el dispositivo y las entidades de las zonas que ya no existen, y su
  estado sale del almacén.
- **Al estilo actual de HA.** Los servicios se registran en `async_setup` (con
  `CONFIG_SCHEMA` de solo entradas), una vez, y no se quitan al descargar; el
  coordinador va en `entry.runtime_data` en vez de `hass.data[DOMAIN]`; los
  errores que ve el usuario son `ServiceValidationError` (zona desconocida,
  integración sin cargar, zona sin topic); el manifest lleva
  `single_config_entry: true` (se quita el aborto manual del flujo) e
  `iot_class: local_push`, que es lo que es: todo llega por cambios de estado y
  MQTT. `riego.ajustar_deficit` rechaza en el esquema lo que pase de ±50 mm,
  como su selector.
- **«ET₀ acumulada del periodo»** pasa de
  `measurement` a `total` con `last_reset` en el último ciclo, que es lo que es:
  un acumulado que el ciclo pone a cero. Home Assistant puede abrir un aviso de
  estadísticas por el cambio de clase; se resuelve desde Herramientas para
  desarrolladores → Estadísticas.
- **Ciclo partido en funciones**: balance, motivos para no regar, riego de las
  zonas y riego de una zona. Sin cambios de comportamiento aparte de los de
  arriba.
- **Documentación.** `en.json` tenía 13 descripciones de menos y 6 de más (entre
  ellas la de la simulación en las opciones, que ya no existe); ahora las tres
  traducciones tienen las mismas claves, las cinco descripciones que solo tenía
  el inglés pasan también a `strings.json`/`es.json`, y la prueba de
  traducciones compara todas las claves. El README pide HA 2026.9 (por
  `via_device_id`, §7.9) y `hacs.json` también. Las pruebas de ET₀ cargan
  `et0.py` sin pasar por el `__init__.py` del paquete, así que de verdad corren
  con Python a secas. Se corrige el docstring del huso horario de `et0.py`: el
  desfase es el de la hora de reloj, con el horario de verano incluido.


### 7.30 Reserva de suelo: la lluvia que sobra ya no se pierde (v0.8.0)

**Fecha:** 18/11/2026. Revisión del primer mes de otoño con el riego real
(19/10–18/11), hecha con las estadísticas de HA.

**Qué se vio.** El sistema funcionaba como debía: la ET₀ por ciclo cuadraba
con la climatología de Alicante (2,5 mm/día del 21 al 31 de octubre; 1,74 del
1 al 18 de noviembre), cada dosis era exactamente ET₀ × Kc × superficie,
pedido y entregado coincidían al litro y los tres aplazamientos por previsión
(19/10, 02/11 y 11/11) acertaron. Pero el 20/10 cayeron 13 mm de madrugada, el
ciclo de ese día no regó (bien) y **el del 21/10 regó 305 L en Frutales**
(2,18 mm, la ETc del día) como si el suelo no guardara nada. Lo mismo tras los
8 mm del 03–04/11: un solo ciclo sin regar y al siguiente, la dosis entera.

El motivo es el recorte del déficit a 0 en `_aplicar_balance`: la lluvia
cubre el déficit que hay y el resto se tira. De los 28 mm que llovieron en el
mes, el balance aprovechó unos 5. FAO-56 (cap. 8) modela el balance con el
agotamiento de la zona radicular `Dr ≥ 0`, pero el agua que entra por encima
de la capacidad de campo es percolación; lo que entra **por debajo** se queda
en el suelo y la planta la usa los días siguientes. Con el déficit siempre
cerca de 0 (umbral 0,5 mm, riego diario) la zona radicular está casi llena
todo el tiempo y una lluvia de 13 mm sí percola en parte, pero no entera: un
frutal con raíces a 50–60 cm en un suelo franco tiene 40–50 mm de agua
fácilmente aprovechable.

**Decisión (Maxi, 18/11/2026):** cada zona tiene una **reserva de suelo** en
mm, en Configurar. El déficit puede bajar hasta `-reserva`; por debajo, la
lluvia se pierde como hasta ahora. Los días siguientes la ET₀ sube el déficit
desde ahí y no se riega hasta que vuelve a superar el umbral. Con la reserva a
0 (valor por defecto, y el de las zonas existentes mientras no se toque) el
comportamiento es idéntico al anterior.

**Cómo está hecho.**

- `Z_RESERVA` (`reserva`, mm, 0–50) en el formulario de zona, junto al
  coeficiente; `DEFECTO_RESERVA = 0`.
- Todo recorte del déficit pasa por `_acotar_deficit(zid, valor)`: entre
  `-reserva` y el déficit máximo. Lo usan el balance, la proyección que
  planifica la hora, el descuento al regar, la devolución de lo que la
  válvula no dio y `riego.ajustar_deficit` (que antes tampoco dejaba bajar
  de 0).
- El sensor de déficit publica `reserva_mm` junto a los demás ajustes; con
  reserva el estado puede ser negativo, y `falta_para_regar` lo refleja.
- Panel (estrategia): fila «Reserva de suelo» en los ajustes; la proyección
  en vivo recorta a `-reserva` en vez de a 0 y, cosa que antes no hacía,
  **solo cuenta litros si la proyección llega al umbral** (antes anunciaba
  «42 L previstos» con 0,3 mm de déficit, que el ciclo no iba a regar). En
  el Detalle, «🪣 el suelo aún guarda X mm de lluvia» mientras el déficit es
  negativo. El panel fijo `riego-balance` de casa es una copia (§7.25) y se
  retoca aparte.
- Prueba 20 del coordinador: 13 mm de lluvia dejan Frutales (reserva 10) en
  −10 mm y Aptenia (sin reserva) en 0; al día siguiente, con 3 mm de ET₀,
  Frutales no riega y queda en −7,87 mm mientras Aptenia riega sus 132 L.

**Valores puestos el 18/11/2026 a las 23:38** (decisión de Maxi, por la API
de opciones desde su navegador, tras reiniciar HA con la 0.8.0 cargada):

| Zona | Umbral (antes 0,5) | Reserva | En noviembre | En verano |
|---|---|---|---|---|
| Frutales | 3 mm | 10 mm | ~420 L cada 3–4 días | a diario, ~500 L |
| Aptenia | 2 mm | 5 mm | ~160 L cada 3 días | a diario, ~260 L |
| Cipreses | 4 mm | 8 mm | ~180 L cada 6 días | ~210 L cada 2 días |

El umbral también sube: en mm de déficit, un umbral fijo riega a diario en
verano y espacia los riegos solo cuando la ETc baja, que es lo que se quería
(riego más hondo y menos frecuente en otoño e invierno sin tocar nada en
julio). El primer ciclo con los valores nuevos es el del 19/11; con el déficit
a 0 y ~0,9 mm/día de ETc, Frutales regará hacia el 22/11, Aptenia hacia el
21/11 y Cipreses hacia el 24/11, salvo lluvia. Orientación que se usó: la
reserva no debería pasar del agua fácilmente aprovechable de la zona radicular (frutal
50–60 cm, 40–50 mm; tapizante 15–20 cm, 10–15 mm; seto 40–50 cm, 30–40 mm) y
conviene empezar por una fracción: 10–15 mm en Frutales, 5 mm en Aptenia y
8–10 mm en Cipreses. La lluvia efectiva sigue capada a 20 mm por ciclo
(`lluvia_cap`), así que una reserva mayor que eso no se llenaría nunca de una
vez.


### 7.31 `DeviceInfo` pasa a ser una dataclass (v0.8.1)

**Fecha:** 03/12/2026. Tras actualizar a Home Assistant 2026.12 (Python 3.14),
el registro avisaba en cada arranque de que la integración «sets
`DeviceInfo['via_device_id']`», en `entity.py`. Desde esa versión `DeviceInfo`
ya no es un `TypedDict` sino una dataclass, y todo el acceso de diccionario
(`info["clave"]`, `"clave" in info`, `.get()`, `.keys()`, `.items()`,
`.update()`, `**info`, compararla con un `dict`) queda como capa de
compatibilidad que se retira en **2027.12**.

Se revisó toda la integración y solo había un punto: `info_zona` creaba el
`DeviceInfo` y después le añadía `via_device_id` por clave (§7.9). Ahora
reúne los campos en un diccionario corriente y construye el `DeviceInfo` de
una vez, con `via_device_id` solo si hay id de sistema. Pasar los campos por
nombre al constructor vale igual para la dataclass y para el `TypedDict` de
las versiones anteriores, así que `hacs.json` sigue pidiendo 2026.9.0. El
resto ya estaba bien: `info_sistema` construye de una vez, `__init__.py` llama
a `async_get_or_create` con argumentos sueltos y lo que lee con
`.identifiers` son entradas del registro, no `DeviceInfo`.

Prueba nueva (`test_device_info`): crea los `DeviceInfo` vigilando el aviso
de HA (`_report_deprecated_mapping_use`), comprueba los campos y recorre con
`ast` los módulos de la integración para que nadie vuelva a leer, escribir o
desempaquetar un `DeviceInfo` como diccionario. Con el código anterior falla
en las dos cosas. Las pruebas pasan ahora con HA 2026.12.0, que es lo que
instala el venv.

### 7.32 Cierre de seguridad: si la válvula no cierra, se le manda cerrar (v0.9.0)

Salió en la auditoría del 22/12/2026. La integración manda la dosis y confía
en que la válvula cierre sola (§4.2). Si no lo hacía (motor atascado, contador
parado, programa perdido), nadie cerraba el agua: la comprobación de §7.28
mira que no *falte*, y las dos automatizaciones de Telegram avisan de que
sobra, pero ninguna la corta. Maxi pidió arreglarlo ese mismo día.

**Qué hace.** Cada orden de riego que envía la integración, sea del ciclo o de
`riego.regar_zona`, queda apuntada, y cada minuto se mira si la válvula ya ha
cerrado:

| Lo que se ve | Lo que hace |
|:--|:--|
| Dosis dada y sin agua | Se acabó: deja de vigilarla, sin decir nada. Es lo normal |
| Dosis dada y sigue pasando agua 5 min | Le manda cerrar |
| Ha pasado 1,5 veces la duración estimada, pasa agua y el contador lleva 10 min quieto | Le manda cerrar: el contador no sirve para saber si ha llegado a la dosis |
| Tarda mucho, pero el contador avanza | Nada: riega despacio, y acabará |
| Sin agua a media dosis | Espera 35 min, porque puede volver; la válvula se cierra sola a los 30 (§7.28) |
| El caudal está `unavailable` o `unknown` | No decide nada hasta que vuelva |

La orden de cerrar es `{"state": "OFF"}` en el mismo topic de la zona. Si sigue
pasando agua la repite a los 5 min, a los 10, a los 15… y luego cada media
hora, hasta que pare. Avisa la primera vez, la segunda (que ya pide cerrar la
llave de paso) y cuando deja de pasar agua; las demás van en silencio. Cada
orden dispara `riego_evento` con tipo `valvula_no_cierra`.

Las órdenes pendientes se guardan en el almacén: tras un reinicio se siguen
vigilando, con las cuentas de tiempo a cero. En simulación no se envía nada,
así que no hay nada que vigilar.

**Con qué se decide.** Los márgenes salen de los 13 riegos que hubo entre el
21/11 y el 17/12:

- El agua para 1,5 s después de llegar a la dosis, en los 13. Con 5 min de
  margen no hay riego normal que se acerque.
- Regando, el contador suma un litro cada ~12 s, y nunca tardó más de 26 s.
- **El caudal va de 100 en 100 L/h, redondeando hacia abajo.** Un hilo de agua
  sale como 0, así que «caudal 0» no basta para darla por cerrada: si el
  contador se ha movido en los dos últimos minutos, también pasa agua.
- Al enviar la orden, el contador tiene aún el total del riego anterior, que
  puede ser mayor que la dosis nueva. Por eso no cuenta hasta que se mueve.

**Lo que se descartó:**

- *Cortar por tiempo a secas.* Cortaría un riego lento (poca presión) que está
  dando su dosis bien. Por eso el tiempo solo manda si el contador está quieto.
- *Sumar el caudal como segundo contador.* Por el redondeo se queda en el 72 %
  de lo que cuenta la válvula, y de un riego a otro va del 68 al 87 %.
- *Mirar el interruptor.* Puede seguir en `on` horas después de cerrar (§7.22).

**Si el contador se para**, la comprobación de §7.28 da la dosis por entregada.
Ha pasado agua de sobra; hacer caso a un contador roto sería devolver al
déficit lo que falta y regar otra vez lo mismo al día siguiente.

**Lo que no hace:**

- No toca una válvula abierta a mano. Hay una excepción: si se abre a mano en
  la media hora siguiente a un riego que se quedó a medias, la toma por ese
  mismo riego.
- Si se pierde el último mensaje de caudal, Home Assistant cree que sigue
  pasando agua con la válvula cerrada, y no hay forma de saberlo desde fuera.
  Manda cerrar igual, que no hace daño, y el aviso dice que el contador no se
  mueve y que el caudal puede haberse quedado congelado.
- **No está comprobado que una válvula averiada obedezca** la orden. Los 13
  riegos reales, pasados por el código nuevo, no dan ni una orden de cerrar ni
  un aviso; las averías solo se han probado simuladas.

Pruebas nuevas en `tests/test_riego.py` (bloque 21), que pasan el tiempo minuto
a minuto con una válvula simulada: riego normal, no cierra, no obedece, MQTT
caído, contador parado, caudal congelado, riego lento, hilo de agua, sensores
sin lectura, corte de agua, apertura a mano y reinicio.

### 7.33 No regar dos veces y no callar si falta la estación (v0.10.0)

Tres fallos de la auditoría del 22/12/2026, reproducidos con válvulas simuladas:

- **Válvula ilegible.** Con Zigbee2MQTT parado, el volumen contaba como 0 L y
  al día siguiente se regaba lo mismo otra vez. Ahora, si el caudal o el
  volumen no se pueden leer, se vuelve a mirar cada 45 min, hasta 16 veces
  (medio día). Si no vuelven, o si antes toca otra orden, el riego se da por
  hecho y se avisa.
- **Corte de agua a media dosis.** Un minuto sin caudal cerraba la cuenta,
  aunque la válvula espera media hora y sigue donde estaba. Ahora, si falta
  agua, se espera 35 min desde que paró.
- **Estación sin datos.** Sin temperatura, humedad o radiación, la ET₀ no
  sumaba y no se decía nada: días sin regar. Ahora se guarda la ET₀ media de
  cada hora del día (unos cinco días) y con ella se rellenan los huecos de 3 h
  o más, como mucho la última semana. Vale también con Home Assistant parado.
  Lo estimado no entra en la media. Se avisa una vez a las 3 h y otra al volver.

**Lo que no hace:** sin la media de las 24 horas (el primer día tras instalar)
no estima, y el aviso lo dice. Si la lluvia sale de la misma estación, durante
el corte tampoco se ve. No se ha visto aún con una avería real.

### 7.34 Las cuentas del día no llegaban al disco (v0.10.1, 22/12/2026)

`async_delay_save` no se acumula: cada petición aplaza la pendiente. El tick
la repetía cada minuto con un retraso de 5, así que entre ciclo y ciclo no se
escribía nada. Un corte de luz a las 21:00 de un día de julio perdía 6,67 mm de
ET₀ (unos 710 L en una zona de 140 m² con Kc 0,76) y esa noche se regaba de menos. Lo de
§7.29, que se perdían 5 minutos como mucho, no era cierto. No se veía porque
las paradas limpias sí guardan.

Ahora hay un solo guardado pendiente cada vez. Vence a los 5 min y escribe los
datos de ese momento, así que un corte pierde como mucho 5 min. El guardado en
el acto anula el pendiente, y el primer cambio posterior pide otro; por eso una
parada limpia no pierde nada.

### 7.35 Los demás defectos de la auditoría (v0.11.0, 22/12/2026)

- **Aplazar y saltar solo cuentan si tocaba regar.** Se decidían sin mirar si
  alguna zona llegaba a su umbral. El aplazamiento dura un día como mucho: si
  se gastaba en un día sin riego, al siguiente se regaba aunque fuera a llover.
  Con «Saltar el próximo riego» (§7.24), el interruptor se apagaba sin haber
  saltado nada. Ahora ese ciclo hace el balance, consulta la previsión para el
  registro y termina como «completado» sin litros. Tampoco avisa de helada.
- **Previsión sin probabilidad.** Open-Meteo no la da, así que de los dos
  criterios de §7.23 solo queda el de los milímetros, y la ayuda decía que ese
  casi nunca aplazaba. Se corrigen los textos y se apunta en el registro una
  vez por arranque.
- **Hora fija, por reloj.** Se calculaba respecto al amanecer: con una hora
  posterior, el ciclo se repetía cada minuto hasta el día siguiente, y con una
  muy anterior regaba 8 h antes del amanecer. Ahora toca una vez al día a esa
  hora. Si Home Assistant estaba parado, se recupera al volver solo si faltan
  menos de 12 h para el amanecer.
- **Formulario de zona.** Tras un error, los 12 Kc volvían troceados letra a
  letra y había que teclearlos otra vez. El alta ya no admite dos zonas con el
  mismo nombre, que compartían déficit.
- **Nubosidad nocturna.** El 0,20 fijo se describía como cielo despejado y es
  más bien cubierto. Cuesta 1 mm de más en 30 días de diciembre (un 2,6 %). Se
  corrige el comentario, no la cuenta.
- El déficit ya no sale como «-0.0».
