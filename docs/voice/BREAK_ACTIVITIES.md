# Break activities pilot

After the lesson runtime completes its closing, the child timetable shows a break if the school day has a break slot after that lesson. When a lesson finishes early, its saved finish time opens the break while the next lesson keeps its scheduled start. The child can choose an activity, try another, or rest. Two minutes are reserved before class. The next class can be joined directly from the break, including when it is a different subject.

In the parent dashboard, favourites influence the order of offers. The allowed list, outdoor permission, movement preference, supervision rules, and the remaining time determine eligibility. Cycling requires a grown-up, equipment, and sufficient time to get ready and return. Fixed activity cards supply instructions. Kokoro reads those lines when the voice is available. Written instructions work without audio.

The child can finish early, report completion, or leave an activity unfinished. They can optionally show artwork in their local consent-gated camera preview, tell the teacher about it, or continue. The activity record contains an ID, outcome and sharing flag. There are no image or audio attachments. The parent summary covers the last seven days of recorded choices, separate from academic scores.

Migration 0008 adds per-child break preferences and one activity record per break. It needs Track C review before household rollout. This pilot stores records in the lesson delivery module. An append-only event would require a separate contract change.
