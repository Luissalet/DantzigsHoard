# Dantzig · capacidades actuales

Motor de planificación con editor, resolución lexicográfica en dos etapas, calendarios de indisponibilidad y tema oscuro común. Configurador finito con completado, reparación mínima y lista de materiales. Estado exacto de aprobación e integración de1938/1941/1942/1980 en el Ágora del espacio dantzig; una prueba positiva no equivale a un voto de revisión.

MCP: `dantzig_example` y `dantzig_validate` declaran lectura pura para su descubrimiento en modo Plan. No crean datos. Guardar, resolver y exportar siguen siendo operaciones persistentes; no se marcan como lectura.

Siete herramientas nativas de planificación: dantzig_validate, dantzig_export, dantzig_example, dantzig_save_problem, dantzig_solve, dantzig_records, dantzig_record. Comparten servicio con HTTP. Descubrimiento/validación no inician HTTP ni abren datos. Sin Sparks ni GPU para calcular.

Interfaz: editor de recursos/pedidos y cierres por recurso, Gantt más tabla, comparación de objetivos, historial propio, importación/exportaciónJSON y borrador persistente. Estados optimal/feasible/infeasible/unknown. Objetivos y alcance detallados en README. Los ciclos de precedencia se rechazan explícitamente; no interpretar unknown como imposible.

Verificación del conjunto con calendarios y anotaciones:118pruebas positivas en16,37s. MCPstdio real, contraste independiente de objetivos y24casos exhaustivos de calendarios, más regresiones de tiempos grandes. La revisión1938r2 contrastó300casos adicionales del motor anterior. Brave: comparar, guardar, reabrir, invalidar al editar, imposibilidad, importación y borrador incompleto; calendario, renombrado Unicode y vista390px. Icono basado en el dragón común. Copilot1941 aprobado.

Registro nativo comprobado: Hub puerto5241, conector Faustus53af00d1 y servidorMCPc00af948,16herramientas conectadas desde la instalación permanente. Un turno real del modelo global deepseek-v4.1-flash leyó y validó el ejemplo mediante dos llamadas MCP, con entrada y resultado coincidentes;37,34s y3rondas, sin herramientas persistentes. Es un caso de integración, no una evaluación de competencia general. Evidencia DANTZIG-MODELO-HERRAMIENTAS-QA.json en Research.

Coordinación: dantzig1938 y1939, programa ecosystem1937. Investigación: E:/Development/IA/Research/Hangar-2026-11-02.

Los pedidos admiten `fixed_resource`, `fixed_start` o ambos. La validación y el cálculo por API y MCP aceptan los mismos campos que la importación JSON del planificador. Las asignaciones fijadas se conservan al recolocar los demás pedidos y el verificador comprueba ambos valores en el resultado.

Los resultados del cálculo incluyen `summary` con entregas en plazo, pedidos con retraso y tiempos de trabajo, disponibilidad y cierre por recurso. Los resultados guardados anteriores se completan al leerlos.

`dantzig_replan_draft` y `GET /api/records/{id}/replan` preparan la variante de un cálculo guardado a partir de un instante de corte.

Las comparaciones de escenarios conservan los dos cálculos y los cambios por pedido. Se crean desde el planificador, con `POST /api/comparisons` o con `dantzig_compare`.

`dantzig_import_orders` y `POST /api/orders/import` convierten un CSV de pedidos en un borrador de plan. La operación no guarda registros.

`dantzig_configuration_draft` convierte una lista de materiales guardada en pedidos editables con cantidades y sin duraciones estimadas. `dantzig_create_configuration_lot` y `POST /api/records/{id}/preparation/lot` guardan esa preparación como lote, con su tamaño de serie, su demanda por pieza y su fecha solicitada. `project_id` permite enlazarlo con un proyecto de Atlas y enviar cantidades a los receptores de inventario y compras. Las piezas conservan una dirección `hoard://dantzig/configuration/{id}/part/{part}` que abre la fila correspondiente del resultado guardado.

`dantzig_atlas_publish_csv` guarda una secuencia o lista de materiales como archivo registrado en el proyecto de Atlas. `dantzig_record_csv` y `GET /api/records/{id}/table.csv` devuelven la secuencia de un cálculo o la lista de materiales de una configuración guardada.

## Configurador (tarea1939)

Herramientas: `dantzig_config_examples`, `dantzig_config_example`, `dantzig_config_save_catalog`, `dantzig_config_catalogs`, `dantzig_config_propagate`, `dantzig_config_complete`, `dantzig_config_repair`, `dantzig_config_explain`, `dantzig_config_verify`. Aceptan `catalog_id` (guardado o de ejemplo, p. ej. `drive-kit`) o `catalog` en línea y `selections` `{hueco: opción | null}`.

El configurador expone `batch_size` en el campo «Unidades del lote» para una serie de unidades idénticas. Las herramientas de propagación, completado, reparación y explicación calculan las existencias necesarias para el lote. El completado y la reparación devuelven sus cantidades y precios totales en la lista de materiales. `batch-kit` es un catálogo de ejemplo con un lote de tres unidades.

Para un encargo de configurador: formular el catálogo como JSON (huecos, opciones con atributos, reglas requires/excludes/compare/sum), guardarlo, usar propagate mientras se elige, complete para cerrar, repair cuando el cliente pide algo imposible y explain para justificarlo. Con catálogos pequeños, verify demuestra el resultado por enumeración. El configurador se abre en `/configurator`.

## Integración de familia1941

Copiloto común con biblioteca canónica; /api/copilot/info y launcher200, panel abierto enBrave sin invocar modelo. Contexto propio del borrador definido en window.hoardCopilot. No se afirma lectura viva de ese objeto desde el evaluador de navegador. Manifiesto arrancable y puerto adaptable, validado con el parser real delHub. MCPstdio probado con16herramientas desde el cliente nativo McpManager de Faustus en un entorno aislado. Esto no acredita por sí mismo una conexión operativa registrada en el panel.

Exportación1942: preparación JSON persistente por API y dantzig_export, descargaHTTP con nombre controlado. API/MCP y selector de importación probados; descarga en disco desde el navegador sin certificar. Consultar README para límites de la verificación. El total de herramientas del candidato es16 (7planificación/exportación y9configurador).

## Calendarios candidatos1980

Campo opcional del problema: `unavailability: {recurso: [{start, end}]}`. Periodos sin disponibilidad semiabiertos, enteros, sin interrupción del trabajo; recursos desconocidos y ventanas inválidas se rechazan explícitamente. Las herramientas validate/solve y la API aceptan el mismo campo. El editor y el contexto del copiloto conservan el calendario, incluido un borrador incompleto. Ejemplo: un trabajo de12unidades y cierre10–20 se planifica20–32.

117pruebas positivas en esta rama, incluidas25de calendarios y24contrastes exhaustivos. MCPstdio/HTTP y Brave probados, móvil390px. No afirmar capacidad integrada: tarea1980 pendiente de revisión propia y de integrar su base1938/1942.

Cada recurso admite cierres puntuales y series finitas en `recurring_unavailability` con `start`, `end`, `every` y `repetitions`. Las ocurrencias se cuentan desde el primer cierre. El editor, la API y MCP comparten el campo. Los resultados incluyen los cierres de la secuencia y descuentan su duración de la capacidad.

Desde el resumen de un cálculo se puede filtrar la tabla de la secuencia por identificador, por recurso o por pedidos con retraso. `dantzig_job_address` y `GET /api/records/{id}/job-address?job=...` devuelven un enlace de familia con el localizador `job:<identificador>`. Cada barra del cronograma enfoca la fila de su pedido en la secuencia.

`dantzig_deadline_variant` y `POST /api/records/{id}/deadline-variant` guardan una variante de un cálculo inviable que convierte sus límites en entregas deseadas. `deadline_review` conserva la dirección original y los pedidos que rebasan el plazo.

El configurador filtra las posiciones por nombre o por elecciones pendientes y conserva las elecciones al mostrar u ocultar filas.

`dantzig_config_compare_materials` y `GET /api/configurator/material-runs/{id}/compare` comparan las listas de materiales guardadas por posición, con totales y diferencia en la misma moneda.

`dantzig_atlas_publish_problem` y `POST /api/records/{id}/project/problem` registran en Atlas el problema de un cálculo o un problema guardado. `file_format=json` busca esos archivos y `dantzig_atlas_file_draft` los abre con sus condiciones y sus referencias de origen.

`dantzig_inventory_locations` devuelve direcciones de ubicación obtenidas con `home_list_location` y conserva la revisión de origen o de la instantánea consultada. `dantzig_reserve_lot` llama a `reserve_inventory`. Con `only_missing` pide el resto de la demanda a otra ubicación y reutiliza la entrega de esa ubicación y revisión. `dantzig_lot_handoffs` admite `summary` para leer el total confirmado por línea. `dantzig_track_lot_purchases` llama a `track_purchase_lines` con el sobre común y usa las reservas combinadas para calcular los faltantes. `dantzig_lot_purchase_receipts` consulta `shipment_purchase_lines`, agrupa por expedición y suma las cantidades recibidas a la reserva por línea del lote. Cada línea incluye cantidad, fecha, dirección y ruta nativa de sus recepciones individuales cuando están disponibles. La interfaz abre esa ruta en el destino que resuelve el Hub. La respuesta incluye `coverage`, con las cantidades disponibles, por recibir, por confirmar y por comprar. `sources` agrupa por pieza las referencias nativas, las cantidades de cada reserva y los balances de cada expedición confirmada. `dantzig_track_lot_purchases` y la API de compras aceptan `only_uncovered` para enviar solo lo que quede por comprar y recuperar el mismo envío por referencia y moneda. `dantzig_resume_lot_handoff` consulta o reenvía una entrega con sus argumentos y clave originales. `dantzig_lot_handoffs` recupera las respuestas de destino, incluidas sus revisiones y localizadores.

`plan_from_parts` recibe las piezas de la familia y devuelve la referencia del plan editable que se ha guardado. `family_delivery_get` recupera esa entrega por clave. Ambas operaciones también existen en `/api/family`.

`dantzig_lot_draft` y `dantzig_save_lot_draft` leen y guardan el borrador de taller de un lote recibido. La API ofrece la misma operación en `GET` y `POST /api/records/{id}/lot/draft`. El borrador conserva el problema editable, las cantidades, las llegadas y los cierres adicionales de la variante (`variant_closures`). `dantzig_compare_lot` y `POST /api/lots/compare` aceptan esos intervalos de inicio y fin por recurso y los aplican solo al calendario de la variante. `dantzig_repeat_lot` y `POST /api/records/{id}/lot/repeat` crean una serie con dirección y flujo propios usando las operaciones guardadas, con enlace al lote anterior. `dantzig_latest_lot_comparison` y `GET /api/records/{id}/lot/latest-comparison` recuperan el resultado guardado más reciente de la serie. El catálogo de `dantzig_records` y `GET /api/records` señala los lotes originales con `received_lot` y su fecha solicitada. Aceptan `received_lots` para limitar el resultado a esas fichas. La ficha de origen abre el borrador guardado y las comparaciones recuperan sus propios escenarios. El localizador `material:{line}` en la dirección del lote abre y enfoca la disponibilidad de esa pieza. Se puede copiar desde su fila o seguir desde una falta del resultado.

`dantzig_lot_readiness` y `POST /api/lots/readiness` informan de las faltas directas y las esperas por precedencias sin ejecutar el planificador. La ficha permite abrir los pedidos afectados en el editor.

Cada pedido puede indicar varias piezas del lote en `material_lines`. El editor permite marcar o quitar todas las piezas en una sola acción. El escenario aplaza el inicio hasta la última llegada necesaria. El modo `only_available` guarda una variante con los pedidos que cuentan con material y registra los aplazados por faltas o precedencias. Si todos quedan pendientes, devuelve `status: blocked`. `dantzig_compare_lot` y `POST /api/lots/compare` comparan capacidad con material completo y parcial. Guardan los dos cálculos y su comparación, con diferencias de tiempos y líneas que faltan. Con `planning_start` se proyectan las fechas en hora local del taller. El final del día solicitado se aplica como objetivo a los pedidos finales sin entrega deseada propia. La comparación conserva ese origen y los objetivos derivados. La comparación conserva el pedido afectado y la referencia de cada pieza con su localizador y revisión. El editor puede mostrar solo las piezas pendientes y actualiza el recuento al editar o consultar existencias. La vista del lote agrupa las faltas por pedido, abre su fila en cada escenario y permite ajustar la disponibilidad de cada pieza pendiente. La exportación CSV de una comparación incluye los intervalos, aplazamientos, datos de las faltas y referencias de los pedidos y piezas. Se descarga por `GET /api/records/{id}/table.csv` o se registra en el proyecto del lote con `dantzig_atlas_publish_csv`. `dantzig_lot_variant_calendar` y `GET /api/records/{id}/calendar.ics` devuelven un calendario iCalendar con los pedidos asignados de la variante en hora local. `dantzig_atlas_publish_lot_calendar` registra el archivo en Atlas.

`dantzig_duplicate_jobs` y `POST /api/orders/duplicate` añaden al borrador copias de una selección de pedidos, con un desplazamiento opcional de tiempos y las precedencias internas entre las copias.

El planificador muestra el resultado al abrir un cálculo guardado. `dantzig_records(query=...)` y `GET /api/records?query=...` filtran el historial por palabras del nombre. Las direcciones de familia abren problemas, cálculos, comparaciones, catálogos, configuraciones y exportaciones guardadas. Las fichas permiten copiar la dirección, consultar sus relacionados y publicar una referencia en la memoria central. Las referencias seleccionadas por el usuario se conservan en el registro con su localizador. Para consultarlas y cambiarlas se usan `GET/POST/DELETE /api/records/{id}/references` y las herramientas `dantzig_references`, `dantzig_save_reference` y `dantzig_remove_reference`. Las herramientas `dantzig_memory_status` y `dantzig_publish_memory` consultan y publican la misma dirección. `dantzig_family_search` busca direcciones exactas y reconoce los CSV de Atlas que se pueden importar al planificador. `dantzig_knowledge_status` informa del modo sombra opcional. Los cálculos leen la base local. `dantzig_atlas_projects` y `dantzig_atlas_order_files` permiten elegir un proyecto de Atlas y encontrar sus CSV registrados. `dantzig_atlas_file_draft` importa los pedidos de un archivo CSV registrado y conserva su dirección. `dantzig_atlas_append_orders` y `POST /api/atlas/files/{id}/append` los añaden al borrador, devuelven el número incorporado y conservan sus direcciones en `source_uri` y `additional_sources`. `dantzig_atlas_draft` trae un proyecto de Atlas como borrador con su dirección de origen y `dantzig_atlas_publish` añade la dirección del registro al proyecto de origen o a uno recién creado.

## Skills for the agents that connect

This app carries procedures from the skill library of the family's workspace for the agents that connect to it: `constraint-scheduling`, `spec-driven-development`, `verification-loop`. They are named in what an agent reads on connecting, read with `skills_list` and `skill_read`, searched and assigned with `skills_library` and `skills_assign`, and offered as prompts. The person chooses them on the skills page (`/api/agent/skills/page`) or in the hub's Skills tab; the `skills` block of `faustus-plugin.json` holds what the app asks for by default.
