"""Evidence processing, conflict detection, missing-info analysis, and NetworkX graph package."""

from evidence.conflict_detector import DetectedConflict, detect_conflicts
from evidence.extractor import ExtractedEvidence, extract_evidence, lookup_source
from evidence.graph import build_decision_graph, graph_to_json
from evidence.missing_info import MissingFieldInfo, analyze_missing_information

__all__ = [
    "DetectedConflict",
    "ExtractedEvidence",
    "MissingFieldInfo",
    "analyze_missing_information",
    "build_decision_graph",
    "detect_conflicts",
    "extract_evidence",
    "graph_to_json",
    "lookup_source",
]
