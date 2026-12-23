# Bancos conectados con Fintoc

El usuario conecta su banco en el panel (Mis gastos → Tus bancos) y sus movimientos se registran solos.

## Qué cubre

- Personas: Banco de Chile, Santander, Itaú, BICE, Scotiabank, BCI y BancoEstado (según la documentación de
  Fintoc, dic 2026). Cuentas corriente y vista, en pesos.
- **No cubre tarjetas de crédito de personas:** solo se ve el pago de la tarjeta como un cargo. Si el usuario además
  anota esas compras por WhatsApp o con el estado de cuenta, el pago de la tarjeta se cuenta aparte: conviene borrarlo.
- Banco Security: solo empresas.

## Cómo funciona

1. El usuario autoriza y Fintoc abre su propia ventana: ahí escribe la clave. Finmate no la recibe.
2. Finmate guarda un permiso de solo lectura, cifrado, y trae los movimientos.
3. Se actualiza con los avisos de Fintoc y, de respaldo, a las 9:00, 14:00 y 20:00.

Reglas: cada movimiento entra una vez; se une con un gasto anotado a mano del mismo monto (±3 días); los traspasos
entre cuentas propias se ignoran; la categoría sale de lo que el usuario corrigió antes y de palabras clave, sin
usar Claude. Máximo 3 bancos por usuario. Al desconectar se apaga en Fintoc y se borra el permiso.

Primera lectura: Fintoc tarda en leer el banco. Finmate insiste hasta que `refreshed_at` tenga fecha y recién ahí lo
marca al día. El botón "Actualizar" pide a Fintoc ir al banco en ese momento (`refresh_intents`); si la cuenta de
Fintoc no lo tiene habilitado, lee lo último disponible.

Modo de prueba (`sk_test_…`): solo lo ven los números de `WHATSAPP_RECIPIENTS`. Datos ficticios: RUT 41614850-3, clave
jonsnow. Los gastos ficticios entran a Mis gastos como los demás (también suman en los resúmenes) y se borran al
desconectar o, solos, al arrancar con las claves reales.

## Activación

1. Crear la cuenta en https://dashboard.fintoc.com y copiar las claves de prueba (`sk_test_…`, `pk_test_…`).
2. En Railway → Variables: `FINTOC_SECRET_KEY` y `FINTOC_PUBLIC_KEY`.
3. Admin → Fuentes → "Fintoc (bancos)" → Probar. Después, conectar un banco de prueba en el panel con los usuarios
   de prueba que publica la documentación de Fintoc.
   Con claves de prueba, la tarjeta solo la ven los números de `WHATSAPP_RECIPIENTS`; con las reales, todos.
4. Opcional: en Fintoc, crear un webhook a `<PANEL_BASE_URL>/fintoc/webhook` con los eventos
   `account.refresh_intent.succeeded`, `account.refresh_intent.movements_removed` y `link.credentials_changed`, y
   cargar su secreto en `FINTOC_WEBHOOK_SECRET`.
5. Para bancos reales: pedir a Fintoc el acceso real de Movements y el precio (no está publicado). Preguntar si
   exigen empresa y el cobro mínimo.

## Más adelante

El Sistema de Finanzas Abiertas (CMF) parte en julio de 2027; los movimientos de personas, a más tardar en abril de
2028. Ese será el camino oficial.
