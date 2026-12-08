from app import answers, evaluation, ingest


def test_parse_citations_formats_and_bounds():
    text = "Indexes help [1]. Vectors too [2][3]. Both [1, 3]. Range [2-3]. Bogus [9] and [0]."
    assert answers.parse_citations(text, 3) == [1, 2, 3]
    assert answers.parse_citations("No citations here.", 3) == []
    assert answers.parse_citations("Only [2].", 1) == []


def test_build_prompt_numbers_passages():
    hits = [
        {"document_title": "A", "page_start": 1, "page_end": 1, "content": "alpha"},
        {"document_title": "B", "page_start": 2, "page_end": 3, "content": "beta"},
    ]
    prompt = answers.build_prompt("q?", hits)
    assert "[1] A (page 1)\nalpha" in prompt
    assert "[2] B (page 2-3)\nbeta" in prompt
    assert prompt.rstrip().endswith("Answer with citations:")


def test_chunking_sizes_pages_and_overlap():
    sentence = "This sentence is about database indexing and retrieval. "
    pages = [(1, sentence * 30), (2, "Second page talks about vectors. " * 30)]
    chunks = ingest.chunk_pages(pages)
    assert len(chunks) > 2
    assert all(len(c["content"]) <= ingest.CHUNK_CHARS for c in chunks)
    assert [c["chunk_index"] for c in chunks] == list(range(len(chunks)))
    assert chunks[0]["page_start"] == 1 and chunks[-1]["page_end"] == 2
    assert any(c["page_start"] == 1 and c["page_end"] == 2 for c in chunks)
    # consecutive chunks share overlapping text
    assert chunks[1]["content"].split(". ")[0] in chunks[0]["content"]


def test_chunking_splits_very_long_sentence():
    chunks = ingest.chunk_pages([(1, "word " * 1000)])
    assert all(0 < len(c["content"]) <= ingest.CHUNK_CHARS for c in chunks)


def test_extract_text_pages_and_cleanup():
    pages = ingest.extract_pages("notes.md", "Page one\x00 text.\fPage   two.\f\f".encode())
    assert pages == [(1, "Page one text."), (2, "Page two.")]


def test_extract_rejects_unknown_type():
    try:
        ingest.extract_pages("x.docx", b"data")
    except ingest.IngestError as exc:
        assert "Unsupported" in str(exc)
    else:
        raise AssertionError("expected IngestError")


def test_metrics():
    labels = {10: 3, 20: 1}
    m = evaluation.score([10, 30, 20], labels, k=3, min_grade=1)
    assert m["recall"] == 1.0 and m["mrr"] == 1.0
    assert 0.9 < m["ndcg"] <= 1.0
    m = evaluation.score([30, 20], labels, k=2, min_grade=2)
    assert m["recall"] == 0.0 and m["mrr"] == 0.0
    assert evaluation.score([20], labels, k=1, min_grade=1)["mrr"] == 1.0
