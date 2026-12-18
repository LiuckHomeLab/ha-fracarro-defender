# Fracarro Defender per Home Assistant

Integrazione locale per centrali Fracarro Defender con modulo MOD-LAN, protocollo iDefender ricostruito dall'app.

![Esempio](docs/esempio.svg)

## Entita
- `alarm_control_panel` totale e per partizione: stato, inserimento/disinserimento con codice obbligatorio
- `binary_sensor` per linea (aperta/allarme, attributi esclusa/inserita/bypassata)
- `binary_sensor` guasti: mancanza rete, batteria, tamper, guasto, sovraccarico
- sensori diagnostici versioni centrale/MOD-LAN

## Configurazione
Aggiungi l'integrazione da Impostazioni -> Dispositivi e servizi: IP locale del MOD-LAN (porta 50080) e codice utente. Il codice va inserito solo nel config flow di Home Assistant.

## Comandi e permessi
Armare/disarmare richiede sempre il codice allarme (lo stesso inserito in configurazione), verificato lato Home Assistant; dopo 5 tentativi errati i comandi si bloccano per 5 minuti. Nelle **opzioni** dell'integrazione scegli quali utenti Home Assistant possono armare e quali disarmare (liste separate); il controllo e lato server, quindi vale anche per API e automazioni senza utente autorizzato. Se le opzioni non sono mai state salvate, possono comandare solo gli amministratori.

## Limiti noti
- Niente uscite o bypass linee.
- Formato XML locale da confermare sul campo (MOD-LAN 4.2.3); parser tollerante XML/JSON.
- Sessioni concorrenti app/HA da verificare.
