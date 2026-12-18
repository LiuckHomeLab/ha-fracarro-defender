## Fracarro Defender v0.1.1

Fix parser stato locale: scelta della sezione `PANEL_STATUS`/`LINE_STATUS` corretta tra elementi omonimi, ricerche discendenti per `TIME`/`AREA`/`PARTITION`/`LINE`, decodifica campi con varianti IV accettate solo per valori noti e priorità `s_get_all` a rotazione come l'app iDefender (stato/linee/uscite). Corregge stato grezzo cifrato e partizioni disinserite con allarme inserito. Rimosso sensore diagnostico stato grezzo (spam a ogni poll). Sola lettura, nessun comando.
