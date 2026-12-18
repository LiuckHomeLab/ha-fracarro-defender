# Fracarro Defender 0.2.0

- Inserimento/disinserimento totale e per partizione (`s_command_part`, come l'app iDefender).
- Codice allarme obbligatorio a ogni comando, verificato lato Home Assistant con confronto a tempo costante e blocco temporaneo dopo 5 tentativi errati.
- Permessi per utente HA nelle opzioni dell'integrazione: liste separate per armare e disarmare; controllo lato server, anche via API/automazioni. Se mai configurate, possono comandare solo gli amministratori.
- Attributi sul pannello totale per la card Jarvis: permessi, partizioni, linee aperte/totali.
