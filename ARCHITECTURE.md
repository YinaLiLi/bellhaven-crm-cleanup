# Architecture - and why it looks like this

This design was checked against the current research and engineering
literature on entity resolution and human-in-the-loop data cleaning
(December 2026 review). The conclusion: at this scale the right
architecture is the classic one, kept deliberately small. This file
records what was adopted, what was rejected, and why - so every
choice can be defended in the walkthrough.

## The scale fact that drives everything

34 website locations x ~120 CRM accounts = 4,080 candidate pairs.
Scoring every pair takes milliseconds. Most entity-resolution
machinery (blocking, learned indexing, clustering algorithms,
distributed frameworks) exists to avoid all-pairs comparison at
millions of records - a problem this system does not have. Pair
completeness is 1.0 by construction.

## The shape

```
scrape -> snapshot -> match -> propose -> human review -> apply
         (frozen)    (scores)  (diff)     (decisions)     (writes)
```

This is the plan/apply separation used by infrastructure-as-code
(Terraform's Write / Plan / Apply): the pipeline produces a frozen,
reviewable diff; applying never re-runs matching. It is also the
pipeline view of the Magellan research line (Konda et al., PVLDB
2016): matching is a whole workflow - build, inspect, debug - not a
single function call.

## Adopted, with sources

1. **Fellegi-Sunter three-way decision** (Fellegi & Sunter, JASA
   1969): link / possible link / non-link - implemented as a plain
   checklist, not arithmetic. Every location is compared against
   every account; `parent_id` never narrows the pool, because a
   wrong parent is one of the faults being fixed - instead the
   parent is read as evidence after a match (right parent: clean;
   wrong parent: a re-parent or CHOW proposal; right parent and no
   match anywhere: a possible inactivation). Name + address
   comparison sorts each location into clear / unsure / no-match.
   No weighted score, no learned weights: Splink-style EM training
   on 4,080 pairs would be unstable and cannot be explained ("the
   optimiser converged" is not an explanation), and even hand-set
   weights add a layer of numbers between the reviewer and the
   actual evidence. The field-by-field comparison IS the evidence.
   A small additive score over the field outcomes is used for one
   thing only - ordering candidate pairs for the greedy assignment -
   and decides nothing by itself.
2. **Greedy 1-to-1 assignment, no transitive closure.** Connected
   components chain unrelated records together; a greedy best-match
   can be explained in one sentence. Survey context: Christophides
   et al., ACM Computing Surveys 2020; Binette & Steorts, Science
   Advances 2022. Within-CRM duplicate candidates are the only
   grouping, and they output duplicate-marking proposals, never
   merges.
3. **Deterministic proposal ids + append-only decisions store +
   read-check-write apply.** The id hashes the proposal's content
   (not the run), so re-runs recognise decided items. The apply step
   re-reads before writing and aborts on drift - the client-side
   form of Stripe's idempotency-key pattern for exactly-once effect.
4. **Golden-set evaluation.** All 34 locations are hand-labelled
   (a census, possible only at this scale) and the evaluation
   harness replays frozen snapshots against them: pairwise
   precision/recall, per-class confusion across the four business
   classes, field-level proposal precision, and false-create /
   false-inactivate reported separately because those are the
   expensive errors a single F1 score would bury.
5. **Evidence as structured data on every proposal** - snapshot ids,
   both values, per-field comparisons, rule id, revenue/AR flags.
   This is HoloClean's "combine multiple weak signals" principle
   (Rekatsinas et al., PVLDB 2017) kept as inspectable data rather
   than a factor-graph system.
6. **Review queue ordered by risk, then uncertainty** - uncertainty
   sampling from the active-learning literature (Dedupe's
   ~50%-certain questions; Meduri et al., SIGMOD 2020; Kasai et al.,
   ACL 2019) repurposed from training to attention: ownership /
   create / inactivate proposals first, then the "unsure" matches.
   Decisions are NOT fed back into any retraining: daily runs must
   stay comparable and explainable, and nothing auto-accepts a
   write at any confidence level.
7. **Named validation checks in the Great Expectations spirit**
   (expectations as unit tests for data) - about ten plain Python
   checks: row-count band (a scrape returning 3 locations fails the
   run instead of minting 31 "create" proposals), state codes, ZIP
   format, no duplicate normalised keys. The GX framework itself is
   not a dependency.
8. **Rules as pure functions in one module; the API writer contains
   zero rule logic.** The brief's ownership rule (revenue history
   AND outstanding AR > 0 => create-new + link, never re-parent)
   lives in `src/matching/rules.py` and nowhere else.

## No LLM in the pipeline - on the evidence

Peeters, Steiner & Bizer (EDBT 2025) get ~90 F1 zero-shot from
GPT-4 on entity matching, but report that no single prompt is best
across models/datasets - the prompt becomes an unversioned
hyperparameter. Narayan et al. (PVLDB 2022) flag the same
brittleness for data wrangling. For this system the disqualifiers
are structural: LLM output is non-deterministic (breaks idempotent
re-runs and reproducible evaluation), its verbalised confidence is
uncalibrated, its explanations are rationalisations rather than
evidence (and risk anchoring the human approver), and CRM data
would leave the building. The frontier itself converges on
LLM-only-on-the-uncertainty-band (Li et al. 2024; ComEM, COLING
2025) - here that seat is already filled by the human reviewer.
The brief also states no LLM calls are required inside the pipeline.
Ditto (Li et al., PVLDB 2021) needs thousands of labelled pairs;
this project has 34 locations, fully labelled by hand instead.

## Deliberately not built

Splink, Ditto / any pretrained-language-model matcher, Dedupe as a
dependency, Magellan / py_entitymatching, embeddings / vector
search, learned or LSH blocking, correlation clustering, Bayesian
entity resolution, Great Expectations, dbt, Airflow, OpenLineage,
event sourcing, microservices, a rules-engine DSL, and auto-accept
at any confidence threshold. Each solves a problem of scale,
organisational complexity, or label volume that this project does
not have; each would cost explainability in the walkthrough.
