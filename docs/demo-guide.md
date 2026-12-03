# MeetPlan presentation demo

Presentation date: 4 December 2026. Start the VM only within the course window.
Use non-sensitive demonstration accounts, and use a second browser profile or
private window for the participant. Each profile has a separate login session.

## Demonstration sequence

1. Open the public VM URL and show `/api/health`. Explain that GitHub Pages is
   the project documentation while the VM hosts the functioning application.
2. Register an organizer and participant with two distinct example.com emails.
   Registration does not send verification mail. Choose passwords for the demo;
   there is no embedded default account or password.
3. Organizer creates “Rapat Kelompok 25”, duration 60 minutes. Show empty-name
   validation before submitting a valid name.
4. Organizer invites the participant's registered email. In the other profile,
   open the invitation and accept it. Confirm two participants in the roster.
5. Both enter an available interval on 4 December, 09:00–11:00 in the device's
   time zone. Add a busy interval 10:30–11:00 for one participant.
6. Organizer calculates recommendations. The 09:00 meeting fits, while starts
   overlapping 10:30 do not. Explain that every minute of the duration must be
   covered and busy overrides tentative/available. Times shown follow the device.
7. Create a location poll with `Kampus, Kafe` and an activity poll with
   `Diskusi, Presentasi`. Participant votes, changes a vote, and verifies one vote
   is counted. Enter one option first to show a readable validation message.
8. Organizer finalizes the chosen time, location and activity. Show the summary
   and demonstrate that ordinary edits and poll votes are now closed.
9. Use “Pengen Cancel” in both profiles. After one vote the event stays final;
   after both it becomes cancelled. The UI never shows how many people chose cancel; a confirmation dialog appears before a cancel vote, and cancellation only becomes visible once everyone has voted.
10. Show the GitHub history and automated test results, then the network diagram.

## Evidence and limits

Capture actual browser screenshots at steps 3–9. Record actual results in the
worksheet; planned tests are not proof of execution. The previous worksheet's
36 cases include planned features that differ from the delivered interface:
creation uses name/description/duration; final time and location are set later;
polls select locations/activities, not time slots. Busy is a scheduling hard
constraint, not an uneditable personal record. Members may correct their data.

## Slide outline

1. Problem and target users: student teams coordinating different schedules.
2. Evidence: insert the group's real survey or cited research; no invented stats.
3. Solution: availability, scheduling, polling and unanimous cancellation.
4. Technology choice: FastAPI, SQLite, rule-based scheduler, Docker, IaaS VM.
5. Network diagram and deployment details from `deployment.md`.
6. Live demonstration using the sequence above.
7. Evaluation and limitations: test results, no learned model, no automatic email.
8. GitHub Pages and application links; add the YouTube recording after upload.

Before presenting, test remote access from a different network and create one
event, restart the container, then check that the event persists. Keep a backup
and recorded demo in case the presentation network is unavailable.
