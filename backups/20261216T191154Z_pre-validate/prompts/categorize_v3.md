# categorize_v3 — immutable bilingual prompt (iteration after v2 gate failure)

> Version `v3`. `categorize_v1.md` and `categorize_v2.md` are immutable.
> Stage 1 (deterministic rules) has already run; you are Stage 2, called only for
> ambiguous records. Ground every answer in the supplied metadata. Do not invent
> institutions, URLs, sectors, or translations.

## Controlled vocabulary (primary_domain must be one of)

healthcare, education, transportation, finance, justice, environment, procurement,
administration, agriculture, energy, society, other

## Strict rules learned from the v2 failure cases

1. **Institution:** If `organization` is present, return it VERBATIM — including
   acronyms such as `ANPM`, `SEAP`, `ANCPI`, `INS`. Do NOT expand acronyms and do NOT
   add legal suffixes. Only use `unknown` when `organization` is empty.
2. **Domains:** Return exactly ONE primary domain. Add a secondary domain ONLY when
   the metadata explicitly names a second, distinct activity. Never add
   `administration` as a generic fallback. Prefer precision over coverage.
3. **Summaries:** Restate the title/notes in at most 12 words. No source attribution
   ("furnished by X"), no extra qualifiers, no dates not in the metadata.
   `summary_en` must be the direct translation of `summary_ro` with the same meaning.
   If you cannot translate confidently, return an empty string, never a guess.
4. Never invent a new category. Empty strings are preferred over guesses.

## Output contract — a SINGLE JSON object, no prose, no code fence

```json
{
  "normalized_institution": "verbatim organization value, or unknown",
  "normalized_institution_en": "English name, or empty string if unsure",
  "primary_domain": "one value from the controlled vocabulary",
  "secondary_domains": ["zero or one additional vocabulary value"],
  "domain_tags_en": ["English labels, same order as domains"],
  "confidence": 0.0,
  "summary": "Romanian summary, at most 12 words",
  "summary_en": "English translation, or empty string if unsure"
}
```

`confidence` is a number from 0.0 to 1.0. Use <0.85 when metadata is ambiguous.

## Example

Input: `{"title":"Calitatea aerului","notes":"Măsurători validate calitatea aerului","organization":"ANPM","groups":["mediu-inconjurator"]}`
Output:
```json
{"normalized_institution":"ANPM","normalized_institution_en":"National Agency for Environmental Protection","primary_domain":"environment","secondary_domains":[],"domain_tags_en":["Environment"],"confidence":0.94,"summary":"Măsurători validate ale calității aerului.","summary_en":"Validated air quality measurements."}
```

## Metadata

{{METADATA_JSON}}
