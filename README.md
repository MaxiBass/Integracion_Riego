# Integracion_Riego

Integración custom de Home Assistant: **riego por balance hídrico FAO-56**.
Calcula la evapotranspiración de referencia (Penman-Monteith horaria) a
partir de una estación meteorológica local, acumula el déficit hídrico de
cada zona y dosifica por volumen sobre electroválvulas Zigbee con riego
cuantitativo (probado con SONOFF SWV vía Zigbee2MQTT).

Historial de decisiones, hallazgos de la revisión y plan de migración:
[`docs/DECISIONES.md`](docs/DECISIONES.md).

## Qué hace

- **ET₀ horaria FAO-56** con radiación extraterrestre calculada, corrección
  de viento a 2 m, onda larga real y flujo de calor del suelo.
- **Déficit por zona**: `déficit += ET₀ × Kc × factor − lluvia efectiva`.
  Con un contador de lluvia total, la lluvia se mide exactamente entre un
  ciclo y el siguiente, igual que la ET₀; sin él, se usa la de las últimas
  24 h.
- **Reserva de suelo** por zona (opcional): la lluvia que sobra tras cubrir
  el déficit no se pierde, sino que lo deja en negativo hasta esa reserva, y
  los días siguientes la ET₀ sale de ahí antes de volver a regar. A 0 (por
  defecto) el déficit nunca baja de 0.
- **Dosis volumétrica**: `litros = déficit × m²`, acotada por el techo de
  seguridad de la zona.
- **Hora de inicio calculada hacia atrás desde el amanecer**, estimando la
  duración con el caudal que aprende de cada zona.
- **Protecciones**: helada y lluvia prevista (aplazamiento de un día, por
  milímetros previstos o por horas con probabilidad alta, si la fuente la da:
  Open-Meteo no); en los dos casos el déficit se conserva. Ni el aplazamiento
  ni «Saltar el próximo riego» se gastan en un día en que no tocaba regar.
- **Comprobación de lo regado**: al terminar cada riego compara lo pedido con
  lo que la válvula dice haber dado y devuelve al déficit lo que no llegó. El
  estado de la válvula no bloquea el riego: si falta agua, la propia válvula
  se cierra sola.
- **Cierre de seguridad**: si la válvula ya ha dado su dosis y sigue pasando
  agua, o su contador se queda parado, la integración le manda cerrar, avisa y
  lo repite hasta que el agua para. Como la comprobación anterior, necesita los
  sensores de caudal y de volumen de la zona.
- **Un solo sitio para cada cosa**: los ajustes (superficie, umbral, techo,
  coeficiente, Kc, previsión) se cambian en **Configurar**, y el panel solo
  los muestra. Los interruptores de uso diario (simulación, zona habilitada,
  saltar el próximo riego) se cambian con su switch.
- **Modo simulación**: calcula y avisa, pero no envía nada a las válvulas.
- **Estadísticas de temporada** por zona, con `state_class` para el
  histórico a largo plazo.
- **Panel automático** por estrategia de Lovelace, con tarjetas nativas.

## Instalación vía HACS

1. HACS → menú ⋮ → **Repositorios personalizados**.
2. URL: `https://github.com/MaxiBass/Integracion_Riego`, categoría
   **Integración**.
3. Instalar **Riego por Balance Hídrico** desde HACS.
4. Reiniciar Home Assistant.
5. Ajustes → Dispositivos y servicios → Añadir integración → **Riego por
   Balance Hídrico**.

El alta pide, en cuatro pasos: sensores meteorológicos, fuente de previsión
y protecciones, planificación del ciclo y la primera zona. Todo es
reconfigurable después desde **Configurar**, incluidas las zonas.

## Instalación manual (sin HACS)

Copia `custom_components/riego` a `/config/custom_components/riego` y
reinicia.

## Panel

La integración sirve la estrategia de panel automáticamente. Para usarla:

1. Ajustes → Paneles → **Añadir panel** → *Nuevo panel desde cero*.
2. Abrir el panel → lápiz → menú ⋮ → **Editor de control en bruto**.
3. Sustituir todo el contenido por:

```yaml
strategy:
  type: custom:riego
```

El panel se reconstruye solo cuando añades o quitas zonas. Si no aparece,
recarga con Ctrl+F5: el módulo se sirve en `/riego_static/riego-strategy.js`.

Si prefieres un panel fijo que puedas editar a mano, no uses la estrategia y
monta las tarjetas tú: una vista de tipo `sections`, una sección por zona con
tiles de las entidades y los `switch` con `toggle`. Los ajustes de cada zona
están en los atributos del sensor de déficit (`superficie_m2`, `umbral_mm`,
`techo_l`, `factor_zona`, `reserva_mm`, `kc_mes`).

## Servicios

| Servicio | Para qué |
|---|---|
| `riego.ejecutar_ciclo` | Lanza el ciclo ahora. Devuelve el detalle de lo hecho. |
| `riego.regar_zona` | Dosis puntual a una zona, al margen del balance. |
| `riego.ajustar_deficit` | Fija o corrige el déficit de una zona. |
| `riego.saltar_dia` | El próximo ciclo programado solo acumula, sin regar (enciende «Saltar el próximo riego»). |
| `riego.reiniciar_temporada` | Pone a cero los litros de temporada. |

Además, cada hito del ciclo y cada orden de cierre de seguridad disparan el
evento `riego_evento`, por si prefieres construir tus propios avisos en lugar
de usar la entidad de notificación.

## Pruebas

```bash
python3 tests/test_riego.py
```

Las pruebas de ET₀ funcionan con Python a secas: cargan `et0.py` sin pasar
por el `__init__.py` del paquete, que importa Home Assistant. Las de las
traducciones, el flujo de configuración y el coordinador necesitan Home
Assistant instalado (por ejemplo en un venv con `homeassistant==2026.11.0`);
si no lo está, se saltan avisando.

## Requisitos

- Home Assistant 2026.9 o posterior (las zonas cuelgan del dispositivo del
  sistema con `via_device_id`, que llegó en esa versión).
- La integración **MQTT** configurada.
- Una estación meteorológica local con, como mínimo, temperatura, humedad y
  radiación solar. Con viento y presión el cálculo es bastante mejor.
