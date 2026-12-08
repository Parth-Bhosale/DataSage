"""Citation-grounded answers: prompt construction, citation parsing, storage."""

from __future__ import annotations

import re

SYSTEM_PROMPT = """You are DataSage, a research assistant that answers strictly from the numbered passages provided.

Rules:
- Use only facts stated in the passages. Do not use outside knowledge.
- After every sentence that uses a passage, cite it with its number in square brackets, e.g. [1] or [1][3].
- Cite only passage numbers that exist in the list.
- If the passages do not contain the answer, say so plainly and cite nothing.
- Be concise: at most about 150 words. Plain text, no headings."""

MAX_PASSAGE_CHARS = 2000


def build_prompt(question: str, hits: list[dict]) -> str:
    blocks = []
    for n, hit in enumerate(hits, start=1):
        pages = hit.get("page_start")
        if hit.get("page_end") and hit.get("page_end") != pages:
            pages = f"{pages}-{hit['page_end']}"
        content = (hit.get("content") or "")[:MAX_PASSAGE_CHARS]
        blocks.append(f"[{n}] {hit.get('document_title') or 'Untitled'} (page {pages})\n{content}")
    return "Passages:\n\n" + "\n\n".join(blocks) + f"\n\nQuestion: {question}\n\nAnswer with citations:"


_CITATION_GROUP = re.compile(r"\[(\s*\d+\s*(?:[,;–-]\s*\d+\s*)*)\]")


def parse_citations(text: str, passage_count: int) -> list[int]:
    """Passage numbers cited in the answer, in order of first use.

    Accepts [1], [1][2], [1, 2] and ranges like [1-3]; ignores numbers
    outside 1..passage_count.
    """
    seen: list[int] = []
    for group in _CITATION_GROUP.findall(text):
        for part in re.split(r"[,;]", group):
            bounds = [int(x) for x in re.findall(r"\d+", part)]
            numbers = range(bounds[0], bounds[-1] + 1) if len(bounds) == 2 and bounds[0] <= bounds[1] else bounds
            for n in numbers:
                if 1 <= n <= passage_count and n not in seen:
                    seen.append(n)
    return seen


def save_answer(conn, run_id: int, text: str, model_name: str, hits: list[dict], cited: list[int]) -> dict:
    """Insert generated_answer and one answer_citation per cited passage.

    citation_no is the number used in the answer text, so [2] in the text
    is answer_citation(citation_no=2), pointing at that passage's chunk.
    """
    answer_id = conn.execute(
        "INSERT INTO datasage.generated_answer (run_id, answer_text, model_name) VALUES (%s, %s, %s) RETURNING answer_id",
        (run_id, text, model_name),
    ).fetchone()["answer_id"]
    citations = [{"citation_no": n, "chunk_id": hits[n - 1]["chunk_id"],
                  "document_title": hits[n - 1].get("document_title"), "page_start": hits[n - 1].get("page_start")}
                 for n in cited]
    if citations:
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO datasage.answer_citation (answer_id, citation_no, chunk_id) VALUES (%s, %s, %s)",
                [(answer_id, c["citation_no"], c["chunk_id"]) for c in citations],
            )
    return {"answer_id": answer_id, "citations": citations}
