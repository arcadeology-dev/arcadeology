<p align="center">
  <img src="docs/assets/logo.svg" alt="Logo di Arcadeology" width="96" height="96">
</p>

<h1 align="center">Arcadeology</h1>

<p align="center">
  <b>Estrai sprite, mappe dei livelli, font, animazioni e musiche dai giochi arcade in MAME — Capcom CPS-1 e CPS-2, SNK Neo Geo e Sega Mega Drive.</b><br>
  Uno strumento per lo studio e la conservazione della grafica e dell'audio dei giochi arcade.
</p>

<p align="center">
  <a href="https://github.com/arcadeology-dev/arcadeology/releases/latest"><img src="https://img.shields.io/github/v/release/arcadeology-dev/arcadeology?label=scarica&color=1d1b19" alt="Ultima versione"></a>
  <a href="https://arcadeology.dev/it/"><img src="https://img.shields.io/badge/sito-arcadeology.dev-ffcc33" alt="Sito: arcadeology.dev"></a>
  <a href="https://www.facebook.com/arcadeology/"><img src="https://img.shields.io/badge/Facebook-arcadeology-1877f2?logo=facebook&logoColor=white" alt="Facebook: arcadeology"></a>
  <a href="https://www.instagram.com/arcadeology.dev/"><img src="https://img.shields.io/badge/Instagram-arcadeology.dev-e1306c?logo=instagram&logoColor=white" alt="Instagram: arcadeology.dev"></a>
  <img src="https://img.shields.io/badge/piattaforma-Windows%2010%20%7C%2011-0078d4" alt="Piattaforma: Windows 10 | 11">
  <img src="https://img.shields.io/badge/MAME-0.282-3ad6c5" alt="MAME 0.282">
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/python-3.12-3776ab" alt="Python 3.12"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licenza-PolyForm%20Noncommercial-ff4d5e" alt="Licenza: PolyForm Noncommercial 1.0.0"></a>
</p>

<p align="center">🇬🇧 <i>English version: <a href="README.md">README.md</a></i></p>

Arcadeology è un programma per Windows che trasforma ciò che MAME mostra in materiale da studiare: **sheet degli
sprite**, **mappe dei livelli**, **animazioni dei personaggi** e **tracce audio** dei giochi arcade. Non legge le ROM da solo: MAME esegue il gioco, un plugin di cattura
registra la memoria video frame per frame e l'app ricostruisce ogni sprite esattamente come lo disegna l'hardware
(verificato pixel per pixel con le schermate di MAME).

<p align="center">
  <img src="docs/img/it/app-main.png" alt="La finestra principale di Arcadeology: elenco dei giochi, scheda del gioco e tabella delle sessioni" width="820">
</p>

## ✨ Cosa fa

- 🕹️ **Famiglie di macchine**: Capcom CPS-1, Capcom CPS-2 e SNK Neo Geo (MVS). Qualsiasi gioco di queste famiglie si può catturare
  ed elaborare con i parametri di famiglia; un piccolo profilo di gioco (indirizzo del livello, cheat) aggiunge gli
  sheet divisi per livello e il giro automatico.
- 📼 **Cartucce Sega Mega Drive**: le cartucce vengono riconosciute dal checksum grazie
  all'elenco software `megadriv` di MAME (un file `.zip`, `.md`, `.bin` o `.gen` nella cartella ROM o in
  `roms\megadriv`, con qualsiasi nome) e catturate sulla console giusta per la loro regione. Sheet di sprite e
  fondali, animazioni e, per i giochi con un profilo, audio (inclusi i profili di Gods e Gunstar Heroes).
- 🧪 **Cartucce homebrew**: i giochi homebrew Neo Geo descritti in un elenco software
  `neogeo.xml` (per esempio quelli costruiti con ngdevkit) si catturano come qualsiasi gioco della famiglia.
- 🎬 **Cattura**: la demo (attract mode), una partita che giochi e registri, oppure il **giro automatico**, che
  completa il gioco da solo con vite infinite.
- 🧩 **Sheet degli sprite**: ogni pattern osservato con colori e varianti, una cartella per livello; i livelli di
  fondale; la validazione al pixel della scena ricostruita.
- 🗺️ **Mappe dei livelli** (novità della 0.5.0): i fondali visti mentre i livelli scorrono vengono riuniti in
  un'immagine per ogni zona e strato, più una d'insieme con gli strati da accendere e spegnere. Punteggi e titoli
  restano fuori, introduzione e demo stanno a parte.
- 🔤 **Font** (novità della 0.6.0): gli alfabeti dello strato dei testi dei giochi CPS-1, CPS-2 e Neo Geo,
  riconosciuti dalla forma delle lettere, salvati come immagine con la trasparenza e come font bitmap (`.fnt`,
  BMFont) per i motori di gioco, con un'anteprima.
- 🔄 **Immagini dritte** (novità della 0.5.0): i giochi con il monitor girato hanno sprite, animazioni e mappe
  come sul cabinato.
- ✂️ **Correzione degli sprite**: fai clic su uno sprite sbagliato per separare personaggi uniti, aggiungere parti
  mancanti, togliere un pezzo di troppo o scartarlo; le correzioni vengono ricordate e applicate agli sheet e alle
  animazioni.
- 🏃 **Animazioni**: scegli un tratto di una partita registrata o di un giro; cicli di
  camminata, azioni e animazioni singole vengono trovati da soli con i tempi del gioco e segnati come *affidabili* o
  *da verificare*. Fai clic su un oggetto per identificarne l'animazione; esportala come GIF.
- 🎵 **Audio**: un sound test pilota il programma audio del gioco e registra ogni brano; i giri vengono riconosciuti e
  tagliati a intro + due giri, gli effetti sonori vengono scansionati, ripuliti dai doppioni e raggruppati per
  l'ascolto. Sul Mega Drive il sound test pilota anche i driver musicali eseguiti dal processore principale (Gunstar
  Heroes) e registra la musica del gioco mentre gira (i brani che suona solo con il gioco in funzione).
- 💾 **Sessioni compatte**: le catture sono salvate compresse (un giro automatico completo occupa decine di
  megabyte).
- 🔔 **Notifiche di Windows** (novità della 0.5.0) alla fine di un lavoro lungo, con l'avanzamento sull'icona nella
  barra delle applicazioni.
- 🌍 **Interfaccia in italiano e inglese** (Impostazioni → Lingua); si possono aggiungere altre lingue
  (`locale/README.md`).

## 📋 Requisiti

- Windows 10 o 11 (64 bit).
- Su un portatile tieni attaccato l'alimentatore: a batteria Windows rallenta il processore e catture, sound test e
  generazione degli sheet possono durare fino a dieci volte di più. L'app te lo segnala quando succede.
- Solo per avviarlo dai sorgenti: [Python 3.12](https://www.python.org/) (64 bit).
- [MAME](https://www.mamedev.org/) (verificato con la 0.282), installato a parte.
- I set ROM dei giochi, **che devi possedere legalmente** (vedi sotto). Il programma non contiene né scarica ROM.
- Facoltativo: BridgeM1 (l'interfaccia del lettore di musica arcade M1), per i nomi dei brani usati dalla
  configurazione audio automatica.

## 📦 Installazione

**Eseguibile portable (consigliato):** scarica `Arcadeology-<versione>-win64-portable.zip` dall'
[ultima versione](https://github.com/arcadeology-dev/arcadeology/releases/latest), estrailo dove vuoi e avvia `Arcadeology.exe`. Impostazioni, sessioni e output restano
nella cartella `data` accanto al programma.

**Dai sorgenti:**

    py -3.12 -m venv .venv
    .venv\Scripts\python.exe -m pip install -r requirements.txt

Avvialo con `Arcadeology.cmd` (doppio clic). In entrambi i casi, in **Impostazioni** indica la cartella di MAME, quella delle ROM, quella
di output e, se ce l'hai, quella di BridgeM1.

## 🚀 Primi passi

1. Scegli un gioco nell'elenco (🟢 profilo supportato, 🟡 bozza, ⚪ non ancora configurato); il menu **Sistema**
   accanto alla ricerca mostra solo i giochi di un sistema.
2. Per un gioco senza profilo: **Crea profilo bozza**, poi **Analizza hardware**. Se la famiglia viene
   riconosciuta, cattura ed estrazione diventano disponibili.
3. **Cattura → Demo** per una prima prova, oppure **Giro automatico** / **Partita** per la copertura completa.
4. Spunta le sessioni e premi **Genera sprite sheet**; **Ricostruisci le mappe** per i livelli, **Estrai i font**
   per gli alfabeti, **Estrai audio** per il suono.
5. I risultati sono nelle schede **Sprite** (font compresi), **Mappe** e **Audio** e nella cartella di output.
6. Per le animazioni: seleziona una partita registrata o un giro automatico e premi **Estrai animazioni…**; i
   risultati sono nella scheda **Animazioni**.

## 🗂️ Profili di gioco e contributi

Le famiglie sono in `families/`. I profili dei singoli giochi vanno in `games/<set>/` (condivisi, solo dati) e i
tuoi in `local/<set>/` (mai distribuiti). Come scrivere e controllare un profilo: `games/README.md`.

## ⚖️ Avviso legale

- Usa il programma **solo per studio e conservazione personali**, con giochi e ROM che possiedi legalmente. Sei
  responsabile di come lo usi e di cosa fai con il materiale estratto.
- Sprite, fondali e musiche appartengono ai titolari dei diritti (Capcom, SNK, Sega e gli altri). **Non distribuire il
  materiale estratto.** Il progetto non ne contiene.
- Questo progetto non è affiliato né approvato da Capcom, SNK, Sega, dal team di MAME o da altri titolari di diritti. I
  nomi di giochi e aziende servono solo a descrivere la compatibilità.
- MAME è un programma separato con la sua licenza; non fa parte di questo pacchetto.

## 📜 Licenza

Arcadeology è **a sorgente disponibile** con la [PolyForm Noncommercial License 1.0.0](LICENSE):

- 🆓 **gratis** per uso personale, studio, ricerca, hobby, conservazione e organizzazioni senza scopo di lucro;
- 💼 l'**uso commerciale** (aziende, prodotti o servizi a pagamento, remaster e riedizioni) richiede una licenza
  separata dall'autore: vedi [COMMERCIAL.md](COMMERCIAL.md).

Se Arcadeology ti è stato utile, una citazione è sempre gradita (è una richiesta, non un obbligo).

## 🤝 Contribuire

Profili di gioco, traduzioni e codice sono benvenuti: vedi [CONTRIBUTING.md](CONTRIBUTING.md). I contributi
richiedono l'[accordo per i contributori](CLA.md) (CLA; resti proprietario del tuo lavoro).

## 🙏 Riconoscimenti e avvisi di terze parti

- Parti dei decoder grafici reimplementano il comportamento dei driver di MAME (BSD-3-Clause): vedi
  `THIRD_PARTY_NOTICES.md`.
- Gli indirizzi dei cheat vengono dalla raccolta di cheat di MAME (Pugsy); le fonti sono citate nel `notes.md` di
  ogni gioco.
- I titoli dei giochi e i nomi dei personaggi sono marchi dei rispettivi proprietari, usati solo per identificare i
  giochi; Arcadeology non è affiliato con loro e non include ROM né materiale dei giochi.
