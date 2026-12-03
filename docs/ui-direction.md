# MeetPlan interface direction

The audience is a student group agreeing on a meeting. The most useful visual
element is the shared schedule, rather than decorative statistics.

Palette: white #FFFFFF, workspace #F5F7F2, text #17231F, green #157451,
tentative amber #A46705, busy red #AA3434. System sans serif carries controls;
the existing Georgia headings preserve the familiar MeetPlan identity.

Layout: left-aligned event details and a tabbed workspace. Schedule responses
are grouped by actual dates, with state labels as well as colour. On smaller
screens, navigation wraps and form fields become a single column.

```text
Event name                         duration and participants
Ringkasan | Ketersediaan | Waktu | Polling | Anggota | ...
Start and end inputs                         state / save
Saved responses                              delete own
Shared schedule grouped by day                state label
```

Review against the brief: retain the established green identity rather than
introduce an unrelated visual redesign before the demonstration. Give the
schedule the strongest structural emphasis. Focus rings, reduced motion and
explicit failure messages support use during a live demonstration.
