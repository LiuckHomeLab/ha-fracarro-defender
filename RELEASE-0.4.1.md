# Fracarro Defender 0.4.1

- **Poll ambiguo senza falso `unknown`**: se una risposta MOD-LAN contiene la sezione centrale ma non uno stato ON/OFF, partizioni inserite o transitorio riconosciuto, l'integrazione conserva l'ultimo stato centrale noto invece di pubblicare `unknown`. Linee, uscite e nuovi guasti/allarmi della risposta restano aggiornati.
- **Transitori noti**: `ENTRY TIME` ed `EXIT TIME` sono stati centrali noti; il pannello totale li espone come `pending`/`arming` quando applicabile.
- Allo startup, senza uno stato precedente noto, resta `unknown`: nessun falso disarmato e nessuna falsa notifica da riavvio.
- Nessuna modifica a comandi o uscite: le uscite restano in sola lettura.
