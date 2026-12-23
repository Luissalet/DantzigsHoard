# Dantzig's Hoard

*English version: [README.en.md](README.en.md).*

Planificador de taller y configurador de catálogos con restricciones, en local.

![Dantzig's Hoard](app-icon.png)

## Qué es

Dantzig's Hoard resuelve decisiones con restricciones sobre un motor CP-SAT (OR-Tools) que corre dentro del propio proceso. Tiene dos módulos que comparten servicio, base SQLite y herramientas MCP: un **planificador** de trabajos sobre recursos alternativos y un **configurador** de catálogos de componentes con compatibilidades cruzadas.

Cada solución se comprueba fuera del solver. Un plan guardado se cambia en su sitio y conserva sus versiones anteriores; cada cálculo guarda su propia entrada y no cambia nunca. El cálculo no consulta ningún modelo de lenguaje.

## Qué hace

**¿Llego a tiempo?**
- `dantzig_fit_tasks` (en la app, «Ver si llego a una lista de tareas», en el planificador) toma tareas con su duración y su fecha, en JSON o escritas a mano (`- Guion (2 h) para el viernes`), y las horas que hay al día. Reparte el trabajo largo en varios días, lo ordena y contesta en una frase: si se llega a todo y cuándo se acaba, o qué se pasa, cuánto y cuántas horas faltan. El plan queda guardado con sus fechas y sale como calendario ICS.
- Desde cualquier app de la familia, la pregunta aparece junto a la cosa que tiene tareas o plazos.

**Planificador**
- La pantalla de un cálculo enseña el orden dibujado por recurso, con horas legibles («10 h 35 min») o fechas si el plan tiene horario. Al apuntar a un pedido se quedan encendidos los que espera y los que lo esperan. Las horas en las que todo está cerrado no ocupan sitio.
- «Guardar cambios en este plan» escribe sobre el plan abierto y conserva la versión anterior, que se recupera en «Versiones anteriores»; «Guardar problema» crea otro.
- Un agente puede proponer cambios en un plan: cada duración, fecha o pedido se ve en su celda y se conserva o se descarta por separado.
- Para comparar dos cálculos guardados, abre el primero y pulsa **Usar como base**. Abre el segundo y pulsa **Comparar con la base**. **Pedidos que terminan más tarde** enlaza las dos posiciones y muestra cierres, cambios directos y esperas por dependencia o recurso compartido. El análisis se limita al orden elegido y señala la espera sin explicar. Solo se comparan tiempos entre planes factibles verificados con la misma unidad.
- Asigna cada trabajo a exactamente un recurso compatible, sin interrupciones, con tiempos enteros, disponibilidad, precedencias, fechas de liberación, fechas deseadas con retraso ponderado, fechas límite obligatorias y separación mínima entre trabajos consecutivos de familias distintas.
- Calendarios por recurso: periodos sin disponibilidad (cierres y mantenimiento) como intervalos semiabiertos; los solapados o contiguos se unen para el cálculo y la entrada original se conserva.
- Dos objetivos lexicográficos, retraso ponderado y finalización, en cualquiera de los dos órdenes; la primera etapa se fija solo si su óptimo está demostrado. Ambas comparten el presupuesto de tiempo.
- Estados honestos: `optimal`, `feasible` (plan comprobado sin prueba de óptimo), `infeasible` (el modelo es incompatible) y `unknown` (sin conclusión). `objective_bounds.primary/secondary` dan las cotas por objetivo.
- Rechaza ciclos de precedencia con un mensaje propio. Sin horizonte explícito, deriva uno suficiente para modelos válidos.
- Interfaz: editor de pedidos y recursos sin escribir JSON, cronograma con tabla equivalente (periodos sin disponibilidad rayados), comparación de objetivos, importación y exportación JSON de problemas y ejecuciones, historial y borradores locales que sobreviven a recargar.
- Exportaciones nativas: `POST /api/exports` conserva una instantánea y devuelve un enlace de descarga.

**Configurador** (`/configurator`)
- «Opciones» enseña todas las opciones de cada posición con su precio, cuáles siguen encajando y cuáles no; se elige pulsándolas.
- Catálogos con huecos (`slots`) obligatorios u opcionales y opciones con precio, cantidad, existencias y atributos; reglas `requires`, `excludes`, `compare` (atributo frente a atributo de otro hueco o a una constante, con factor y desplazamiento) y `sum`.
- `propagate`: qué opciones siguen siendo posibles en cada hueco, cuáles quedan obligadas y si las elecciones encajan.
- En las elecciones del configurador, busca una posición por su nombre o activa «Solo pendientes». Las elecciones previas se conservan al ajustar los filtros.
- En una configuración guardada, «Comparar materiales» contrasta las opciones, cantidades y costes con otra configuración. Muestra los dos totales y, cuando comparten moneda, su diferencia.
- Cambia «Unidades del lote» en el configurador. El campo también está disponible como `batch_size` en el editor JSON. Su valor inicial es 1. Para un lote de unidades idénticas, la lista de materiales multiplica las cantidades y el coste por el tamaño del lote y comprueba las existencias necesarias. El ejemplo «Delta · 3 × X1» muestra una alternativa que cambia al aumentar el lote.
- `complete`: rellena lo que falta con objetivo lexicográfico (`price`, `count` o cualquier atributo numérico, `min`/`max`) y devuelve la lista de materiales con precios exactos (enteros, decimales o fracciones `"p/q"`).
- `repair`: cambia el menor número de elecciones, varias a la vez si hace falta, y después optimiza; lista los cambios y los conflictos de partida.
- `explain`: conjuntos mínimos de elecciones incompatibles y la regla (o la falta de existencias) que los causa.
- `verify`: contrasta `complete` y `repair` con enumeración exhaustiva independiente (hasta 250.000 combinaciones) y comprueba que `complete` conserve las elecciones fijadas.
- Si cambian las elecciones o el catálogo, la interfaz descarta las respuestas de cálculos anteriores para conservar la selección actual.
- Estados `optimal`, `feasible`, `infeasible` e `inconclusive`. `seconds` es el presupuesto total de la operación; si una etapa posterior se queda sin tiempo se devuelve la mejor configuración ya encontrada como `feasible`. Incluye un ejemplo (`drive-kit`).

## Cómo ejecutarlo

Requiere Python 3.11 o superior.

Windows:

```powershell
git clone https://github.com/Luissalet/DantzigsHoard.git
cd DantzigsHoard
python -m venv .venv
.venv\Scripts\python -m pip install -e .
.venv\Scripts\python -m dantzig   # http://127.0.0.1:5241
```

Linux y macOS:

```sh
git clone https://github.com/Luissalet/DantzigsHoard.git
cd DantzigsHoard
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m dantzig   # http://127.0.0.1:5241
```

`--port` cambia el puerto. `DANTZIG_DATA` selecciona otra carpeta de datos; por defecto se usa `data/`, ignorada por Git.

API del planificador: `GET /api/health`, `GET /api/example`, `POST /api/validate`, `POST /api/problems`, `POST /api/solve` (cuerpo `{"problem": ..., "seconds": 10}`), `GET /api/records`, `GET /api/records/{id}`, `POST /api/exports`, `GET /api/exports/{id}`. El configurador cuelga de `/api/configurator/*`. El esquema completo está en `/openapi.json`.

## Semántica del planificador

- `durations` indica recursos compatibles y duración positiva en cada uno.
- `release` es el instante mínimo de inicio; `after` referencia trabajos que deben terminar antes.
- `due` es una preferencia (el retraso positivo se multiplica por `weight`); `deadline` es obligatoria.
- `family_change` es tiempo transcurrido y puede pasar durante un cierre. Con `setup_occupies: true` el cambio es una preparación que ocupa el recurso dentro de su horario y, con `setup_needs: {"Ana": 1}`, a quien la hace.
- `setups: [{"resource": "Torno", "before": "blanco", "after": "negro", "duration": 5}]` da la duración de cada cambio. Un campo omitido vale para cualquiera y gana la regla más concreta. `initial_family` indica lo que ya hay montado en cada recurso.
- `shared: [{"id": "Operarios", "kind": "operator", "capacity": 2}]` declara personas o útiles que varios pedidos usan a la vez, y `needs: {"Operarios": 1}` lo que pide cada pedido. `unavailability` puede dejar menos capacidad en un periodo (`capacity`).
- `calendar: {"start": "2027-01-04T08:00:00", "weekly": {"*": [{"days": [0, 1, 2, 3, 4], "start": "08:00", "end": "14:00"}]}, "holidays": ["2027-01-06"]}` fija el horario semanal (0 es lunes) de todos los recursos y personas, o el propio de cada uno por su nombre. Un turno que acaba antes de empezar cruza la medianoche.
- Estos campos se escriben en el JSON del problema, por API o por MCP. El editor los conserva y el resultado muestra las preparaciones y la ocupación de cada grupo.
- `unavailability: {"Torno": [{"start": 10, "end": 20}]}`: un pedido puede terminar a las 10 o empezar a las 20, pero no atravesar el cierre. Con horizonte explícito el calendario se recorta a él.
- Importa CSV o JSON desde el planificador. La plantilla CSV usa una fila por pareja de pedido y recurso. Las columnas `pedido/recurso/duración` o `job/resource/duration` son obligatorias. Se admiten campos opcionales como entrega y precedencias, separadas por `|`.
- En el calendario de un recurso, «Añadir cierre recurrente» programa el mismo cierre a intervalos regulares. Indica el inicio, el fin, el intervalo y el número total de ocurrencias, incluida la primera. El campo JSON es `recurring_unavailability: {"Torno": [{"start": 10, "end": 20, "every": 24, "repetitions": 5}]}`. El resultado refleja los cierres que coinciden con la secuencia en la línea de tiempo y en la capacidad disponible.
- Si un cálculo con límites obligatorios es inviable, «Calcular con plazos flexibles» usa esos límites como fechas deseadas y prioriza las entregas. La variante muestra qué pedidos rebasan el límite original y enlaza al cálculo de partida.
- «Pedidos pendientes de material» muestra qué trabajos esperan una pieza o dependen de otro trabajo con faltas. Desde la lista puedes ir al pedido en el editor, incluso antes de completar las duraciones.
- En la columna «Materiales» de cada pedido puedes elegir las piezas del lote una a una, marcarlas todas o quitar todas de una vez. Un pedido que necesite varias piezas pendientes espera a la última llegada. «Planificar solo con el material disponible» compara el lote completo con una variante que aplaza los pedidos con faltas propias o heredadas. Con una lista de materiales, «Comparar disponibilidad de material» contrasta el lote completo con una reserva parcial. «Mostrar solo faltas» reduce la lista a las piezas pendientes sin borrar los valores de las demás. Indica el instante de llegada del resto en unidades del plan y ajusta por separado las piezas que lleguen en otro momento. Si indicas el comienzo local del taller, la comparación muestra las fechas de finalización. Los pedidos finales sin fecha propia toman como objetivo el final del día solicitado. Al reabrir la comparación se recuperan las cantidades, las llegadas y el plan de partida. Ambos cálculos respetan el calendario del taller. «Cierres adicionales en la variante» permite simular paradas sin editar ese calendario. La comparación guarda los cierres simulados y muestra la diferencia de finalización y retraso. El resultado agrupa las faltas por pedido, muestra sus intervalos en la base y la variante y permite abrir cada fila y la pieza de origen. «Ajustar cantidad» lleva al campo de disponibilidad de cada falta en el escenario. «Ver material del lote» abre esa pieza en la ficha original. Cada fila del lote permite copiar su dirección directa. La comparación se puede descargar como CSV o guardar en el proyecto de Atlas del lote. Cuando la variante tiene fechas, sus pedidos asignados también se pueden descargar como calendario ICS o guardar directamente en el mismo proyecto.
- En «Duplicar pedidos» selecciona una tanda y añade las copias al borrador. Puedes desplazar su disponibilidad, entrega, límite obligatorio e inicio fijado con el mismo intervalo. Las precedencias entre los seleccionados pasan a sus copias y se conservan las dependencias externas.
- Busca un pedido por su identificador en la secuencia y combina la búsqueda con recurso y retraso. Pulsa un recurso o el recuento de pedidos con retraso en el resumen para ir directamente a las filas correspondientes. Desde la fila de un cálculo guardado puedes copiar la dirección de familia del pedido. Quien la abra llega a esa fila. Pulsa una barra del cronograma para ir a la fila exacta del pedido. Si un filtro la oculta, se ajusta para mostrarla.
- En un problema o cálculo guardado, «Guardar plan en Atlas» registra sus condiciones completas como JSON. En el selector de Atlas, elige «Plan JSON» para recuperar los pedidos, recursos y calendarios en un borrador editable. El borrador conserva los enlaces de origen y añade el archivo recuperado.
- Descarga la secuencia de un cálculo o la lista de materiales del configurador como CSV. Desde un resultado guardado puedes descargar el CSV o guardarlo como archivo registrado en el proyecto de Atlas. «Planificar preparación» abre un borrador de taller con un pedido por componente y su cantidad. Introduce los tiempos de preparación antes de calcular. «Crear lote de taller» guarda la serie configurada como lote con su fecha solicitada, sus piezas y su propia ficha. Al elegir un proyecto de Atlas, el lote queda enlazado desde el proyecto y puede enviar materiales a inventario y compras. Cada pieza del lote abre su fila en la lista de materiales del configurador. Su dirección se puede copiar desde esa fila. Si se ha editado el archivo en Atlas, la siguiente exportación guarda una copia nueva.
- El resultado muestra entregas a tiempo y con retraso, y la carga por recurso desde el inicio hasta la finalización del plan. La capacidad disponible descuenta los cierres de ese intervalo. La secuencia se puede filtrar por recurso y por retraso.
- «Replanificar desde un corte» mantiene las asignaciones de los pedidos iniciados y pospone los pendientes hasta el corte. El cálculo original queda seleccionado como base de comparación.
- Usa un cálculo como base y compáralo con otro para guardar los cambios de asignación, fin y retraso por pedido. Las comparaciones se vuelven a abrir desde el historial.
- Para replanificar un compromiso, fija su recurso, su inicio o ambos en la tabla de pedidos. «Fijar y editar» trae la asignación de un cálculo guardado al borrador. El JSON admite `fixed_resource` y `fixed_start`. El cálculo mantiene esas condiciones al recolocar los pedidos libres.
- No hay conversión de unidades: duraciones y fechas deben usar la misma unidad y el mismo origen temporal.
- No se modelan operarios compartidos, interrupciones, rutas ni inventario. La compatibilidad del configurador es lógica y no sustituye un cálculo físico ni de resistencia.

## Conexión con Faustus y Hoard Hub

Desde un lote con proyecto, «Inventario y compras» permite buscar la ubicación por nombre o ruta y reservar materiales y enviar las cantidades pendientes a seguimiento de compras. «Consultar recepciones de compras» suma lo recibido en Hermes a lo reservado y actualiza las cantidades de la comparación. Cada pieza permite abrir las recepciones que aportan sus unidades. «Consultar cobertura de compras» separa lo disponible, lo que está por llegar y lo que queda por comprar. Al consultar una pieza aparecen los enlaces a sus reservas y envíos con las cantidades aportadas por cada uno. «Seguir solo compras sin cubrir» envía esa última parte a compras. «Reservar faltantes» permite completar una reserva en otra ubicación. Las reservas confirmadas se suman para comparar y seguir compras, y la ficha conserva sus enlaces individuales. Al reabrir el lote, los envíos pendientes o fallidos ofrecen consultar o reintentar la petición guardada.

Los lotes recibidos desde otras aplicaciones aparecen como planes guardados con sus piezas, unidades, fecha solicitada y proyecto. «Guardar borrador del lote» conserva los pedidos, recursos y supuestos de disponibilidad mientras preparas el plan. Al volver a abrir la dirección original recuperas el borrador, aunque aún falten duraciones. «Repetir lote» crea una serie con otra cantidad y fecha a partir de las operaciones guardadas. La serie nueva tiene su propia ficha de inventario y compras. «Abrir última comparación» recupera el cálculo más reciente de esa serie. Desde el resultado puedes volver a su ficha. En «Documentos guardados», «Solo lotes recibidos» muestra las fichas originales por fecha solicitada. «Planificar varios lotes» calcula una cola sobre recursos compartidos y compara el final de cada lote con su preparación independiente. «Añadir otro lote» amplía la cola. Antes de calcular, el selector muestra la preparación del lote elegido, su tamaño, fecha solicitada, duraciones pendientes y un enlace a su ficha. Usa las preparaciones guardadas y un mismo instante cero. El resultado conserva las faltas de material, sus llegadas y los enlaces a los lotes. «Recalcular desde los lotes» reutiliza la selección y el comienzo de la cola, lee las preparaciones y entregas confirmadas actuales y compara el nuevo final de cada lote con la referencia. Desde cada lote con faltas, «Completar reserva de inventario» busca ubicaciones y reserva la cantidad aún sin reservar en Home Hoard. La respuesta muestra las cantidades y enlaza su reserva. «Seguir compras pendientes» consulta la cobertura, envía a Hermes las cantidades sin cubrir y permite abrir el seguimiento confirmado. «Simular cierre de un recurso» guarda una variante y muestra cuánto cambia el final de cada lote respecto al cálculo base. El corte opcional conserva el recurso y la hora de los pedidos iniciados antes de ese instante. «Abrir último cálculo conjunto» vuelve al resultado guardado desde cualquiera de sus lotes. «Consultar reservas y recepciones confirmadas» incorpora lo reservado y recibido al cálculo y muestra las cantidades, fuentes y envíos pendientes de lectura. Con un comienzo de taller, muestra las horas de finalización y si cada cálculo cumple el día solicitado. Los pedidos finales sin fecha propia toman como objetivo el final de ese día. El resumen busca lotes por nombre y combina la búsqueda con los filtros de faltas, plazos y retrasos frente a la base. También permite abrir el pedido que fija el final de cada lote en la secuencia. Cada asignación conjunta abre el pedido exacto en su ficha original. La agenda fechada se descarga como ICS. Al guardarla en Atlas, cada proyecto recibe un calendario con sus pedidos, recursos y enlaces de origen. «Guardar CSV por proyecto» registra la secuencia de cada proyecto con los intervalos, las fechas disponibles y las direcciones de los pedidos. «Vincular cálculo en los proyectos de origen» registra su dirección en los proyectos de Atlas de los lotes y permite abrir cada proyecto confirmado.

**Materiales y gestos.** Planes, órdenes calculados, listas de materiales, catálogos y comparaciones son cosas de la familia: con Espacio se ven, con Ctrl K se hace algo con lo elegido y se arrastran a otra app. Un plan sale como CSV que se vuelve a importar, y un orden calculado como CSV, calendario ICS o imagen. La app acepta tablas CSV de pedidos o de tareas (`x-family.materials`).

**Direcciones de familia.** «Buscar en la memoria» consulta la memoria central desde el planificador y el configurador. Los resultados abren su dirección exacta y los CSV de Atlas se pueden importar desde la lista. En el selector de archivos de Atlas, «Añadir pedidos al borrador» mantiene los pedidos, recursos y calendario existentes. Une los recursos por nombre, distingue los pedidos repetidos y conserva los enlaces de origen. Los valores del CSV se incorporan en las unidades del borrador y se indica si la unidad de importación difiere. Las direcciones de problemas, cálculos, comparaciones, catálogos, configuraciones y exportaciones llevan al elemento exacto. Abre un documento guardado para copiar su dirección o consultar «Relacionado en la familia». La consulta usa el nombre guardado para buscar en todas las esferas y muestra el proyecto o la esfera de cada coincidencia. Desde la ficha puedes consultar y publicar su referencia en la memoria central. Puedes iniciar un borrador desde un proyecto de Atlas, elegir un CSV registrado en un proyecto de Atlas o importar el archivo por su dirección y vincular el registro guardado a ese proyecto o crear uno si el registro no tiene origen.

En «Referencias guardadas» puedes añadir una dirección de familia a un registro o usar «Vincular al registro» en un resultado de búsqueda. La referencia conserva el localizador y se puede abrir o retirar al volver al registro.

`faustus-plugin.json` registra la app como plugin: el Hub la arranca bajo demanda con una comprobación de salud y adaptación de puerto mediante `--port`, y el panel común entrega a Faustus el borrador real del planificador y los resultados mostrados. El acceso de agentes es por MCP stdio (`python -m dantzig.mcp_server`); descubrir herramientas no arranca HTTP ni abre datos. Una llamada va a la app si está abierta y se contesta ahí mismo si está cerrada; en los dos casos queda en su historial, se puede deshacer, y un agente que solo propone deja una propuesta. Con la app web en marcha, las mismas herramientas están en la ruta común de la familia, `GET /api/agent/tools` y `POST /api/agent/call` (token en `data/mcp-token`), para que el proxy del Hub (`hub_call_app`, `hub_app_tools`, encargos reanudables con `family_delivery_get`) llegue a ellas (`dantzig/agent_bridge.py`). `GET /api/copilot/info` devuelve los metadatos locales y el último destino conocido. La búsqueda de Faustus se solicita al abrir el panel o con `?recheck=1`.

El bloque `x-knowledge` del manifiesto dice a la memoria central de la familia qué sabe esta app: los tipos que escribe (`plan`, `run`, `catalog`, `configuration`, `comparison`); no emite eventos; y las tablas que su catálogo puede leer (`records` sin sus columnas ocultas). Ver docs/KNOWLEDGE.md del Hub.

| Grupo | Herramientas |
| --- | --- |
| Planificación, lectura | `dantzig_example`, `dantzig_validate` (indicación de solo lectura, usables en modo Plan) |
| Planes y tareas | `dantzig_fit_tasks`, `dantzig_plan_from_table`, `dantzig_edit_plan`, `dantzig_solve_plan`, `dantzig_plan_revisions`, `dantzig_restore_plan` |
| Planificación, cálculo y datos | `dantzig_solve`, `dantzig_save_problem`, `dantzig_export`, `dantzig_records`, `dantzig_record` |
| Configurador, catálogos | `dantzig_config_examples`, `dantzig_config_example`, `dantzig_config_save_catalog`, `dantzig_config_catalogs` |
| Configurador, cálculo | `dantzig_config_propagate`, `dantzig_config_complete`, `dantzig_config_repair`, `dantzig_config_explain`, `dantzig_config_verify` |

La app lleva además procedimientos de la biblioteca de skills de la familia para los agentes que se conectan (`constraint-scheduling`, `spec-driven-development`, `verification-loop`): aparecen en lo que el agente lee al conectarse, se leen con `skills_list` y `skill_read`, se buscan y asignan con `skills_library` y `skills_assign`, y se ofrecen como prompts. Se eligen en `/api/agent/skills/page` o en la pestaña Skills del Hub.

El planificador muestra primero el resultado al abrir un cálculo guardado y permite filtrar el historial por nombre. «Editar un pedido por vez» muestra todos sus campos en una ficha adaptable. En pantallas estrechas, la columna del pedido permanece visible al desplazar la tabla.

## Estructura del proyecto

| Ruta | Contenido |
| --- | --- |
| `dantzig/solver.py`, `models.py`, `service.py` | Modelo CP-SAT, esquemas y servicio del planificador |
| `dantzig/app.py`, `static/` | API HTTP e interfaz del planificador |
| `dantzig/fit.py` | Tareas sueltas a un plan con fechas y la respuesta en una frase |
| `dantzig/family_materials.py`, `plan_proposals.py` | Cosas y materiales para la familia; cambios propuestos a un plan |
| `dantzig/configurator/` | Configurador: catálogo, reglas, solver, verificación, API, herramientas MCP e interfaz |
| `dantzig/mcp_server.py` | Servidor MCP |
| `dantzig/hoard_link/` | Código compartido de la familia Hoard |
| `tests/` | Pruebas del planificador, calendarios, configurador y MCP |
| `data/` | Base SQLite de problemas, catálogos y ejecuciones |

Pruebas: `pip install pytest httpx` y `python -m pytest -q`.

## Créditos

El motor es [OR-Tools](https://developers.google.com/optimization/scheduling/job_shop) (Apache 2.0, Google), ejecutado en proceso y no como CLI externa. Los ejemplos son datos inventados y no representan una fábrica real.
