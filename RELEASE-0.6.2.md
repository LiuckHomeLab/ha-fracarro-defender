# Fracarro Defender 0.6.2

## Supporto Habix Shortcuts (interno, retrocompatibile)

- Nuovo metodo interno `coordinator.async_confirmed_command(armed,
  user_id, partition=None)`: esegue il comando con il codice
  custodito nella configurazione, solo dopo una conferma con
  impronta già verificata dal chiamante (Habix Shortcuts: firma
  Habix Confirm su sfida monouso). Il codice non lascia mai Home
  Assistant e i permessi arm/disarm dell'utente vengono comunque
  riverificati da `async_command`, con lockout condiviso.
- Nessun nuovo servizio Home Assistant esposto: automazioni e API
  non possono usarlo come bypass del codice. Tastierino, impronta
  in card e permessi invariati; il percorso impronta esistente usa
  ora lo stesso metodo.
- Versioni allineate a 0.6.2: manifest e costante `VERSION`
  (rimasta a 0.6.0 nella 0.6.1).
