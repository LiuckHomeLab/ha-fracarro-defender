# Fracarro Defender 0.6.0

## Conferma con impronta tramite Habix Confirm

- Nuovi comandi websocket `fracarro_defender/fingerprint_start` e
  `fracarro_defender/fingerprint_result`: la card allarme Habix puo chiedere
  la conferma con impronta (Habix Confirm) per armare/disarmare.
- La sfida e legata ad azione, partizione e utente; permessi di
  inserimento/disinserimento verificati lato server sia alla richiesta sia
  all'esecuzione.
- Il comando viene eseguito lato Home Assistant con il codice custodito
  nella configurazione: il codice allarme non va mai sul telefono.
- Habix Confirm e opzionale: senza, o senza telefono abbinato, resta il
  tastierino con codice come sempre.
