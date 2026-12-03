# Rule based scheduling evaluation

MeetPlan uses explicit constraints and weighted preferences rather than a trained
model. This follows Module 1's allowance for AI implemented through rules.
Input is each joined participant's UTC start/end intervals and state, plus event
duration. Output is up to five ranked start times. The UI converts them to local
device time. Organizer counts as a participant.

## Decision procedure

Candidate starts are generated every 15 minutes from submitted positive
intervals. Adjacent positive intervals may combine to cover a meeting. For every
candidate, the algorithm examines interval boundaries throughout the requested
duration. Any overlapping busy interval rejects it. Missing coverage rejects it.
Otherwise each participant contributes 1 for fully available or 0.5 if any part
is tentative. The mean score ranks candidates; ties prefer fewer tentative
participants then earlier time. Identifiers, rather than display names, keep
participants with identical names separate.

This is an explainable rule system. It does not learn preferences, predict
attendance or infer availability from missing responses. Weights are a design
choice, not a statistically learned parameter.

## Reproducible evaluation

Run `python -m unittest discover -s tests -v` and the scheduler suite in README.

| Scenario | Expected result | Automated evidence |
|---|---|---|
| One available and one tentative | Mean score 0.75 | Complete event integration flow |
| 60-minute event with only 30-minute common coverage | No candidate | Full duration test |
| Busy overlaps the last part of a candidate | Reject that start | Busy overlap test |
| Adjacent available intervals cover the meeting | Candidate accepted | Adjacent ranges test |
| A joined participant has no response | No candidate | Missing participant test |
| Availability or duration changes | Remove stale candidates | Availability integration flow |

These tests verify specified rules, not user satisfaction. For user validation,
ask real groups to compare the proposed time with their chosen time, and record
acceptance rate and time spent coordinating. No real-user outcome is claimed.
