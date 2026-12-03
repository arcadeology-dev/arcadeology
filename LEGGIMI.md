# Arcadeology

**Estrai sprite, fondali e musiche dai giochi arcade in MAME — Capcom CPS-2 e SNK Neo Geo.**
Uno strumento per lo studio e la conservazione della grafica e dell'audio dei giochi arcade. Sito:
[arcadeology.dev](https://arcadeology.dev)

*English version: [README.md](README.md)*

Arcadeology è un programma per Windows che trasforma ciò che MAME mostra in materiale da studiare: **sheet di sprite e
fondali** e **tracce audio** dei giochi arcade. Non legge le ROM da solo: MAME esegue il gioco, un plugin di cattura
registra la memoria video frame per frame e l'app ricostruisce ogni sprite esattamente come lo disegna l'hardware
(verificato pixel per pixel con le schermate di MAME).

## Cosa fa

- **Famiglie di macchine**: Capcom CPS-2 e SNK Neo Geo (MVS). Qualsiasi gioco di queste famiglie si può catturare ed
  elaborare con i parametri di famiglia; un piccolo profilo di gioco (indirizzo del livello, cheat) aggiunge gli
  sheet divisi per livello e il giro automatico.
- **Cattura**: la demo (attract mode), una partita che giochi e registri, oppure il **giro automatico**, che
  completa il gioco da solo con vite infinite.
- **Sheet degli sprite**: ogni pattern osservato con colori e varianti, una cartella per livello; i livelli di
  fondale; la validazione al pixel della scena ricostruita.
- **Audio**: un sound test pilota il programma audio del gioco e registra ogni brano; i giri vengono riconosciuti e
  tagliati a intro + due giri, gli effetti sonori vengono scansionati, ripuliti dai doppioni e raggruppati per
  l'ascolto.
- **Interfaccia in italiano e inglese** (Impostazioni → Lingua); si possono aggiungere altre lingue
  (`locale/README.md`).

## Requisiti

- Windows 10 o 11.
- [Python 3.12](https://www.python.org/) (64 bit).
- [MAME](https://www.mamedev.org/) (verificato con la 0.282), installato a parte.
- I set ROM dei giochi, **che devi possedere legalmente** (vedi sotto). Il programma non contiene né scarica ROM.
- Facoltativo: BridgeM1 (l'interfaccia del lettore di musica arcade M1), per i nomi dei brani usati dalla
  configurazione audio automatica.

## Installazione

    py -3.12 -m venv .venv
    .venv\Scripts\python.exe -m pip install -r requirements.txt

Avvialo con `Arcadeology.cmd` (doppio clic). In **Impostazioni** indica la cartella di MAME, quella delle ROM, quella
di output e, se ce l'hai, quella di BridgeM1.

## Primi passi

1. Scegli un gioco nell'elenco (verde = profilo supportato, giallo = bozza, grigio = non ancora configurato).
2. Per un gioco senza profilo: **Crea profilo bozza**, poi **Analizza hardware**. Se la famiglia viene
   riconosciuta, cattura ed estrazione diventano disponibili.
3. **Cattura → Demo** per una prima prova, oppure **Giro automatico** / **Partita** per la copertura completa.
4. Spunta le sessioni e premi **Genera sprite sheet**; **Estrai audio** per il suono.
5. I risultati sono nelle schede **Audio** e **Sprite** e nella cartella di output.

## Profili di gioco e contributi

Le famiglie sono in `families/`. I profili dei singoli giochi vanno in `games/<set>/` (condivisi, solo dati) e i
tuoi in `local/<set>/` (mai distribuiti). Come scrivere e controllare un profilo: `games/README.md`.

## Avviso legale

- Usa il programma **solo per studio e conservazione personali**, con giochi e ROM che possiedi legalmente. Sei
  responsabile di come lo usi e di cosa fai con il materiale estratto.
- Sprite, fondali e musiche appartengono ai titolari dei diritti (Capcom, SNK e gli altri). **Non distribuire il
  materiale estratto.** Il progetto non ne contiene.
- Questo progetto non è affiliato né approvato da Capcom, SNK, dal team di MAME o da altri titolari di diritti. I
  nomi di giochi e aziende servono solo a descrivere la compatibilità.
- MAME è un programma separato con la sua licenza; non fa parte di questo pacchetto.

## Licenza

Arcadeology è **a sorgente disponibile** con la [PolyForm Noncommercial License 1.0.0](LICENSE):

- **gratis** per uso personale, studio, ricerca, hobby, conservazione e organizzazioni senza scopo di lucro;
- l'**uso commerciale** (aziende, prodotti o servizi a pagamento, remaster e riedizioni) richiede una licenza
  separata dall'autore: vedi [COMMERCIAL.md](COMMERCIAL.md).

Se Arcadeology ti è stato utile, una citazione è sempre gradita (è una richiesta, non un obbligo).

## Contribuire

Profili di gioco, traduzioni e codice sono benvenuti: vedi [CONTRIBUTING.md](CONTRIBUTING.md). I contributi
richiedono l'[accordo per i contributori](CLA.md) (CLA; resti proprietario del tuo lavoro).

## Riconoscimenti e avvisi di terze parti

- Parti dei decoder grafici reimplementano il comportamento dei driver di MAME (BSD-3-Clause): vedi
  `THIRD_PARTY_NOTICES.md`.
- Gli indirizzi dei cheat vengono dalla raccolta di cheat di MAME (Pugsy); le fonti sono citate nel `notes.md` di
  ogni gioco.
