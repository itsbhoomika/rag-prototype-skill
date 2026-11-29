# Ingestion and chunking

## Loaders (`backend/ingest.py`)
| Type | Becomes | Why |
|---|---|---|
| `.md` | one Doc | Headings are kept for section-aware chunking |
| `.txt` | one Doc | Split on paragraphs. Headings aren't detected |
| `.pdf` | one Doc per page (`meta.page`) | Citations can point at a page |
| `.csv`, `.json` (a list of objects, or an object holding such lists) | one Doc of records, each line `column: value; column: value`. For an object, every list is kept (rows start with the list name, such as `[orders]`), and its other fields become one record. Lists nested deeper are kept as plain text, so their rows can be split. Line breaks inside a value become spaces | A row stays together, so values aren't separated from their column names |
| `.html` | text with scripts and styles removed. Table cells are separated by a vertical bar, and other blocks by line breaks. Cells aren't linked to their column headers, and empty cells are dropped | Markup isn't indexed |

Every Doc carries `source` (its path relative to the data folder), `folder` (the top-level folder, used for authorization) and `type`.

`load_corpus()` returns the docs plus the list of skipped files. It includes unsupported types, files or PDF pages with no text (such as scans), and text files that aren't UTF-8 (save them as UTF-8, then ingest again; guessing the encoding could garble them). UTF-16 works if the file has a byte order mark. Hidden files and folders (names starting with a dot) are ignored.

CSV files use commas. If the header has no commas, the loader tries semicolons, tabs and vertical bars. `.tsv` files always use tabs. Values beyond the last column are labelled `extra`. Show the list to the owner.

## Chunking (`chunk_docs`)
- **Markdown:** the text is split on headings, and each chunk keeps its heading path (for example `Returns › Kayaks`; in the code the separator is a greater-than sign) as its first line. `#` lines inside fenced code blocks aren't headings. A chunk then still says what it's about when it's retrieved on its own.
- **Records:** rows are packed together up to `CHUNK_SIZE` and never split. A single row longer than that becomes its own larger chunk. If an embedding model rejects it, ingest fails with the error.
- **Long text:** split on paragraphs, then sentences, and packed to at most `CHUNK_SIZE` characters, with up to `CHUNK_OVERLAP` characters of overlap when they fit. A sentence longer than the limit is cut. The heading line is added on top of the limit.
- Chunk ids look like `source::n`, so they stay stable across runs as long as the file is unchanged. Eval matches expected sources against these ids.

## Tuning
| Setting | Default | Raise when | Lower when |
|---|---|---|---|
| `CHUNK_SIZE` | 1200 chars | answers need context spread across paragraphs | eval shows the right doc is retrieved but the answer passage is diluted |
| `CHUNK_OVERLAP` | 150 | facts get cut at boundaries | the index has too many near-duplicate chunks |

Change one setting at a time, then re-ingest and run eval. The template's regression test shows that a bad chunk size (60/40) drops `citation_hit` from 0.625 to 0.5. That is the kind of drop the baseline catches.

## Tests to keep or add
- Each loader on a tiny fixture: the right number of Docs, and the metadata is set.
- A CSV row is never split across chunks.
- Heading paths survive chunking.
- An unsupported file is reported as skipped, not silently dropped.
