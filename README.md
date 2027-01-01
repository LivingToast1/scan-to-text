# Scan to Text

If a page has low OCR confidence, compare the text with the scan before relying on it. A missed-line warning is separate: the reader can find all the lines and still misread their words.

For library workflows, `engine.recovery.restore_words` is an offline helper for reconciling two readings of the same page against independent texts. The standalone converter does not automatically replace clipped words with this helper. Its caller must check that the texts come from different sources and preserve any script warnings.

Turns scanned books into text you can search and copy. It saves a PDF, an ODT or a plain text file, and the scan itself is never changed. Everything is read on your own computer or phone. Nothing gets uploaded unless you choose to have Perplexity check it (see below).

It was made for old theology books, which tend to have small type in two columns, margin notes, and Latin or Greek in the middle of an English sentence. Modern books are a lot easier.

Convert checks each PDF page for text. It keeps that text if it agrees closely with a quick reading of the page image. Otherwise it reads the page at the selected setting. When saving a text PDF, it checks the copied words and punctuation again, ignoring layout and spacing. An exact copy can still contain mistakes from the original scan.

On the command line, use `--force-ocr` to ignore existing text. The `--json` report lists copied pages under `extracted` and those checked after PDF export under `verified_pdf_text`.

## Languages and export

The 20 [Tesseract models](https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0) include Dutch, Portuguese, Russian, Armenian, Syriac, Arabic and historical Italian and Spanish. Select historical Italian or Spanish by hand. Automatic detection can recognize the language without identifying the edition's spelling.

Use the download buttons under Languages or run scan-to-text language followed by one code: [cop for Coptic](https://github.com/Shreeshrii/tessdata_coptic), [cu for Church Slavonic](https://github.com/slavonic/church-slavonic-ocr/releases/tag/v1.0) or [Ethiopic for experimental Geʽez](https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0/script). The last model recognizes a script shared by several languages. It is not a dedicated Geʽez model. Downloads verify SHA-256 before installation and send no pages. Check the model author's terms before redistribution.

PDF uses HarfBuzz for complex scripts. Linux source installations need libharfbuzz.so.0. ODT uses the computer's installed fonts. Verify unfamiliar passages against the scan, especially mixed scripts, punctuation and vowel points.

## Step 0: Find a public text

Tick “Allow internet lookup” for a PDF, or pass `--lookup`. Enter a title if the PDF title or filename is unhelpful (CLI: `--book "Pride and Prejudice"`). Opening another file resets permission. Searches run locally. Providers see your IP, catalogue requests and selected book identifiers. They do not receive the title field, filename, PDF or page text.

Step 0 checks the [Gutenberg catalogue](https://www.gutenberg.org/ebooks/offline_catalogs.html), [Schaff’s CCEL list](https://ccel.org/ccel/schaff) and a small list of [Internet Archive](https://archive.org/) editions published before 1931. It checks the Archive item’s access status and file checksum. Archive OCR is not a proofread transcription. CCEL candidates must be marked public domain. [Wikisource](https://en.wikisource.org/wiki/Category:Christianity) and [New Advent](https://www.newadvent.org/fathers/) supply title leads only. These are selected lists, not site-wide searches.

On desktop, an optional local index at `~/.local/share/scan-to-text/bibliography.jsonl` contains one JSON array per line: collection (libgen or zlibrary), title, author, year, language. Use metadata only, such as the [MajinBook research dataset](https://huggingface.co/datasets/mazieres/majinbook). The app never connects to those libraries or takes download addresses from the index. A catalogue entry establishes neither access rights nor textual accuracy.

At startup, “Download local models?” offers **Set up Qwen3 (1.84 GB)**, initially off. To opt in, download [Qwen3-1.7B-Q8_0.gguf](https://huggingface.co/Qwen/Qwen3-1.7B-GGUF), choose **Install file** and select the download. The app checks its SHA-256 checksum before installing a local copy. No GLM-OCR files are needed for book lookup. Choose **Not now** to skip both models. You can return through **Set up a local model**.

Downloads precede conversion. The app then checks for matching phrases across the local reading before comparing OCR words. It never replaces pages with a download. A passage match does not establish the edition. Check quotations against the scan. Missing matches and connection failures leave ordinary conversion available.

## Faint pages and local proofreading

At levels 4 and 5, the letter correction tool checks faint print against a second reading with the local paper shade removed. It keeps the original layout and accepts only close, well-supported word changes. A recovered page still needs review. Empty pages remain in order. “Likely blank” is an estimate, not permission to discard a page.

For English, choose **Confirm with a local model** with both GLM-OCR files and the optional Qwen3 file installed. Qwen3 considers up to 48 doubtful words in context, fewer for small samples. It closes before GLM-OCR reads the corresponding scan lines independently. A Qwen suggestion cannot change a word on its own. Conflicts are left for review. Names, known words and historical forms require particular care. Without Qwen3 the ordinary image check still works.

This check runs offline. The Step 0 checkbox controls book lookup only. On Android, install Qwen3 separately or select all three files together. On the command line use `--model FOLDER`. The Markdown report separates lookup, contrast correction, contextual suggestions and image confirmation.

## Export and report problems

After converting, choose **Tools and results (.md)** for a record of the settings, pages, checks and errors. **Scan, text and tools (.zip)** contains Scan.pdf, Text.pdf and Tools.md. Only the selected pages are included, in conversion order. Treat the ZIP as private. On the command line, use `-o review.zip` or `-o tools.md`.

Use Help on Android or the main menu on desktop to report a bug or bad scan. Opening the draft sends basic settings to GitHub. It does not attach the scan, extracted text, filename or ZIP. Describe the problem, remove any private details, then submit the public issue yourself.

## Installing

Get the files from [Releases](https://github.com/LivingToast1/scan-to-text/releases).

### Linux

On Ubuntu 24.04, Linux Mint 22, Debian 13 or anything newer, use the `.deb`. Double-click it, or run:

    sudo apt install --no-install-recommends ./scan-to-text_2.0.0_amd64.deb

It shows up in the menu as Scan to Text, and `ScantoText` opens it from a terminal. `sudo apt remove scan-to-text` gets rid of it. A new version has to be downloaded and installed the same way.

### Android

Copy the `.apk` to your phone and open it. Android will warn you because it isn't from Google Play. You need Android 8 or newer and a 64-bit ARM phone, which is nearly all of them. It has been used on one Pixel phone and otherwise only on an emulator.

### Mac

An automated test on an Intel Mac installs it, runs part of the test suite, opens a scan and uninstalls it. No person has used it on a Mac yet, and it has never run on an Apple processor. If you try it, please open an issue and say what happened.

Unzip `ScanToText-2.0.0-mac.zip`, open Terminal in that folder and run:

    bash mac/install-mac.sh

It downloads about 350 MB and needs macOS 12 or newer. The app ends up in the Applications folder inside your home folder. Add `--uninstall` to the same command to get rid of it.

## Using it

Open a scan, press "Choose tools for me", then Convert. When it's done, press Export.

Check the result against the scan before you quote from it. There will be mistakes, and more of them in Latin and Greek.

The slider has five settings, from fastest to most accurate. The middle one is right for most books. On clean print they differ by a fraction of a percent, and the last one takes about twice as long as the middle one. You can still switch each tool on or off yourself.

Flyers and posters work if the lettering is ordinary print, including white text on a dark background. Lists keep one item per line. A picture with no text in it gives "No text recognised".

Photos of pages work too. Take one page per photo, from straight above, with decent light. Slanted or curved pages get straightened out, and a strip of the facing page is cut off. Blurry photos come out badly, words that disappear into the binding are often wrong, and it can't split a photo of an open book into two pages. The Android app can take the photos itself.

### Only a clean copy

If you don't need text, Export has "Clean copy without text", which works as soon as a scan is open. It straightens the pages, takes perspective and shadows out of photos, and saves them as pictures in a PDF. You can't search that PDF. Grey suits most books, colour is for maps and plates, and black and white gives the smallest file but ruins photographs.

## Fixing mistakes

Press Check after converting. "Double-check and fix" looks at the scan again wherever a word isn't in the dictionary or was hard to read. "Review" shows you the words it still isn't sure about, each with a picture of how it was printed, and you type the right one.

You can also have a second program, GLM-OCR, read the same lines and see where the two disagree. This is slow, especially on a phone. It's a 1.4 GB download in two files:

- https://huggingface.co/ggml-org/GLM-OCR-GGUF/resolve/main/GLM-OCR-Q8_0.gguf
- https://huggingface.co/ggml-org/GLM-OCR-GGUF/resolve/main/mmproj-GLM-OCR-Q8_0.gguf

The app shows you how to add them when you first open it. GLM-OCR likes to modernise old spelling and is bad at Greek. When both programs agree they can still both be wrong.

### Checking with Perplexity

Export, then "Check with Perplexity", saves the scan, the text and a list of doubtful words, and opens the Perplexity app, or the website if you don't have the app. A window shows a prompt to copy first. On Android the files go straight to the app. On a computer you attach them yourself, because the desktop app has no documented way to receive files.

The files leave your device when you do this, and a long book can use a lot of Perplexity credits.

## Known problems

- Handwriting and hand-drawn poster lettering mostly don't work.
- A page of tables or engravings can take several seconds more than plain text.
- PDF readers differ when copying mixed right-to-left passages. Use ODT or UTF-8 text for exact order.
- Fraktur is full of errors.
- Small Greek footnotes and raised note numbers are often wrong.
- If a misread word happens to be a real word, nothing will flag it.
- On Android, closing the app during a check loses the check, though not the text.

## Command line

    scan-to-text suggest book.pdf
    scan-to-text convert book.pdf --auto -o book.odt -o book_text.pdf
    scan-to-text convert book.pdf --tools columns,letters,hyphens --lang eng+lat --pages 1-20 -o part.txt
    scan-to-text convert book.pdf --auto --with doublecheck --model MODELFOLDER --confirm-lines 60 --review open.tsv -o book.odt
    scan-to-text convert book.pdf --mode image --color-mode bw -o clean.pdf
    scan-to-text tools

### Page workers

On Linux and Mac, leave Page workers on Automatic or select a number before converting. Choose tools for me reports physical cores where available, available CPU threads and the selected number. Automatic reserves capacity for other work and limits parallel pages by memory. A manual limit survives tool selection and also applies to clean copies and double-checks. Only pending pages need workers. Android always uses one page worker for safety. The command line accepts `--workers 0` for automatic or `--workers 1` through `--workers 32`, bounded by available threads. The count is not the number of threads inside a local language model.

### Heat and interrupted scans

Leave the app open and it will continue when the device cools. If it closes, reopen the same scan in the same version with the same settings. Keep photos in the same order. Completed OCR and image-only pages are saved before the progress counter advances. A page still being read and later checks may run again. The app does not launch itself after a reboot.

Linux pauses at 77°C and waits for 70°C by default. Without a readable CPU sensor at startup, the OS handles heat. On Mac, serious or critical thermal pressure pauses work until pressure falls to fair or nominal. Android uses one page worker. It pauses at moderate pressure or a battery reading of 39°C and waits for normal pressure and at most 36°C on available sensors. Older Android versions use the battery reading. If cooling cannot be verified after a sensor error, reopen the scan after the sensor recovers. Checks occur between units of work, not inside every native operation.

Recovery data can contain readable text or page images. Desktop recovery uses `SCANTOTEXT_RESUME` if set, otherwise `scan-to-text/resume` under the XDG state directory (normally `~/.local/state`). A private cache or temporary folder is used if necessary. Temporary storage may not survive reboot. Android uses private app storage excluded from backup. A successful ordinary text or searchable PDF or review ZIP export removes the saved OCR pages. A successful clean copy removes its saved images. Interrupted jobs retain their files. Delete unwanted recovery files only when the app is closed. Explicit work folders remain under your control.

`--work FOLDER` lets you stop a long book and pick it up later. `--json` prints a report. `--mode image` makes the clean copy, as `.pdf` or as a `.zip` of pictures, and doesn't need Tesseract; `--color-mode` is `gray`, `color` or `bw`.

Exit codes: 0 is fine, 1 means some pages failed, 2 is a bad command or a file it can't read, 3 means it was stopped.

## Building from source

On Debian, Ubuntu or Mint:

    sudo apt install python3-venv python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 tesseract-ocr
    ./install.sh

It needs Python 3.10 and Tesseract 5, or newer. If you can't use sudo, `./install.sh --cli-only --fetch-tesseract` installs the command line version without it. `./install.sh --help` has the rest, including `--fetch-model` and `--uninstall`.

Build the Debian package with `bash deb/build.sh`.

For Android, read the top of `android/build.sh`. The Mac zip comes from `mac/pack.sh`.

Tests:

    python3 -m unittest discover -s tests

Set `SCANTOTEXT_COMMAND` if you want to test an installed copy.

## Licence

MIT. Other people's code and word lists are in `licenses/README.txt`.
