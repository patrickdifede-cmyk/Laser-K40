# K40 Studio

Software desktop in stile **LightBurn** (tema scuro **PySide6 / Qt6**) progettato per comandare laser **CO2 K40** con scheda originale **M2 Nano / Lihuiyu (USB CH341 / protocollo EGV)**.

## Funzionalità principali

- **Area di lavoro 2D in mm** con griglia, righelli, snap, zoom/pan, origine in alto a sinistra (home standard K40), selezione multipla, spostamento, ridimensionamento e rotazione.
- **Strumenti di disegno integrati**: Selezione, Rettangolo, Ellisse, Linea, Poligono, Testo vettoriale (convertito automaticamente in contorni tagliabili/incidibili).
- **Importazione file**:
  - **SVG** (tracciati, curve Bézier/archi, forme base, trasformazioni, assegnazione automatica colori → livelli: Nero = Incisione, Blu = Linea, Rosso = Taglio).
  - **DXF** (via `ezdxf` + parser ASCII integrato di fallback).
  - **Immagini Raster** (PNG, JPG, BMP, WEBP, TIFF) con editor **Dithering live**: Floyd-Steinberg, Atkinson, Ordered Bayer 4×4 e Soglia + contrasto/luminosità/inverti.
- **Livelli Tagli / Incisioni (C00–C15)** in stile LightBurn: velocità (`mm/s`), potenza promemoria (`%`), modalità (`Linea`, `Riempi`, `Raster`), passate, intervallo linee, scansione bidirezionale, overscan, spunta `Output` e barra colori rapida in basso.
- **Controllo Laser K40 M2 Nano**:
  - Connessione **USB CH341 (`1A86:5512`)** con pacchetti 34 byte + checksum **Dallas/Maxim 1-Wire CRC-8**, oppure modalità **Simulatore** sicura senza hardware.
  - **Jog manuale** (8 direzioni + passo personalizzabile), **Home**, **Sblocca Assi**, **Impulso Test** (con conferma di sicurezza), **Riquadro (Frame)** a laser spento.
  - **Simulazione animata del percorso** con testa laser in tempo reale, **Avvia / Pausa / Stop** su thread separato, barra di avanzamento e stima tempo/distanza.
  - **Anteprima ed esportazione `.egv`** diretta.
- **Progetti salvabili** in formato `.k40proj` (JSON) con **Annulla/Ripristina** (`Ctrl+Z` / `Ctrl+Y`).

> **Nota importante su K40 M2 Nano originale:** la scheda M2 Nano non regola la corrente del tubo laser via USB — la potenza effettiva (mA) si imposta sul potenziometro/pannello fisico della macchina. Il valore `%` nei livelli serve come promemoria e riferimento visivo.

---

## Come generare `K40Studio.exe` (Windows)

Dato che questo progetto è stato creato su macOS (senza cross-compiler Windows), hai **2 metodi semplicissimi**:

### Metodo 1 — Automatico su Windows (1 clic)
1. Copia la cartella `k40-studio` sul tuo PC Windows (con Python 3.11+ installato).
2. Fai doppio clic su **`build_exe.bat`**.
3. Al termine troverai l'eseguibile pronto in **`dist\K40Studio.exe`**.

### Metodo 2 — GitHub Actions (senza installare Python su Windows)
1. Carica questa cartella in un repository GitHub.
2. Vai nella tab **Actions** → workflow **Build Windows EXE**.
3. Scarica l'artifact **`K40Studio-Windows-EXE`** contenente `K40Studio.exe`.

---

## Driver USB su Windows (Scheda M2 Nano)

La scheda originale K40 M2 Nano usa un chip **CH341 (`VID 0x1A86`, `PID 0x5512`)** in modalità parallela EPP:

1. Collega e accendi il K40 via USB.
2. Apri [Zadig](https://zadig.akeo.ie).
3. Menu **Options → List All Devices**.
4. Seleziona il dispositivo CH341 con ID `1A86 5512`.
5. Scegli **libusb-win32** o **WinUSB** e clicca **Install/Replace Driver**.
6. Avvia `K40Studio.exe` e seleziona **USB M2 Nano** nel pannello di connessione.

---

## Avvio da sorgente (sviluppo / macOS / Windows)

```bash
python -m pip install -r requirements.txt
python main.py
```

## Esecuzione test automatici (core)

```bash
python3 -m unittest discover -s tests -v
```

---

## Sicurezza laser CO2

- Indossa **sempre** occhiali protettivi certificati per **10600 nm**.
- Controlla pompa dell'acqua di raffreddamento (temperatura < 24 °C) e aspirazione fumi.
- Non superare i **15–16 mA** sull'amperometro della K40.
- **Mai** tagliare PVC, vinile, ABS o materiali contenenti cloro.
- Non lasciare mai la macchina in funzione incustodita.
