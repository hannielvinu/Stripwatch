# Stripwatch: the medicine recall India never had

**One photo of your medicine box. Every batch is checked against India's official failed-medicine lists, and watched: the day a new list names your batch, your family is told, in English, Hindi or Tamil.**

Built for the **Campus to Cloud Hackathon sponsored by AWS** (Techfest 2026-27, IIT Bombay) on the AWS Free Tier.

## The problem in one line
Every month India's medicine regulator (CDSCO) publishes batches that failed quality tests, or were found fake or contaminated. India has no binding recall law, so the families who already bought those batches are never told.

**One real example:** Coldrif cough syrup, batch **SR-13** (expiry April 2027), was found adulterated with diethylene glycol in 2025 and linked to child deaths in Madhya Pradesh. It is in our index, listed for October 2025, with 18 months of shelf life left at the time.

## What we measured (from the government's own lists)
| Number | Value | Produced by |
|---|---|---|
| Failed-batch records indexed | **3,823** (3,719 unique batches) | `scripts/build_index.py` → `data/stats.json` |
| Monthly lists covered | **26** report months, Jun 2024 → Oct 2026 (central + state labs) | same |
| Flagged batches still within expiry when the list was published | **97.1%** (3,599 of 3,707 with dates) | same |
| Shelf life left when published (median, IQR) | **13 months** (8–17) | same |
| Months from manufacture to being flagged (median) | **9 months** | same |
| Flagged batches still in date in Nov 2026 | **2,443** | same (live counter on the home page) |
| Parser recall vs the row count stated in each list's headline | **99.8%** mean over 41 lists (36 exact, lowest 96.7%) | same |
| PDF parser vs HTML tables on the same lists (central labs) | **96/96** batches agree | same (`pdf_cross_check`) |

**The insight:** a batch is usually flagged about 9 months after it is made, when it is already in homes. "Check before you buy" tools answer too early: on the day you buy, the batch is almost never on a list yet. Stripwatch keeps watching for the remaining ~13 months.

## What it does
1. **Read:** one photo of several strips; Amazon Bedrock (Nova) transcribes each strip's name, batch, manufacturing and expiry dates.
2. **Check:** deterministic rules (not the AI) compare each batch with every indexed list: `match`, `possible` or `none`.
3. **Watch:** save the box (no login, optional email). A daily job fetches new lists; a newly listed batch that is in a saved box triggers an alert.
4. **Tell:** an email (Amazon SES) and the private box page, in English, Hindi or Tamil, read aloud (Amazon Polly for en-IN/hi-IN, the phone's voice for Tamil). A WhatsApp share link lets a son or daughter watch their parents' box.

## Architecture
```mermaid
flowchart LR
  U[Phone browser<br/>PWA, 3 languages, voice] --> CF[CloudFront<br/>+ OAC + security headers]
  CF --> S3W[(S3: website)]
  CF -->|/api/*| AG[API Gateway HTTP API<br/>throttled]
  AG --> L1[Lambda: api/app.py]
  L1 --> BR[Amazon Bedrock<br/>Nova: read strips]
  L1 --> IDX[(S3: versioned index)]
  L1 --> DDB[(DynamoDB: boxes,<br/>batch watches, alerts)]
  L1 --> PO[Amazon Polly: voice]
  SCH[EventBridge Scheduler<br/>06:30 IST daily] --> L2[Lambda: ingest/app.py]
  L2 -->|fetch lists| GOV[CDSCO site<br/>+ public mirror]
  L2 --> IDX
  L2 --> DDB
  L2 --> SES[Amazon SES: alert email]
```

**Why each AWS service**
| Service | Why this one |
|---|---|
| Amazon Bedrock (Nova Lite, fallback chain) | Multimodal reading of small print on foil; pay per photo; the model ID list is tried in order so the same code works wherever Nova is enabled |
| AWS Lambda (Python 3.12, arm64) | Two short jobs (API, daily ingest); zero cost when idle |
| API Gateway HTTP API | Cheapest HTTP front for Lambda; built-in throttling (20 rps, burst 40) |
| S3 (index) | The whole index (~2.5 MB) is one versioned object each Lambda caches by ETag: sub-millisecond, look-alike-aware matching in memory |
| DynamoDB (on demand) | Boxes and reverse watch keys (`W#<batch>`), so a new list finds every family owning that batch with one query |
| EventBridge Scheduler | Daily 06:30 IST check of the regulator's lists, timezone-aware |
| Amazon SES / Amazon Polly | Alert email; spoken results in Indian English and Hindi for elders and low-literacy users |
| CloudFront (+ OAC, CloudFront Function) | HTTPS, caching and one origin for site + API (no CORS); the function passes the public host for links in emails |

## Matching rules (`backend/stripwatch_core/match.py`)
Normalised batch key $k(b)$ = upper case, label words ("B.No.", "Batch", "Lot") removed, only `A–Z0–9` kept. Look-alike key $c(b)$ maps O,Q,D→0, I,L→1, Z→2, S→5, B→8, G→6.

Product agreement is containment of the user's name tokens $U$ in the listed name tokens $L$ (dosage words removed):
$$o = \frac{|\{u \in U : u \in L \lor \exists l \in L,\ \text{prefix}(u,l)\}|}{|U|}$$

Verdict:
- `match` if $k(\text{user}) = k(\text{listed})$, the expiry does not contradict, and ($o \ge 0.5$, or the batch is distinctive: length ≥ 7 with letters and digits, and $o > 0$ or the expiry is the same);
- `possible` if only $c(\cdot)$ agree, or the expiry contradicts, or the evidence above is too weak;
- `none` otherwise, shown as "not on any list yet", never "safe".

**Worked example:** a strip reads "PAN-40, B.No. 25444650, EXP 05/2028". $k$ = `25444650` equals the October 2026 listed batch "Pantoprazole Sodium I.P 40mg (Brand Name: PAN-40)". $U$ = {pan}, and "pan" is a prefix of "pantoprazole", so $o = 1$. Expiry 2028-05 matches → **match**. Had the camera read `2544465O`, $k$ would differ but $c$ would agree → **possible**, with "compare letter by letter".

## Tricky cases
| Case | What goes wrong | What we do | Test |
|---|---|---|---|
| Short batch like `1030` on a different medicine | False alarm | Needs product agreement, else only `possible` | `test_short_batch_without_product_is_only_possible` |
| Camera reads S as 5 | Missed or false match | Look-alike key → `possible`, never `match` | `test_lookalike_read_is_possible`, `test_lookalike_watch_triggers_possible` |
| Same batch code, different expiry | Different product | Downgrade to `possible` | `test_expiry_contradiction_downgrades` |
| Batch wrapped over two PDF lines (`RNFT-` / `016`) | Truncated key | Joined across lines; a bare number in the batch column is not a page number | `test_parse_layout_text_and_wrapped_batch` |
| PDF rows the layout parser is unsure about | Wrong key → false alarm | 42 rows held for review, not indexed | `is_clean_pdf_row` (build script) |
| Same list seen again | Duplicate alerts | Merge by (batch, month, product word); one alert per (box, record) | `test_alert_loop_finds_family_once` |
| Model reply wrapped in prose or code fences | Crash | Tolerant JSON extraction; empty entries dropped | `test_parse_json_reply_*` |
| Regulator site unreachable | No new data | Mirror fallback; each run logged with sources tried | ingest log in DynamoDB (`RUN#`) |

## Data
Source: CDSCO monthly "Not of Standard Quality / Spurious / Misbranded / Adulterated" alerts (central and state laboratories). `cdsco.gov.in` resets connections from outside India, so the seed index was built from the full tables republished by Medical Dialogues (list in `data/source_articles.txt`, hashes in `data/raw/manifest.json`), cross-checked against six original PDFs. In AWS (Mumbai), the daily job tries the regulator first.

## Run it
```bash
pip install pytest pypdf
python -m pytest -q                        # 37 tests
python scripts/fetch_sources.py            # download sources (public pages)
python scripts/build_index.py              # rebuild data/index.json + data/stats.json
python scripts/dev_server.py               # http://localhost:8000 (photo reading needs Bedrock or STRIPWATCH_READER=gemini)
./deploy.sh you@example.com                # AWS CloudShell, ap-south-1: deploy + live self-test
```

## Impact and safe deployment
- Free for families; no login, no name or illness stored; the box link is a secret capability (hashed in DynamoDB); DPDP-style consent before saving.
- Wording rules: never "safe"; never "stop your medicine"; always "show your chemist or doctor before the next dose and ask for a different batch", with the government source linked.
- Cost: one Bedrock call per photo; lookups are in memory; idle cost is near zero.
- Next payers (not yet approached): pharmacy chains and e-pharmacies (same-day pull lists), health insurers, state drug controllers (a ready channel to consumers).

## Limits we state openly
- Photo-reading accuracy on real foil strips has **not yet been measured** with Bedrock; the result screen always asks the user to confirm the batch it read.
- Lists before June 2024 and a few months only published as PDFs are incomplete; report months are approximate for older lists whose title has no month.
- SES starts in sandbox mode: until production access is granted, emails reach only verified addresses; alerts always show on the box page.
- Polly has no Tamil voice; Tamil uses the phone's built-in voice where available.
- Not tested with real users yet.

## Original work and AI-tool disclosure
All code was written for this hackathon in November 2026. Data: public CDSCO lists (via the sources above). Libraries: pypdf, boto3. AI: Amazon Bedrock (Nova) reads photos at run time; an AI coding assistant (Claude) was used during development. Licence: MIT.
