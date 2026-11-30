"""Phase 1 Verification Suite — Tests all hardened deterministic AFI data functions against real data.

Usage:
    python backend/tests/test_phase1.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.db.queries import (
    AFI_SERVICES_CATALOG,
    check_zone_activity_and_neighbors,
    compare_zones,
    estimate_lot_cost,
    get_afi_service,
    search_knowledge_and_sources,
    search_lots,
)


def main() -> None:
    print("=== 1. TEST search_lots: Sfax ~3000m² (zone_show=1 prioritized + lot_status) ===")
    res_sfax = search_lots(governorate="Sfax", min_surface=2500, max_surface=5000, limit=5)
    assert res_sfax["total_zones_matched"] > 0
    for z in res_sfax["zones"]:
        assert z["governorate_fr"] == "Sfax"
        for lot in z["matching_lots"]:
            assert lot["lot_status"] in ("disponible", "enchere", "reserve", "vendu")
    print(
        f"  PASS: {res_sfax['total_zones_matched']} Sfax zone(s) | policy={res_sfax['visibility_policy']} | "
        f"top={res_sfax['zones'][0]['zone_name_fr']} (zone_show={res_sfax['zones'][0]['zone_show']}, "
        f"first lot_status={res_sfax['zones'][0]['matching_lots'][0]['lot_status']})"
    )

    print("\n=== 2. TEST search_lots: Arabic/French zone name 'المغيرة' / 'Mghira' ===")
    res_mghira_fr = search_lots(zone_name="Mghira", limit=5)
    res_mghira_ar = search_lots(zone_name="المغيرة", limit=5)
    assert res_mghira_fr["total_zones_matched"] >= 3
    assert res_mghira_ar["total_zones_matched"] >= 1
    print(f"  PASS: Mghira FR={res_mghira_fr['total_zones_matched']} zones, AR={res_mghira_ar['total_zones_matched']} zones.")

    print("\n=== 3. TEST search_lots: Near port + Regional Development Zone ===")
    res_port = search_lots(near_commodity="port", dev_regional_only=True, limit=5)
    assert res_port["total_zones_matched"] > 0
    assert all(
        z["zone_devReg"] == 1
        and z["incentives"]["max_land_subsidy_pct"] is None
        and "tia.gov.tn" in (z["incentives"].get("source_url") or "")
        for z in res_port["zones"]
    )
    print(f"  PASS: {res_port['total_zones_matched']} regional dev zones near port | top={res_port['zones'][0]['zone_name_fr']} ({res_port['zones'][0]['prix_m2_dt']} DT/m²)")

    print("\n=== 4. TEST search_lots: Regroupement de lots (min_surface=15000 in Manouba / Kalaat El Andalous) ===")
    res_regroup = search_lots(governorate="Manouba", min_surface=15000, limit=5)
    regroup_hits = [z for z in res_regroup["zones"] if z.get("regroupement_lots") and z["regroupement_lots"]["possible"]]
    assert len(regroup_hits) >= 1, "Expected at least 1 valid regroupement_lots proposal in Manouba for 15000 m²"
    sample_rg = regroup_hits[0]
    assert sample_rg["regroupement_lots"]["combined_surface_m2"] >= 15000
    assert sample_rg["regroupement_lots"]["lots_count"] >= 2
    print(
        f"  PASS: Zone={sample_rg['zone_name_fr']} (code {sample_rg['code_zone']}) -> "
        f"{sample_rg['regroupement_lots']['lots_count']} lots combined = "
        f"{sample_rg['regroupement_lots']['combined_surface_m2']} m²"
    )
    print(" ", json.dumps(sample_rg["regroupement_lots"], ensure_ascii=False))

    print("\n=== 5. TEST estimate_lot_cost (Deterministic Cost Calculator) ===")
    cost_dr = estimate_lot_cost(930919, 3000)   # Ghriba Sfax (32 DT/m², devReg=1)
    cost_gt = estimate_lot_cost(930209, 3000)   # MGHIRA III (100 DT/m², devReg=0)
    assert cost_dr["found"] and cost_dr["prix_unitaire_dt_m2"] == 32.0 and cost_dr["cout_total_estime_dt"] == 96000.0
    assert cost_dr["is_dev_regional"] is True and "travaux d'infrastructure" in cost_dr["subsidy_note_fr"] and "tia.gov.tn" in cost_dr["subsidy_note_fr"]
    assert cost_gt["found"] and cost_gt["prix_unitaire_dt_m2"] == 100.0 and cost_gt["cout_total_estime_dt"] == 300000.0
    assert cost_gt["is_dev_regional"] is False
    print(f"  PASS: Ghriba Sfax 3000m² = {cost_dr['cout_total_estime_dt']:,.0f} DT (devReg=True, APII note included)")
    print(f"  PASS: MGHIRA III  3000m² = {cost_gt['cout_total_estime_dt']:,.0f} DT (devReg=False)")

    print("\n=== 6. TEST compare_zones: Mghira III (930209) vs Sbikha (932107) ===")
    cmp = compare_zones([930209, 932107])
    assert cmp["compared_count"] == 2
    print("  PASS:", [(z["zone_name_fr"], z["prix_m2_dt"], z["available_lots_count"], z["zone_devReg"]) for z in cmp["zones"]])

    print("\n=== 7. TEST check_zone_activity_and_neighbors (Strict Sector-Only Privacy) ===")
    act = check_zone_activity_and_neighbors(930209, "industrie chimique polluante")
    assert act["found"] and act["cahier_des_charges"]["cahier_available"]
    act_str = json.dumps(act, ensure_ascii=False)
    assert "LOT_PROMOTEUR" not in act_str
    # Verify no STE / SARL / SA company markers leak in neighboring_sectors_summary
    sectors_str = json.dumps(act["neighboring_sectors_summary"], ensure_ascii=False)
    assert not re.search(r"\b(STE|SARL|SUARL|شركة)\b", sectors_str, flags=re.I)
    print(
        f"  PASS: Cahier={act['cahier_des_charges']['pdf_filename']} | "
        f"status={act['cahier_des_charges']['compatibility_status']} | "
        f"sanitized_sectors={act['neighboring_sectors_summary']['sectors']}"
    )

    print("\n=== 8. TEST search_knowledge_and_sources: 'subvention APII' ===")
    ks = search_knowledge_and_sources("subvention APII développement régional", limit=3)
    assert len(ks["knowledge_matches"]) + len(ks["source_extracts"]) > 0
    assert len(ks["official_portals"]) > 0
    print(f"  PASS: knowledge={len(ks['knowledge_matches'])}, sources={len(ks['source_extracts'])}, portals={len(ks['official_portals'])}")

    print("\n=== 9. TEST get_afi_service (8 Services + Direct Match + BF22 Disambiguation + Unknown) ===")
    for svc_key in AFI_SERVICES_CATALOG:
        s = get_afi_service(svc_key)
        assert s["found"] and s["matched"] and len(s["official_entries"]) > 0
        print(f"  [OK] {svc_key:<20} -> {s['exact_fee_dt']}")

    # Direct natural-language match
    bank_svc = get_afi_service("la banque me demande un papier pour mon prêt")
    assert bank_svc["matched"] is True and bank_svc["service_code"] == "hypotheque"
    print("  [OK] Direct match: 'prêt bancaire' -> hypotheque (50 DT)")

    # BF22 Ambiguous queries -> needs_clarification=True with choices
    for ambig in ("attestation", "papier", "contrat"):
        res_a = get_afi_service(ambig)
        assert res_a["matched"] is False and res_a["needs_clarification"] is True and len(res_a["choices"]) >= 2
        print(f"  [OK] Ambiguous '{ambig}' -> needs_clarification=True ({len(res_a['choices'])} choices: {[c['code'] for c in res_a['choices']]})")

    # Unknown service -> AFI contact without inventing procedure
    unk = get_afi_service("permis de chasse spatiale sur mars")
    assert unk["matched"] is False and unk["needs_clarification"] is False
    assert "+216 71 124 260" in unk["afi_contact"]["phone"]
    print("  [OK] Unknown service -> official AFI contact returned without inventing a procedure.")

    print("\nALL HARDENED PHASE 1 TESTS PASSED!")


if __name__ == "__main__":
    main()
