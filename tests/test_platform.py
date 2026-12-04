"""End-to-end tests: ingest validation, scenarios A–E, fusion safety rules, case workflow, resilience.
Run: python -m pytest -q tests"""
import os
import time
import tempfile

os.environ["VAR_DIR"] = tempfile.mkdtemp(prefix="aqua-test-")
os.environ["DB_PATH"] = os.path.join(os.environ["VAR_DIR"], "test.db")
os.environ["WATCH_INBOX"] = "0"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import scenarios  # noqa: E402
from app.db import Faults  # noqa: E402
from app.main import app  # noqa: E402

H = {"X-Actor": "Tester", "X-Actor-Role": "coordinator"}


@pytest.fixture()
def client():
    Faults.model_down, Faults.db_down, Faults.roles_down = False, False, set()
    with TestClient(app) as c:
        c.post("/api/reset")
        yield c
    Faults.model_down, Faults.db_down, Faults.roles_down = False, False, set()


def item(c, dma):
    return next(i for i in c.get("/api/queue").json()["items"] if i["dma_id"] == dma)


def test_invalid_ingest_rejected_and_logged(client):
    r = client.post("/api/selftest/invalid-ingest").json()
    assert r["accepted"] == 0 and r["rejected"] == 6
    errs = " ".join(e for x in r["rejections"] for e in x["errors"])
    for needle in ["minimum of 0", "invalid timestamp", "unknown DMA", "unknown_flag", "not a number", "required"]:
        assert needle in errs
    assert len(client.get("/api/ingest/rejects").json()) >= 6


def test_history_extended_and_labelled(client):
    s = client.get("/api/system").json()
    assert s["counts"]["generated_rows"] >= 8 * 28


def test_baseline_ranking_top_is_gul_with_evidence(client):
    q = client.get("/api/queue").json()
    top = q["items"][0]
    assert top["dma_id"] == "DMA-GUL-014" and "physical_loss" in top["hypotheses"]
    assert top["action"] == "acoustic_verify"
    assert "WO-8831" in top["explanation"]["text_en"] and top["explanation"]["text_bn"]
    assert {f["factor"] for f in top["factors"]} == {"loss_likelihood", "impact", "citizen_signal", "hydraulic_stress", "urgency"}


def test_scenario_a_billing_artifact_not_leak(client):
    client.post("/api/scenarios/A/replay")
    it = item(client, "DMA-JTR-002")
    assert "billing_artifact" in it["hypotheses"] and "physical_loss" not in it["hypotheses"]
    assert it["action"] == "billing_review" and it["crew_type"] is None and it["review_required"]


def test_scenario_b_report_flood_verification_first(client):
    client.post("/api/scenarios/B/replay")
    it = item(client, "DMA-DHN-003")
    assert "report_driven_unverified" in it["hypotheses"]
    assert it["action"] == "field_verify" and it["review_required"]
    assert it["confidence"] <= 0.55
    detail = client.get("/api/dma/DMA-DHN-003").json()
    reps = detail["roles"]["reports"]
    reasons = [r["dup_reason"] or "" for r in detail["reports"]]
    assert reps["n_reports_24h"] == 10 and reps["n_unique"] == 4 and reps["amplified"]
    assert reasons.count("explicit duplicate_of") == 4
    assert sum(reason.startswith("same-incident social echo") for reason in reasons) == 2


def test_scenario_c_stale_degraded_and_frozen(client):
    previous = {row["dma_id"]: row for row in client.get("/api/queue").json()["items"]}
    before = previous["DMA-GUL-014"]
    client.post("/api/scenarios/C/replay")
    gul, mdp, dhn = item(client, "DMA-GUL-014"), item(client, "DMA-MDP-007"), item(client, "DMA-DHN-003")
    assert gul["feed_status"] == "stale" and mdp["feed_status"] == "offline" and dhn["feed_status"] == "live"
    assert gul["confidence"] <= 0.5 and mdp["confidence"] <= 0.35 and gul["review_required"]
    assert gul["frozen"] and gul["priority_score"] == before["priority_score"]
    assert gul["action"] == "sensor_check"
    q = client.get("/api/queue").json()
    affected = {"DMA-GUL-014", "DMA-MDP-007"}
    assert q["global_ingest_status"] == "degraded" and set(q["degraded_dmas"]) == affected
    for row in q["items"]:
        old = previous[row["dma_id"]]
        assert row["rank"] == old["rank"] and row["priority_score"] == old["priority_score"]
        if row["dma_id"] in affected:
            assert row["confidence"] < old["confidence"]
        else:
            assert row["confidence"] == old["confidence"] and row["action"] == old["action"]


def test_scenario_d_multi_cause(client):
    client.post("/api/scenarios/D/replay")
    it = item(client, "DMA-MDP-007")
    assert {"physical_loss", "demand_surge"} <= set(it["hypotheses"])
    assert "Narrative" in it["explanation"]["text_en"]


def test_scenario_e_case_closed_and_rank_refresh(client):
    before = item(client, "DMA-GUL-014")
    client.post("/api/scenarios/E/replay")
    after = item(client, "DMA-GUL-014")
    assert after["priority_score"] < before["priority_score"] - 20
    wo = next(w for w in client.get("/api/work-orders").json() if w["wo_id"] == "WO-8831")
    assert wo["status"] == "closed" and wo["assignee_role"] == "crew_lead_night" and wo["resolution_code"] == "leak_repaired"
    case = next(c for c in client.get("/api/cases").json() if c["wo_id"] == "WO-8831")
    assert case["status"] == "closed"
    audit = client.get(f"/api/cases/{case['case_id']}/audit").json()
    assert any(a["entity_type"] == "case" and a["entity_id"] == case["case_id"] and
               a["to_status"] == "closed" for a in audit)
    assert any(a["entity_type"] == "work_order" and a["to_status"] == "closed" for a in audit)


def test_case_workflow_and_review_gate(client):
    client.post("/api/scenarios/B/replay")
    case = next(c for c in client.get("/api/cases").json() if c["dma_id"] == "DMA-DHN-003")
    r = client.post(f"/api/cases/{case['case_id']}/transition", json={"to_status": "assigned", "assigned_to": "CREW-N1"}, headers=H)
    assert r.status_code == 428  # review_required needs explicit human confirmation
    r = client.post(f"/api/cases/{case['case_id']}/transition", json={"to_status": "assigned", "assigned_to": "CREW-N1", "confirm_review": True}, headers=H)
    assert r.status_code == 200
    r = client.post(f"/api/cases/{case['case_id']}/transition", json={"to_status": "closed"}, headers=H)
    assert r.status_code == 409  # illegal jump
    for st in ["acknowledged", "in_progress", "resolved", "closed"]:
        assert client.post(f"/api/cases/{case['case_id']}/transition", json={"to_status": st}, headers=H).status_code == 200
    audit = client.get(f"/api/cases/{case['case_id']}/audit").json()
    assert [a["to_status"] for a in audit if a["action"] == "transition"] == ["assigned", "acknowledged", "in_progress", "resolved", "closed"]


def test_model_down_fallback_and_role_down(client):
    client.post("/api/admin/faults", json={"model_down": True, "roles_down": ["reports"]})
    q = client.get("/api/queue").json()
    assert q["mode"] == "degraded"
    top = q["items"][0]
    assert top["ranker"].startswith("fallback") and top["review_required"] and "reports" in top["role_gaps"]
    assert top["confidence"] <= 0.6


def test_db_down_serves_cached_snapshot(client):
    client.get("/api/queue")
    client.post("/api/admin/faults", json={"db_down": True})
    r = client.get("/api/queue")
    assert r.status_code == 200 and r.json()["mode"] == "read_only_cached"
    assert client.post("/api/cases", json={"dma_id": "DMA-GUL-014"}, headers=H).status_code == 503
    client.post("/api/admin/faults", json={"db_down": False})


def test_holdout_selftest(client):
    r = client.post("/api/holdout-selftest").json()
    assert r["accuracy"] == 1.0


def test_language_redetection_and_ambiguity():
    from app.roles.reports import Gazetteer, detect_language, norm
    assert detect_language("Mirpur 10 e shower e pani kom")[0] == "mixed"
    gaz = Gazetteer([{"landmark": "Mirpur-10", "aliases": "Mirpur 10|মিরপুর ১০", "dma_id": "DMA-MDP-007"},
                     {"landmark": "Mirpur-12", "aliases": "Mirpur 12|মিরপুর ১২", "dma_id": "DMA-MDP-019"}], {})
    m = gaz.match(norm("Mirpur e pani nai"))
    assert m["ambiguous"] and m["dma_id"] is None


def test_health_metrics(client):
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/ready").status_code == 200
    assert "aqua_http_requests_total" in client.get("/metrics").text


def test_readiness_tracks_ranking_failure_and_recovery(client, monkeypatch):
    from app import pipeline

    def unavailable():
        raise RuntimeError("ranking unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(pipeline, "compute", unavailable)
        response = client.get("/ready")
        assert response.status_code == 503
        assert response.json()["status"] == "not_ready"
        assert response.json()["checks"]["database"] == "ok"
        assert "ranking unavailable" in response.json()["checks"]["pipeline"]
        assert client.get("/health").status_code == 200
    assert client.get("/ready").json()["status"] == "ready"
    client.post("/api/admin/faults", json={"model_down": True})
    degraded = client.get("/ready")
    assert degraded.status_code == 200
    assert degraded.json()["status"] == "degraded"


def test_snapshot_reader_keeps_complete_previous_ranking(client):
    import json
    from app import pipeline

    with pipeline.SNAPSHOT_FILE.open() as reader:
        original = json.load(reader)
        reader.seek(0)
        client.post("/api/scenarios/C/replay").raise_for_status()
        assert json.load(reader) == original
    assert pipeline.cached_snapshot()["mode"] == "degraded"


def test_snapshot_publish_failure_preserves_queue(client, monkeypatch):
    from pathlib import Path
    from app import pipeline

    previous = pipeline.cached_snapshot()

    def disk_error(source, target):
        raise OSError("cannot publish snapshot")

    monkeypatch.setattr(Path, "replace", disk_error)
    result = client.post("/api/scenarios/C/replay")
    assert result.status_code == 200
    assert pipeline.cached_snapshot() == previous
    assert not list(pipeline.SNAPSHOT_FILE.parent.glob(".ranking-*.tmp"))


def test_model_reliability_bin_boundaries():
    import numpy as np
    from handoff.tools.model_check import reliability_bins

    bins = reliability_bins(np.array([0, 1, 1]), np.array([0.0, 0.2, 1.0]))
    assert [b["lower"] for b in bins] == [0, 0.2, 0.8]
    assert [b["count"] for b in bins] == [1, 1, 1]
    assert [b["observed_fraction"] for b in bins] == [0, 1, 1]


def test_dma_cache_tracks_case_fault_and_recompute(client):
    path = "/api/dma/DMA-GUL-014"
    first = client.get(path)
    assert first.headers.get("x-cache") == "miss"
    assert client.get(path).content == first.content
    assert client.get(path).headers["x-cache"] == "hit"
    case = first.json()["cases"][0]
    changed = client.post(f"/api/cases/{case['case_id']}/transition",
                          json={"to_status": "assigned", "assigned_to": "CREW-N1"}, headers=H)
    assert changed.status_code == 200
    updated = client.get(path)
    assert updated.headers["x-cache"] == "miss"
    assert updated.json()["cases"][0]["assigned_to"] == "CREW-N1"
    client.post("/api/admin/faults", json={"model_down": True})
    assert client.get(path).json()["item"]["review_required"]
    client.get("/api/queue?fresh=true")
    assert client.get(path).headers["x-cache"] == "miss"
    assert client.get("/api/dma/unknown").status_code == 404


def test_parallel_dma_reads_keep_distinct_evidence(client):
    from concurrent.futures import ThreadPoolExecutor

    dmas = [item["dma_id"] for item in client.get("/api/queue").json()["items"]]
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda dma: client.get(f"/api/dma/{dma}").json(), dmas * 2))
    assert [r["item"]["dma_id"] for r in responses] == dmas * 2
    assert [r["dma"]["dma_id"] for r in responses] == dmas * 2


def test_economics_water_balance_and_cost_of_waiting(client):
    q = client.get("/api/queue").json()
    city = q["city"]
    assert city["active_events"] >= 2 and city["cost_of_waiting_tk_day"] > 0
    gul = item(client, "DMA-GUL-014")["economics"]
    b = gul["balance"]
    assert abs(b["system_input_kl"] - b["billed_metered_kl"] - b["nrw_kl"]) < 0.2
    assert gul["event"]["excess_kl_day"] > 0 and gul["event"]["cost_of_waiting_tk_day"] == round(gul["event"]["excess_kl_day"] * 25)
    assert gul["iwa"]["indicative"] and gul["iwa"]["band"] in "ABCD"
    quiet = item(client, "DMA-UTT-011")["economics"]["event"]
    assert quiet["excess_kl_day"] == 0 and quiet["cost_of_waiting_tk_day"] == 0


def test_economics_ignore_billing_distorted_day(client):
    client.post("/api/scenarios/A/replay")
    jtr = item(client, "DMA-JTR-002")["economics"]
    assert "baseline" in jtr["balance"]["basis"] and jtr["balance"]["nrw_kl"] >= 0
    assert jtr["event"]["cost_of_waiting_tk_day"] == 0


def test_benchmark_beats_industry_threshold():
    from app.benchmark import run_benchmark
    r = run_benchmark(n=200, seed=7)["results"]
    ours, rule = r["aquasentinel_confirmed"], r["mnf_threshold"]
    assert ours["recall"] > rule["recall"] and ours["false_alarm_rate"] <= rule["false_alarm_rate"] + 0.02
    assert ours["net_economic_score_tk"] > max(v["net_economic_score_tk"] for k, v in r.items() if k.startswith("mnf"))


def test_water_balance_report_json_and_csv(client):
    r = client.get("/api/report/water-balance").json()
    assert len(r["rows"]) == 8 and all(abs(x["system_input_kl"] - x["billed_metered_kl"] - x["nrw_kl"]) < 0.2 for x in r["rows"])
    csv_text = client.get("/api/report/water-balance?format=csv").text
    assert csv_text.splitlines()[0].startswith("dma_id,dma_name") and len(csv_text.splitlines()) == 9


def test_field_view_and_outcome_feedback(client):
    assert client.get("/field").status_code == 200
    cid = next(c["case_id"] for c in client.get("/api/cases").json() if c["dma_id"] == "DMA-GUL-014" and c["status"] != "closed")
    client.post(f"/api/cases/{cid}/transition", headers=H, json={"to_status": "assigned", "assigned_to": "CREW-N1",
                                                                 "sent_to": "crew_lead_night", "owner": "Tester", "confirm_review": True})
    crew = {"X-Actor": "CREW-N1", "X-Actor-Role": "crew_lead"}
    for st in ("acknowledged", "in_progress"):
        assert client.post(f"/api/cases/{cid}/transition", headers=crew, json={"to_status": st}).status_code == 200
    assert client.post(f"/api/cases/{cid}/transition", headers=crew,
                       json={"to_status": "resolved", "resolution": "leak_repaired"}).status_code == 200
    oc = client.get("/api/outcomes").json()
    assert oc["leak_found"] >= 1 and oc["hit_rate"] is not None
    trail = client.get(f"/api/cases/{cid}/audit").json()
    assert any(a["actor"] == "CREW-N1" and a["to_status"] == "resolved" for a in trail)


@pytest.mark.parametrize("order", [("B", "C"), ("C", "B")])
def test_b_and_c_together_on_same_baseline(client, order):
    for s in order:
        client.post(f"/api/scenarios/{s}/replay")
    gul, mdp, dhn = (item(client, d) for d in ("DMA-GUL-014", "DMA-MDP-007", "DMA-DHN-003"))
    assert gul["confidence_band"] == "low" and mdp["confidence_band"] == "low" and gul["frozen"] and mdp["frozen"]
    assert dhn["action"] == "field_verify" and dhn["review_required"] and dhn["confidence"] <= 0.55
    assert gul["rank"] == 1 and mdp["rank"] == 2 and dhn["rank"] == 3


def test_prediction_log_and_ood_flag(client):
    client.get("/api/queue?fresh=1")
    st = client.get("/api/models").json()
    assert st["predictions_logged"] >= 8 and st["champion"]["is_shipped"]
    mdp = client.get("/api/dma/DMA-MDP-007").json()["roles"]["impact"]
    assert "ood_features" in mdp and any(o["feature"] == "nf_z" for o in mdp["ood_features"])


def test_challenger_gate_promote_rollback_audited(client, monkeypatch):
    from app import modelops
    # a resolved case becomes a labelled field outcome
    cid = next(c["case_id"] for c in client.get("/api/cases").json() if c["dma_id"] == "DMA-GUL-014")
    client.get("/api/queue?fresh=1")
    for body in ({"to_status": "assigned", "assigned_to": "CREW-N1", "sent_to": "crew_lead_night", "owner": "T", "confirm_review": True},
                 {"to_status": "acknowledged"}, {"to_status": "in_progress"}, {"to_status": "resolved", "resolution": "leak_repaired"}):
        assert client.post(f"/api/cases/{cid}/transition", headers=H, json=body).status_code == 200
    assert len(modelops.labelled_outcomes()) == 1
    crew = {"X-Actor": "CREW-N1", "X-Actor-Role": "crew_lead"}
    assert client.post("/api/models/challenger", headers=crew).status_code == 403
    r = client.post("/api/models/challenger", headers=H).json()
    assert r["trained_on"]["field_outcomes"] == 1 and "challenger" in r["evaluation"]
    v = r["model_version"]
    if not r["gate"]["passed"]:
        assert client.post(f"/api/models/{v}/promote", headers=H).status_code == 409
        monkeypatch.setattr(modelops, "gate", lambda a, b: {"passed": True, "checks": []})
        meta = modelops._meta(modelops.REGISTRY / v); meta["gate"] = {"passed": True, "checks": []}
        (modelops.REGISTRY / v / "loss_model_meta.json").write_text(__import__("json").dumps(meta))
    assert client.post(f"/api/models/{v}/promote", headers=H).json()["active"] == v
    assert client.get("/api/queue").json()["model_version"] == v
    back = client.post("/api/models/rollback", headers=H).json()
    assert back["active"] == client.get("/api/models").json()["shipped_version"]
    actions = [h["action"] for h in client.get("/api/models").json()["history"]]
    assert {"challenger_trained", "promoted", "rolled_back"} <= set(actions)


def test_map_layers_place_reports_crews_and_routes(client):
    client.post("/api/scenarios/B/replay")
    m = client.get("/api/map").json()
    assert {d["dma_id"] for d in m["dmas"]} >= {"DMA-GUL-014", "DMA-DHN-003"}
    top = min(m["dmas"], key=lambda d: d["rank"])
    assert {"action", "confidence", "cost_tk_day", "critical_near", "ood"} <= set(top)
    # reports without GPS are still placed, at the landmark they mention, and echoes stay marked
    assert any(r["placed_by"] == "landmark" for r in m["reports"])
    dhn = m["report_counts"]["DMA-DHN-003"]
    assert dhn["total"] > dhn["unique"] >= 1
    assert m["crews"] and all(c["base_is_approx"] for c in m["crews"])
    ids = {c["crew_id"] for c in m["crews"]}
    assert all(r["crew_id"] in ids for r in m["routes"])


def test_tile_proxy_serves_cache_and_degrades_offline(client, tmp_path, monkeypatch):
    import app.main as main
    monkeypatch.setattr(main, "TILE_DIR", tmp_path)
    monkeypatch.setattr(main, "TILE_URL", "http://127.0.0.1:9/{z}/{x}/{y}.png")
    r = client.get("/tiles/12/3021/1755.png")
    assert r.status_code == 200 and r.headers["x-tile"] == "offline" and r.content.startswith(b"\x89PNG")
    (tmp_path / "12" / "3021").mkdir(parents=True)
    (tmp_path / "12" / "3021" / "1755.png").write_bytes(b"\x89PNGcached")
    r = client.get("/tiles/12/3021/1755.png")
    assert r.headers["x-tile"] == "cache" and r.content == b"\x89PNGcached"
    assert client.get("/tiles/2/9/0.png").status_code == 404


COORD = {"X-Actor": "Coordinator-1", "X-Actor-Role": "coordinator"}
ANALYST = {"X-Actor": "Analyst-1", "X-Actor-Role": "nrw_analyst"}
N1 = {"X-Actor": "CREW-N1", "X-Actor-Role": "crew_lead"}
N2 = {"X-Actor": "CREW-N2", "X-Actor-Role": "crew_lead"}


def test_each_role_can_only_do_its_own_job(client):
    me = client.get("/api/me", headers=N1).json()
    assert me["home"] == "jobs" and me["crew_id"] == "CREW-N1" and "case.assigned" not in me["can"]
    assert "Only the control-room coordinator can send a crew" in me["why_not"]["case.assigned"]
    assert client.get("/api/me", headers=ANALYST).json()["home"] == "desk"
    # a crew lead cannot open cases or send crews
    r = client.post("/api/cases", headers=N1, json={"dma_id": "DMA-GUL-014"})
    assert r.status_code == 403 and "coordinator" in r.json()["error"]
    cid = client.post("/api/cases", headers=ANALYST, json={"dma_id": "DMA-UTT-011"}).json()["case_id"]
    body = {"to_status": "assigned", "assigned_to": "CREW-N1", "sent_to": "crew_lead_night", "confirm_review": True}
    assert client.post(f"/api/cases/{cid}/transition", headers=N1, json=body).status_code == 403
    assert client.post(f"/api/cases/{cid}/transition", headers=ANALYST, json=body).status_code == 403
    assert client.post(f"/api/cases/{cid}/transition", headers=COORD, json=body).status_code == 200
    # only the crew it was given to can accept it
    r = client.post(f"/api/cases/{cid}/transition", headers=N2, json={"to_status": "acknowledged"})
    assert r.status_code == 403 and "another crew" in r.json()["error"]
    assert client.post(f"/api/cases/{cid}/transition", headers=N1, json={"to_status": "acknowledged"}).status_code == 200


def test_inbox_hands_work_from_role_to_role(client):
    coord = client.get("/api/inbox", headers=COORD).json()
    trip = next(t for t in coord["tasks"] if t["kind"] == "trip" and t["dma_id"] == "DMA-GUL-014")
    assert trip["gist"] and trip["facts"] and trip["money"]["tk_day"] > 0 and "Tk" not in trip["gist"]
    cid = trip["case"]["case_id"] if trip["case"] else client.post("/api/cases", headers=COORD, json={"dma_id": "DMA-GUL-014"}).json()["case_id"]
    client.post(f"/api/cases/{cid}/transition", headers=COORD, json={"to_status": "assigned", "assigned_to": trip["crew"]["crew_id"],
                                                                    "sent_to": trip["crew"]["assignee_role"], "confirm_review": True})
    jobs = client.get("/api/inbox", headers=N1).json()["tasks"]
    job = next(t for t in jobs if t["dma_id"] == "DMA-GUL-014")
    assert [b["act"] for b in job["buttons"]][0] == "accept" and job["bn"]
    assert not any(t["dma_id"] == "DMA-GUL-014" for t in client.get("/api/inbox", headers=N2).json()["tasks"])
    for st in ("acknowledged", "in_progress"):
        client.post(f"/api/cases/{cid}/transition", headers=N1, json={"to_status": st})
    client.post(f"/api/cases/{cid}/transition", headers=N1, json={"to_status": "resolved", "resolution": "leak_repaired"})
    coord = client.get("/api/inbox", headers=COORD).json()
    assert any(t["kind"] == "close" and t["dma_id"] == "DMA-GUL-014" for t in coord["tasks"])
    assert [t["kind"] for t in coord["tasks"] if t["dma_id"] == "DMA-GUL-014"] == ["close"]
    client.post(f"/api/cases/{cid}/transition", headers=COORD, json={"to_status": "closed"})
    coord = client.get("/api/inbox", headers=COORD).json()
    assert not any(t["dma_id"] == "DMA-GUL-014" and t["kind"] == "trip" for t in coord["tasks"])
    assert any("handled a short while ago" in f for f in coord["fyi"])


def test_analyst_desk_sends_unclear_cases_on_to_the_coordinator(client):
    client.post("/api/scenarios/B/replay")
    desk = client.get("/api/inbox", headers=ANALYST).json()["tasks"]
    t = next(t for t in desk if t["dma_id"] == "DMA-DHN-003")
    assert t["kind"] == "desk" and "complaints" in t["title"]
    cid = t["case"]["case_id"] if t["case"] else client.post("/api/cases", headers=ANALYST, json={"dma_id": "DMA-DHN-003"}).json()["case_id"]
    assert client.post(f"/api/cases/{cid}/transition", headers=ANALYST, json={"to_status": "escalated", "note": "please send a crew"}).status_code == 200
    coord = client.get("/api/inbox", headers=COORD).json()["tasks"]
    esc = next(t for t in coord if t["kind"] == "escalation" and t["dma_id"] == "DMA-DHN-003")
    assert "Analyst-1" in esc["who_asked"] and esc["note"] == "please send a crew"
    assert esc["review_reason"].startswith("Check first:") and "<" not in esc["review_reason"]


def test_handled_district_leaves_queue_until_new_readings(client):
    def gul():
        return next(i for i in client.get("/api/queue").json()["items"] if i["dma_id"] == "DMA-GUL-014")
    assert gul()["handled"] is None
    cid = gul()["case"]["case_id"]
    for body in ({"to_status": "assigned", "assigned_to": "CREW-N1", "sent_to": "crew_lead_night", "confirm_review": True},
                 {"to_status": "acknowledged"}, {"to_status": "in_progress"}, {"to_status": "resolved", "resolution": "leak_repaired"}):
        assert client.post(f"/api/cases/{cid}/transition", headers=COORD, json=body).status_code == 200
    h = gul()["handled"]
    assert h["case_id"] == cid and h["resolution"] == "leak_repaired"
    assert next(d for d in client.get("/api/map").json()["dmas"] if d["dma_id"] == "DMA-GUL-014")["handled"]
    time.sleep(1.1)
    client.post("/api/reset")  # fresh readings arrive: the district is judged again
    assert gul()["handled"] is None


def _wait(pred, timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if pred():
            return True
        time.sleep(0.2)
    return False


def test_live_night_feeds_real_records_and_reset_puts_everything_back(client):
    base_reports = len(client.get("/api/reports").json()["reports"])
    assert client.get("/api/live").json()["running"] is False
    st = client.post("/api/live/start?speed=10").json()
    assert st["running"] is True and st["total"] >= 0
    assert _wait(lambda: not client.get("/api/live").json()["running"], 40)
    feed = client.get("/api/live").json()["recent"]
    kinds = {e["kind"] for e in feed}
    assert {"report", "meter", "sensor"} <= kinds
    reports = [e for e in feed if e["kind"] == "report"]
    assert len(reports) == 10 and all(e["text"].startswith("New complaint") for e in reports)
    assert any("counted once" in e["text"] for e in reports)  # echoes of the same complaint are not double counted
    assert item(client, "DMA-MDP-007")["feed_status"] in ("stale", "offline")
    # a person acting on a case lands on the feed too
    client.post("/api/cases", json={"dma_id": "DMA-UTT-011"}, headers=H)
    assert any(e["kind"] == "case" and e.get("dma_id") == "DMA-UTT-011" for e in client.get("/api/live").json()["recent"])
    # reset: the live run stops, the feed starts over with one message, and the data is back at baseline
    r = client.post("/api/reset")
    assert r.status_code == 200
    after = client.get("/api/live").json()
    assert after["running"] is False and [e["kind"] for e in after["recent"]] == ["reset"]
    assert item(client, "DMA-MDP-007")["feed_status"] not in ("stale", "offline")
    assert len(client.get("/api/reports").json()["reports"]) == base_reports


def test_stream_sends_history_then_resumes_from_last_event_id(client):
    first = client.get("/api/live").json()["recent"]
    assert [e["kind"] for e in first] == ["reset"]
    client.post("/api/cases", json={"dma_id": "DMA-UTT-011"}, headers=H)
    with client.stream("GET", "/api/stream?max_events=1") as s:  # fresh page: history, hello, then waits for news
        client.post("/api/live/stop")
        body = "".join(s.iter_text())
    assert body.index('"kind": "reset"') < body.index('"kind": "case"') < body.index("event: hello")
    case_id = max(e["id"] for e in client.get("/api/live").json()["recent"] if e["kind"] == "case")
    with client.stream("GET", "/api/stream?max_events=1", headers={"Last-Event-ID": str(case_id)}) as s:
        body = "".join(s.iter_text())
    assert '"kind": "reset"' not in body and '"kind": "case"' not in body  # nothing the browser already has
    assert "Live night paused" in body


def test_one_district_is_either_a_trip_or_a_desk_check_never_both(client):
    for sid in ("A", "B"):
        client.post(f"/api/scenarios/{sid}/replay")
        coord = client.get("/api/inbox", headers=H).json()
        desk = client.get("/api/inbox", headers={"X-Actor": "Analyst-1", "X-Actor-Role": "nrw_analyst"}).json()
        trips = {t["dma_id"] for t in coord["tasks"] if t["kind"] == "trip"}
        checks = {t["dma_id"] for t in desk["tasks"]}
        assert not trips & checks
        flagged = {i["dma_id"] for i in client.get("/api/queue").json()["items"] if i["needs_check"]}
        assert flagged == checks  # the hero's "check first" count is the analyst's desk


def test_citizen_phone_numbers_are_removed_before_storage(client):
    csv_text = ("report_id,ts,channel,text,language,landmark,dma_id_hint,lat,lon,duplicate_of\n"
                "RPT-PII-1,2025-12-01T16:20:00Z,app,Beribadh e pani nai call 01712345678 or a@b.com,en,Beribadh,DMA-GUL-014,,,\n")
    r = client.post("/api/ingest/citizen_reports", content=csv_text, headers=H | {"Content-Type": "text/csv"})
    assert r.status_code == 200, r.text
    rep = next(a for a in client.get("/api/reports").json()["reports"] if a["report_id"] == "RPT-PII-1")
    assert "01712345678" not in rep["text"] and "a@b.com" not in rep["text"] and "[PHONE]" in rep["text"]
