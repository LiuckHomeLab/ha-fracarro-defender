# Fracarro Defender 0.2.1

- Fix: i comandi di inserimento/disinserimento fallivano con `'DefenderPanel' object has no attribute 'context'`. L'utente della service call va letto da `_context`, dove Home Assistant lo imposta con `async_set_context`; ora permessi e codice vengono verificati correttamente.
