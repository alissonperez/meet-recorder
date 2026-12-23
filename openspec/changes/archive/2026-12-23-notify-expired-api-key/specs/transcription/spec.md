# Spec Delta

## ADDED Requirements

### Requirement: Account failures are distinguishable
The system SHALL report an account failure from a transcription, summary, or title request to its caller as a kind of failure distinct from every other failure, together with its reason: invalid key, insufficient credits, or spending limit reached. An account failure is one that affects every request made with the key, rather than one particular recording.

#### Scenario: Request rejected with 401
- **WHEN** a transcription, summary, or title request receives an HTTP 401 response
- **THEN** the run fails with an account failure whose reason is invalid key

#### Scenario: API key is missing
- **WHEN** a request needs the API key and `OPENROUTER_API_KEY` is unset or empty
- **THEN** the run fails with an account failure whose reason is invalid key, before any request is sent

#### Scenario: Request rejected with 402
- **WHEN** a request receives an HTTP 402 response that does not identify the temporary in-flight spending budget as its cause
- **THEN** the run fails with an account failure whose reason is insufficient credits

#### Scenario: Request rejected with 403 by a spending limit
- **WHEN** a request receives an HTTP 403 response that identifies a key, workspace, or guardrail spending limit as its cause
- **THEN** the run fails with an account failure whose reason is spending limit reached

#### Scenario: Account failure is not retried immediately
- **WHEN** a transcription request fails with an account failure
- **THEN** no immediate retry is made, the fallback model is not tried, and no partial output files are written

### Requirement: Request-specific rejections stay ordinary failures
The system SHALL report an HTTP 403 response that does not identify a spending limit, and an HTTP 402 response caused by the temporary in-flight spending budget, as ordinary non-retryable failures rather than account failures.

#### Scenario: Content blocked by moderation
- **WHEN** a request receives an HTTP 403 response for moderation, a content guardrail, or missing permission, or one whose cause cannot be determined
- **THEN** the run fails as an ordinary non-retryable failure

#### Scenario: In-flight spending budget exceeded
- **WHEN** a request receives an HTTP 402 response that identifies the in-flight spending budget as its cause
- **THEN** the run fails as an ordinary non-retryable failure
