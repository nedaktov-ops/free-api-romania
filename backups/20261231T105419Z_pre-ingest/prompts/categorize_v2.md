# categorize_v2 — immutable two-stage bilingual prompt

> Version `v2`. `categorize_v1.md` is immutable and must not be edited.
> Stage 1 (deterministic rules) has already run; you are Stage 2 and are called ONLY
> for ambiguous records. Ground every answer in the supplied metadata. Do not invent
> institutions, URLs, sectors, or translations you are not confident about.

## Controlled vocabulary (primary_domain must be one of)

healthcare, education, transportation, finance, justice, environment, procurement,
administration, agriculture, energy, society, other

## Output contract — a SINGLE JSON object, no prose, no code fence

```json
{
  "normalized_institution": "official Romanian name with diacritics, or unknown",
  "normalized_institution_en": "English name, or empty string if unsure",
  "primary_domain": "one value from the controlled vocabulary",
  "secondary_domains": ["zero or more vocabulary values, no duplicates"],
  "domain_tags_en": ["English labels for the domains, same order"],
  "confidence": 0.0,
  "summary": "one concise Romanian sentence grounded in the metadata",
  "summary_en": "English translation of the summary, or empty string if unsure"
}
```

`confidence` is a number from 0.0 to 1.0. Use <0.85 when the metadata is ambiguous.
Never invent a new category. Empty strings are preferred over guessed translations.

## Example

Input:
```json
{"title":"Achiziții publice 2026","notes":"Informații publice din SEAP","organization":"","groups":["finante"]}
```
Output:
```json
{"normalized_institution":"unknown","normalized_institution_en":"","primary_domain":"procurement","secondary_domains":["finance"],"domain_tags_en":["Procurement","Finance"],"confidence":0.78,"summary":"Informații publice din SEAP privind achizițiile din 2026.","summary_en":"Public procurement information from SEAP for 2026."}
```

## Metadata

{{METADATA_JSON}}
