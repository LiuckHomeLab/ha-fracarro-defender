# Fracarro Defender per Home Assistant

![Fracarro Defender](custom_components/fracarro_defender/brand/logo.png)

Integrazione locale per centrali Fracarro Defender con modulo MOD-LAN, protocollo iDefender ricostruito dall'app.

![Esempio](docs/esempio.svg)

## Entita
- `alarm_control_panel` totale e per partizione: stato, inserimento/disinserimento con codice obbligatorio. Il pannello totale espone negli attributi il dettaglio per card/automazioni: partizioni, linee (aperte/escluse/inserite/bypassate/in allarme), guasti, uscite, tempi di ingresso/uscita, `arm_mode` (`total`/`partial`/`disarmed`/`triggered`/`unknown`), `partially_armed`, `partitions_armed`/`partitions_total`. Lo stato `armed_home` del totale significa inserimento parziale (alcune partizioni inserite)
- `binary_sensor` per linea (aperta/allarme, attributi numero/aperta/esclusa/inserita/bypassata/allarme)
- `binary_sensor` guasti: mancanza rete, batteria, tamper, guasto, sovraccarico
- `binary_sensor` per uscita, **in sola lettura** (attributi numero/nome/tipo/manuale/stato se esposti dal MOD-LAN): nessun comando di attivazione o esclusione uscite
- sensore "Ultimo evento": eventi negli attributi, piu recente prima. Sorgente primaria la **memoria eventi della centrale** (`s_mem_ev`, sola lettura, ultimi 60 come l'app: sopravvive ai riavvii di HA perche sta in centrale); se la lettura non riesce, ripiego sugli eventi osservati da Home Assistant e **persistiti nello Store locale** (sopravvivono al riavvio). La sorgente e dichiarata in `source` (`panel`/`observed`), entrambe le liste sono in `panel_events`/`observed_events`, l'eventuale errore in `panel_events_error`
- sensori diagnostici versioni centrale/MOD-LAN

## Configurazione
Aggiungi l'integrazione da Impostazioni -> Dispositivi e servizi: IP locale del MOD-LAN (porta 50080) e codice utente. Il codice va inserito solo nel config flow di Home Assistant e nella modale/servizio a ogni comando: mai salvato in dashboard o attributi.

Nelle **opzioni**: permessi comandi per utente, servizio notify critico (vuoto = nessuna notifica, nessun destinatario predefinito), percorso dashboard da aprire dalle notifiche critiche (vuoto = dashboard predefinita), numero massimo eventi conservati (default 100) e conservazione in giorni degli eventi osservati (default 90, 0 = illimitata).

## Comandi e permessi
Ogni comando richiede sempre il codice allarme (lo stesso inserito in configurazione), verificato lato server; dopo 5 tentativi errati **tutti** i comandi si bloccano per 5 minuti (contatore condiviso). Nelle opzioni scegli quali utenti Home Assistant possono armare, disarmare ed escludere/includere linee (liste separate); il controllo e lato server, quindi vale anche per API e automazioni senza utente autorizzato. Se le opzioni non sono mai state salvate, possono comandare solo gli amministratori; opzioni salvate prima della 0.4.0 senza lista esclusione: per escludere linee vale la lista disinserimento finche le opzioni non vengono risalvate.

Servizi (codice obbligatorio a ogni chiamata):
- `fracarro_defender.arm_partition` / `disarm_partition` (`partition`, `code`): inserimento parziale per singola partizione, in alternativa alle entita `alarm_control_panel` di partizione
- `fracarro_defender.exclude_line` / `include_line` (`line`, `code`): esclusione (bypass) e reinclusione linea

Con piu centrali configurate aggiungi `entry_id` alla chiamata.

## Notifiche critiche
Nelle **opzioni** puoi indicare un servizio notify (es. `notify.telefono`) per le notifiche critiche: allarme scattato, tamper, batteria scarica, mancanza rete, guasto, sovraccarico, ognuna attivabile singolarmente. Campo vuoto = nessuna notifica (nessun destinatario predefinito nel codice). Titoli e messaggi riportano l'ora dell'evento (e le linee in allarme per lo scattato); payload completo per l'app companion: canale dedicato "Allarme", `importance`/`priority` high, `ttl: 0`, tag per tipo, pulsante "🔓 APRI ALLARME" e tocco sulla notifica che aprono la dashboard configurata nelle opzioni (vuoto = dashboard predefinita) con `?jarvis-alarm=<entity_id del pannello totale>` (entity_id derivato dal registry, segue le rinomine), cosi la card con modale codice si apre gia pronta. Le notifiche partono solo su transizioni reali off -> on tra stati noti: allo startup la prima lettura e solo la baseline, quindi un guasto gia presente al riavvio non genera falsi allarmi, e lo stato centrale assente resta `unknown`, mai un falso "disarmato".

Nomi non decodificati dalla centrale (sequenze di `?`, es. `????????`) non vengono mai mostrati: negli eventi e nello stato si usa il nome reale noto per quel numero di linea/partizione quando disponibile, altrimenti il ripiego numerato ("Linea 4", "Partizione 1") o l'omissione del dettaglio. Nessun nome viene inventato.

## Limiti noti
- Uscite in sola lettura: niente attivazione ne esclusione uscite (sirena inclusa). Nome/tipo/manuale delle uscite sono mostrati solo se il MOD-LAN li espone in `OUTPUT_STATUS`; altrimenti restano ignoti.
- Memoria eventi centrale: formato decodificato dall'app iDefender e testato offline su fixture; la prima lettura sul campo va verificata (se fallisce, il sensore dichiara `source: observed` e `panel_events_error`, senza falsi eventi). Esclusione linee e armamento per partizione: protocollo come l'app, testati offline, da provare sul campo con codice e permessi.
- Formato XML locale da confermare sul campo (MOD-LAN 4.2.3); parser tollerante XML/JSON.
- Sessioni concorrenti app/HA da verificare.
