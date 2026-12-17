# Profili di gioco della comunità

*English version: [README.en.md](README.en.md)*

Questa cartella contiene i profili dei singoli giochi, uno per cartella: `games/<setname>/`.
Il motore conosce già le **famiglie di macchine** (CPS-1, CPS-2, Neo Geo, Mega Drive: `families/hardware_profiles.json`):
decoder grafico, cattura, audio automatico, modelli di giro automatico. Un profilo di gioco aggiunge solo
quello che vale per quel gioco: in genere l'indirizzo del livello, i cheat e i nomi dei livelli.

I tuoi profili personali stanno in `local/<setname>/` (non vengono mai distribuiti) e hanno la precedenza su
quelli di questa cartella.

## Cosa può contenere una cartella

| File | Obbligatorio | Contenuto |
|---|---|---|
| `profile.json` | sì | il profilo del gioco (vedi sotto) |
| `cheats.txt` | con `auto_cheats` o `auto_tour` | cheat deterministici, solo dati |
| `sound.json` + `tracks.txt` | no | audio, solo se diverso da quello automatico di famiglia |
| `notes.md` | consigliato | cosa è stato verificato, come, con quale versione di MAME, fonti |

**Niente codice**: file `.lua`, `.ps1`, `.py`, `.cmd`, eseguibili e simili vengono rifiutati, perché verrebbero
eseguiti sul computer di chi installa il profilo. Per i cheat c'è `cheats.txt`; se un gioco ha bisogno di
qualcosa che il formato non sa esprimere, proponi un'estensione del formato invece di uno script.

## Come si crea un profilo

1. Copia `_template/` in una cartella con il nome del set MAME (es. `games/shocktro/`) e metti lo stesso nome
   in `setname`.
2. **Profilo di partenza**: nell'app, "Crea profilo bozza" e "Analizza hardware" riconoscono la famiglia; già
   così si possono catturare la demo ed estrarre sprite e audio.
3. **Indirizzo del livello** (sheet divisi per livello, giro automatico): cercalo nella raccolta di cheat di MAME
   (`<set>.xml`, cheat "Select Starting Level / Stage / Mission") o con il debugger. È il byte che vale
   "livello - 1".
4. **Partita in corso o demo**: per il Neo Geo è già noto (BIOS). Per le altre famiglie
   `python -m pysg find-game-flag <set>` cerca il byte che distingue la demo dalla partita.
5. **Cheat** (`cheats.txt`): vite infinite e invincibilità bastano per il giro automatico. Direttive:
   - `start N`: primo frame in cui applicarli (default 600)
   - `cpu :tag`: CPU delle righe successive (default `:maincpu`)
   - `write ADDR VALUE`: a ogni frame il byte ADDR vale VALUE (una word del 68000 = due righe, byte alto
     all'indirizzo più basso)
   - `setbits ADDR MASK`: a ogni frame accende i bit MASK del byte ADDR
   - `level ADDR`: livello di partenza scelto nell'app (scritto come livello - 1, solo finché il byte vale 0)
   - `choice ADDR [VALUE]`: scelta del giocatore (aereo, arma, personaggio): l'indice scelto, oppure VALUE
6. **Giro automatico** (`auto_tour`): `level_addr`, `last_level` e, se serve, un modello diverso da quello di
   famiglia (`"template": "shmup"`) o singoli tasti in `env`. Prova il giro dall'app.
7. **Controllo**: `python -m pysg check-game games/<set>`. Deve dire "profilo valido e condivisibile".

## profile.json

| Chiave | Significato |
|---|---|
| `setname`, `title` | nome del set MAME (= nome della cartella) e titolo |
| `graphics` | famiglia: `cps1`, `cps2`, `neogeo` o `megadrive` |
| `audio` | `true` per attivare "Estrai audio" (la configurazione automatica di famiglia basta quasi sempre) |
| `level_addr` | indirizzo del byte "livello - 1" (se non c'è il giro automatico) |
| `auto_cheats` | `levels` (numero di livelli), `planes` (nomi delle scelte), `choice_label`: "Weapon", "Character" o "Plane" (tradotti dall'app; altri testi restano come scritti) |
| `auto_tour` | `level_addr`, `last_level`, `default_choice`, `template`, `env` (solo chiavi `SG_TOUR_*`) |
| `graphics_options` | `level_read: "level"` (sheet per livello), `level_names` (es. `{"8": "tutorial"}`), `object_grouping` (come gli sprite formano un personaggio: CPS-1 `grid` o `contact`, CPS-2 `auto`, `blocks` o `contact`, Mega Drive `vram_block`, `contact` o `owner`), `linked_colors` (CPS-1 e CPS-2, con `contact`: gruppi colore degli stessi personaggi, es. `[[30, 31]]`) |
| `controls_note` | nota facoltativa mostrata prima di registrare una partita (cosa fanno i pulsanti) |

Tutto il resto (campionamento della cattura, scala, validazione, audio automatico) viene dalla famiglia: scrivilo
solo se il gioco ha bisogno di un valore diverso.

## Cosa non mettere

- Nulla che venga dalle ROM: immagini, suoni, dati estratti, sessioni di cattura.
- Nomi dei brani copiati da liste di terzi (es. BridgeM1): l'app li legge dalla copia dell'utente.
- Indirizzi o valori di cui non sei sicuro senza dirlo in `notes.md`.

Cita sempre le fonti in `notes.md` (es. "cheat da mslug.xml, raccolta di cheat di MAME 0.264, Pugsy").
Scrivi i file condivisi in inglese (note, commenti, nomi delle scelte). I nomi dei giochi sono marchi dei rispettivi
proprietari: una cartella contiene solo dati (indirizzi e impostazioni), mai ROM, grafica o suoni del gioco.
