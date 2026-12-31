"""The one list of tools: used by the window, the command line, the automatic choice and the help page."""

from collections import namedtuple

Tool = namedtuple('Tool', 'id name summary does best avoid group')
TOOLS = [
    Tool(
        'straighten',
        'Straighten pages',
        'Turns crooked pages level before reading.',
        'Measures the slope of the printed lines on each page and rotates a working copy until they are level. The scan itself is not changed.',
        'Books photographed or scanned by hand, where lines climb or fall across the page.',
        'Harmless on level pages, which are left alone.',
        'Page',
    ),
    Tool(
        'fine',
        'High-resolution reading',
        'Reads at 400 instead of 300 dots per inch.',
        'Gives the reader a larger picture of each letter. Conversion takes about half as long again.',
        'Small type, footnotes, Greek, and scans made at 400 dots per inch or more.',
        'Large print, or coarse scans made below 250 dots per inch: there is no further detail to find.',
        'Page',
    ),
    Tool(
        'watermark',
        'Remove library marks',
        'Leaves out "Digitized by" lines at the foot of the page.',
        'Drops lines in the lowest tenth of a page that carry a digitising library’s notice.',
        'Scans from Google Books and similar collections.',
        'Not needed for your own scans.',
        'Page',
    ),
    Tool(
        'columns',
        'Two columns',
        'Reads the left column, then the right.',
        'Finds the blank strip or printed line down the middle of the page, reads each column by itself, and keeps headings that run across both in their place. Pages without two columns are read normally.',
        'Encyclopedias, church fathers series, journals, newspapers.',
        'Single-column books: a chance gap between words can very occasionally be taken for a column.',
        'Layout',
    ),
    Tool(
        'index',
        'Ruled index columns',
        'Reads three to five columns divided by printed lines.',
        'Looks for evenly spaced vertical lines and reads each column between them separately.',
        'Indexes and tables of three or more columns with lines between them.',
        'Books without such pages: it only costs time.',
        'Layout',
    ),
    Tool(
        'notes',
        'Side notes',
        'Keeps notes in the margin apart from the main text.',
        'Finds the straight edge of the main text. Words beyond it are read again by themselves and placed after the page as "Margin".',
        'Older theology, law and history with references or summaries in the margin.',
        'Pages with ragged edges, such as poetry, when the margins are empty.',
        'Layout',
    ),
    Tool(
        'footnotes',
        'Footnotes in columns',
        'Reads footnotes set in two columns under single-column text.',
        'Finds a gap in the small print at the foot of the page and reads the note columns one after the other.',
        'Critical editions and scholarly reprints.',
        'Books without footnotes in columns.',
        'Layout',
    ),
    Tool(
        'repair',
        'Find and repair skipped print',
        'Checks that all print was read, and reads again where it was not.',
        'Compares the ink on each page with the words found. Where whole lines were passed over, the page is read in several other ways, and a new reading is kept only if it is fuller, keeps the order of the old one and adds little nonsense.',
        'Any long book; dense or stained pages.',
        'Quick drafts. Checking is fast, but each repaired page takes several times longer.',
        'Accuracy',
    ),
    Tool(
        'letters',
        'Correct misread letters',
        'Looks again at unknown words and fixes clear misreadings.',
        'Each word found in no dictionary is read again at three sizes. It is changed only when the readings agree on a well-attested word. In a check of 60 such changes in older English and Latin books, 58 matched the scan.',
        'English and Latin books in modern type.',
        'Other languages, where it does nothing. It cannot find a misreading that is itself a real word.',
        'Accuracy',
    ),
    Tool(
        'oldspelling',
        'Protect old spelling',
        'Leaves pages with early modern spelling uncorrected.',
        'Recognises pages with spellings such as "haue", "vpon" and "selfe", and keeps the letter correction away from them.',
        'Books printed before about 1700, and later editions that keep the old spelling.',
        'Makes no difference to books in modern spelling.',
        'Accuracy',
    ),
    Tool(
        'clean',
        'Clean up signs and stray marks',
        'Removes specks read as letters and mends common sign errors.',
        'Drops low-confidence lines without any real word, usually the shadow at the page edge. Mends double quotation marks, the section sign, the long s, and æ in common Latin words. Puts each item of a list on its own line, reads light print on dark ground, and leaves out letters "read" from a picture.',
        'Nearly every scan.',
        'When you need every mark exactly as first read.',
        'Accuracy',
    ),
    Tool(
        'hyphens',
        'Join divided words',
        'Joins words split at the end of a line.',
        'Closes the hyphen when the two parts make one word, also across paragraphs, and keeps it in true compounds.',
        'Text for reading, searching or quoting.',
        'When you want the line-end hyphens of the original.',
        'Accuracy',
    ),
    Tool(
        'compare',
        'Compare with another text',
        'Uses a second transcription to correct this one.',
        'You supply a plain text file of the same work, for example an independent transcription. A word is changed only where the surroundings match and the evidence favours the other text. The rest of the other text is never copied in.',
        'Works for which a lawful plain-text copy exists.',
        'A different edition or translation: few places will match.',
        'Accuracy',
    ),
    Tool(
        'doublecheck',
        'Double-check and fix',
        'Reads doubtful words again and mends clear errors.',
        'Goes through the finished text once more. Every line with a word that is in no dictionary, was read with low confidence or mixes letters and figures is read three more times. A word is changed only when it is no known word and the new readings agree on one that is. The rest is listed under "Review doubtful words", where you see the print and decide.',
        'Any text you mean to quote, search or publish.',
        'Greek and Hebrew words are not checked. A misreading that is itself a real word is found only with a local model.',
        'Checking',
    ),
    Tool(
        'confirm',
        'Confirm with a local model',
        'A second reader on this computer checks the text.',
        'Loads a reading model that you supply. The model reads printed lines by itself, a random sample or every line, and its words are compared with the text. You are told what share it confirms. Clear errors are mended when a dictionary supports the model; other differences are listed for review.',
        'Knowing how far a text can be trusted, and finding misreadings that are real words, such as "Bat" for "But".',
        'Greek and Hebrew are left out of the count. The model errs too, and may modernise old spelling: a difference is a question, not proof of an error. Needs a model of about 1.4 GB.',
        'Checking',
    ),
]
BY = {t.id: t for t in TOOLS}
GROUPS = [
    ('Page', 'Tools that prepare the page'),
    ('Layout', 'Tools that follow the arrangement of the print'),
    ('Accuracy', 'Tools that read closely and correct'),
    ('Checking', 'Tools that check the finished text'),
]
DEFAULT = ['straighten', 'repair', 'clean', 'hyphens']
Level = namedtuple('Level', 'name summary tools')
LEVELS = [  # from fastest to most accurate; each sets the switches in PACE and leaves the others alone
    Level('Fastest', 'One plain reading. For a quick look at a clean, level scan.', ('hyphens',)),
    Level('Fast', 'Also levels crooked pages and removes stray marks.', ('straighten', 'clean', 'hyphens')),
    Level('Balanced', 'Also finds skipped print and reads it again.', tuple(DEFAULT)),
    Level('Accurate', 'Also corrects clear misreadings in English and Latin.', (*DEFAULT, 'letters')),
    Level(
        'Most accurate',
        'Also reads in high resolution and checks every doubtful word again. For text you mean to quote or publish.',
        (*DEFAULT, 'fine', 'letters', 'doublecheck'),
    ),
]
PRESETS = {frozenset(l.tools): i for i, l in enumerate(LEVELS, 1)}
PACE = set().union(*PRESETS)


def paced(tools, level):
    """the tools with those that decide speed set as in the level (1 to 5)"""
    if not 1 <= level <= len(LEVELS):
        raise ValueError('Invalid speed and accuracy level')
    on = set(tools) - PACE | set(LEVELS[level - 1].tools)
    return [t.id for t in TOOLS if t.id in on]


def level(tools):
    """the level (1 to 5) these tools amount to, or 0 for a selection of one's own"""
    return PRESETS.get(frozenset(tools) & PACE, 0)


LANGS = [
    ('eng', 'English'),
    ('enm', 'English, before 1500'),
    ('lat', 'Latin'),
    ('grc', 'Greek, ancient'),
    ('ell', 'Greek, modern'),
    ('heb', 'Hebrew'),
    ('deu', 'German'),
    ('frk', 'German in Fraktur type'),
    ('fra', 'French'),
    ('frm', 'French, before 1600'),
    ('ita', 'Italian'),
    ('spa', 'Spanish'),
    ('ita_old', 'Italian, historical'),
    ('spa_old', 'Spanish, historical'),
    ('nld', 'Dutch'),
    ('por', 'Portuguese'),
    ('rus', 'Russian'),
    ('hye', 'Armenian'),
    ('syr', 'Syriac'),
    ('ara', 'Arabic'),
    ('cop', 'Coptic (optional)'),
    ('cu', 'Church Slavonic (optional)'),
    ('Ethiopic', 'Geʽez (Ethiopic script, experimental)'),
]
LNAME = dict(LANGS)
HELP = [
    (
        'How to convert a scan',
        'Open a PDF or one or more images. Press "Choose tools for me", or set the switches yourself. Press "Convert". Compare the text with the scan page by page, then export it as PDF or as an OpenDocument text (.odt), which LibreOffice and Word can edit.',
    ),
    (
        'Photographs of pages',
        'Pictures made with a camera are recognised and prepared before reading: the page is cut out of its surroundings, perspective and shadows are removed, and curved lines are pulled level. What you see beside the text is this prepared copy. For good results fill the picture with one page, hold the camera level above it in even light, press the page flat, and check that the photo is sharp. A strip of the facing page is cut off at the binding, but words that disappear into the binding are often wrong. Two whole pages in one picture are read poorly. A photograph rarely reaches the accuracy of a flat scan.',
    ),
    (
        'How tools are chosen for you',
        'The program reads up to eight pages spread through the scan and measures slope, columns, margins, type size, language and spelling. It then switches on the tools that these pages call for and says why. Pages of an unusual kind, such as an index at the end, may be missed: look at the choice before you convert.',
    ),
    (
        'Speed and accuracy',
        'The slider has five settings. Each one sets the tools that decide how long a conversion takes and leaves the layout tools and languages alone. You can still change any switch afterwards; the slider then says that the selection is mixed. The middle setting is the usual one.',
    ),
    (
        'Languages',
        'Choose only the languages that are really on the pages. Each further language makes reading slower and adds errors. For Fraktur type choose "German in Fraktur type". Hebrew inside English or Latin pages is read poorly.',
    ),
    (
        'What to expect',
        'Clean modern print is usually read with very few errors. Accuracy is lower in old spelling, Greek notes, dense indexes and poor scans. Always check a passage against the scan before you quote it.',
    ),
    (
        'Checking the text',
        '"Double-check and fix" and "Confirm with a local model" can be switched on before a conversion, or started afterwards from the "Check" menu. Use both for the best result: a word on which the two agree is settled, and only the rest is left for you. "Review doubtful words" shows each open word in the scan; type what is printed and press "Change", or "Keep". Nothing is exported until you export it, so check first.',
    ),
    (
        'Clean copy without text',
        'Under "Export", as soon as a scan is open. It saves the pages as pictures in a PDF: straightened, and with perspective and shadows taken out of photographs. No text is read, so the file cannot be searched. Grey is right for most books, colour for plates and maps, black and white for the smallest file. The field "Pages" decides which pages are saved.',
    ),
    (
        'Check with Perplexity',
        'Under "Export". The program saves the converted pages of the scan, the text and any doubtful words in a new folder and copies a prompt that explains the check. It then opens the Perplexity app or, if there is none, its web page. On a computer you attach the files yourself; on Android the app receives them. You need a Perplexity account, and a check can use a substantial amount of credits. Look over the changes it reports: it can make mistakes too. If you switched the notice off, "Show notice" in the message after saving brings it back.',
    ),
    (
        'Getting a local model',
        'Your web browser fetches the model, once. Press "Set up" beside "Local model": the page that opens has the download buttons and the steps for pointing the program at the files. The suggested model is GLM-OCR (1.4 GB in two files, MIT licence). Other picture-reading models for llama.cpp may work but were not tested. About 3 GB of free memory is needed. A graphics card makes it faster.',
    ),
    (
        'What the percentage means',
        'It is the share of words on which the model and the text agree, not a measured accuracy. In a test on 170 lines from older books, checked by eye, the model confirmed 98.2 % and 98.5 % were in fact right. Old spelling, notes and side notes gave lower agreement, 92 to 95 %. With a sample, the likely range for the whole text is given as well.',
    ),
    (
        'Privacy',
        'Reading stays on this device. Optional Step 0 requests public catalogues and selected texts by ID, not by your title or page text. Separately, files you hand to Perplexity are sent to that service.',
    ),
]
