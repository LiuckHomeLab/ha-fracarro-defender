"""Memoria eventi centrale (s_mem_ev) ed eventi osservati persistenti.

Formato s_mem_ev ricostruito dall'app iDefender (analisi statica APK,
nessuna chiamata di prova alla centrale):

    <MEMORY_EVENT>
      <NUMBER>1</NUMBER>            <!-- 1 = piu recente -->
      <DATE>2026-12-18</DATE>
      <TIME>09:17:00</TIME>
      <TYPE>
        <CODE>EVL_ALLARME_INIZIO</CODE>
        <SUBCODE>0</SUBCODE>
        <DATA>00 00 ...</DATA>      <!-- byte esadecimali separati da spazio -->
        <MODULE><NUMBER/><NAME/><TYPE/></MODULE>
        <USER><TYPE/><PARTITION><NAME/></PARTITION>
              <LINE><NAME/></LINE><OUTPUT><NAME/></OUTPUT></USER>
        <LINE><NAME/></LINE>
        <SOURCE>KEYPAD|AUX MODULE|KEY READER</SOURCE>
      </TYPE>
    </MEMORY_EVENT>

Etichette italiane dai locales dell'app; codice ignoto = etichetta
generica con codice conservato, mai descrizioni inventate. Logica pura
(nessuna dipendenza da Home Assistant) cosi e testabile offline.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

from .const import clean_display_name

# Etichette eventi dai locales it dell'app iDefender (abbreviazioni
# sciolte solo dove inequivocabili).
EVENT_LABELS = {
    "EVL_RITARDO_ALLARME_INIZIO": "Ritardo allarme",
    "EVL_ALLARME_INIZIO": "Allarme linea",
    "EVL_TAMPER_ALLARME": "Autoprotezione linea",
    "EVL_AUTOESCLUSE": "Linea autoesclusa",
    "EVL_ESCLUSE": "Linea esclusa",
    "EVL_INCLUSE": "Linea inclusa",
    "EVL_TEST_INIZIO": "Linee in test",
    "EVL_TEST_FINE": "Fine test linee",
    "EVL_NO_SUPERVISIONE": "Sensore perso",
    "EVL_BATTERIA_BASSA": "Sensore scarico",
    "EVL_NO_SUPERVISIONE_R": "Sensore perso rientrato",
    "EVL_BATTERIA_BASSA_R": "Sensore scarico rientrato",
    "EVC_INSERITA": "Inserimento",
    "EVP_INSERITE": "Inserimento partizioni",
    "EVC_DISINSERITA": "Disinserimento",
    "EVP_DISINSERITE": "Disinserimento partizioni",
    "EVM_BUS_ERROR": "Problemi bus",
    "EVM_BUS_ERROR_FINE": "Ripristino problemi bus",
    "EVM_SERIAL_ERROR": "Sostituzione modulo",
    "EVM_SERIAL_ERROR_FINE": "Ripristino modulo",
    "EVS_BATTERIA_PREALLARME_INIZIO": "Batteria bassa",
    "EVS_BATTERIA_PREALLARME_FINE": "Ripristino batteria",
    "EVS_BATTERIA_ALLARME_INIZIO": "Batteria scarica",
    "EVS_RESET_INIZIO": "Reset centrale",
    "EVS_GUASTO_INIZIO": "Guasto centrale",
    "EVS_GUASTO_FINE": "Guasto centrale rientrato",
    "EVS_SOVRACCARICO_INIZIO": "Sovraccarico uscita",
    "EVS_SOVRACCARICO_FINE": "Ripristino sovraccarico uscita",
    "EVS_LINEA_PSTN_INIZIO": "Mancanza linea telefonica",
    "EVS_LINEA_PSTN_FINE": "Ripristino linea telefonica",
    "EVS_CAMPO_GSM_INIZIO": "Mancanza campo GSM",
    "EVS_CAMPO_GSM_FINE": "Ripristino campo GSM",
    "EVS_TAMPER_APERTO": "Autoprotezione centrale",
    "EVU_USCITE_ESCLUSE": "Uscite escluse",
    "EVU_USCITE_INCLUSE": "Uscite incluse",
    "EVU_NO_SUPERVISIONE": "Sensore perso (uscita)",
    "EVU_BATTERIA_BASSA": "Sensore scarico (uscita)",
    "EVU_NO_SUPERVISIONE_R": "Sensore perso rientrato (uscita)",
    "EVU_BATTERIA_BASSA_R": "Sensore scarico rientrato (uscita)",
    "EVC_FACTORY_DEFAULT": "Ripristino fabbrica",
    "EVC_PERDITA_DATA": "Perdita data",
    "EVC_RIPRISTINO_DATA": "Ripristino data",
    "EVC_CAMBIO_CONFIGURAZIONE": "Modifica configurazione",
    "EVS_TIMER_MANCANZA_RETE_FINE": "Mancanza rete",
    "EVS_TIMER_RIPRISTINO_RETE_FINE": "Ripristino rete",
    "EVC_LOGIN": "Accesso utente",
    "EVC_CONNESSIONE_MONITOR_INIZIO": "Inizio monitor",
    "EVC_CONNESSIONE_MONITOR_FINE": "Fine monitor",
    "EVU_ATTIVA_USCITA": "Attivazione uscita",
    "EVU_DISATTIVA_USCITA": "Disattivazione uscita",
    "EVU_STOP_COMUNICATORE_INIZIO": "Esclusione comunicatore",
    "EVU_STOP_COMUNICATORE_FINE": "Ripristino comunicatore",
    "EVU_STOP_PROGRAMMATORE_INIZIO": "Esclusione programmatore orario",
    "EVU_STOP_PROGRAMMATORE_FINE": "Ripristino programmatore orario",
    "EVM_ESCLUSIONE": "Modulo escluso",
    "EVM_INCLUSIONE": "Modulo incluso",
    "EVM_CANCELLAZIONE": "Modulo cancellato",
    "EVU_ALLARME_MANUALE": "Allarme manuale",
    "EVS_POWER_ON": "Accensione centrale",
    "EVC_ATTIVATO_UTENTE": "Utente aggiunto",
    "EVC_DISATTIVATO_UTENTE": "Utente rimosso",
    "EVC_FORZATURA_INSERIMENTO": "Inserimento forzato",
    "EVC_L24H": "Allarme linea 24h",
    "EVC_BLOCCO_ACCESSO": "Accesso bloccato",
    "EVM_MEMORIA_EVENTI_MPE": "Evento modulo esterno",
    "EVC_COSTRIZIONE": "Costrizione",
}

_ALARM_CODES = {"EVU_ALLARME_MANUALE", "EVL_ALLARME_INIZIO"}
_SOURCE_LABELS = {
    "KEYPAD": "da tastiera",
    "AUX MODULE": "da modulo ausiliario",
    "KEY READER": "da inseritore",
}
# Tipo utente per allarme manuale (PrintDescription app).
_MANUAL_ALARM_TYPES = {
    0: "Intrusione", 1: "Tecnologico", 2: "Emergenza",
    3: "Telesoccorso", 4: "Antirapina", 5: "Costrizione",
}


def _text(el, tag):
    """Testo del primo discendente con quel tag (case-insensitive)."""
    if el is None:
        return ""
    for child in el.iter():
        if child is not el and child.tag.upper() == tag and child.text:
            return child.text.strip()
    return ""


def _child(el, tag):
    if el is None:
        return None
    for child in el.iter():
        if child is not el and child.tag.upper() == tag:
            return child
    return None


def _parse_timestamp(date_text, time_text):
    """ISO naive da DATE+TIME tollerante; None se non interpretabile.

    L'app fa new Date(DATE) e mostra TIME separato: il formato esatto
    di DATE sul campo non e verificato, quindi si accettano ISO e i
    formati numerici comuni e si conservano sempre date/time grezzi.
    """
    date_text = (date_text or "").strip()
    time_text = (time_text or "").strip()
    if not date_text:
        return None
    # DATE potrebbe gia contenere data+ora ISO.
    candidate = date_text.replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(candidate, fmt).isoformat(timespec="seconds")
        except ValueError:
            pass
    day = None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y",
                "%m/%d/%Y", "%d/%m/%y", "%Y%m%d"):
        try:
            day = datetime.strptime(date_text, fmt)
            break
        except ValueError:
            continue
    if day is None:
        return None
    match = re.match(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", time_text)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        second = int(match.group(3) or 0)
        if hour > 23 or minute > 59 or second > 59:
            return day.isoformat(timespec="seconds")
        day = day.replace(hour=hour, minute=minute, second=second)
    return day.isoformat(timespec="seconds")


def _arm_is_total(data_text):
    """ArmEvent_isTotal app: secondo byte DATA, nibble alto != 0."""
    parts = (data_text or "").split()
    if len(parts) < 2:
        return False
    try:
        return (int(parts[1], 16) >> 4) != 0
    except ValueError:
        return False


def _event_label(code, subcode, data_text, module_name):
    if code in ("EVC_INSERITA", "EVP_INSERITE") and _arm_is_total(data_text):
        return "Inserimento totale"
    if code in ("EVC_DISINSERITA", "EVP_DISINSERITE") and _arm_is_total(data_text):
        return "Disinserimento totale"
    if code == "EVC_PERDITA_DATA" and subcode not in ("", "0", None):
        return EVENT_LABELS["EVC_RIPRISTINO_DATA"]
    if code == "EVM_MEMORIA_EVENTI_MPE" and data_text and module_name:
        # Nome modulo non decodificato ("????"): etichetta generica,
        # mai i punti interrogativi ne un nome inventato.
        return clean_display_name(module_name, EVENT_LABELS[code])
    return EVENT_LABELS.get(code) or "Evento sconosciuto"


_DETAIL_KINDS = {"PARTITION": ("partition", "Partizione"),
                 "LINE": ("line", "Linea"),
                 "OUTPUT": ("output", "Uscita")}


def _element_number(el):
    """Numero da figlio NUMBER o attributo, o None."""
    if el is None:
        return None
    text = _text(el, "NUMBER") or el.get("NUMBER") or el.get("ID") or ""
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def _detail_name(el, tag, known_names):
    """Nome leggibile per partizione/linea/uscita di un evento.

    Nome reale se decodificato; se e "????" (non decodificato) si
    mappa sul nome noto dello stato corrente quando l'evento porta
    il numero, altrimenti ripiego numerato ("Partizione 1"); senza
    numero il dettaglio si omette. Mai "????", mai nomi inventati.
    """
    name = clean_display_name(_text(el, "NAME"))
    if name:
        return name
    number = _element_number(el)
    if number is None:
        return ""
    key, kind = _DETAIL_KINDS[tag]
    known = clean_display_name((known_names or {}).get(key, {}).get(number))
    return known or f"{kind} {number}"


def _event_detail(type_el, code, known_names=None):
    parts = []
    module = _child(type_el, "MODULE")
    module_number = _text(module, "NUMBER")
    module_name = clean_display_name(_text(module, "NAME"))
    # App: nome modulo omesso se numero 29 (centrale stessa).
    if module_name and module_number != "29":
        parts.append(module_name)
    user = _child(type_el, "USER")
    if user is not None:
        for tag in ("PARTITION", "LINE", "OUTPUT"):
            for item in user.iter():
                if item.tag.upper() == tag:
                    name = _detail_name(item, tag, known_names)
                    if name and name not in parts:
                        parts.append(name)
    else:
        line_el = _child(type_el, "LINE")
        line_name = _detail_name(line_el, "LINE", known_names) \
            if line_el is not None else ""
        if line_name and line_name not in parts:
            parts.append(line_name)
    source = _SOURCE_LABELS.get(_text(type_el, "SOURCE").upper())
    if source:
        parts.append(source)
    if code == "EVU_ALLARME_MANUALE":
        user_type = _text(user, "TYPE")
        try:
            label = _MANUAL_ALARM_TYPES.get(int(user_type))
        except (TypeError, ValueError):
            label = None
        if label:
            parts.append(label)
    return " - ".join(parts)


def parse_memory_events(text, known_names=None):
    """Eventi s_mem_ev, piu recente prima (NUMBER crescente).

    known_names: {"partition"/"line"/"output": {numero: nome}} dallo
    stato corrente, per mappare i nomi evento non decodificati
    ("????") sul nome reale quando l'evento porta il numero.
    Solleva ValueError su XML malformato; nessun MEMORY_EVENT = [].
    Nessun campo credenziale/codice utente viene esposto: CODE e il
    codice *evento* del protocollo, non il codice allarme.
    """
    root = ET.fromstring((text or "").strip())
    events = []
    for item in root.iter():
        if item.tag.upper() != "MEMORY_EVENT":
            continue
        number_text = _text(item, "NUMBER")
        try:
            number = int(number_text)
        except ValueError:
            number = None
        date_text = _text(item, "DATE")
        # TIME dell'evento: figlio diretto, non eventuali TIME annidati.
        time_text = ""
        for child in item:
            if child.tag.upper() == "TIME" and child.text:
                time_text = child.text.strip()
                break
        type_el = _child(item, "TYPE")
        code = _text(type_el, "CODE")
        subcode = _text(type_el, "SUBCODE")
        data_text = _text(type_el, "DATA")
        module_name = _text(_child(type_el, "MODULE"), "NAME")
        events.append({
            "timestamp": _parse_timestamp(date_text, time_text),
            "date": date_text or None,
            "time": time_text or None,
            "type": code or "panel_event",
            "code": code or None,
            "subcode": subcode or None,
            "label": _event_label(code, subcode, data_text, module_name),
            "detail": _event_detail(type_el, code, known_names),
            "number": number,
            "is_alarm": code in _ALARM_CODES,
            "source": "panel",
        })
    events.sort(key=lambda e: (e["number"] is None, e["number"] or 0))
    return events


# --- Eventi osservati da HA: persistenza locale (Store) -------------

# Niente "code": nello Store non deve finire nessun codice, di nessun tipo.
_EVENT_FIELDS = ("timestamp", "type", "label", "detail", "number",
                 "date", "time", "is_alarm", "source")


def sanitize_events(raw):
    """Solo eventi ben formati da uno Store letto da disco.

    Scarta record malformati e qualsiasi campo extra (mai codici o
    credenziali persistiti per sbaglio).
    """
    if not isinstance(raw, list):
        return []
    clean = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        timestamp = item.get("timestamp")
        label = item.get("label")
        if not isinstance(timestamp, str) or not timestamp:
            continue
        if not isinstance(label, str) or not label:
            continue
        event = {key: item[key] for key in _EVENT_FIELDS
                 if key in item and isinstance(item[key], (str, int, bool))}
        # Nomi non decodificati gia persistiti ("????"): ripuliti in
        # lettura, con ripiego numerato se il numero e noto.
        number = event.get("number")
        kind = ("Partizione" if str(event.get("type", "")).startswith(
            "partition") else "Linea")
        fallback = f"{kind} {number}" if isinstance(number, int) else ""
        event["label"] = clean_display_name(
            event.get("label"), "Evento sconosciuto")
        if isinstance(event.get("detail"), str):
            event["detail"] = clean_display_name(event["detail"], fallback)
        event.setdefault("source", "observed")
        clean.append(event)
    return clean


def _event_datetime(event):
    try:
        return datetime.fromisoformat(str(event.get("timestamp")))
    except (TypeError, ValueError):
        return None


def prune_events(events, max_count, retention_days, now):
    """Cap + retention su eventi cronologici (vecchio -> recente).

    retention_days <= 0 = nessuna scadenza temporale. Eventi con
    timestamp non interpretabile restano soggetti solo al cap.
    """
    result = list(events)
    if retention_days and retention_days > 0:
        cutoff = now - timedelta(days=retention_days)
        kept = []
        for event in result:
            when = _event_datetime(event)
            if when is None:
                kept.append(event)
                continue
            # Confronto naive/aware: normalizza togliendo tzinfo se serve.
            ref = cutoff
            if (when.tzinfo is None) != (ref.tzinfo is None):
                ref = ref.replace(tzinfo=when.tzinfo)
            if when >= ref:
                kept.append(event)
        result = kept
    if max_count and max_count > 0:
        result = result[-max_count:]
    return result
