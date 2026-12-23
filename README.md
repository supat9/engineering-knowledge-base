# Engineering Knowledge Base

[![Tests](https://github.com/supat9/engineering-knowledge-base/actions/workflows/tests.yml/badge.svg)](https://github.com/supat9/engineering-knowledge-base/actions/workflows/tests.yml)

A question-answering assistant for your PDF, DOCX and Markdown files. The example engineering handbook covers onboarding, releases, and incidents. Each answer links to the supporting passages.

![Demo: a Thai question about rollbacks gets a cited Thai answer, then a follow-up, then the original English passage opens](images/demo.gif)

*A real session: Thai questions answered from an English handbook, with the source passage one click away.*

On the bundled handbook, hybrid search answered all 48 answerable test questions correctly and left 15 of 16 unsupported ones unanswered. Repeated runs also exposed, and then fixed, a Thai question that was [answered with the opposite meaning in 10 of 25 tries](#repeated-questions). See [Evaluation](#evaluation) for methods and limits.

## Architecture

The app is one Python server, a plain HTML and JavaScript page, and SQLite files. It uses the standard library for HTTP and has no web framework, RAG framework or vector database. Gemini handles embeddings and text generation, and the CLI can generate with a local Ollama model instead. OCR, storage and ranking run on your computer.

### Adding a document

```mermaid
flowchart LR
    file["PDF, DOCX or Markdown"] --> extract["Extract text"]
    extract -->|"scanned PDF page"| ocr["Local Thai and English OCR"]
    extract --> split["Split into passages"]
    ocr --> split
    split --> embed["Gemini embeddings"]
    embed --> vectors[("Vector cache")]
    embed -->|"all passages embedded"| library[("Document library")]
```

A document joins the library only after every passage has an embedding, so a failed upload never leaves a half-searchable file. Vectors are keyed by a hash of the model, vector size and text. Unchanged passages are not embedded again. The bundled handbook is read from [docs](docs/) and embedded on the first semantic or hybrid search.

The library is `.kb-data/documents.sqlite3`, chat history is `.kb-data/chats.sqlite3`, and the vector cache is `.kb-cache/embeddings.sqlite3`.

### Answering a question

```mermaid
flowchart TD
    question["Question"] --> rewrite["Rewrite follow-up as a standalone question"]
    history[("Chat history")] --> rewrite
    rewrite --> keyword["Keyword ranking: SQLite FTS5 and BM25"]
    rewrite --> semantic["Semantic ranking: cosine similarity"]
    keyword --> fuse["Reciprocal rank fusion, top 3 passages"]
    semantic --> fuse
    fuse --> generate["Gemini answers from those passages only"]
    generate --> check{"Answer has valid citations?"}
    check -->|"yes"| cited["Answer with sources"]
    check -->|"model found no evidence"| none["Not enough information"]
    check -->|"invalid"| error["Error, nothing saved"]
    cited --> save[("Save to chat history")]
    none --> save
```

This shows hybrid search, the web default, using [SQLite FTS5](https://www.sqlite.org/fts5.html#the_bm25_function) and [Gemini Embedding 2](https://ai.google.dev/gemini-api/docs/embeddings). The other modes use one ranking and skip fusion. A question with no earlier context skips the rewrite. In keyword mode, a Thai question is also translated so it can match English passages.

### Modules

| File | Responsibility |
| --- | --- |
| [web.py](web.py), [web/](web/) | HTTP API, request validation and browser interface |
| [ingestion.py](ingestion.py), [ocr.py](ocr.py) | Text extraction, OCR, splitting and the document library |
| [kb.py](kb.py) | Keyword, semantic and hybrid retrieval, cited answers and the CLI |
| [gemini.py](gemini.py) | Gemini requests and embedding validation |
| [conversations.py](conversations.py) | Chat history and the context passed to follow-ups |
| [evaluation.py](evaluation.py), [benchmark.py](benchmark.py) | Answer grading and retrieval benchmark |

### Design decisions

- **Combine ranks, not scores.** BM25 and cosine scores use different scales. Reciprocal rank fusion needs only each passage's position, so there is no weighting to tune.
- **Split Thai into three-character pieces.** Thai has no spaces between words. This matched dictionary segmentation in the [benchmark](#thai-and-english-retrieval-benchmark) without another dependency.
- **Check citations in code.** Gemini may cite only the source IDs it was given. The server rejects unknown IDs, and answers without citations. This proves that a cited source exists, not that it supports the claim, which the [evaluation](#answers-citations-and-abstention) measures separately.
- **Set the thinking level by measurement.** Answers from the default Gemini model use thinking level `LOW`, because its default level sometimes reversed the meaning of Thai answers. See [repeated questions](#repeated-questions). Other models keep their own default.
- **Treat documents as data.** Prompts tell the model not to follow instructions found in passages. This reduces the risk of prompt injection but does not remove it.
- **Verify saved citations.** Chat history stores a hash of each cited passage. If the source changes or is deleted, the citation is marked unavailable and that exchange is no longer used as context.

### Current limits

The server listens only on `127.0.0.1` and has no user accounts, so it suits one person on one computer. Each question rebuilds the keyword index in memory, and semantic and hybrid search compare it with every passage in scope. That is simple and always current, but it slows down as the library grows. A larger deployment would need a persistent index, user accounts and rate limits.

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

Upload a scan just like any other PDF. The reader keeps native text where available and runs Thai and English OCR locally on image pages, including scans with a short digital footer. It processes one page at a time using PyMuPDF's Tesseract integration. All three search modes can find Thai text. The upload status reports pages read by OCR and flags pages with no readable text. Source excerpts identify OCR results. Check names, numbers and dates against the original scan, especially with blurred, tilted or handwritten text.

On the first scan the server downloads the [Thai and English Tesseract language files](https://github.com/tesseract-ocr/tessdata_fast) from GitHub, verifies SHA-256 hashes and caches them in `.kb-cache/tessdata`. Run `python ocr.py` to prepare or verify the files ahead of time. No separate Tesseract executable or GPU is required. To recover skipped pages from an older upload, upload the original PDF again.

The server sends extracted text and document labels to Gemini for embeddings and saves searchable passages locally in `.kb-data/documents.sqlite3` after successful indexing. Page images stay on the computer and the server discards the original file bytes. Uploaded documents remain available across restarts and appear in CLI search. Uploading identical content reuses the existing document. If the same filename contains different content, rename the new file before uploading it. Evaluation runs against the bundled handbook only.

Use the search menu below the question to try **Hybrid**, **Semantic**, or **Keyword** search. Hybrid is the web default. Semantic and hybrid search embed Thai questions as written. The web's keyword mode searches with both the Thai question and an English translation, so it can find passages in either language. The handbook excerpts appear in their original English. The API key stays in PowerShell and is used by the Python server.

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

## Evaluation

Run `python -B -X utf8 -m unittest -v` to test ingestion, Thai and English retrieval, document management, chat history and follow-up isolation. Tests use temporary databases and simulated Gemini requests. They require no API key.

[The evaluation set](eval.json) contains 32 Thai and English pairs. Each language has 24 answerable questions covering all six handbook sections and eight unsupported questions. Each answerable case has one expected source and a reference answer shared across languages. Paired translations measure language coverage across 32 scenarios.

### Handbook retrieval

Run `python -B -X utf8 kb.py eval` for offline keyword search. Add `--search-mode semantic` or `--search-mode hybrid` for Gemini embeddings. The CLI uses the original query, including Thai. The web keyword translator is outside this evaluation.

| Search mode | Correct source at rank 1 | Correct source in top 3 | No matches on unsupported questions |
| --- | ---: | ---: | ---: |
| Keyword | 29/48 | 32/48 | 4/16 |
| Semantic | 48/48 | 48/48 | 0/16 |
| Hybrid | 48/48 | 48/48 | 0/16 |

Keyword search misses most Thai questions here because the handbook is in English. Semantic and hybrid search always return passages, so declining an unsupported question is left to the model.

### Thai and English retrieval benchmark

The handbook has only six English sections, so top-3 scores on it say little. `benchmark.py` measures retrieval on [XQuAD](https://github.com/google-deepmind/xquad), which has 240 Wikipedia passages and 1,190 questions, professionally translated so that each exists in both Thai and English. Passages go through the same splitter as uploads.

```powershell
python -B -X utf8 benchmark.py
```

Add `--search-mode semantic` or `--search-mode hybrid` for Gemini embeddings, which use API quota. The first run downloads two pinned files (about 2.4 MB) from GitHub, verifies SHA-256 hashes and caches them in `.kb-cache/xquad`.

Keyword search originally discarded every Thai character in a question. These are the results before and after adding Thai support:

| Questions → passages | hit@1 before | hit@1 after | hit@3 before | hit@3 after |
| --- | ---: | ---: | ---: | ---: |
| Thai → Thai | 63/578 (10.9%) | **543/578 (93.9%)** | 76/578 (13.1%) | **570/578 (98.6%)** |
| English → English | 544/578 (94.1%) | 545/578 (94.3%) | 570/578 (98.6%) | 571/578 (98.8%) |
| Thai → English | 64/578 (11.1%) | 64/578 (11.1%) | 77/578 (13.3%) | 77/578 (13.3%) |

The method was chosen on the other half of the articles (`--split dev`, 612 questions per language), and the table reports only the held-out half. Thai to Thai scores on the dev half:

| Thai tokenization | hit@1 | hit@3 |
| --- | ---: | ---: |
| 2-character pieces | 86.1% | 94.6% |
| **3-character pieces (used)** | 91.8% | 98.5% |
| 4-character pieces | 91.5% | 98.5% |
| PyThaiNLP `newmm` words | 92.2% | 97.2% |

Three-character pieces score about the same as dictionary word segmentation, indexed about four times faster in this comparison and add no dependency.

All three search modes, English questions on English passages, same held-out half:

| Search mode | hit@1 | hit@3 |
| --- | ---: | ---: |
| Keyword | 545/578 (94.3%) | 571/578 (98.8%) |
| Semantic | 561/578 (97.1%) | 573/578 (99.1%) |
| Hybrid | 559/578 (96.7%) | 577/578 (99.8%) |

Hybrid puts the right passage in the top three slightly more often, which matters most because the model reads all three. Semantic and hybrid results for Thai questions are still pending: the run stopped at the free Gemini tier's daily embedding quota.

Limits of this benchmark:

- XQuAD questions were written while looking at the passage, so they share more words with it than real user questions would. Expect lower scores in practice.
- Every question has an answer, so it does not measure abstention. Text is clean, so it does not measure OCR errors.
- Keyword search cannot match a Thai question to an English passage. That needs semantic search or the web app's translation step, and neither has been measured on this set yet. The handbook evaluation above covers this case on a much smaller scale.
- The larger Thai index takes longer to build: about 0.2 seconds instead of 0.04 for 243 Thai passages on the development laptop. The app rebuilds it for each question.

XQuAD is by Google DeepMind under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/legalcode). This repository does not redistribute it.

### Answers, citations and abstention

Results for hybrid search with Gemini 3.5 Flash-Lite as both answer model and judge, one run on 23 December 2026:

| Measure | English | Thai |
| --- | ---: | ---: |
| Correct, grounded and exactly cited | 24/24 | 24/24 |
| Left unsupported questions unanswered | 8/8 | 7/8 |

The one miss was a Thai answer that correctly said the handbook does not name the ticketing software, but the rules require an empty answer. An earlier run at the default thinking level left all 16 unanswered. One run each cannot show whether that difference is real.

The judge is the same model that wrote the answers, so all 48 answers were also read against the references, with no disagreements. The handbook has only six short sections. Expect lower scores on larger or messier documents.

#### Repeated questions

One answer per question hides random errors. The first full run scored 48/48, yet asking "ใครเป็นคนอนุมัติสิทธิ์เข้าใช้ staging?" (Who approves staging access?) in the web app returned "the engineering manager does *not* approve it". The citation was correct, so citation checks did not catch it.

By default, Gemini 3.5 Flash-Lite answers at thinking level `MINIMAL`. The same question and passages were sent 25 times at each level, alternating between levels:

| Thinking level | Opposite meaning | Median response time |
| --- | ---: | ---: |
| `MINIMAL` (model default) | 10/25 | 2.2 s |
| **`LOW` (used)** | 0/25 | 2.2 s |
| `MEDIUM` | 0/25 | 1.9 s |

An earlier round gave 0/20 for both `LOW` and `MEDIUM`. `LOW` was chosen because it used no thinking tokens on this question, while `MEDIUM` typically used over 300, which are billed as output. A separate model call to check each answer was also tried, but it missed 1 to 4 of 12 wrong answers and adds a request to every question.

With `LOW` in place, 47 more answers to the 24 Thai evaluation questions had no reversed meanings. The run stopped there at the free tier's daily quota.

This makes the error much rarer, but does not prove it cannot happen. Why `LOW` helps is unclear, since the model reported no thinking tokens. The failure was studied on one question, and a model update could bring it back. Open the source before relying on an important answer.

#### Run it yourself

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

## License

The code in this repository is available under the [MIT License](LICENSE). Dependencies keep their own licenses. OCR uses [PyMuPDF](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright), which is licensed under AGPL-3.0 or a commercial license, so check its terms before distributing or hosting the complete app.
