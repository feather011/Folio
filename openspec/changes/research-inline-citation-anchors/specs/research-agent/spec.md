## ADDED Requirements

### Requirement: Locate Research Citations from verified inline markers

Before committing a Research answer, Folio SHALL resolve each model-supplied inline Citation marker and its unique structured source manifest to an exact Unicode codepoint offset in the final displayed text. Folio SHALL remove temporary markers, retain existing trusted source and authorization checks, and reject ambiguous or unbound mappings through the bounded native output retry path.

#### Scenario: Cite two claims

- **WHEN** a Research answer contains two unique matching inline markers and eligible Citation manifests
- **THEN** Folio removes the temporary markers and records each Citation at its actual position in the displayed message

#### Scenario: Marker and manifest disagree

- **WHEN** a marker is missing, malformed, inside code, or references an unknown manifest label
- **THEN** Folio rejects the answer before commit and provides bounded actionable correction feedback

#### Scenario: Repeat the same source for separate claims

- **WHEN** the same verified manifest label occurs after multiple claims
- **THEN** Folio creates a separate stable anchor for each visible occurrence with its own position and the same verified sources

#### Scenario: Unicode text precedes a citation

- **WHEN** a Research claim contains Emoji or combining characters before its marker
- **THEN** Folio computes the location in Unicode codepoints and preserves the original visible characters

#### Scenario: Source identity remains untrusted

- **WHEN** a valid marker refers to an unknown, unauthorized, unverified or mismatched source
- **THEN** existing source validation rejects the answer and no Citation or Turn is committed
