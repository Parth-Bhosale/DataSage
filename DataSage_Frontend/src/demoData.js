// Matches the three synthetic example documents in 02_insert_demo_data.sql.
// This file is an offline UI fixture, NOT a live PostgreSQL query or a model output.
export const demoCollections = [
  { collection_id: 1, name: 'Database Systems', description: 'Sample passages about PostgreSQL and retrieval.', count: 3 },
  { collection_id: 2, name: 'Machine Learning', description: 'Reserved for future documents.', count: 0 },
  { collection_id: 3, name: 'Research Methods', description: 'Reserved for future documents.', count: 0 },
];
export const demoDocuments = [
  {
    document_id: 1, collection_id: 1, title: 'Database Indexing Notes', source_url: 'https://example.org/indexing',
    uploaded_at: '2026-11-11T10:00:00Z', version_no: 1, parse_status: 'parsed', chunk_count: 1,
    chunks: [{ chunk_id: 1, chunk_index: 0, page_start: 1, page_end: 1, content: 'Database indexes speed up retrieval by reducing the rows examined. PostgreSQL GIN indexes support full-text search over a tsvector column. Index maintenance adds storage and write overhead.' }],
  },
  {
    document_id: 2, collection_id: 1, title: 'Semantic Search Notes', source_url: 'https://example.org/semantic-search',
    uploaded_at: '2026-11-11T10:05:00Z', version_no: 1, parse_status: 'parsed', chunk_count: 1,
    chunks: [{ chunk_id: 2, chunk_index: 0, page_start: 1, page_end: 1, content: 'Semantic search retrieves passages by meaning using vector embeddings and cosine distance. Vector indexes such as HNSW can accelerate similarity search, with a trade-off between speed and recall.' }],
  },
  {
    document_id: 3, collection_id: 1, title: 'Hybrid Retrieval Notes', source_url: 'https://example.org/hybrid-retrieval',
    uploaded_at: '2026-11-11T10:10:00Z', version_no: 1, parse_status: 'parsed', chunk_count: 1,
    chunks: [{ chunk_id: 3, chunk_index: 0, page_start: 1, page_end: 1, content: 'Hybrid retrieval combines keyword search and vector similarity search. Reciprocal Rank Fusion combines ranked result lists without requiring comparable raw scores. Both keyword and vector indexes can improve retrieval latency.' }],
  },
];

export const demoHistory = [
  {
    query_id: 1, question: 'How do database indexes improve retrieval performance?', requested_at: '2026-11-11T11:10:00Z',
    runs: [
      { run_id: 1, strategy: 'keyword', index_mode: 'gin', top_k: 1, latency_ms: 2.5 },
      { run_id: 2, strategy: 'vector', index_mode: 'exact', top_k: 1, latency_ms: 3.8 },
      { run_id: 3, strategy: 'hybrid', index_mode: 'gin_exact', top_k: 1, latency_ms: 5.1 },
    ],
  },
  { query_id: 2, question: 'What is semantic search?', requested_at: '2026-11-11T11:15:00Z', runs: [] },
  { query_id: 3, question: 'How does hybrid retrieval combine search methods?', requested_at: '2026-11-11T11:20:00Z', runs: [] },
];

export const demoEvaluation = [
  { case_id: 1, question: 'How do database indexes improve retrieval performance?', category: 'indexing', chunk_id: 1, relevance_grade: 3 },
  { case_id: 2, question: 'What is semantic search?', category: 'vector_search', chunk_id: 2, relevance_grade: 3 },
  { case_id: 3, question: 'How does hybrid retrieval combine search methods?', category: 'hybrid_search', chunk_id: 3, relevance_grade: 3 },
];

const stopWords = new Set(['a','an','the','is','are','of','for','to','and','or','in','on','by','with','what','how','does','do','can','we','it','its','their','this','that','from','at','as','using','use','about','which','when','where','why','explain','describe']);
const tokens = (text) => (text.toLowerCase().match(/[a-z0-9]+/g) || []).filter(t=>t.length>2 && !stopWords.has(t));

function estimateScore(query, doc, method) {
  const words = tokens(query);
  const combined = `${doc.title} ${doc.chunks.map(c=>c.content).join(' ')}`.toLowerCase();
  const lexical = words.reduce((count, w) => count + (combined.includes(w) ? 1 : 0), 0);
  // Demo-only topical mapping to illustrate the UI. This does NOT compute embeddings.
  const topic = /index|perform|gin|btree|b.tree/i.test(query) ? 'index' :
    /semantic|embed|vector|cosine|meaning/i.test(query) ? 'semantic' :
    /hybrid|fusion|combin|keyword/i.test(query) ? 'hybrid' : '';
  const topicDoc = topic === 'index' ? 1 : topic === 'semantic' ? 2 : topic === 'hybrid' ? 3 : -1;
  const semantic = doc.document_id === topicDoc ? 2 : lexical ? 0.45 : 0;
  if(method==='keyword') return lexical;
  if(method==='vector') return lexical * 0.2 + semantic;
  return lexical + semantic;
}

export function searchDemo({question, collection_id, strategy, top_k=3}) {
  const docs = demoDocuments.filter(d=>d.collection_id===Number(collection_id));
  const ranked = docs.map(doc=>({...doc, score:estimateScore(question,doc,strategy)}))
    .filter(doc=>doc.score>0).sort((a,b)=>b.score-a.score).slice(0, top_k);
  const hits = ranked.map((doc, i) => ({
    chunk_id:doc.chunks[0].chunk_id, document_id:doc.document_id, document_title:doc.title,
    rank:i+1, score:Number(doc.score.toFixed(2)), page_start:1, page_end:1,
    content:doc.chunks[0].content,
  }));
  return {
    strategy, index_mode: strategy==='keyword'?'gin':strategy==='vector'?'exact':'gin_exact',
    top_k, latency_ms:null, hits,
    answer: hits.length ? {
      text: hits[0].content,
      model_name:'none (demo passage preview)',
    } : null,
    note:'Offline UI preview: matching and topical hints are simulated. No SQL/vector search or AI generation ran.',
  };
}

export const demoAnalytics = {
  summary:{documents:3, chunks:3, questions:3, runs:3},
  latencies:[
    {strategy:'keyword', index_mode:'gin', latency_ms:2.5},
    {strategy:'vector', index_mode:'exact', latency_ms:3.8},
    {strategy:'hybrid', index_mode:'gin_exact', latency_ms:5.1},
  ],
  evaluation:demoEvaluation,
  note:'Numbers are synthetic seed values, not measured benchmarks or evidence of production retrieval quality.',
};
