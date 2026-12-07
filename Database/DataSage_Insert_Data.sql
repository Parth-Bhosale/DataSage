
BEGIN;
SET LOCAL search_path = datasage, public;

INSERT INTO user_account (user_id, email, display_name, role) VALUES
(1, 'alex@example.org', 'Alex Chen', 'admin'),
(2, 'sam@example.org', 'Sam Patel', 'researcher'),
(3, 'jordan@example.org', 'Jordan Lee', 'researcher');

INSERT INTO collection (collection_id, created_by_user_id, name, description) VALUES
(1, 1, 'Database Systems', 'Sample passages about PostgreSQL and retrieval.'),
(2, 2, 'Machine Learning', 'Reserved for future documents.'),
(3, 3, 'Research Methods', 'Reserved for future documents.');

INSERT INTO document (document_id, collection_id, uploaded_by_user_id, title, source_url, license) VALUES
(1, 1, 1, 'Database Indexing Notes', 'https://example.org/indexing', 'Demo text'),
(2, 1, 2, 'Semantic Search Notes', 'https://example.org/semantic-search', 'Demo text'),
(3, 1, 3, 'Hybrid Retrieval Notes', 'https://example.org/hybrid-retrieval', 'Demo text');

INSERT INTO document_version (version_id, document_id, version_no, checksum, parse_status) VALUES
(1, 1, 1, 'demo-checksum-001', 'parsed'),
(2, 2, 1, 'demo-checksum-002', 'parsed'),
(3, 3, 1, 'demo-checksum-003', 'parsed');

INSERT INTO document_chunk (chunk_id, version_id, chunk_index, content, page_start, page_end, embedding) VALUES
(1, 1, 0, 'Database indexes speed up retrieval by reducing the rows examined. PostgreSQL GIN indexes support full-text search over a tsvector column. Index maintenance adds storage and write overhead.', 1, 1,
 (ARRAY[0.9,0.1,0.0]::real[] || array_fill(0::real, ARRAY[381]))::vector),
(2, 2, 0, 'Semantic search retrieves passages by meaning using vector embeddings and cosine distance. Vector indexes such as HNSW can accelerate similarity search, with a trade-off between speed and recall.', 1, 1,
 (ARRAY[0.1,0.9,0.1]::real[] || array_fill(0::real, ARRAY[381]))::vector),
(3, 3, 0, 'Hybrid retrieval combines keyword search and vector similarity search. Reciprocal Rank Fusion combines ranked result lists without requiring comparable raw scores. Both keyword and vector indexes can improve retrieval latency.', 1, 1,
 (ARRAY[0.6,0.6,0.2]::real[] || array_fill(0::real, ARRAY[381]))::vector);

INSERT INTO evaluation_case (case_id, defined_by_user_id, question, category, reference_answer) VALUES
(1, 1, 'How do database indexes improve retrieval performance?', 'indexing', 'Indexes reduce work during retrieval but add storage and maintenance overhead.'),
(2, 2, 'What is semantic search?', 'vector_search', 'It retrieves passages by meaning using embeddings and a similarity metric.'),
(3, 3, 'How does hybrid retrieval combine search methods?', 'hybrid_search', 'It combines ranked keyword and vector results, for example using Reciprocal Rank Fusion.');

INSERT INTO search_query (query_id, user_id, collection_id, evaluation_case_id, question) VALUES
(1, 1, 1, 1, 'How do database indexes improve retrieval performance?'),
(2, 2, 1, 2, 'What is semantic search?'),
(3, 3, 1, 3, 'How does hybrid retrieval combine search methods?');


INSERT INTO retrieval_run (run_id, query_id, strategy, index_mode, top_k, latency_ms) VALUES
(1, 1, 'keyword', 'gin', 1, 2.50),
(2, 1, 'vector', 'exact', 1, 3.80),
(3, 1, 'hybrid', 'gin_exact', 1, 5.10);

INSERT INTO retrieval_hit (run_id, chunk_id, rank, score) VALUES
(1, 1, 1, 0.42),
(2, 3, 1, 0.88),
(3, 1, 1, 0.0325);

INSERT INTO generated_answer (answer_id, run_id, answer_text, model_name) VALUES
(1, 1, 'Indexes reduce the number of rows examined, although they increase storage and write overhead. [1]', 'demo-placeholder'),
(2, 2, 'Keyword and vector indexes can improve retrieval latency by accelerating the respective search methods. [1]', 'demo-placeholder'),
(3, 3, 'Indexes improve retrieval by reducing the work required to locate matching rows. GIN supports PostgreSQL full-text search. [1]', 'demo-placeholder');

INSERT INTO answer_citation (answer_id, citation_no, chunk_id) VALUES
(1, 1, 1),
(2, 1, 3),
(3, 1, 1);

INSERT INTO relevance_label (case_id, chunk_id, relevance_grade) VALUES
(1, 1, 3),
(2, 2, 3),
(3, 3, 3);

