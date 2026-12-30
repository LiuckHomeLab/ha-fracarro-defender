# Fracarro Defender 0.6.3

## Correzione stato dopo disarmo reale

- Regressione 30/12/2026: disarmo totale da Habix Shortcut registrato
  dalla centrale, ma Home Assistant continuava a mostrare l'impianto
  armato. Un poll centrale ambiguo veniva fuso con l'ultimo stato
  noto "armato" e quel risultato diventava a sua volta l'ultimo noto,
  perpetuando lo stato congelato.
- La sezione `AREA` arrivata senza `PARTITION` è ora riconosciuta come
  disinserito noto (presenza = inserita), anche se il campo ON/OFF
  cifrato non si lascia decodificare.
- Un `OFF` esplicito vince su eventuali `PARTITION` elencate nella
  risposta: le partizioni risultano disinserite e il completamento
  dalle partizioni dichiarate in `s_connect` non le riarma.
- Uno stato ripreso dall'ultimo poll noto è marcato come non fresco e
  non sostituisce l'ultimo stato realmente letto. Dopo tre poll con
  priorità centrale consecutivi senza stato leggibile, il pannello
  passa a `unknown` invece di restare armato per sempre; linee,
  uscite e guasti freschi restano aggiornati.
- Causa scatenante individuata: inserimenti/disinserimenti da
  telecomando fisico (MOD-WL16) del 26-30/12/2026 registrati in
  memoria eventi, con stato letto fermo all'inserimento del 26/12.
  Se l'ultimo inserimento/disinserimento totale recente in memoria
  eventi contraddice lo stato letto, la sessione MOD-LAN viene
  invalidata e lo stato riletto subito con una sessione nuova
  (una sola volta per evento, senza riavvio Home Assistant).
- Test di regressione aggiunti: AREA senza partizioni con ON/OFF
  illeggibile, OFF con partizioni elencate, sequenza di tre poll
  centrali ambigui seguita da OFF fresco, disaccordo memoria
  eventi/stato con nuova sessione.
- Versioni allineate a 0.6.3: manifest e costante `VERSION`.
