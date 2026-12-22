# Fracarro Defender 0.6.1

## Correzione impronta allarme

- Il listener degli eventi Habix Confirm ora e marcato `@callback`:
  senza, Home Assistant lo eseguiva in un thread executor e rifiutava
  `async_create_task` per thread-safety, quindi dopo la conferma con
  impronta il comando di armamento/disarmamento non partiva mai
  (coroutine mai attesa nei log).
- Nessun cambiamento a permessi, codice o tastierino: il codice resta
  alternativa e non lascia mai Home Assistant.
