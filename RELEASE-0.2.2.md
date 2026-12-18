# Fracarro Defender 0.2.2

- Aggiornamento immediato dopo arma/disarma: il refresh post-comando non passa più dal debouncer del coordinator (cooldown 10 s), che faceva restare la card sullo stato precedente fino al poll successivo. Ora lo stato viene riletto subito forzando la priorità sullo stato centrale (`O_STATO_CENTRALE`) e riprovando a breve (0,6 / 1,2 / 2 s) finché la centrale non rispecchia il comando; in caso contrario resta il poll periodico a 5 s.
