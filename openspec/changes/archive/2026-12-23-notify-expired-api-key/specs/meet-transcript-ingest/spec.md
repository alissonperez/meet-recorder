# Spec Delta

## ADDED Requirements

### Requirement: Account failure stops the Meet run
The system SHALL stop a Meet-ingestion run when an occurrence fails with an account failure from the summary API, and report that failure to the caller. It SHALL NOT create or change a ledger entry, so that the occurrence is retried while it remains in the look-back window.

#### Scenario: Account failure does not penalize occurrences
- **WHEN** generating an occurrence's summary fails with an account failure
- **THEN** the run stops, no ledger entry is created or changed, and the remaining occurrences are not attempted

#### Scenario: Occurrence ingested after the problem is resolved
- **WHEN** a later run starts with a working key and the occurrence is still in the look-back window
- **THEN** the occurrence is ingested normally

#### Scenario: Meet CLI run with an account failure
- **WHEN** the Meet-ingestion command hits an account failure
- **THEN** it reports the reason and exits with a non-zero status
