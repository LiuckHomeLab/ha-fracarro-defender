# Fracarro Defender per Home Assistant

Integrazione locale per centrali Fracarro Defender con modulo MOD-LAN, protocollo iDefender ricostruito dall'app.

![Esempio](docs/esempio.svg)

## Entita
- `alarm_control_panel` totale e per partizione: stato, inserimento/disinserimento con codice obbligatorio. Il pannello totale espone negli attributi il dettaglio per card/automazioni: partizioni, linee (aperte/escluse/inserite/bypassate/in allarme), guasti, uscite, tempi di ingresso/uscita
- `binary_sensor` per linea (aperta/allarme, attributi esclusa/inserita/bypassata)
- `binary_sensor` guasti: mancanza rete, batteria, tamper, guasto, sovraccarico
- `binary_sensor` per uscita, **in sola lettura** (attributi numero/nome/tipo/manuale/stato se esposti dal MOD-LAN): nessun comando di attivazione
- sensore "Ultimo evento": ultimi 50 eventi osservati da Home Assistant (scattato/rientrato, guasti, inserimenti/disinserimenti partizioni, linee in allarme) negli attributi
- sensori diagnostici versioni centrale/MOD-LAN

## Configurazione
Aggiungi l'integrazione da Impostazioni -> Dispositivi e servizi: IP locale del MOD-LAN (porta 50080) e codice utente. Il codice va inserito solo nel config flow di Home Assistant.

## Comandi e permessi
Armare/disarmare richiede sempre il codice allarme (lo stesso inserito in configurazione), verificato lato Home Assistant; dopo 5 tentativi errati i comandi si bloccano per 5 minuti. Nelle **opzioni** dell'integrazione scegli quali utenti Home Assistant possono armare e quali disarmare (liste separate); il controllo e lato server, quindi vale anche per API e automazioni senza utente autorizzato. Se le opzioni non sono mai state salvate, possono comandare solo gli amministratori.

## Notifiche critiche
Nelle **opzioni** puoi indicare un servizio notify (es. `notify.famiglia`) per le notifiche critiche: allarme scattato, tamper, batteria scarica, mancanza rete, guasto, sovraccarico, ognuna attivabile singolarmente. Campo vuoto = nessuna notifica (nessun destinatario predefinito nel codice). Le notifiche partono solo su transizioni reali off -> on tra stati noti: allo startup la prima lettura e solo la baseline, quindi un guasto gia presente al riavvio non genera falsi allarmi, e lo stato centrale assente resta `unknown`, mai un falso "disarmato".

## Limiti noti
- Uscite in sola lettura: niente attivazione uscite ne bypass linee. Nome/tipo/manuale delle uscite sono mostrati solo se il MOD-LAN li espone in `OUTPUT_STATUS`; altrimenti restano ignoti.
- Gli eventi recenti sono quelli osservati da Home Assistant mentre gira (non persistono al riavvio). La memoria eventi della centrale (`s_mem_ev` nell'app) non e usata: formato della risposta non verificato sul campo.
- Formato XML locale da confermare sul campo (MOD-LAN 4.2.3); parser tollerante XML/JSON.
- Sessioni concorrenti app/HA da verificare.
