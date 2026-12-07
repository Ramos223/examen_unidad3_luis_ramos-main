# Auditoría y corrección de un dashboard financiero

## Diagnóstico inicial (TODO EXAMEN 0)

### Síntomas reproducidos y evidencia inicial
Al ejecutar `pytest` sobre el proyecto base (`commit bb1d899`), se reprodujo exactamente la línea base indicada: **4 pruebas aprobadas, 8 fallidas y 3 omitidas**.

1. **Aislamiento roto entre empresas y cuentas inactivas (TODO 1):**
   - *Evidencia:* `test_foreign_account_is_not_visible` fallaba porque `admin-empresa-a` consultaba `account-b-private` (`company-b`) y obtenía sus saldos (`5000.00` / `7500.00`) en lugar de `"Cuenta no disponible"`.
   - *Evidencia:* `test_inactive_account_is_not_available` fallaba porque `admin-empresa-a` consultaba `account-a-closed` (`is_active=False`) y obtenía `300.00`.
2. **Invariantes financieros incorrectos en la serie diaria (TODO 2):**
   - *Evidencia:* `test_series_preserves_financial_invariants` devolvía `openingBalance = '1000.00'` en lugar de `'1200.00'`; `test_partial_period_uses_prior_active_transactions` devolvía `'1000.00'` en lugar de `'1400.00'`; `test_cash_account_can_close_negative` devolvía `1` punto en vez de `7`; `test_savings_account_returns_zero_days` devolvía `0` puntos en vez de `7`.
3. **Ausencia de idempotencia en `createTransaction` (TODO 3):**
   - *Evidencia:* `test_repeating_the_same_key_returns_the_same_transaction` creaba dos filas distintas (`tx-100` y `tx-101`) con la misma llave y los mismos datos; `test_reusing_a_key_with_different_data_is_rejected` insertaba `tx-101` con `26.00` en lugar de rechazar `"same-key"`.
4. **Respuestas asíncronas fuera de orden en el dashboard (TODO 4):**
   - *Evidencia:* En `dashboard/app.js`, `loadSeries()` no cancelaba ni invalidaba peticiones en curso; una respuesta lenta (`delayMs=1200`) que terminaba después de una más reciente (`delayMs=0`) sobrescribía la gráfica, la tabla y los totales vigentes.

### Hipótesis iniciales
- **TODO 1:** `get_account_for_session` en `app/services.py` únicamente verificaba `account is None`, omitiendo validar `account.company_id != session.company_id` y `not account.is_active`.
- **TODO 2:** `build_financial_series` en `app/services.py` no acumulaba transacciones activas anteriores a `from_date` en `opening_balance`, no filtraba `transaction.is_active`, y solo iteraba sobre los días con movimientos (`sorted(by_day)`).
- **TODO 3:** `Store.create_transaction` en `app/store.py` ignoraba `idempotency_key` y agregaba siempre una nueva transacción.
- **TODO 4:** `loadSeries()` en `dashboard/app.js` carecía de cancelación (`AbortController`) y control de secuencia para descartar respuestas obsoletas sin activar el `catch` que limpia el dashboard.

### Orden de trabajo elegido
1. **TODO 1 (`app/services.py`):** Cerrar primero la brecha de seguridad y aislamiento multitenant en consultas y mutaciones.
2. **TODO 2 (`app/services.py`):** Corregir el cálculo de saldo inicial, exclusión de inactivos y continuidad diaria con `Decimal`.
3. **TODO 3 (`app/store.py` y `app/services.py`):** Implementar idempotencia atómica dentro de `with self._lock`.
4. **TODO 4 (`dashboard/app.js`):** Controlar peticiones concurrentes fuera de orden en el frontend.
5. **TODO 5 (`tests/test_student.py`):** Reemplazar los 3 casos omitidos por pruebas reales y ejecutar `pytest` completo.
6. **TODO 6 (`README.md`):** Consolidar documentación, resultados y decisión arquitectónica.

---

## 1. Ejecución

### Requisitos previos
- **Python:** 3.10 o superior (desarrollado y probado con **Python 3.12.3**).
- **Git:** para clonar el repositorio.

### Clonar e instalar dependencias
```bash
git clone https://github.com/Ramos223/examen_unidad3_luis_ramos.git
cd examen_unidad3_luis_ramos
```

**Linux / macOS:**
```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

**Windows (PowerShell o CMD):**
```powershell
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
```

### Variables de ambiente y configuración
No se requieren variables de ambiente ni servicios externos (Docker o base de datos). El almacén en `app/store.py` vive en memoria de manera determinista; al reiniciar el servidor `uvicorn`, los movimientos vuelven al estado inicial semilla.

### Iniciar la aplicación
```bash
uvicorn app.main:app --reload
```
Si el puerto `8000` está ocupado:
```bash
uvicorn app.main:app --reload --port 8001
```

### URLs disponibles
- **Dashboard web:** `http://127.0.0.1:8000` (o `:8001` según el puerto elegido)
- **GraphiQL:** `http://127.0.0.1:8000/graphql`
- **Healthcheck:** `http://127.0.0.1:8000/health`

### Sesiones y tokens de demostración disponibles
Definidos en `app/store.py` (son identificadores de demostración para las sesiones del examen, no secretos reales):

| Token | Usuario | Empresa | Permisos |
| --- | --- | --- | --- |
| `admin-empresa-a` | Ana Administradora | `company-a` | `accounts.read`, `transactions.read`, `transactions.write` |
| `consulta-empresa-a` | Carlos Consulta | `company-a` | `accounts.read`, `transactions.read` |
| `admin-empresa-b` | Beatriz Administradora | `company-b` | `accounts.read`, `transactions.read`, `transactions.write` |
| `sin-lectura-empresa-a` | Samuel Sin Permiso | `company-a` | *(ninguno)* |

Para autorizar consultas en GraphiQL, agrega en el panel **Headers**:
```json
{ "Authorization": "Bearer admin-empresa-a" }
```

### Ejecutar las pruebas
```bash
pytest
```
Para ver el detalle por prueba:
```bash
pytest -v
```
**Resultado esperado:** `15 passed` (0 fallidas, 0 omitidas). Puede mostrarse un `StarletteDeprecationWarning` propio de la versión instalada de `starlette`/`httpx`, el cual no afecta las aserciones.

---

## 2. Diagnóstico y decisiones

### TODO 1 — Aislamiento entre empresas (`app/services.py`)
- **Síntoma y causa:** Las sesiones de Empresa A podían consultar cuentas de Empresa B (`account-b-private`) y cuentas inactivas (`account-a-closed`) porque `get_account_for_session` solo comprobaba `account is None`.
- **Solución seleccionada:** Validar en `get_account_for_session` (después de `require_permission(session, "accounts.read")`) que `account is None or account.company_id != session.company_id or not account.is_active`, lanzando en todos esos casos exactamente `ValidationError("Cuenta no disponible")`. Como tanto `build_financial_series` como `create_transaction` obtienen la cuenta mediante `get_account_for_session`, quedan protegidas tanto las consultas como las mutaciones sin filtrar nombre, saldo, empresa ni identificador.
- **Alternativa descartada y motivo:** Lanzar mensajes distintos como `"La cuenta pertenece a otra empresa"` o `"Cuenta inactiva"`. Se descartó porque revela la existencia o estado de recursos ajenos al tenant (enumeración de IDs) e incumple la regla de seguridad del examen.
- **Evidencia:** `test_foreign_account_is_not_visible`, `test_inactive_account_is_not_available`, `test_company_owner_can_read_its_account` y `test_mutation_rejects_foreign_or_inactive_accounts_and_unprivileged_sessions`.

### TODO 2 — Serie financiera correcta (`app/services.py`)
- **Síntoma y causa:** `build_financial_series` usaba directamente `account.opening_balance`, procesaba transacciones con `is_active=False` (como `tx-inactive` de `9999.00`) y solo generaba puntos para los días con movimientos, omitiendo los días vacíos.
- **Solución seleccionada:**
  1. Filtrar `if not transaction.is_active: continue`.
  2. Acumular en `opening_balance` todo movimiento activo con `transaction.transaction_date < from_date` sumando `INCOME` y restando `EXPENSE` con `Decimal`.
  3. Agrupar en `by_day` únicamente los movimientos activos dentro de `[from_date, to_date]`.
  4. Iterar día por día desde `from_date` hasta `to_date` usando `timedelta(days=1)` para emitir cada fecha exactamente una vez, inicializando días sin movimientos en `Decimal("0.00")`, calculando `net = income - expense` y acumulando `balance += net`. Al finalizar, `closing_balance` coincide con el último `balance`.
- **Alternativa descartada y motivo:** Usar `float` para los cálculos diarios o rellenar huecos después de calcular los balances parciales. Se descartó porque `float` introduce errores de redondeo binario en dinero y el relleno posterior es más propenso a desincronizar el saldo acumulado.
- **Evidencia:** `test_series_preserves_financial_invariants`, `test_partial_period_uses_prior_active_transactions`, `test_cash_account_can_close_negative`, `test_savings_account_returns_zero_days` y `test_single_day_series_excludes_future_transactions_and_keeps_decimal_precision`.

### TODO 3 — Idempotencia (`app/store.py` y `app/services.py`)
- **Síntoma y causa:** `Store.create_transaction` ignoraba `idempotency_key` e insertaba una nueva fila en `self.transactions` en cada petición.
- **Solución seleccionada:**
  - En `app/services.py`, normalizar `transaction_type` a mayúsculas, `idempotency_key` con `.strip()`, validar `amount.is_finite()`, `amount > 0` y máximo 2 decimales, y cuantizar `amount.quantize(Decimal("0.01"))` para que `"25"`, `"25.0"` y `"25.00"` se comparen como el mismo `Decimal`.
  - En `app/store.py`, dentro del mismo bloque `with self._lock:`, buscar si ya existe una transacción con esa `idempotency_key`. Si existe y coinciden `(account_id, transaction_date, transaction_type, amount)`, devolver `replace(existing)` sin crear otra fila; si algún campo difiere, lanzar `ValidationError("La llave de idempotencia ya fue utilizada con otros datos")` importada desde `app.errors`.
  - **Alcance de la llave elegido:** **Única en todo el almacén** (`Store`). Se eligió esta opción para respetar la firma original de `Store.create_transaction` y mantener una única fuente de verdad sobre `self.transactions` sin requerir `company_id` en el almacén. En un sistema multitenant en producción convendría usar clave compuesta `(company_id, idempotency_key)` para que una empresa no bloquee llaves elegidas por otra.
- **Alternativa descartada y motivo:** Validar fuera de `self._lock` o lanzar `ValueError`. Sin el lock único habría condición de carrera (*check-then-act*) bajo peticiones concurrentes; con `ValueError`, `graphql_error()` oculta la causa con `"No fue posible completar la operación"`.
- **Evidencia:** `test_repeating_the_same_key_returns_the_same_transaction`, `test_reusing_a_key_with_different_data_is_rejected` y `test_idempotency_normalizes_equivalent_retries_rejects_date_mismatch_and_allows_distinct_keys`.

### TODO 4 — Respuestas fuera de orden (`dashboard/app.js`)
- **Síntoma y causa:** Al disparar una consulta con retraso (`1200 ms`) y enseguida otra más reciente sin retraso (`0 ms`), la primera respuesta llegaba después y sobrescribía la gráfica, tabla y métricas del período más reciente.
- **Solución seleccionada:** Combinar **`AbortController` + número de secuencia monotónico (`seriesRequestSeq` / `accountsRequestSeq`)** en `dashboard/app.js`:
  - Al iniciar `loadSeries()`, se aborta cualquier petición anterior activa (`activeSeriesController?.abort()`), se crea un nuevo `AbortController` cuyo `signal` se pasa a `fetch()` dentro de `graphql()`, y se incrementa `seriesRequestSeq`.
  - Si la petición anterior es abortada, `fetch` rechaza con `AbortError`; tanto en el bloque `try` como en el `catch` se verifica `error.name === "AbortError" || controller.signal.aborted || requestId !== seriesRequestSeq` para retornar silenciosamente sin ejecutar `setStatus(..., true)` ni `clearDashboard()`.
  - En el bloque `finally`, si `activeSeriesController === controller`, se limpia la referencia a `null`. Además, `loadAccounts()` también aborta cualquier `loadSeries()` pendiente al cambiar de sesión.
  - **Qué ocurre con la petición anterior:** El navegador cancela la conexión/lectura HTTP de la petición anterior mediante `AbortController.abort()`, su promesa entra al `catch` con `AbortError`, es ignorada sin limpiar la interfaz ni mostrar error, y permanece visible el resultado de la petición más reciente.
- **Alternativa descartada y motivo:** Usar únicamente un número de secuencia sin `AbortController` dejaría abierta la petición lenta consumiendo red/procesamiento innecesario; bloquear los botones hasta que responda cada consulta empeoraría la experiencia de usuario si una petición tarda demasiado.
- **Evidencia:** Revisión directa del flujo de `loadSeries()` y `loadAccounts()`, verificación sintáctica con `node --check dashboard/app.js` y simulación asíncrona en Node.js con `fetch` simulado (petición lenta `150 ms` abortada por petición rápida `0 ms`, manteniendo `2026-11-04 — 2026-11-07` y `$1,400.00`). *(Nota: el servidor `chrome_devtools` MCP no estaba conectado a una instancia de Chrome en el entorno de ejecución, por lo que se validó mediante simulación en Node.js y se recomienda probar también visualmente en Chrome al abrir `http://127.0.0.1:8000`.)*

### TODO 5 — Pruebas propias (`tests/test_student.py`)
- **Síntoma y causa:** Las tres pruebas de `tests/test_student.py` estaban marcadas con `@pytest.mark.skip`.
- **Solución seleccionada:** Se reemplazaron por tres pruebas ejecutables que cubren condiciones adicionales a `tests/test_visible.py`:
  1. `test_single_day_series_excludes_future_transactions_and_keeps_decimal_precision`: valida un período de un solo día (`fromDate == toDate`), exclusión de movimientos posteriores a `toDate` y exactitud decimal (`0.10 + 0.20 = 0.30`).
  2. `test_mutation_rejects_foreign_or_inactive_accounts_and_unprivileged_sessions`: valida que `createTransaction` también respeta el aislamiento de cuentas ajenas e inactivas sin crear filas, que `sin-lectura-empresa-a` recibe `"Permiso insuficiente"` y un token inválido `"No autorizado"`.
  3. `test_idempotency_normalizes_equivalent_retries_rejects_date_mismatch_and_allows_distinct_keys`: valida reintentos equivalentes normalizados (`"40"` / `"income"` / llave con espacios vs `"40.00"` / `"INCOME"`), rechazo por fecha distinta con `"otros datos"` y creación independiente al usar llaves distintas.
- **Alternativa descartada y motivo:** Duplicar los casos ya cubiertos en `tests/test_visible.py`, lo cual no aporta cobertura sobre condiciones de borde.
- **Evidencia:** Ejecución completa de `pytest -v` con `15 passed`.

---

## 3. Resultados

- **Resumen de `pytest`:** `15 passed, 1 warning in 0.56s` (12 pruebas visibles + 3 pruebas propias; 0 fallidas, 0 omitidas).
- **Saldo inicial y final de Banco (`account-a-bank`) del 1 al 7 de noviembre de 2026:**
  - **Saldo inicial (`openingBalance`):** `1200.00` (saldo base `1000.00` + `tx-prior` del `2026-10-31` por `200.00`).
  - **Saldo final (`closingBalance`):** `1450.00` (`1200.00 + 300.00 - 100.00 + 50.00`; `tx-inactive` de `9999.00` excluido).
- **Explicación de un día sin movimientos:**
  - En Banco, los días `2026-11-03` (donde solo existía un movimiento inactivo), `2026-11-05`, `2026-11-06` y `2026-11-07` no tienen movimientos activos. Aparecen igualmente en la serie diaria con `totalIncome = 0.00`, `totalExpense = 0.00`, `net = 0.00`, y conservan el saldo acumulado del día anterior (`1400.00` el `2026-11-03` y `1450.00` del `2026-11-05` al `2026-11-07`). Lo mismo ocurre en `Ahorro` (`account-a-savings`), cuyos 7 días permanecen en `0.00`.
- **Identificadores obtenidos al repetir una llave:**
  - Al ejecutar dos veces seguidas `createTransaction` con `idempotencyKey = "exam-key-001"` y los mismos datos normalizados desde el estado limpio de pruebas (`tx-100` en adelante), ambos envíos devolvieron exactamente el identificador **`tx-100`** (`firstId == secondId`), quedando únicamente una transacción registrada en `store.transactions`.

---

## 4. Decisión arquitectónica

**Escenario:** *La empresa quiere avisar al navegador cuando una cuenta entre en números rojos, aunque el cálculo se realice en segundo plano. ¿Usarías polling, SSE, WebSocket, una cola, publicación/suscripción o una combinación?*

**Elección:** **Combinación de cola de trabajo / publicación-suscripción (Pub/Sub) en backend + Server-Sent Events (SSE) hacia el navegador** (complementado con consulta inicial/reconciliación HTTP/GraphQL al reconectar).

1. **Flujo propuesto desde el movimiento hasta el navegador:**
   - Al crearse un movimiento (`createTransaction`), se guarda la transacción y un registro en una tabla *outbox* dentro de la misma transacción de base de datos (patrón *Transactional Outbox*), o se publica un mensaje en una **cola de trabajo** (p. ej. RabbitMQ, SQS o Redis Streams).
   - Un **worker en segundo plano** consume el evento, recalcula el saldo de la cuenta de forma consistente y evalúa la regla de transición (saldo anterior $\ge 0$ y saldo nuevo $< 0$).
   - Cuando detecta entrada en números rojos, el worker publica un evento `AccountOverdrawn` (con `eventId`, `companyId`, `accountId`, `balance`, `occurredAt`) en un **bus Pub/Sub** (p. ej. Redis Pub/Sub o Kafka).
   - Los nodos del servidor web suscritos al Pub/Sub filtran estrictamente por el `companyId` de la sesión autenticada y envían la alerta al navegador mediante un stream **SSE (`text/event-stream`)**.
2. **Diferencia entre comunicación interna y transporte al navegador:**
   - **Comunicación interna (cola + Pub/Sub):** ocurre entre procesos del backend. Sus objetivos son desacoplar la respuesta de la mutación del cálculo pesado, absorber picos de carga, garantizar durabilidad y reintentos con entrega *at-least-once*.
   - **Transporte al navegador (SSE):** ocurre en el borde entre el servidor HTTP y el cliente web. Como las alertas financieras son un flujo unidireccional (servidor $\rightarrow$ navegador), SSE es más simple y eficiente que WebSocket (usa HTTP estándar, no requiere *handshake* bidireccional completo y ofrece reconexión automática nativa con `Last-Event-ID`) y evita la latencia y carga innecesaria del *polling* constante.
3. **Qué ocurre si el consumidor está desconectado:**
   - Si el **worker interno** está caído, la cola retiene el mensaje hasta que se recupere y confirme el procesamiento (`ACK`).
   - Si el **navegador** está desconectado en el momento de la alerta, el stream SSE no puede entregar en vivo; por ello, las alertas deben persistirse en base de datos (por ejemplo, una tabla `account_alerts` con estado no leído). Al reconectar, `EventSource` envía el encabezado `Last-Event-ID` para reproducir eventos recientes o el cliente consulta las alertas pendientes vía GraphQL, garantizando que el usuario nunca pierda el aviso.
4. **Cómo evitar repetir el efecto de un evento duplicado:**
   - Debido a que las colas y sistemas Pub/Sub suelen garantizar entrega *at-least-once*, tanto el worker como el navegador deben aplicar **idempotencia**:
     - Cada evento lleva un `eventId` único (p. ej. UUID o clave determinista `<accountId>:<txId>:overdrawn`).
     - En backend, el worker usa una tabla de eventos procesados (clave primaria `eventId` o restricción única por transición) dentro de la transacción que registra la alerta, descartando duplicados.
     - En el navegador, el cliente mantiene un conjunto (`Set`) con los `eventId` ya mostrados para no duplicar notificaciones visuales si recibe el mismo evento tras una reconexión.

---

## 5. Uso responsable de IA

- **Tareas donde se utilizó IA:** Análisis inicial de fallos, localización de los defectos en `app/services.py`, `app/store.py` y `dashboard/app.js`, diseño de las pruebas adicionales en `tests/test_student.py` y estructuración de este `README.md`.
- **Código o respuesta que se corrigió tras verificar:** En la primera versión propuesta para `dashboard/app.js`, `loadSeries()` y `loadAccounts()` conservaban la referencia a `activeSeriesController` / `activeAccountsController` después de concluir una petición exitosa; al probar el flujo con simulación asíncrona en Node.js se detectó que la siguiente petición invocaba `.abort()` sobre un controlador ya finalizado, por lo que se añadió la limpieza `if (activeSeriesController === controller) activeSeriesController = null;` (y su equivalente en `loadAccounts()`) dentro del bloque `finally`.
- **Cómo se comprobó que la solución respetaba las invariantes:**
  - Ejecutando `pytest -v` y verificando que las 12 pruebas visibles del examen y las 3 pruebas propias (cubriendo decimales exactos, aislamiento en mutaciones y normalización de idempotencia) pasaran en su totalidad (`15 passed`).
  - Verificando la sintaxis de `dashboard/app.js` con `node --check` y ejecutando una simulación de peticiones concurrentes fuera de orden y doble envío idempotente en Node.js.
