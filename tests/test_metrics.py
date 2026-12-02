def test_metrics_endpoint_records_requests(client):
    client.get("/health")
    body = client.get("/metrics").text
    assert "http_requests_total" in body
    assert 'path="/health"' in body