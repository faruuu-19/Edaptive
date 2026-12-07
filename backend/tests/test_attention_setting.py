"""The parent's attention-monitoring choice: off, on without calibration, or on with calibration."""

import uuid


def path(child, suffix=""):
    return "/api/consent/" + child["id"] + suffix


def choose(parent_client, child, monitoring, calibration):
    parent_client.put(path(child, "/attention_monitoring"), json={"granted": monitoring})
    parent_client.put(path(child, "/attention_calibration"), json={"granted": calibration})


def test_attention_is_off_by_default(student_client, child):
    assert student_client.get(path(child, "/attention")).json() == {"enabled": False, "calibration": False}


def test_attention_needs_the_camera_too(parent_client, student_client, child):
    choose(parent_client, child, True, False)
    # Monitoring was chosen, but without the camera there is nothing to measure with.
    assert student_client.get(path(child, "/attention")).json() == {"enabled": False, "calibration": False}
    parent_client.put(path(child, "/camera"), json={"granted": True})
    assert student_client.get(path(child, "/attention")).json() == {"enabled": True, "calibration": False}


def test_parent_chooses_calibration(parent_client, student_client, child):
    parent_client.put(path(child, "/camera"), json={"granted": True})
    choose(parent_client, child, True, True)
    assert student_client.get(path(child, "/attention")).json() == {"enabled": True, "calibration": True}
    # Calibration alone (monitoring off) turns nothing on.
    choose(parent_client, child, False, True)
    assert student_client.get(path(child, "/attention")).json() == {"enabled": False, "calibration": False}


def test_turning_the_camera_off_stops_attention(parent_client, student_client, child):
    parent_client.put(path(child, "/camera"), json={"granted": True})
    choose(parent_client, child, True, True)
    parent_client.put(path(child, "/camera"), json={"granted": False})
    assert student_client.get(path(child, "/attention")).json() == {"enabled": False, "calibration": False}


def test_attention_choices_are_listed_for_the_parent(parent_client, child):
    parent_client.put(path(child, "/attention_monitoring"), json={"granted": True})
    states = {p["kind"]: p for p in parent_client.get(path(child)).json()["permissions"]}
    assert states["attention_monitoring"]["granted"] is True
    assert states["attention_monitoring"]["policy_version"] == "attention-v1"
    assert states["attention_calibration"]["granted"] is False


def test_only_the_parent_decides_and_only_the_child_reads_its_own(
    parent_client, student_client, client, child
):
    refused = student_client.put(path(child, "/attention_monitoring"), json={"granted": True})
    assert refused.status_code in (401, 403)
    assert client.get(path(child, "/attention")).status_code == 401
    other = parent_client.post("/api/profiles", json={"display_name": "Noor", "grade": 2}).json()
    assert student_client.get(path(other, "/attention")).status_code == 403
    assert parent_client.get(path({"id": str(uuid.uuid4())}, "/attention")).status_code == 404
    assert parent_client.get(path(child, "/attention")).status_code == 200
