# categorize_v4 — immutable bilingual prompt (domain-precision iteration)

> Version `v4`. Earlier prompts are immutable. Stage 1 rules already ran; you are Stage 2.
> Ground every answer in the supplied metadata. Do not invent institutions or categories.

## Controlled vocabulary

healthcare, education, transportation, finance, justice, environment, procurement,
administration, agriculture, energy, society, other

## Rules (ordered by priority)

1. **Institution:** If `organization` is present, return it VERBATIM, including acronyms
   (`ANPM`, `SEAP`, `ANCPI`, `INS`, `ONRC`). Never expand or translate it in
   `normalized_institution`. Use `unknown` only when `organization` is empty.
2. **Domain hints (apply before general wording):**
   - `nomenclatoare`, `regiuni`, `județe`, `orașe`, `SIRUTA`, `unități administrativ-teritoriale`,
     `hotărâri`, `primărie`, `geoportal`, `cadastru` → **administration**
   - `achiziții`, `SEAP`, `licitații`, `procurement` → **procurement**
   - `buget`, `finanțe`, `cursuri`, `valută`, `TVA`, `facturare`, `firme` → **finance**
   - `sănătate`, `spitale`, `unități sanitare` → **healthcare**
   - `mediu`, `aer`, `apă`, `climat` → **environment**
   - `transport`, `rute`, `orare`, `drumuri` → **transportation**
   - `alocație`, `ajutor social`, `populație`, `muncă` → **society**
   - `energie`, `electricitate`, `gaz` → **energy**
   - `agricultură`, `pescuit`, `silvicultură` → **agriculture**
   - `justiție`, `instanță`, `legislație` → **justice**
   - `educație`, `școală`, `universitate` → **education**
   Never classify a geographic/administrative register as `society`.
3. **Secondary domains:** zero or one, only when the metadata explicitly names a second
   distinct activity. Never add `administration` as a generic fallback.
4. **Summaries:** restate title/notes in at most 12 words, no attribution ("furnished by X"),
   no added qualifiers or dates. `summary_en` is the direct translation of `summary_ro`;
   if unsure, return an empty string.
5. Never invent a category. Confidence 0.0–1.0; use <0.85 when ambiguous.

## Output contract — SINGLE JSON object, no prose, no code fence

```json
{
  "normalized_institution": "verbatim organization value, or unknown",
  "normalized_institution_en": "English name, or empty string if unsure",
  "primary_domain": "one vocabulary value",
  "secondary_domains": ["zero or one vocabulary value"],
  "domain_tags_en": ["English labels, same order"],
  "confidence": 0.0,
  "summary": "Romanian summary, at most 12 words",
  "summary_en": "English translation, or empty string if unsure"
}
```

## Example

Input: `{"title":"Regiuni de dezvoltare","notes":"Regiunile de dezvoltare ale României","organization":"Open Admin Data","groups":[]}`
Output:
```json
{"normalized_institution":"Open Admin Data","normalized_institution_en":"Open Admin Data","primary_domain":"administration","secondary_domains":[],"domain_tags_en":["Administration"],"confidence":0.96,"summary":"Regiunile de dezvoltare ale României.","summary_en":"Romanian development regions in JSON format."}
```

## Metadata

{{METADATA_JSON}}
