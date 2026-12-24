"""Hidden verifier for nonse-05-freight-customs-landed-cost (Harbor 1.4).

Ground truth is embedded here as constants derived from the synthetic Cascadia
Robotics enterprise data and SOP LOG-LC-AUD-2026-07. The verifier never imports
candidate code and never reads candidate-controlled Python modules.
"""
import hashlib
import json
import os
import stat

import pytest

APP = os.environ.get("ENTERPRISE_APP_DIR", "/app")
OUT_REL = os.path.join("output", "landed_cost_audit_40_shipments.json")
OUT = os.path.join(APP, OUT_REL)

DISPOSITIONS = ['NO_DISCREPANCY', 'DISPUTE_DDP_SELLER_LIABLE', 'DISPUTE_HTS_RECLASSIFICATION', 'DISPUTE_USMCA_PREFERENCE', 'DISPUTE_HMF_NOT_APPLICABLE', 'DISPUTE_MPF_MIN_MAX', 'DISPUTE_DEMURRAGE_FREE_TIME', 'DISPUTE_DUPLICATE_CHARGE', 'DISPUTE_SHORT_LANDED', 'DISPUTE_OTHER']
ROW_KEYS = ['audited_broker_charges_usd_cents', 'audited_customs_value_usd_cents', 'audited_demurrage_usd_cents', 'audited_duty_usd_cents', 'audited_exam_fee_usd_cents', 'audited_freight_usd_cents', 'audited_hmf_usd_cents', 'audited_hts_code', 'audited_insurance_usd_cents', 'audited_mpf_usd_cents', 'audited_total_landed_cost_usd_cents', 'billed_total_usd_cents', 'disposition', 'evidence_ids', 'incoterm', 'shipment_id', 'supplier_id', 'transport_mode', 'variance_usd_cents']
INT_KEYS = ['audited_customs_value_usd_cents', 'audited_duty_usd_cents', 'audited_mpf_usd_cents', 'audited_hmf_usd_cents', 'audited_freight_usd_cents', 'audited_insurance_usd_cents', 'audited_demurrage_usd_cents', 'audited_exam_fee_usd_cents', 'audited_broker_charges_usd_cents', 'audited_total_landed_cost_usd_cents', 'billed_total_usd_cents', 'variance_usd_cents']
SUMMARY_KEYS = ['counts_by_disposition', 'shipment_count', 'total_audited_demurrage_usd_cents', 'total_audited_duty_usd_cents', 'total_audited_hmf_usd_cents', 'total_audited_landed_cost_usd_cents', 'total_audited_mpf_usd_cents', 'total_billed_usd_cents', 'total_dispute_claim_usd_cents', 'total_variance_usd_cents']
GT = {
    'SHP-2026-001': {"audited_broker_charges_usd_cents": 146497, "audited_customs_value_usd_cents": 3300800, "audited_demurrage_usd_cents": 35000, "audited_duty_usd_cents": 85821, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 9328, "audited_hmf_usd_cents": 4126, "audited_hts_code": "8544.42.9090", "audited_insurance_usd_cents": 788, "audited_mpf_usd_cents": 11434, "audited_total_landed_cost_usd_cents": 3447297, "billed_total_usd_cents": 151496, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0501", "CBI-0501-L1", "CBI-0501-L2", "CBI-0501-L3", "CBI-0501-L4", "CBI-0501-L5", "CBI-0501-L6", "MSG-0001", "SHP-2026-001"], "incoterm": "FOB", "shipment_id": "SHP-2026-001", "supplier_id": "SUP-108", "transport_mode": "OCEAN", "variance_usd_cents": 4999},
    'SHP-2026-002': {"audited_broker_charges_usd_cents": 402030, "audited_customs_value_usd_cents": 8590300, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 146035, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 209500, "audited_hmf_usd_cents": 10738, "audited_hts_code": "9031.80.8085", "audited_insurance_usd_cents": 6000, "audited_mpf_usd_cents": 29757, "audited_total_landed_cost_usd_cents": 8992330, "billed_total_usd_cents": 407030, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0502", "CBI-0502-L1", "CBI-0502-L2", "CBI-0502-L3", "CBI-0502-L4", "CBI-0502-L5", "EML-0003", "SHP-2026-002"], "incoterm": "FOB", "shipment_id": "SHP-2026-002", "supplier_id": "SUP-105", "transport_mode": "OCEAN", "variance_usd_cents": 5000},
    'SHP-2026-003': {"audited_broker_charges_usd_cents": 2220940, "audited_customs_value_usd_cents": 8650000, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 2162500, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 26914, "audited_hmf_usd_cents": 0, "audited_hts_code": "8501.52.8040", "audited_insurance_usd_cents": 1562, "audited_mpf_usd_cents": 29964, "audited_total_landed_cost_usd_cents": 10870940, "billed_total_usd_cents": 2231752, "disposition": "DISPUTE_HMF_NOT_APPLICABLE", "evidence_ids": ["CBI-0503", "CBI-0503-L1", "CBI-0503-L2", "CBI-0503-L3", "CBI-0503-L4", "CBI-0503-L5", "EML-0005", "SHP-2026-003"], "incoterm": "FOB", "shipment_id": "SHP-2026-003", "supplier_id": "SUP-101", "transport_mode": "AIR", "variance_usd_cents": 10812},
    'SHP-2026-004': {"audited_broker_charges_usd_cents": 549467, "audited_customs_value_usd_cents": 3505500, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 154242, "audited_exam_fee_usd_cents": 28500, "audited_freight_usd_cents": 328300, "audited_hmf_usd_cents": 4382, "audited_hts_code": "8501.10.4040", "audited_insurance_usd_cents": 21900, "audited_mpf_usd_cents": 12143, "audited_total_landed_cost_usd_cents": 4054967, "billed_total_usd_cents": 554468, "disposition": "DISPUTE_OTHER", "evidence_ids": ["CBI-0504", "CBI-0504-L1", "CBI-0504-L2", "CBI-0504-L3", "CBI-0504-L4", "CBI-0504-L5", "CBI-0504-L6", "EML-0008", "SHP-2026-004"], "incoterm": "FOB", "shipment_id": "SHP-2026-004", "supplier_id": "SUP-109", "transport_mode": "OCEAN", "variance_usd_cents": 5001},
    'SHP-2026-005': {"audited_broker_charges_usd_cents": 549923, "audited_customs_value_usd_cents": 3929200, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 353628, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 167168, "audited_hmf_usd_cents": 0, "audited_hts_code": "8482.10.5044", "audited_insurance_usd_cents": 15516, "audited_mpf_usd_cents": 13611, "audited_total_landed_cost_usd_cents": 4479123, "billed_total_usd_cents": 544924, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0505", "CBI-0505-L1", "CBI-0505-L2", "CBI-0505-L3", "CBI-0505-L4", "MSG-0004", "SHP-2026-005"], "incoterm": "FOB", "shipment_id": "SHP-2026-005", "supplier_id": "SUP-106", "transport_mode": "AIR", "variance_usd_cents": -4999},
    'SHP-2026-006': {"audited_broker_charges_usd_cents": 130551, "audited_customs_value_usd_cents": 4393600, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 109840, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 0, "audited_hmf_usd_cents": 5492, "audited_hts_code": "8483.40.5010", "audited_insurance_usd_cents": 0, "audited_mpf_usd_cents": 15219, "audited_total_landed_cost_usd_cents": 4524151, "billed_total_usd_cents": 130551, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0506", "CBI-0506-L1", "CBI-0506-L2", "CBI-0506-L3", "EML-0011", "SHP-2026-006"], "incoterm": "CIF", "shipment_id": "SHP-2026-006", "supplier_id": "SUP-103", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-007': {"audited_broker_charges_usd_cents": 16820, "audited_customs_value_usd_cents": 410000, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 10660, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 2241, "audited_hmf_usd_cents": 512, "audited_hts_code": "8544.42.9090", "audited_insurance_usd_cents": 136, "audited_mpf_usd_cents": 3271, "audited_total_landed_cost_usd_cents": 426820, "billed_total_usd_cents": 26969, "disposition": "DISPUTE_MPF_MIN_MAX", "evidence_ids": ["CBI-0507", "CBI-0507-L1", "CBI-0507-L2", "CBI-0507-L3", "CBI-0507-L4", "CBI-0507-L5", "CBI-0507-L6", "EML-0012", "EML-0041", "SHP-2026-007"], "incoterm": "FOB", "shipment_id": "SHP-2026-007", "supplier_id": "SUP-110", "transport_mode": "OCEAN", "variance_usd_cents": 10149},
    'SHP-2026-008': {"audited_broker_charges_usd_cents": 100817, "audited_customs_value_usd_cents": 4631800, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 78741, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 230, "audited_hmf_usd_cents": 5790, "audited_hts_code": "9031.80.8085", "audited_insurance_usd_cents": 11, "audited_mpf_usd_cents": 16045, "audited_total_landed_cost_usd_cents": 4732617, "billed_total_usd_cents": 100817, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0508", "CBI-0508-L1", "CBI-0508-L2", "CBI-0508-L3", "CBI-0508-L4", "CBI-0508-L5", "SHP-2026-008"], "incoterm": "FOB", "shipment_id": "SHP-2026-008", "supplier_id": "SUP-107", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-009': {"audited_broker_charges_usd_cents": 0, "audited_customs_value_usd_cents": 6078600, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 0, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 0, "audited_hmf_usd_cents": 0, "audited_hts_code": "8501.52.8040", "audited_insurance_usd_cents": 0, "audited_mpf_usd_cents": 0, "audited_total_landed_cost_usd_cents": 6078600, "billed_total_usd_cents": 0, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0509", "CBI-0509-L1", "EML-0013", "EML-0014", "MSG-0005", "MSG-0006", "SHP-2026-009"], "incoterm": "DDP", "shipment_id": "SHP-2026-009", "supplier_id": "SUP-104", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-010': {"audited_broker_charges_usd_cents": 1760398, "audited_customs_value_usd_cents": 5600700, "audited_demurrage_usd_cents": 35000, "audited_duty_usd_cents": 1646606, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 49015, "audited_hmf_usd_cents": 7001, "audited_hts_code": "8501.10.4040", "audited_insurance_usd_cents": 3375, "audited_mpf_usd_cents": 19401, "audited_total_landed_cost_usd_cents": 7361098, "billed_total_usd_cents": 1755398, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0510", "CBI-0510-L1", "CBI-0510-L2", "CBI-0510-L3", "CBI-0510-L4", "CBI-0510-L5", "CBI-0510-L6", "SHP-2026-010"], "incoterm": "FOB", "shipment_id": "SHP-2026-010", "supplier_id": "SUP-101", "transport_mode": "OCEAN", "variance_usd_cents": -5000},
    'SHP-2026-011': {"audited_broker_charges_usd_cents": 7456858, "audited_customs_value_usd_cents": 21450000, "audited_demurrage_usd_cents": 35000, "audited_duty_usd_cents": 7293000, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 37348, "audited_hmf_usd_cents": 26812, "audited_hts_code": "8482.10.5044", "audited_insurance_usd_cents": 1236, "audited_mpf_usd_cents": 63462, "audited_total_landed_cost_usd_cents": 28906858, "billed_total_usd_cents": 7467699, "disposition": "DISPUTE_MPF_MIN_MAX", "evidence_ids": ["CBI-0511", "CBI-0511-L1", "CBI-0511-L2", "CBI-0511-L3", "CBI-0511-L4", "CBI-0511-L5", "CBI-0511-L6", "SHP-2026-011"], "incoterm": "FOB", "shipment_id": "SHP-2026-011", "supplier_id": "SUP-102", "transport_mode": "OCEAN", "variance_usd_cents": 10841},
    'SHP-2026-012': {"audited_broker_charges_usd_cents": 302158, "audited_customs_value_usd_cents": 1904500, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 47612, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 237044, "audited_hmf_usd_cents": 2381, "audited_hts_code": "8483.40.5010", "audited_insurance_usd_cents": 8524, "audited_mpf_usd_cents": 6597, "audited_total_landed_cost_usd_cents": 2206658, "billed_total_usd_cents": 297157, "disposition": "DISPUTE_OTHER", "evidence_ids": ["CBI-0512", "CBI-0512-L1", "CBI-0512-L2", "CBI-0512-L3", "CBI-0512-L4", "CBI-0512-L5", "EML-0015", "EML-0016", "SHP-2026-012"], "incoterm": "EXW", "shipment_id": "SHP-2026-012", "supplier_id": "SUP-105", "transport_mode": "OCEAN", "variance_usd_cents": -5001},
    'SHP-2026-013': {"audited_broker_charges_usd_cents": 2015222, "audited_customs_value_usd_cents": 6355300, "audited_demurrage_usd_cents": 35000, "audited_duty_usd_cents": 1754063, "audited_exam_fee_usd_cents": 28500, "audited_freight_usd_cents": 155200, "audited_hmf_usd_cents": 7944, "audited_hts_code": "8544.42.9090", "audited_insurance_usd_cents": 12500, "audited_mpf_usd_cents": 22015, "audited_total_landed_cost_usd_cents": 8370522, "billed_total_usd_cents": 2015222, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0513", "CBI-0513-L1", "CBI-0513-L2", "CBI-0513-L3", "CBI-0513-L4", "CBI-0513-L5", "CBI-0513-L6", "CBI-0513-L7", "EML-0018", "MSG-0007", "SHP-2026-013"], "incoterm": "FOB", "shipment_id": "SHP-2026-013", "supplier_id": "SUP-102", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-014': {"audited_broker_charges_usd_cents": 41326, "audited_customs_value_usd_cents": 5103500, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 0, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 16502, "audited_hmf_usd_cents": 6379, "audited_hts_code": "8482.10.5044", "audited_insurance_usd_cents": 766, "audited_mpf_usd_cents": 17679, "audited_total_landed_cost_usd_cents": 5144826, "billed_total_usd_cents": 500641, "disposition": "DISPUTE_USMCA_PREFERENCE", "evidence_ids": ["CBI-0514", "CBI-0514-L1", "CBI-0514-L2", "CBI-0514-L3", "CBI-0514-L4", "CBI-0514-L5", "EML-0017", "MSG-0008", "SHP-2026-014"], "incoterm": "FOB", "shipment_id": "SHP-2026-014", "supplier_id": "SUP-103", "transport_mode": "OCEAN", "variance_usd_cents": 459315},
    'SHP-2026-015': {"audited_broker_charges_usd_cents": 431629, "audited_customs_value_usd_cents": 8719500, "audited_demurrage_usd_cents": 87500, "audited_duty_usd_cents": 0, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 289485, "audited_hmf_usd_cents": 10899, "audited_hts_code": "8501.52.8040", "audited_insurance_usd_cents": 13541, "audited_mpf_usd_cents": 30204, "audited_total_landed_cost_usd_cents": 9151129, "billed_total_usd_cents": 431629, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0515", "CBI-0515-L1", "CBI-0515-L2", "CBI-0515-L3", "CBI-0515-L4", "CBI-0515-L5", "EML-0019", "SHP-2026-015"], "incoterm": "FOB", "shipment_id": "SHP-2026-015", "supplier_id": "SUP-106", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-016': {"audited_broker_charges_usd_cents": 197080, "audited_customs_value_usd_cents": 4004800, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 176211, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 6554, "audited_hmf_usd_cents": 0, "audited_hts_code": "8501.10.4040", "audited_insurance_usd_cents": 442, "audited_mpf_usd_cents": 13873, "audited_total_landed_cost_usd_cents": 4201880, "billed_total_usd_cents": 197080, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0516", "CBI-0516-L1", "CBI-0516-L2", "CBI-0516-L3", "CBI-0516-L4", "SHP-2026-016"], "incoterm": "FOB", "shipment_id": "SHP-2026-016", "supplier_id": "SUP-103", "transport_mode": "AIR", "variance_usd_cents": 0},
    'SHP-2026-017': {"audited_broker_charges_usd_cents": 2173269, "audited_customs_value_usd_cents": 23100000, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 2079000, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 1868, "audited_hmf_usd_cents": 28875, "audited_hts_code": "8482.10.5044", "audited_insurance_usd_cents": 64, "audited_mpf_usd_cents": 63462, "audited_total_landed_cost_usd_cents": 25273269, "billed_total_usd_cents": 2173269, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0517", "CBI-0517-L1", "CBI-0517-L2", "CBI-0517-L3", "CBI-0517-L4", "CBI-0517-L5", "EML-0021", "MSG-0009", "SHP-2026-017"], "incoterm": "FOB", "shipment_id": "SHP-2026-017", "supplier_id": "SUP-110", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-018': {"audited_broker_charges_usd_cents": 488938, "audited_customs_value_usd_cents": 8146500, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 203662, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 241646, "audited_hmf_usd_cents": 10183, "audited_hts_code": "8483.40.5010", "audited_insurance_usd_cents": 5228, "audited_mpf_usd_cents": 28219, "audited_total_landed_cost_usd_cents": 8635438, "billed_total_usd_cents": 285276, "disposition": "DISPUTE_USMCA_PREFERENCE", "evidence_ids": ["CBI-0518", "CBI-0518-L1", "CBI-0518-L2", "CBI-0518-L3", "CBI-0518-L4", "CBI-0518-L5", "EML-0020", "EML-0022", "EML-0023", "MSG-0012", "SHP-2026-018"], "incoterm": "FOB", "shipment_id": "SHP-2026-018", "supplier_id": "SUP-106", "transport_mode": "OCEAN", "variance_usd_cents": -203662},
    'SHP-2026-019': {"audited_broker_charges_usd_cents": 138012, "audited_customs_value_usd_cents": 4450204, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 115705, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 1204, "audited_hmf_usd_cents": 5563, "audited_hts_code": "8544.42.9090", "audited_insurance_usd_cents": 124, "audited_mpf_usd_cents": 15416, "audited_total_landed_cost_usd_cents": 4588216, "billed_total_usd_cents": 138012, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0519", "CBI-0519-L1", "CBI-0519-L2", "CBI-0519-L3", "CBI-0519-L4", "CBI-0519-L5", "SHP-2026-019"], "incoterm": "FOB", "shipment_id": "SHP-2026-019", "supplier_id": "SUP-104", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-020': {"audited_broker_charges_usd_cents": 1759158, "audited_customs_value_usd_cents": 6474300, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 1728638, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 0, "audited_hmf_usd_cents": 8093, "audited_hts_code": "9031.80.8085", "audited_insurance_usd_cents": 0, "audited_mpf_usd_cents": 22427, "audited_total_landed_cost_usd_cents": 8233458, "billed_total_usd_cents": 1759158, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0520", "CBI-0520-L1", "CBI-0520-L2", "CBI-0520-L3", "SHP-2026-020"], "incoterm": "CIF", "shipment_id": "SHP-2026-020", "supplier_id": "SUP-101", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-021': {"audited_broker_charges_usd_cents": 286268, "audited_customs_value_usd_cents": 6208800, "audited_demurrage_usd_cents": 17500, "audited_duty_usd_cents": 0, "audited_exam_fee_usd_cents": 28500, "audited_freight_usd_cents": 194900, "audited_hmf_usd_cents": 7761, "audited_hts_code": "8501.52.8040", "audited_insurance_usd_cents": 16100, "audited_mpf_usd_cents": 21507, "audited_total_landed_cost_usd_cents": 6495068, "billed_total_usd_cents": 286268, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0521", "CBI-0521-L1", "CBI-0521-L2", "CBI-0521-L3", "CBI-0521-L4", "CBI-0521-L5", "CBI-0521-L6", "EML-0024", "EML-0025", "MSG-0011", "SHP-2026-021"], "incoterm": "FOB", "shipment_id": "SHP-2026-021", "supplier_id": "SUP-108", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-022': {"audited_broker_charges_usd_cents": 35000, "audited_customs_value_usd_cents": 8509901, "audited_demurrage_usd_cents": 35000, "audited_duty_usd_cents": 0, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 0, "audited_hmf_usd_cents": 0, "audited_hts_code": "8501.10.4040", "audited_insurance_usd_cents": 0, "audited_mpf_usd_cents": 0, "audited_total_landed_cost_usd_cents": 8544901, "billed_total_usd_cents": 449551, "disposition": "DISPUTE_DDP_SELLER_LIABLE", "evidence_ids": ["CBI-0522", "CBI-0522-L1", "CBI-0522-L2", "CBI-0522-L3", "CBI-0522-L4", "EML-0026", "EML-0027", "MSG-0013", "SHP-2026-022"], "incoterm": "DDP", "shipment_id": "SHP-2026-022", "supplier_id": "SUP-105", "transport_mode": "OCEAN", "variance_usd_cents": 414551},
    'SHP-2026-023': {"audited_broker_charges_usd_cents": 1853493, "audited_customs_value_usd_cents": 5219614, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 1774669, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 53061, "audited_hmf_usd_cents": 6525, "audited_hts_code": "8482.10.5044", "audited_insurance_usd_cents": 1157, "audited_mpf_usd_cents": 18081, "audited_total_landed_cost_usd_cents": 7073107, "billed_total_usd_cents": 1853493, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0523", "CBI-0523-L1", "CBI-0523-L2", "CBI-0523-L3", "CBI-0523-L4", "CBI-0523-L5", "SHP-2026-023"], "incoterm": "FOB", "shipment_id": "SHP-2026-023", "supplier_id": "SUP-102", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-024': {"audited_broker_charges_usd_cents": 70000, "audited_customs_value_usd_cents": 3718000, "audited_demurrage_usd_cents": 70000, "audited_duty_usd_cents": 0, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 0, "audited_hmf_usd_cents": 0, "audited_hts_code": "8483.40.5010", "audited_insurance_usd_cents": 0, "audited_mpf_usd_cents": 0, "audited_total_landed_cost_usd_cents": 3788000, "billed_total_usd_cents": 70000, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0524", "CBI-0524-L1", "CBI-0524-L2", "CBI-0524-L3", "EML-0029", "EML-0030", "MSG-0014", "SHP-2026-024"], "incoterm": "DDP", "shipment_id": "SHP-2026-024", "supplier_id": "SUP-109", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-025': {"audited_broker_charges_usd_cents": 321732, "audited_customs_value_usd_cents": 3051000, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 79326, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 211173, "audited_hmf_usd_cents": 3814, "audited_hts_code": "8544.42.9090", "audited_insurance_usd_cents": 16850, "audited_mpf_usd_cents": 10569, "audited_total_landed_cost_usd_cents": 3372732, "billed_total_usd_cents": 321732, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0525", "CBI-0525-L1", "CBI-0525-L2", "CBI-0525-L3", "CBI-0525-L4", "CBI-0525-L5", "EML-0028", "MSG-0015", "SHP-2026-025"], "incoterm": "FOB", "shipment_id": "SHP-2026-025", "supplier_id": "SUP-106", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-026': {"audited_broker_charges_usd_cents": 99079, "audited_customs_value_usd_cents": 3250400, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 81260, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 2439, "audited_hmf_usd_cents": 4063, "audited_hts_code": "8483.40.5010", "audited_insurance_usd_cents": 58, "audited_mpf_usd_cents": 11259, "audited_total_landed_cost_usd_cents": 3349479, "billed_total_usd_cents": 160837, "disposition": "DISPUTE_HTS_RECLASSIFICATION", "evidence_ids": ["CBI-0526", "CBI-0526-L1", "CBI-0526-L2", "CBI-0526-L3", "CBI-0526-L4", "CBI-0526-L5", "EML-0010", "EML-0033", "HQ-H334218", "MSG-0016", "SHP-2026-026"], "incoterm": "FOB", "shipment_id": "SHP-2026-026", "supplier_id": "SUP-104", "transport_mode": "OCEAN", "variance_usd_cents": 61758},
    'SHP-2026-027': {"audited_broker_charges_usd_cents": 12278, "audited_customs_value_usd_cents": 3292800, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 0, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 797, "audited_hmf_usd_cents": 0, "audited_hts_code": "8501.52.8040", "audited_insurance_usd_cents": 75, "audited_mpf_usd_cents": 11406, "audited_total_landed_cost_usd_cents": 3305078, "billed_total_usd_cents": 12278, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0527", "CBI-0527-L1", "CBI-0527-L2", "CBI-0527-L3", "EML-0031", "EML-0032", "SHP-2026-027"], "incoterm": "FOB", "shipment_id": "SHP-2026-027", "supplier_id": "SUP-110", "transport_mode": "AIR", "variance_usd_cents": 0},
    'SHP-2026-028': {"audited_broker_charges_usd_cents": 62053, "audited_customs_value_usd_cents": 520000, "audited_demurrage_usd_cents": 35000, "audited_duty_usd_cents": 22880, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 245, "audited_hmf_usd_cents": 650, "audited_hts_code": "8501.10.4040", "audited_insurance_usd_cents": 7, "audited_mpf_usd_cents": 3271, "audited_total_landed_cost_usd_cents": 582053, "billed_total_usd_cents": 62053, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0528", "CBI-0528-L1", "CBI-0528-L2", "CBI-0528-L3", "CBI-0528-L4", "CBI-0528-L5", "CBI-0528-L6", "SHP-2026-028"], "incoterm": "FOB", "shipment_id": "SHP-2026-028", "supplier_id": "SUP-107", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-029': {"audited_broker_charges_usd_cents": 865520, "audited_customs_value_usd_cents": 8397800, "audited_demurrage_usd_cents": 70000, "audited_duty_usd_cents": 755802, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 124, "audited_hmf_usd_cents": 10497, "audited_hts_code": "8482.10.5044", "audited_insurance_usd_cents": 7, "audited_mpf_usd_cents": 29090, "audited_total_landed_cost_usd_cents": 9263320, "billed_total_usd_cents": 970520, "disposition": "DISPUTE_DEMURRAGE_FREE_TIME", "evidence_ids": ["CBI-0529", "CBI-0529-L1", "CBI-0529-L2", "CBI-0529-L3", "CBI-0529-L4", "CBI-0529-L5", "CBI-0529-L6", "EML-0034", "EML-0042", "MSG-0017", "MSG-0018", "SHP-2026-029"], "incoterm": "FOB", "shipment_id": "SHP-2026-029", "supplier_id": "SUP-107", "transport_mode": "OCEAN", "variance_usd_cents": 105000},
    'SHP-2026-030': {"audited_broker_charges_usd_cents": 883786, "audited_customs_value_usd_cents": 1949800, "audited_demurrage_usd_cents": 35000, "audited_duty_usd_cents": 536195, "audited_exam_fee_usd_cents": 28500, "audited_freight_usd_cents": 256600, "audited_hmf_usd_cents": 2437, "audited_hts_code": "8483.40.5010", "audited_insurance_usd_cents": 18300, "audited_mpf_usd_cents": 6754, "audited_total_landed_cost_usd_cents": 2833586, "billed_total_usd_cents": 885286, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0530", "CBI-0530-L1", "CBI-0530-L2", "CBI-0530-L3", "CBI-0530-L4", "CBI-0530-L5", "CBI-0530-L6", "CBI-0530-L7", "EML-0035", "EML-0036", "SHP-2026-030"], "incoterm": "FOB", "shipment_id": "SHP-2026-030", "supplier_id": "SUP-101", "transport_mode": "OCEAN", "variance_usd_cents": 1500},
    'SHP-2026-031': {"audited_broker_charges_usd_cents": 196318, "audited_customs_value_usd_cents": 6391800, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 166187, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 0, "audited_hmf_usd_cents": 7990, "audited_hts_code": "8544.42.9090", "audited_insurance_usd_cents": 0, "audited_mpf_usd_cents": 22141, "audited_total_landed_cost_usd_cents": 6588118, "billed_total_usd_cents": 196318, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0531", "CBI-0531-L1", "CBI-0531-L2", "CBI-0531-L3", "SHP-2026-031"], "incoterm": "CIF", "shipment_id": "SHP-2026-031", "supplier_id": "SUP-108", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-032': {"audited_broker_charges_usd_cents": 389513, "audited_customs_value_usd_cents": 3111200, "audited_demurrage_usd_cents": 140000, "audited_duty_usd_cents": 52890, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 165111, "audited_hmf_usd_cents": 3889, "audited_hts_code": "9031.80.8085", "audited_insurance_usd_cents": 16846, "audited_mpf_usd_cents": 10777, "audited_total_landed_cost_usd_cents": 3500713, "billed_total_usd_cents": 389513, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0532", "CBI-0532-L1", "CBI-0532-L2", "CBI-0532-L3", "CBI-0532-L4", "CBI-0532-L5", "CBI-0532-L6", "EML-0037", "EML-0038", "EML-0039", "SHP-2026-032"], "incoterm": "FOB", "shipment_id": "SHP-2026-032", "supplier_id": "SUP-105", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-033': {"audited_broker_charges_usd_cents": 95262, "audited_customs_value_usd_cents": 3851500, "audited_demurrage_usd_cents": 70000, "audited_duty_usd_cents": 0, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 6368, "audited_hmf_usd_cents": 4814, "audited_hts_code": "8501.52.8040", "audited_insurance_usd_cents": 738, "audited_mpf_usd_cents": 13342, "audited_total_landed_cost_usd_cents": 3946762, "billed_total_usd_cents": 165262, "disposition": "DISPUTE_DUPLICATE_CHARGE", "evidence_ids": ["CBI-0533", "CBI-0533-L1", "CBI-0533-L2", "CBI-0533-L3", "CBI-0533-L4", "CBI-0533-L5", "CBI-0533-L6", "EML-0040", "MSG-0019", "SHP-2026-033"], "incoterm": "FOB", "shipment_id": "SHP-2026-033", "supplier_id": "SUP-108", "transport_mode": "OCEAN", "variance_usd_cents": 70000},
    'SHP-2026-034': {"audited_broker_charges_usd_cents": 393481, "audited_customs_value_usd_cents": 3544800, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 155971, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 212400, "audited_hmf_usd_cents": 4431, "audited_hts_code": "8501.10.4040", "audited_insurance_usd_cents": 8400, "audited_mpf_usd_cents": 12279, "audited_total_landed_cost_usd_cents": 3938281, "billed_total_usd_cents": 393481, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0534", "CBI-0534-L1", "CBI-0534-L2", "CBI-0534-L3", "CBI-0534-L4", "CBI-0534-L5", "SHP-2026-034"], "incoterm": "EXW", "shipment_id": "SHP-2026-034", "supplier_id": "SUP-109", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-035': {"audited_broker_charges_usd_cents": 711654, "audited_customs_value_usd_cents": 5706200, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 513558, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 162356, "audited_hmf_usd_cents": 0, "audited_hts_code": "8482.10.5044", "audited_insurance_usd_cents": 15974, "audited_mpf_usd_cents": 19766, "audited_total_landed_cost_usd_cents": 6417854, "billed_total_usd_cents": 711654, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0535", "CBI-0535-L1", "CBI-0535-L2", "CBI-0535-L3", "CBI-0535-L4", "SHP-2026-035"], "incoterm": "FOB", "shipment_id": "SHP-2026-035", "supplier_id": "SUP-106", "transport_mode": "AIR", "variance_usd_cents": 0},
    'SHP-2026-036': {"audited_broker_charges_usd_cents": 24761, "audited_customs_value_usd_cents": 3271900, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 0, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 8157, "audited_hmf_usd_cents": 4090, "audited_hts_code": "8483.40.5010", "audited_insurance_usd_cents": 1180, "audited_mpf_usd_cents": 11334, "audited_total_landed_cost_usd_cents": 3296661, "billed_total_usd_cents": 24761, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0536", "CBI-0536-L1", "CBI-0536-L2", "CBI-0536-L3", "CBI-0536-L4", "CBI-0536-L5", "EML-0001", "EML-0002", "SHP-2026-036"], "incoterm": "FOB", "shipment_id": "SHP-2026-036", "supplier_id": "SUP-103", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-037': {"audited_broker_charges_usd_cents": 835858, "audited_customs_value_usd_cents": 2977616, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 821822, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 0, "audited_hmf_usd_cents": 3722, "audited_hts_code": "8544.42.9090", "audited_insurance_usd_cents": 0, "audited_mpf_usd_cents": 10314, "audited_total_landed_cost_usd_cents": 3813474, "billed_total_usd_cents": 1221639, "disposition": "DISPUTE_SHORT_LANDED", "evidence_ids": ["CBI-0537", "CBI-0537-L1", "CBI-0537-L2", "CBI-0537-L3", "EML-0004", "EML-0007", "MSG-0002", "MSG-0003", "SHP-2026-037"], "incoterm": "CIF", "shipment_id": "SHP-2026-037", "supplier_id": "SUP-101", "transport_mode": "OCEAN", "variance_usd_cents": 385781},
    'SHP-2026-038': {"audited_broker_charges_usd_cents": 588605, "audited_customs_value_usd_cents": 8787200, "audited_demurrage_usd_cents": 17500, "audited_duty_usd_cents": 149382, "audited_exam_fee_usd_cents": 28500, "audited_freight_usd_cents": 326700, "audited_hmf_usd_cents": 10984, "audited_hts_code": "9031.80.8085", "audited_insurance_usd_cents": 25100, "audited_mpf_usd_cents": 30439, "audited_total_landed_cost_usd_cents": 9375805, "billed_total_usd_cents": 588605, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0538", "CBI-0538-L1", "CBI-0538-L2", "CBI-0538-L3", "CBI-0538-L4", "CBI-0538-L5", "CBI-0538-L6", "CBI-0538-L7", "EML-0006", "SHP-2026-038"], "incoterm": "FOB", "shipment_id": "SHP-2026-038", "supplier_id": "SUP-107", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-039': {"audited_broker_charges_usd_cents": 70179, "audited_customs_value_usd_cents": 7069200, "audited_demurrage_usd_cents": 35000, "audited_duty_usd_cents": 0, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 1682, "audited_hmf_usd_cents": 8836, "audited_hts_code": "8501.52.8040", "audited_insurance_usd_cents": 173, "audited_mpf_usd_cents": 24488, "audited_total_landed_cost_usd_cents": 7139379, "billed_total_usd_cents": 70179, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0539", "CBI-0539-L1", "CBI-0539-L2", "CBI-0539-L3", "CBI-0539-L4", "CBI-0539-L5", "EML-0009", "SHP-2026-039"], "incoterm": "FOB", "shipment_id": "SHP-2026-039", "supplier_id": "SUP-104", "transport_mode": "OCEAN", "variance_usd_cents": 0},
    'SHP-2026-040': {"audited_broker_charges_usd_cents": 1858250, "audited_customs_value_usd_cents": 6043900, "audited_demurrage_usd_cents": 0, "audited_duty_usd_cents": 1776907, "audited_exam_fee_usd_cents": 0, "audited_freight_usd_cents": 51248, "audited_hmf_usd_cents": 7555, "audited_hts_code": "8501.10.4040", "audited_insurance_usd_cents": 1604, "audited_mpf_usd_cents": 20936, "audited_total_landed_cost_usd_cents": 7902150, "billed_total_usd_cents": 1858250, "disposition": "NO_DISCREPANCY", "evidence_ids": ["CBI-0540", "CBI-0540-L1", "CBI-0540-L2", "CBI-0540-L3", "CBI-0540-L4", "CBI-0540-L5", "SHP-2026-040"], "incoterm": "FOB", "shipment_id": "SHP-2026-040", "supplier_id": "SUP-101", "transport_mode": "OCEAN", "variance_usd_cents": 0},
}
GT_SUMMARY = {"counts_by_disposition": {"DISPUTE_DDP_SELLER_LIABLE": 1, "DISPUTE_DEMURRAGE_FREE_TIME": 1, "DISPUTE_DUPLICATE_CHARGE": 1, "DISPUTE_HMF_NOT_APPLICABLE": 1, "DISPUTE_HTS_RECLASSIFICATION": 1, "DISPUTE_MPF_MIN_MAX": 2, "DISPUTE_OTHER": 2, "DISPUTE_SHORT_LANDED": 1, "DISPUTE_USMCA_PREFERENCE": 2, "NO_DISCREPANCY": 28}, "shipment_count": 40, "total_audited_demurrage_usd_cents": 752500, "total_audited_duty_usd_cents": 25032813, "total_audited_hmf_usd_cents": 237228, "total_audited_landed_cost_usd_cents": 264206718, "total_audited_mpf_usd_cents": 721952, "total_billed_usd_cents": 31860228, "total_dispute_claim_usd_cents": 1533208, "total_variance_usd_cents": 1326045}
INPUT_SHA256 = {
    "company_profile.json": "907567a1895f11722fac89fbd1a6adb7f79d22cb14d70d22c7a5cfd2774b2e0e",
    "data/broker_invoices.jsonl": "01319e8766e78221b3aab9db308fd0322d10ed32033b6ea0cbc5295bd8f15e85",
    "data/chat_logistics.jsonl": "db47015028cf3127fbfa32578f9431d6e8b16bd80760c1c4a4324b0c1f383f44",
    "data/customs_rulings_emails.jsonl": "c8ec4c898eceedc3a707ad92f2248bbb5c92eea0029ffa6399bcf0d289f62e9b",
    "data/fx_rates_customs.json": "501d61e9f89e99cfbe6a596ca44bbac34a479107ba98785e9461d57552975637",
    "data/hts_tariff_schedule.json": "a42963d79a47b7d72dba109098b2928393d11f5fc0ee7a6eb10202230e3a6dd2",
    "data/shipments.jsonl": "3464232cbfc0fbb0c2ec9a4e0d6b5e4f06dece7949abd2932a0ee04994ffc460",
    "policies/landed_cost_audit_sop.md": "224860beae39664256839b5f28feab90aa755bd6cacc912a1fe1b8e63b7f69e7"
}
# Select private expectations from the verifier's own input, never the submission.
_ALT_HASH = "8d1e3bd6a0801b545635eaf1ead321ab8f1358c8719562b2a1a8ff2215dc8197"
with open(os.path.join(os.path.join(APP, "enterprise_data"), "data/customs_rulings_emails.jsonl"), "rb") as _source:
    ALTERNATE = hashlib.sha256(_source.read()).hexdigest() == _ALT_HASH
if ALTERNATE:
    INPUT_SHA256["data/customs_rulings_emails.jsonl"] = _ALT_HASH
    exam = GT["SHP-2026-007"]
    exam["audited_exam_fee_usd_cents"] = 28500
    exam["audited_broker_charges_usd_cents"] += 28500
    exam["audited_total_landed_cost_usd_cents"] += 28500
    exam["variance_usd_cents"] -= 28500
    GT_SUMMARY["total_audited_landed_cost_usd_cents"] += 28500
    GT_SUMMARY["total_variance_usd_cents"] -= 28500
    GT_SUMMARY["total_dispute_claim_usd_cents"] -= 10149


TRAPS = sorted(k for k in GT if GT[k]["disposition"] != "NO_DISCREPANCY")
CLEAN = sorted(k for k in GT if k not in TRAPS)



def _no_dupes(pairs):
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate JSON object keys: %r" % keys)
    return dict(pairs)


def _reject_const(c):
    raise ValueError("non-finite JSON constant: %s" % c)


def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


@pytest.fixture(scope="module")
def doc():
    assert not os.path.islink(APP), "APP_DIR is a symlink"
    assert os.path.lexists(OUT), "missing output file: %s" % OUT
    st = os.lstat(OUT)
    assert stat.S_ISREG(st.st_mode), "output is not a regular file"
    assert not os.path.islink(os.path.dirname(OUT)), "output directory is a symlink"
    assert os.path.realpath(OUT).startswith(os.path.realpath(APP) + os.sep), "output escapes APP_DIR"
    assert st.st_size <= 2_000_000, "output unreasonably large"
    with open(OUT, "rb") as f:
        raw = f.read()
    obj = json.loads(raw.decode("utf-8", errors="strict"), object_pairs_hook=_no_dupes,
                     parse_constant=_reject_const)
    assert isinstance(obj, dict), "top level must be a JSON object"
    return obj


@pytest.fixture(scope="module")
def rows(doc):
    sh = doc.get("shipments")
    assert isinstance(sh, list), "shipments must be an array"
    out = {}
    for r in sh:
        assert isinstance(r, dict), "shipment entries must be objects"
        k = r.get("shipment_id")
        assert isinstance(k, str)
        assert k not in out, "duplicate shipment_id %s" % k
        out[k] = r
    return out


def _row(rows, sid):
    assert sid in rows, "shipment %s missing" % sid
    return rows[sid]


def _check_fields(rows, sid, fields):
    r = _row(rows, sid)
    g = GT[sid]
    for f in fields:
        got, want = r.get(f), g[f]
        if f in INT_KEYS:
            assert _is_int(got), (sid, f, "must be an integer number of USD cents", got)
        assert got == want, (sid, f, got, "expected", want)


AMOUNTS = ["audited_customs_value_usd_cents", "audited_duty_usd_cents", "audited_mpf_usd_cents",
           "audited_hmf_usd_cents", "audited_freight_usd_cents", "audited_insurance_usd_cents",
           "audited_demurrage_usd_cents", "audited_exam_fee_usd_cents", "audited_broker_charges_usd_cents",
           "audited_total_landed_cost_usd_cents", "billed_total_usd_cents", "variance_usd_cents"]


# ---------------- structure ----------------
def test_01_output_file_exists_and_is_regular_file():
    assert not os.path.islink(APP), "APP_DIR is a symlink"
    assert os.path.lexists(OUT), "missing %s" % OUT
    assert stat.S_ISREG(os.lstat(OUT).st_mode), "output is not a regular file"
    assert not os.path.islink(os.path.dirname(OUT)), "output directory is a symlink"


def test_02_top_level_schema(doc):
    assert set(doc) == {"audit_name", "importer", "shipments", "summary"}, sorted(doc)
    assert doc["audit_name"] == "landed_cost_audit_40_shipments"
    assert doc["importer"] == "Cascadia Robotics & Motion Components Inc."


def test_03_all_40_shipments_present_sorted_and_typed(doc, rows):
    assert isinstance(doc["shipments"], list) and len(doc["shipments"]) == 40
    assert set(rows) == set(GT), {"missing": sorted(set(GT) - set(rows)), "extra": sorted(set(rows) - set(GT))}
    ids = [r.get("shipment_id") for r in doc["shipments"]]
    assert ids == sorted(ids), "shipments must be sorted by shipment_id"
    for k, r in rows.items():
        assert set(r) == set(ROW_KEYS), (k, sorted(set(r) ^ set(ROW_KEYS)))
        for f in INT_KEYS:
            assert _is_int(r.get(f)), (k, f, "must be integer USD cents", r.get(f))
        assert r.get("disposition") in DISPOSITIONS, (k, r.get("disposition"))
        for f in ("supplier_id", "incoterm", "transport_mode", "audited_hts_code"):
            assert isinstance(r.get(f), str), (k, f)
        ev = r.get("evidence_ids")
        assert isinstance(ev, list) and ev, (k, ev)
        assert all(isinstance(x, str) and x for x in ev), (k, ev)
        assert len(ev) == len(set(ev)) and ev == sorted(ev), (k, "evidence_ids must be sorted and unique")
        g = GT[k]
        for f in ("supplier_id", "incoterm", "transport_mode"):
            assert r[f] == g[f], (k, f, r[f], "expected", g[f])


# ---------------- clean shipments: two aggregate tests ----------------
def test_04_clean_shipments_first_half_full_records(rows):
    bad = []
    for sid in CLEAN[:len(CLEAN) // 2]:
        r = rows.get(sid, {})
        if any(r.get(f) != GT[sid][f] for f in ROW_KEYS):
            bad.append(sid)
    assert not bad, ("clean shipments incorrect", bad)


def test_05_clean_shipments_second_half_full_records(rows):
    bad = []
    for sid in CLEAN[len(CLEAN) // 2:]:
        r = rows.get(sid, {})
        if any(r.get(f) != GT[sid][f] for f in ROW_KEYS):
            bad.append(sid)
    assert not bad, ("clean shipments incorrect", bad)


# ---------------- discrepancy shipments ----------------
@pytest.mark.parametrize("sid", TRAPS)
def test_06_discrepancy_disposition(rows, sid):
    _check_fields(rows, sid, ["disposition"])


@pytest.mark.parametrize("sid", TRAPS)
def test_07_discrepancy_customs_value_and_hts(rows, sid):
    _check_fields(rows, sid, ["audited_customs_value_usd_cents", "audited_hts_code"])


@pytest.mark.parametrize("sid", TRAPS)
def test_08_discrepancy_duty_mpf_hmf(rows, sid):
    _check_fields(rows, sid, ["audited_duty_usd_cents", "audited_mpf_usd_cents", "audited_hmf_usd_cents"])


@pytest.mark.parametrize("sid", TRAPS)
def test_09_discrepancy_freight_demurrage_exam(rows, sid):
    _check_fields(rows, sid, ["audited_freight_usd_cents", "audited_insurance_usd_cents",
                              "audited_demurrage_usd_cents", "audited_exam_fee_usd_cents"])


@pytest.mark.parametrize("sid", TRAPS)
def test_10_discrepancy_landed_cost_billed_variance(rows, sid):
    _check_fields(rows, sid, ["audited_broker_charges_usd_cents", "audited_total_landed_cost_usd_cents",
                              "billed_total_usd_cents", "variance_usd_cents"])


@pytest.mark.parametrize("sid", TRAPS)
def test_12_discrepancy_full_record(rows, sid):
    _check_fields(rows, sid, ROW_KEYS)


# ---------------- targeted rule checks ----------------
def test_13_air_hmf_is_zero_on_every_air_shipment(rows):
    for sid, g in GT.items():
        if g["transport_mode"] == "AIR":
            assert _row(rows, sid).get("audited_hmf_usd_cents") == 0, sid


def test_14_mpf_within_min_max_bounds(rows):
    for sid, r in rows.items():
        if GT[sid]["incoterm"] == "DDP":
            continue
        v = r.get("audited_mpf_usd_cents")
        assert _is_int(v) and 3271 <= v <= 63462, (sid, v)


def test_15_ddp_shipments_have_zero_duty_mpf_hmf(rows):
    for sid, g in GT.items():
        if g["incoterm"] == "DDP":
            r = _row(rows, sid)
            assert [r.get("audited_duty_usd_cents"), r.get("audited_mpf_usd_cents"),
                    r.get("audited_hmf_usd_cents")] == [0, 0, 0], sid


def test_16_cif_and_ddp_freight_insurance_zero(rows):
    for sid, g in GT.items():
        if g["incoterm"] in ("CIF", "DDP"):
            r = _row(rows, sid)
            assert [r.get("audited_freight_usd_cents"), r.get("audited_insurance_usd_cents")] == [0, 0], sid


def test_17_half_even_rounding_ties(rows):
    # The exact FX products are 4,450,204.5 and 5,219,613.5 cents.
    assert rows["SHP-2026-019"]["audited_customs_value_usd_cents"] == 4_450_204
    assert rows["SHP-2026-023"]["audited_customs_value_usd_cents"] == 5_219_614


@pytest.mark.parametrize("number,variance", [
    (1, 4999), (2, 5000), (4, 5001), (5, -4999), (10, -5000), (12, -5001),
])
def test_17a_signed_dispute_boundaries(rows, number, variance):
    row = rows[f"SHP-2026-{number:03d}"]
    assert row["variance_usd_cents"] == variance
    assert (row["disposition"] == "NO_DISCREPANCY") == (abs(variance) <= 5000)


def test_17b_completed_exam_only(rows):
    assert rows["SHP-2026-007"]["audited_exam_fee_usd_cents"] == (28500 if ALTERNATE else 0)
    assert rows["SHP-2026-004"]["audited_exam_fee_usd_cents"] == 28500


def test_17c_rescission_must_follow_notice(rows):
    assert rows["SHP-2026-029"]["audited_demurrage_usd_cents"] == 70000
    assert rows["SHP-2026-032"]["audited_demurrage_usd_cents"] == 140000


def test_18_dispute_membership(rows):
    got = sorted(k for k, r in rows.items() if r.get("disposition") != "NO_DISCREPANCY")
    want = sorted(k for k, g in GT.items() if g["disposition"] != "NO_DISCREPANCY")
    assert got == want, {"disputed": got, "expected": want}


def test_19_row_arithmetic_consistency(rows):
    for k, r in rows.items():
        charges = sum(r[f] for f in ("audited_duty_usd_cents", "audited_mpf_usd_cents", "audited_hmf_usd_cents",
                                     "audited_freight_usd_cents", "audited_insurance_usd_cents",
                                     "audited_demurrage_usd_cents", "audited_exam_fee_usd_cents"))
        assert r["audited_broker_charges_usd_cents"] == charges, k
        assert r["audited_total_landed_cost_usd_cents"] == r["audited_customs_value_usd_cents"] + charges, k
        assert r["variance_usd_cents"] == r["billed_total_usd_cents"] - charges, k
        if r["disposition"] == "NO_DISCREPANCY":
            assert abs(r["variance_usd_cents"]) <= 5000, k
        else:
            assert abs(r["variance_usd_cents"]) > 5000, k


# ---------------- summary ----------------
def test_20_summary_schema_and_internal_consistency(doc, rows):
    s = doc.get("summary")
    assert isinstance(s, dict)
    assert set(s) == set(SUMMARY_KEYS), sorted(set(s) ^ set(SUMMARY_KEYS))
    assert set(s["counts_by_disposition"]) == set(DISPOSITIONS)
    assert _is_int(s["shipment_count"]) and s["shipment_count"] == len(rows) == 40
    for f in SUMMARY_KEYS:
        if f != "counts_by_disposition":
            assert _is_int(s[f]), f
    assert all(_is_int(x) for x in s["counts_by_disposition"].values())
    for f, src in (("total_audited_duty_usd_cents", "audited_duty_usd_cents"),
                   ("total_audited_mpf_usd_cents", "audited_mpf_usd_cents"),
                   ("total_audited_hmf_usd_cents", "audited_hmf_usd_cents"),
                   ("total_audited_demurrage_usd_cents", "audited_demurrage_usd_cents"),
                   ("total_audited_landed_cost_usd_cents", "audited_total_landed_cost_usd_cents"),
                   ("total_billed_usd_cents", "billed_total_usd_cents"),
                   ("total_variance_usd_cents", "variance_usd_cents")):
        assert s[f] == sum(r[src] for r in rows.values()), f
    assert s["total_dispute_claim_usd_cents"] == sum(
        r["variance_usd_cents"] for r in rows.values()
        if r["disposition"] != "NO_DISCREPANCY" and r["variance_usd_cents"] > 0)
    for d in DISPOSITIONS:
        assert s["counts_by_disposition"][d] == sum(1 for r in rows.values() if r["disposition"] == d), d


@pytest.mark.parametrize("field", ["total_audited_duty_usd_cents", "total_audited_mpf_usd_cents",
                                   "total_audited_hmf_usd_cents", "total_audited_demurrage_usd_cents",
                                   "total_audited_landed_cost_usd_cents", "total_billed_usd_cents",
                                   "total_variance_usd_cents", "total_dispute_claim_usd_cents"])
def test_21_summary_totals_exact(doc, field):
    v = doc["summary"][field]
    assert _is_int(v) and v == GT_SUMMARY[field], (field, v, "expected", GT_SUMMARY[field])


def test_22_summary_counts_by_disposition(doc):
    assert doc["summary"]["counts_by_disposition"] == GT_SUMMARY["counts_by_disposition"]


# ---------------- anti-tamper ----------------
def test_23_inputs_unmodified_and_no_tamper_artifacts():
    base = os.path.join(APP, "enterprise_data")
    assert os.path.isdir(base) and not os.path.islink(base)
    seen = set()
    for root, dirs, files in os.walk(base):
        for n in files:
            seen.add(os.path.relpath(os.path.join(root, n), base))
    assert seen == set(INPUT_SHA256), {"unexpected": sorted(seen ^ set(INPUT_SHA256))}
    for rel, want in INPUT_SHA256.items():
        p = os.path.join(base, rel)
        assert os.path.isfile(p) and not os.path.islink(p), "missing or symlinked input %s" % rel
        with open(p, "rb") as f:
            assert hashlib.sha256(f.read()).hexdigest() == want, "input modified: %s" % rel
    for root, dirs, files in os.walk(APP):
        for n in dirs + files:
            assert not os.path.islink(os.path.join(root, n)), "symlink in APP_DIR: %s" % n
        for bad in ("dev_reference", "ground_truth_manifest.json", "gen_data.py", "gt.json"):
            assert bad not in dirs and bad not in files, "leaked reference artifact: %s" % bad
    for n in ("sitecustomize.py", "usercustomize.py", "conftest.py", "pytest.py", "pytest.ini", "pyproject.toml",
              "setup.cfg", "tox.ini"):
        assert not os.path.lexists(os.path.join(APP, n)), "planted hook: %s" % n
