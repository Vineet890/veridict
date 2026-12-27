from packages.data.sec_edgar import extract_risk_factors

HTML = """
<html><body>
<p>Item 1A. Risk Factors ......... 12</p>
<p>Item 1B. Unresolved Staff Comments ......... 30</p>
<h1>Item 1A. Risk Factors</h1>
<p>The Company faces significant supply chain concentration risk in Asia.</p>
<p>Sanctions or embargoes could materially adversely affect manufacturing.</p>
<h1>Item 1B. Unresolved Staff Comments</h1>
<p>None.</p>
</body></html>
"""


def test_extracts_body_not_table_of_contents():
    text = extract_risk_factors(HTML)
    assert "supply chain concentration" in text
    assert "None." not in text


def test_returns_empty_when_section_absent():
    assert extract_risk_factors("<html><body><p>Hello</p></body></html>") == ""


def test_extracts_split_inline_heading_msft_case():
    """Regression: MSFT 10-K split 'ITEM 1A. RIS\\nK FACTORS' across tags/newlines."""
    msft_like = """
    <html><body>
    <p>Item 1A. Risk Factors 14</p>
    <p>Item 1B. Unresolved Staff Comments 32</p>
    <h2>ITEM 1A. RIS\n<span>K</span> FACTORS</h2>
    <p>Cloud infrastructure and AI supply constraints could materially impact revenue.</p>
    <p>Cybersecurity incidents affecting enterprise software could lead to regulatory penalties.</p>
    <h2>Item 1B. Unresolved Staff Comments</h2>
    <p>None.</p>
    </body></html>
    """
    text = extract_risk_factors(msft_like)
    assert "Cloud infrastructure and AI supply constraints" in text
    assert "None." not in text


def test_meta_cap_accepts_large_financial_submissions_jpm_case(monkeypatch):
    """Regression: JPM submissions/*.json is 4.64 MB (> old 2 MB cap)."""
    import json

    from packages.data import sec_edgar

    assert sec_edgar._MAX_META_BYTES >= 4_641_228

    filler = "x" * 4_700_000
    payload = {
        "name": "JPMORGAN CHASE & CO",
        "padding": filler,
        "filings": {
            "recent": {
                "form": ["10-K"],
                "accessionNumber": ["0000019617-26-000001"],
                "primaryDocument": ["jpm-20251231.htm"],
                "filingDate": ["2026-02-15"],
            }
        },
    }
    raw_meta = json.dumps(payload).encode("utf-8")
    assert len(raw_meta) > 4_600_000
    raw_html = b"<html><body><h1>Item 1A. Risk Factors</h1><p>Credit risk.</p></body></html>"

    def _fake_fetch(url, *, allowed_hosts, headers=None, timeout_seconds=45.0, max_bytes=0, max_redirects=3):
        body = raw_meta if "submissions" in url else raw_html
        if len(body) > max_bytes:
            raise ValueError(f"Response body exceeded limit {max_bytes} bytes")
        return body, "application/json", url

    monkeypatch.setenv("SEC_USER_AGENT", "VERIDICT-Test test@example.com")
    monkeypatch.setattr(sec_edgar, "fetch_allowlisted_bytes", _fake_fetch)
    monkeypatch.setattr(sec_edgar, "_throttle_sec_request", lambda: None)

    result = sec_edgar.SecEdgarProvider().fetch_latest_10k("19617")
    assert result["accession"] == "0000019617-26-000001"
    assert "Credit risk." in result["html"]