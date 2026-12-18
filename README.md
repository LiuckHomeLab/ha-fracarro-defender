# Fracarro Defender per Home Assistant

Integrazione locale **in sola lettura** per centrali Fracarro Defender con modulo MOD-LAN, protocollo iDefender ricostruito dall'app.

![Esempio](docs/esempio.svg)

## Entita
- `alarm_control_panel` totale e per partizione (stato, nessun comando in v0.1.1)
- `binary_sensor` per linea (aperta/allarme, attributi esclusa/inserita/bypassata)
- `binary_sensor` guasti: mancanza rete, batteria, tamper, guasto, sovraccarico
- sensori diagnostici versioni centrale/MOD-LAN

## Configurazione
Aggiungi l'integrazione da Impostazioni -> Dispositivi e servizi: IP locale del MOD-LAN (porta 50080) e codice utente. Il codice va inserito solo nel config flow di Home Assistant.

## Limiti noti v0.1.1
- Sola lettura: niente inserimento/disinserimento, uscite o bypass.
- Formato XML locale da confermare sul campo (MOD-LAN 4.2.3); parser tollerante XML/JSON.
- Sessioni concorrenti app/HA da verificare.
