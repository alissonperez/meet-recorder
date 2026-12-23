# Spec Delta

## MODIFIED Requirements

### Requirement: Bounded retry and give-up on failure
The system SHALL, when processing a candidate file fails for any reason
other than an account failure (unreadable/non-text content, or a failure anywhere in the standard
pipeline), record the failure in a persistent retry ledger keyed by the
file's absolute path, retry it no more often than once per hour regardless
of the configured poll interval, and, once the configured `max_attempts`
is reached, move the file into a `failed/` subdirectory of the directory it
was found in and stop retrying it.

#### Scenario: Failed file retried on a throttled schedule
- **WHEN** processing a candidate file fails for a reason other than an
  account failure and its retry budget is not
  yet exhausted
- **THEN** the file is left in place, its ledger entry's attempt count is
  incremented, and it is not retried again until at least one hour has
  elapsed, even if the poll interval is shorter

#### Scenario: Exhausted retry budget moves the file to failed/
- **WHEN** a failing file's attempt count reaches the configured
  `max_attempts`
- **THEN** the file is moved into a `failed/` subdirectory created inside
  the directory it was found in, and is not retried again

#### Scenario: Successful file never reaches the ledger
- **WHEN** a candidate file is processed successfully on its first attempt
- **THEN** no entry is written to the retry ledger for it

## ADDED Requirements

### Requirement: Account failure stops the folder run
The system SHALL stop a folder-ingestion run when a file fails with an account failure, and report that failure to the caller. It SHALL NOT change any file's attempt count or move the file, so that it is processed by a later run.

#### Scenario: Account failure does not penalize files
- **WHEN** a candidate file fails with an account failure
- **THEN** the run stops, the file stays in place with its attempt count unchanged, and the remaining files are not attempted

#### Scenario: Blocked content does not stop the run
- **WHEN** a candidate file fails because its content was rejected by moderation or a guardrail
- **THEN** the failure is recorded for that file only, and the remaining files are still attempted

#### Scenario: File ingested after the problem is resolved
- **WHEN** a run starts with a working key after an earlier run stopped on an account failure
- **THEN** the file that caused the stop is processed without an added hourly wait

#### Scenario: Folder CLI run with an account failure
- **WHEN** the folder-ingestion command hits an account failure
- **THEN** it reports the reason and exits with a non-zero status
