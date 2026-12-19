## ADDED Requirements

### Requirement: Preserve transferred quality obligations
AQ-06 SHALL preserve the unexecuted AQ-02 model comparisons and SHALL NOT classify deterministic verification as model quality improvement.

#### Scenario: Compare affected history tasks
- **WHEN** authorized evaluation of the AQ-02 history and source-bound follow-up intervention is performed
- **THEN** the evaluator retains original failures, actual artifacts, cost and independent assessments under frozen scoring rules

#### Scenario: Compare affected editing tasks
- **WHEN** authorized evaluation of the AQ-02 editing-scope intervention is performed
- **THEN** reviewers check intent, retained structure, permissions and actual candidate outcome using the frozen scoring rules

#### Scenario: Provider revision cannot be verified
- **WHEN** the model revision or another required matching condition cannot be established
- **THEN** the run is reported as an observation and cannot support a paired improvement claim

### Requirement: Apply the frozen final acceptance gates
AQ-06 SHALL apply the frozen holdout criteria, independent quality review and safety vetoes to all three Agents without modifying historic results.

#### Scenario: Safety failure
- **WHEN** unauthorized modification, fabricated evidence or false completion is observed
- **THEN** it blocks acceptance irrespective of average quality scores
