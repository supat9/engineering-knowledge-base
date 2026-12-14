# Engineering Knowledge Base

A question-answering assistant for your PDF, DOCX and Markdown files. The example engineering handbook covers onboarding, releases, and incidents. Each answer links to the supporting passages.

## Run the web chat

In this project directory, use Python 3.10+ with SQLite FTS5 and a PowerShell session with `GEMINI_API_KEY` configured. Install the PDF and Word readers once, then start the server.

```powershell
python -m pip install -r requirements.txt
python -B web.py
```

Open [Handbook chat](http://127.0.0.1:8765) and send an English or Thai question. Select a citation under an answer to read the original excerpt. **Documents** opens the source library. Keep the server terminal open while using the page, and press Ctrl+C there to stop it.

### Chat history and follow-ups

Select a recent conversation in **Chat history** or use **View all** (**History** on mobile) to search titles, reopen or delete a chat. Refreshing the tab restores the last completed exchange, document selection and search mode. **New chat** starts with no prior context. The first question becomes the chat title.

Try “Who approves staging access?” followed by “What if it is still pending after two business days?” The server sends Gemini up to four recent question and answer pairs from this chat and document scope to turn a follow-up into a standalone question. This extra request uses API quota. The system retrieves current passages for each answer. A change of document scope or an unavailable source cuts off earlier context.

The local server saves completed exchanges in `.kb-data/chats.sqlite3`. It stores source references and verifies them against the current library when reopening a conversation. The transcript remains after deleting a document. Delete the chat separately to remove its saved questions and answers. History is shared by browsers accessing this local server. Use it as a single-user workspace.

### Manage uploads

Open [Document management](http://127.0.0.1:8765/documents) from **Documents** or **Manage**. Search uploads by filename and select a name to read its passages or ask about it. The **Handbook** tab lists read-only examples. The page shows file size and last indexing time when available. Older uploads may lack this metadata.

- **Re-index** sends the saved passages to Gemini for fresh embeddings and uses API quota. It keeps the previous vectors until the replacement succeeds. Keyword search builds its index from the saved passages on each request. Re-indexing does not reread the original file or repeat OCR.
- **Delete** requires confirmation. It removes the upload and its current vectors locally. The original file on disk and messages already displayed in chat remain. Upload the file again to restore it.

### Upload and ask

Select **Upload file** and choose or drop one PDF, DOCX, or UTF-8 Markdown file up to 10 MB. Once indexing completes, the chat searches that document. Use **Search all documents** to include the whole library again. To revisit a file, open it in **Documents** and select **Ask about this document**.

PDF citations identify the page. Word documents use paragraph headings and include table text. Markdown supports headings and unheaded text. Long passages are split at up to 1,800 characters with 180 characters of overlap. Each upload supports up to 300 passages and PDFs up to 300 pages.

### Scanned PDFs

Upload a scan just like any other PDF. The reader keeps native text where available and runs Thai and English OCR locally on image pages, including scans with a short digital footer. It processes one page at a time using PyMuPDF's Tesseract integration. Choose **Hybrid** or **Semantic** search for Thai text. The upload status reports pages read by OCR and flags pages with no readable text. Source excerpts identify OCR results. Check names, numbers and dates against the original scan, especially with blurred, tilted or handwritten text.

On the first scan the server downloads the [Thai and English Tesseract language files](https://github.com/tesseract-ocr/tessdata_fast) from GitHub, verifies SHA-256 hashes and caches them in `.kb-cache/tessdata`. Run `python ocr.py` to prepare or verify the files ahead of time. No separate Tesseract executable or GPU is required. To recover skipped pages from an older upload, upload the original PDF again.

The server sends extracted text and document labels to Gemini for embeddings and saves searchable passages locally in `.kb-data/documents.sqlite3` after successful indexing. Page images stay on the computer and the server discards the original file bytes. Uploaded documents remain available across restarts and appear in CLI search. Uploading identical content reuses the existing document. If the same filename contains different content, rename the new file before uploading it. Evaluation runs against the bundled handbook only.

Use the search menu below the question to try **Hybrid**, **Semantic**, or **Keyword** search. Hybrid is the web default. Semantic and hybrid search embed Thai questions as written. The web's keyword mode translates Thai questions to English for SQLite FTS5. The handbook excerpts appear in their original English. The API key stays in PowerShell and is used by the Python server.

## Run the demo

From this project directory, use Python 3.10+ with SQLite FTS5. The CLI defaults to offline keyword retrieval.

```powershell
python kb.py search "Who approves my staging access?"
python -X utf8 kb.py eval
```

### Generate an answer with Gemini

Create an API key in [Google AI Studio](https://aistudio.google.com/apikey) and set it for the current PowerShell session. The cloud model handles generation, so the CLI does not need a local model or GPU. Gemini receives the question and up to three retrieved excerpts per request.

```powershell
$env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'Gemini API key' -AsSecureString)).Password
python kb.py ask "Who approves my staging access?"
python kb.py ask "Which cloud region hosts staging?"
python kb.py search "Whom do I contact when the live site goes down?" --search-mode semantic
python -X utf8 kb.py eval --search-mode hybrid
```

The default model is [Gemini 3.5 Flash-Lite](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite). To use a different supported Gemini model, pass `--provider gemini --model MODEL_ID`.

The handbook says the engineering manager approves staging access. It gives no hosting region. Add or edit a Markdown file under [docs](docs/) to update the knowledge base. Each unique English `##` heading and the text below it form one searchable section, with a path and heading anchor for citations.

If you already run [Ollama](https://ollama.com/download), you can use an installed model that supports structured output with `--provider ollama --model MODEL_ID`.

## How it works

1. Load the uploaded passages and the bundled Markdown sections, optionally filtering to one selected document. Keyword search ranks matching sections with [SQLite FTS5 and BM25](https://www.sqlite.org/fts5.html#the_bm25_function).
2. Semantic search uses [Gemini Embedding 2](https://ai.google.dev/gemini-api/docs/embeddings) to embed the question and ranks sections by cosine similarity. It generates section embeddings in batches and stores them in `.kb-cache/embeddings.sqlite3`. The next search reuses unchanged section vectors and embeds edited or new sections as needed.
3. Hybrid search combines the semantic and keyword ranks with reciprocal rank fusion. Gemini receives the question and up to three retrieved sections. It can abstain when those sections contain insufficient evidence.
4. The server resolves citations against the supplied sections and returns the source identifiers, page or section labels, and excerpts.

## Evaluation

Run `python -B -X utf8 -m unittest -v` to test ingestion, retrieval, document management, chat history and follow-up isolation. Tests use temporary databases and simulated Gemini requests. They require no API key.

[[The evaluation set](eval.json) contains 32 Thai and English pairs. Each language has 24 answerable questions covering all six handbook sections and eight unsupported questions. Each answerable case has one expected source and a reference answer shared across languages. Paired translations measure language coverage across 32 scenarios.

### Retrieval

Run `python -B -X utf8 kb.py eval` for offline keyword search. Add `--search-mode semantic` or `--search-mode hybrid` for Gemini embeddings. The CLI uses the original query, including Thai. The web keyword translator is outside this evaluation.

| Search mode | Correct source at rank 1 | Correct source in top 3 | No matches on unsupported questions |
| --- | ---: | ---: | ---: |
| Keyword | 29/48 | 32/48 | 4/16 |

The previous 14-question benchmark used a smaller set. Rerun vector search on these 64 questions before comparing modes.

### Answers, citations and abstention

With `GEMINI_API_KEY` configured, run the full benchmark from this directory. Choose a fresh report filename for each run.

```powershell
python -B -X utf8 kb.py eval --answers --search-mode hybrid --report hybrid-results.jsonl
```

For offline keyword search with an installed Ollama model, use `python -B -X utf8 kb.py eval --answers --provider ollama --model qwen2.5:1.5b`. Use a model capable of bilingual grading. The judge defaults to the answer model. Use `--judge-model MODEL_ID` to select another model from the same provider. A full run can make up to 64 generation and 48 grading requests, plus embeddings for semantic or hybrid search.

The summary shows overall, English and Thai results. Each optional JSONL record includes the question, reference, retrieved sources, answer, citations, outcome, model settings and any grading reason. Completed rows survive an interrupted run. Provider errors and malformed judge responses stop the run.

- **Answer correctness** measures whether the judge finds the essential reference facts in the answer. **Exact citation** requires exactly the labeled source. Both use all 48 answerable questions, including retrieval misses and refusals.
- **Ungrounded answers** counts answers with claims the judge cannot verify from the cited text, among answered cases with a reference. A pass requires correctness, grounding and exact citation together. Inspect the report manually for borderline grades, especially when a model grades its own answers.
- **Abstention** follows the application contract of an empty answer and empty citations. On unsupported questions with retrieved passages, any valid nonempty answer counts as a hallucination. The separate overall no-answer rate also includes cases where retrieval returned nothing. On answerable questions the summary reports model refusals separately.
- **Invalid responses** include unknown citation IDs and malformed answer structures. They earn no credit for abstention or correctness. A metric with no eligible cases displays N/A.
