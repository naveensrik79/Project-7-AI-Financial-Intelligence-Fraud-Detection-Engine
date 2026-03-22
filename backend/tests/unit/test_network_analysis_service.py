from app.services.network_analysis_service import analyze_clusters


def test_analyze_clusters_marks_suspicious_ring_cluster() -> None:
    nodes = [
        {"id": "A", "risk_score": 0.92},
        {"id": "B", "risk_score": 0.81},
        {"id": "C", "risk_score": 0.75},
    ]
    edges = [
        {"source": "A", "target": "B", "weight": 5, "amount_sum": 50000},
        {"source": "B", "target": "A", "weight": 4, "amount_sum": 41000},
        {"source": "B", "target": "C", "weight": 3, "amount_sum": 25000},
        {"source": "C", "target": "B", "weight": 2, "amount_sum": 17000},
        {"source": "A", "target": "C", "weight": 2, "amount_sum": 14000},
    ]
    clusters = analyze_clusters(nodes, edges)
    assert len(clusters) == 1
    c = clusters[0]
    assert c["is_suspicious"] is True
    assert c["ring_edge_count"] >= 1
    assert c["cluster_score"] > 0.5


def test_analyze_clusters_handles_disconnected_graph() -> None:
    nodes = [
        {"id": "A", "risk_score": 0.1},
        {"id": "B", "risk_score": 0.2},
        {"id": "X", "risk_score": 0.95},
    ]
    edges = [{"source": "A", "target": "B", "weight": 1, "amount_sum": 50}]
    clusters = analyze_clusters(nodes, edges)
    assert len(clusters) == 2
    sizes = sorted([c["node_count"] for c in clusters], reverse=True)
    assert sizes == [2, 1]

