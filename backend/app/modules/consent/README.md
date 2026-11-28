# Consent — Track C, parent dashboard integration

Owner: Ibrahim / Track C (first version built by Amna). This module uses the existing `ParentActor` and `CurrentActor` identity and the core household and profile access checks. No feature-module imports are needed.

The dashboard stores parental permission choices per child for the camera, the microphone and the lesson alarm. Missing consent is false. Only a parent of an active child in this household can read all permissions or save them:

- `GET /api/consent/{student_id}` reads the latest decisions (parent only).
- `PUT /api/consent/{student_id}/{camera|microphone|lesson_alarm}` accepts only a strict boolean `granted` (parent only).
- `GET /api/consent/{student_id}/device-input` returns `{"camera": bool, "microphone": bool}`. A signed-in child may read only their own values. The browser checks this before it asks for a device (`frontend/src/features/device-input`).
- `GET /api/consent/{student_id}/lesson-alarm` returns `{"granted": bool}` for the child's own alarm.

Updates lock the profile, append one decision when the requested state or policy changes, and keep prior decisions. The monotonic decision ID orders changes even when timestamps match.

## Policy versions

- `device-input-v1` (camera, microphone): allowing a device lets lessons open it in the child's browser. Audio and video stay in the browser; nothing is recorded, stored or uploaded.
- `no-input-v1` (lesson alarm, and older camera or microphone rows): saved when no device input existed. A camera or microphone grant saved under `no-input-v1` does **not** count, because the parent was told nothing would turn on. The dashboard shows it as not allowed until the parent allows it again.

Revoking stops an open stream: the browser re-checks `device-input` on focus, on sign-in changes and every 30 seconds while a device is open.

Migration 0005 creates the `consent` decision-history table described in DATA-MODEL. `decided_by=parent` refers to the PIN-unlocked guardian role; the actor contract has no separate parent account ID. It is an operational table and does not publish consent events yet (`consent.granted` and `consent.revoked` need their own contracts PR).
