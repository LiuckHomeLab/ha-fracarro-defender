<p align="center">
  <img src="custom_components/fracarro_defender/brand/logo.png" alt="Fracarro Defender" width="520">
</p>

# Fracarro Defender per Home Assistant

Integrazione locale per centrali Fracarro Defender con modulo MOD-LAN:
stato di partizioni e linee, inserimento/disinserimento con codice e
permessi per utente verificati lato server. Nessun cloud: parla con la
centrale sulla rete di casa (protocollo iDefender ricostruito dall'app).

Questa integrazione non ha una card propria. Lo screenshot mostra la
card dettaglio allarme di **Habix Cards** (`habix-alarm-detail-card`),
che legge partizioni, linee, guasti, uscite ed eventi dagli attributi
esposti da questa integrazione; la card compatta `habix-alarm-card`
arma/disarma con tastierino codice ed è invisibile a chi non è
autorizzato.

<p align="center">
  <img src="docs/card-allarme-habix.png" alt="Card dettaglio allarme Habix Cards con partizioni, linee, guasti, uscite ed eventi" width="420">
</p>

> Screenshot della card reale Habix Cards con dati di esempio.

## Entità

| Entità | Cosa mostra / fa |
|---|---|
| `alarm_control_panel` totale | Stato complessivo, inserimento/disinserimento con codice obbligatorio. Negli attributi il dettaglio per card e automazioni: `partitions`, `lines` (aperte/escluse/inserite/bypassate/in allarme), `faults`, `outputs`, tempi di ingresso/uscita, `arm_mode` (`total`/`partial`/`disarmed`/`triggered`/`unknown`), `partially_armed`, `partitions_armed`/`partitions_total`. Lo stato `armed_home` significa inserimento parziale |
| `alarm_control_panel` per partizione | Inserimento parziale della singola partizione, sempre con codice |
| `binary_sensor` per linea | Aperta/in allarme, con attributi numero, aperta, esclusa, inserita, bypassata, allarme |
| `binary_sensor` guasti | Mancanza rete, batteria, tamper, guasto, sovraccarico |
| `binary_sensor` per uscita | **Sola lettura**: numero, nome, tipo, manuale e stato se esposti dal MOD-LAN. Nessun comando di attivazione o esclusione uscite |
| Sensore «Ultimo evento» | Eventi negli attributi, più recente prima. Sorgente primaria la memoria eventi della centrale (sola lettura, ultimi 60 come l'app); se la lettura non riesce, ripiego sugli eventi osservati da Home Assistant e persistiti localmente. La sorgente è dichiarata in `source` (`panel`/`observed`) |
| Sensori diagnostici | Versioni di centrale e MOD-LAN |

## Installazione

### Marketplace / HACS

Aggiungi questo repository come repository personalizzato
(`https://github.com/LiuckHomeLab/ha-fracarro-defender`, categoria
Integrazione), scarica **Fracarro Defender** e riavvia Home Assistant.

### Manuale

Copia `custom_components/fracarro_defender/` nella cartella
`custom_components/` della tua configurazione e riavvia.

> Scaricare l'integrazione non la installa: va poi aggiunta da
> **Impostazioni → Dispositivi e servizi → Aggiungi integrazione →
> Fracarro Defender**.

## Configurazione

Servono l'IP locale del MOD-LAN (porta 50080) e il codice utente. Il
codice va inserito solo nel config flow e a ogni comando: mai salvato
in dashboard o attributi.

Nelle **opzioni**: permessi comandi per utente, servizio notify critico
(vuoto = nessuna notifica, nessun destinatario predefinito), percorso
dashboard da aprire dalle notifiche critiche, numero massimo di eventi
conservati (default 100) e conservazione in giorni degli eventi
osservati (default 90, 0 = illimitata).

## Comandi e permessi

Ogni comando richiede sempre il codice allarme, verificato lato server;
dopo 5 tentativi errati **tutti** i comandi si bloccano per 5 minuti
(contatore condiviso). Nelle opzioni scegli quali utenti Home Assistant
possono armare, disarmare ed escludere/includere linee (liste separate):
il controllo è lato server, quindi vale anche per API e automazioni
senza utente autorizzato. Se le opzioni non sono mai state salvate,
possono comandare solo gli amministratori.

Servizi (codice obbligatorio a ogni chiamata):

- `fracarro_defender.arm_partition` / `disarm_partition`
  (`partition`, `code`): inserimento parziale per singola partizione
- `fracarro_defender.exclude_line` / `include_line` (`line`, `code`):
  esclusione (bypass) e reinclusione linea

Con più centrali configurate aggiungi `entry_id` alla chiamata.

Esempio di card in plancia (card di Habix Cards, non di questa
integrazione):

```yaml
type: custom:habix-alarm-card
entity: alarm_control_panel.allarme_casa  # la tua entità totale
```

## Notifiche critiche

Nelle opzioni puoi indicare un servizio notify (es. `notify.telefono`)
per allarme scattato, tamper, batteria scarica, mancanza rete, guasto e
sovraccarico, ognuno attivabile singolarmente. Campo vuoto = nessuna
notifica. Le notifiche partono solo su transizioni reali tra stati
noti: allo startup la prima lettura è solo la baseline, quindi un
guasto già presente al riavvio non genera falsi allarmi, e se la
centrale non risponde lo stato resta `unknown`, mai un falso
«disarmato». Il tocco sulla notifica apre la dashboard configurata con
il tastierino codice già pronto.

I nomi non decodificati dalla centrale (sequenze di `?`) non vengono
mai mostrati: si usa il nome noto per quel numero di linea/partizione,
altrimenti il ripiego numerato («Linea 4», «Partizione 1»). Nessun nome
viene inventato.

## Limiti noti

- **Uscite in sola lettura**: niente attivazione né esclusione uscite,
  sirena inclusa — il comando uscite non è dimostrato e non viene
  tentato. Nome/tipo/manuale sono mostrati solo se il MOD-LAN li
  espone; altrimenti restano ignoti.
- Memoria eventi centrale, esclusione linee e armamento per
  partizione: protocollo come l'app iDefender, testati offline su
  fixture; la prima lettura sul campo va verificata (se fallisce, il
  sensore dichiara `source: observed` e l'errore, senza falsi eventi).
- Formato XML locale da confermare sul campo (MOD-LAN 4.2.3); parser
  tollerante XML/JSON.
- Sessioni concorrenti app/HA da verificare.

## Licenza

MIT — vedi [LICENSE](LICENSE). Progetto non affiliato a Fracarro.


## Conferma con impronta (Habix Confirm)

Se è installata **Habix Confirm** e il telefono dell'utente è abbinato, la
card allarme Habix mostra un pulsante con icona impronta nel tastierino:
la conferma biometrica autorizza inserimento/disinserimento, eseguiti lato
Home Assistant con il codice custodito nella configurazione (il codice non
va mai sul telefono). Permessi di inserimento/disinserimento restano
verificati lato server; il codice nel tastierino resta sempre disponibile
come alternativa.
