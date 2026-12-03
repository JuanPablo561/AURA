# Retrieval baseline — `sparse-lexical-v1`

Measured on 2026-12-03 with `python scripts/evaluate_retrieval.py`. The numbers below are
the script's output, copied without editing.

## What was measured

- **Retriever:** lexical search over ingested full-text fragments
  (`LibrarySparseRetrieval`). PostgreSQL: English full-text search, any-term match,
  cover-density ranking. In-memory fallback: BM25 over word tokens.
- **Corpus:** the recorded excerpt of ONE open-access review article
  (`tests/fixtures/europepmc/fulltext.xml`), 18 fragments.
- **Queries:** `tests/evaluation/retrieval_queries.json` (`retrieval-smoke-v1`): five
  queries about one bioprinting technology each, and one off-topic query.
- **Labels:** a fragment is relevant if and only if it lies in the article subsection
  dedicated to the queried technology. Assigned by the developer from the section
  structure before running the retriever; **not reviewed by a domain expert**. Fragments
  elsewhere that mention the technology in passing count as not relevant.

## Read this before quoting any number

This is a **smoke set**: six queries, eighteen fragments, one article, one labeller. It
detects regressions and gross failures. It is **not a benchmark** and supports no claim
about retrieval quality on a real library, on other subfields, or against other systems.
With so few queries, one changed result moves a mean by several points.

## Results

### PostgreSQL (full-text search) — the production path

| query | relevant | returned | P@3 | R@5 | RR |
|---|---|---|---|---|---|
| inkjet | 2 | 10 | 0.67 | 1.00 | 1.00 |
| laser | 3 | 10 | 0.33 | 0.33 | 1.00 |
| light | 3 | 10 | 0.33 | 0.33 | 1.00 |
| extrusion | 2 | 10 | 0.33 | 0.50 | 1.00 |
| intraoperative | 1 | 10 | 0.33 | 1.00 | 0.50 |
| off-topic | 0 | 0 | – | – | – |

Mean precision@3 **0.40** · mean recall@5 **0.63** · mean reciprocal rank **0.90** ·
correct abstentions **1 of 1**.

### In-memory (BM25) — development fallback

| query | relevant | returned | P@3 | R@5 | RR |
|---|---|---|---|---|---|
| inkjet | 2 | 10 | 0.67 | 1.00 | 0.50 |
| laser | 3 | 10 | 0.33 | 0.33 | 1.00 |
| light | 3 | 10 | 0.33 | 0.33 | 1.00 |
| extrusion | 2 | 10 | 0.33 | 0.50 | 1.00 |
| intraoperative | 1 | 10 | 0.00 | 1.00 | 0.25 |
| off-topic | 0 | 0 | – | – | – |

Mean precision@3 **0.33** · mean recall@5 **0.63** · mean reciprocal rank **0.75** ·
correct abstentions **1 of 1**.

## What the numbers show

- The dedicated subsection is usually ranked first (reciprocal rank 1.0 in four of five
  queries on PostgreSQL), but **precision at 3 is low**: the abstract, the introduction
  and a paragraph that surveys all technologies share the query's words and fill the next
  positions. Lexical matching cannot tell "mentions" from "is about".
- **Every answerable query returned the maximum of 10 fragments.** Any fragment sharing
  a single term matches, and in an article about bioprinting nearly every paragraph
  contains "bioprinting". The system abstains only when no term matches at all; it does
  not yet abstain on weak matches. A relevance threshold needs a larger labelled set to
  be chosen honestly.
- Recall at 5 is limited for the laser/light subsection because one of its three
  fragments is a table caption with no query terms.

## Not measured

Synonyms and paraphrases, queries in other languages, multi-document libraries, numeric
or unit-bearing queries, latency at scale, and anything about dense retrieval, which does
not exist yet.

`tests/integration/test_retrieval.py` fails if either backend drops below these values.
