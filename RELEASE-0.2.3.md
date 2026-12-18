# Fracarro Defender 0.2.3

- Corregge la falsa transizione al riavvio di Home Assistant: se la prima risposta del MOD-LAN non contiene ancora lo stato centrale, non viene più pubblicata come "disarmato".
- L'integrazione riprova la lettura forzando la priorità sullo stato centrale; se resta ignoto, le entità restano non disponibili invece di mostrare uno stato inventato.
- Il pannello allarme riporta `unknown` finché lo stato centrale non è realmente noto, evitando notifiche "Allarme attivo" quando nessuno ha cambiato stato.
