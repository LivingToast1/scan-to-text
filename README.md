# Scan to Text

Scan to Text reads scanned books and articles and gives you the text as a PDF, an ODT or a plain text file. It runs on Linux, Android and Mac. Your scan stays as it is, and the reading happens on your own device.

It was made for old theology books: small type, two columns, notes in the margin, Latin and Greek mixed into English. Ordinary books are easier.

## Install

Installers are under Releases.

**Linux (Flatpak)**

    flatpak install --user ScanToText-1.2.0-x86_64.flatpak
    flatpak run local.scantotext.ScanToText

If you don't have the GNOME 51 runtime, Flatpak fetches it from Flathub.

**Android**

Copy `ScanToText-1.2.0-android-arm64.apk` to the phone and open it. Android will ask you to allow the installation, since the app isn't from Google Play. It needs Android 8 or later on a 64-bit ARM phone or tablet.

**Mac**

Unpack `ScanToText-1.2.0-mac.zip` and run this in the unpacked folder:

    bash mac/install-mac.sh

It downloads about 350 MB and puts Scan to Text in the Applications folder inside your home folder. To remove it, run the same command with `--uninstall`. It needs macOS 12 or later. Nobody has run it on a Mac yet, so expect problems, and please report them.

## Use

Open a scan and press "Choose tools for me". The program looks at a few pages, picks the settings and says why it picked them. Then press Convert, and export when it finishes.

Read the result against the scan before you quote it.

## Photos of pages

You can also use photos. The program finds the page, straightens it, evens out the light and flattens curved lines. On Android, "Photograph pages" opens the camera and keeps going until you press back. You can add pictures you already have to the same list.

Photograph one page at a time, from straight above, in good light. Blurry photos come out badly, and an open book with both pages in one photo doesn't work yet.

## Checking the text

There are three ways to check a finished text, all under Check:

- "Double-check and fix" goes back to the scan for words that aren't in a dictionary or were hard to read. It fixes clear mistakes and lists the rest.
- "Review" shows you each doubtful word next to its picture, so you can keep it or change it.
- "Confirm with a local model" has a second program read the same lines and tells you how often the two agree. They can both be wrong about the same word.

The model for the last one is GLM-OCR, a separate download of about 1.4 GB. The program shows you where to get it and how to select it the first time you start it. You can skip that and come back later through the menu, or through Help on Android. These are the two files:

- https://huggingface.co/ggml-org/GLM-OCR-GGUF/resolve/main/GLM-OCR-Q8_0.gguf
- https://huggingface.co/ggml-org/GLM-OCR-GGUF/resolve/main/mmproj-GLM-OCR-Q8_0.gguf

The model likes to modernise old spelling and is poor at Greek, so it can only replace a word by itself when the old word is unknown and the new one is in a dictionary.

## What it does badly

Hebrew, Fraktur, small Greek notes and raised note numbers. It also won't notice a misreading that happens to be a real word.

## Command line

    scan-to-text suggest book.pdf
    scan-to-text convert book.pdf --auto -o book.odt -o book_text.pdf
    scan-to-text convert book.pdf --tools columns,letters,hyphens --lang eng+lat --pages 1-20 -o part.txt
    scan-to-text convert book.pdf --auto --with doublecheck --model MODELFOLDER --confirm-lines 60 --review open.tsv -o book.odt
    scan-to-text tools

Add `--work FOLDER` if you want to stop and carry on later. `--json` prints a report. The exit code is 0 when everything worked, 1 if some pages failed, 2 for a wrong command or an unreadable file, and 3 if it was stopped.

The Flatpak has to be told which folder it may use:

    flatpak run --filesystem="$PWD" --command=scan-to-text local.scantotext.ScanToText convert "$PWD/book.pdf" --auto -o "$PWD/book.odt"

## Build it yourself

You need Python 3.10 or later with venv, and Tesseract 5. The window also needs GTK 4 and libadwaita. On Debian, Ubuntu or Mint:

    sudo apt install python3-venv python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 tesseract-ocr
    ./install.sh

Without administrator rights you can install just the command line with `./install.sh --cli-only --fetch-tesseract`. `./install.sh --fetch-model` downloads the model too, `--help` lists the other options, and `--uninstall` removes everything.

For the Flatpak:

    flatpak install --user flathub org.flatpak.Builder org.gnome.Platform//51 org.gnome.Sdk//51
    ./flatpak/build.sh

The first lines of `android/build.sh` explain the Android build. `mac/pack.sh` makes the Mac zip.

To run the tests:

    python3 -m unittest discover -s tests

Set `SCANTOTEXT_COMMAND` to test an installed copy instead.

## Licence

MIT. `licenses/README.txt` lists the parts written by other people.
