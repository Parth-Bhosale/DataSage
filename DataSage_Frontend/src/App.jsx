import { useEffect, useMemo, useState } from 'react';
import * as React from 'react';
import {
  Activity, ArrowDownToLine, ArrowRight, BarChart3, BookOpen, Check, ChevronDown,
  ChevronRight, Clock3, Database, FileClock, FileSearch, FileText, FlaskConical,
  Folder, Layers, LayoutDashboard, Menu, Microscope, Search, Settings2, ShieldCheck,
  Sparkles, TrendingUp, Upload, X, Zap
} from 'lucide-react';
import { dataService, DATA_MODE } from './api';

const NAV = [
  { id:'research', label:'Research Assistant', icon:FileSearch },
  { id:'library', label:'Document Library', icon:Folder },
  { id:'history', label:'Search History', icon:Clock3 },
  { id:'analytics', label:'Retrieval Analytics', icon:BarChart3 },
];
const MODE_OPTIONS = [
  {id:'keyword',label:'Keyword',short:'SQL full-text',desc:'tsvector + GIN index'},
  {id:'vector',label:'Vector',short:'Semantic',desc:'pgvector similarity'},
  {id:'hybrid',label:'Hybrid',short:'Combined',desc:'Keyword + vector ranking'},
];
const EXAMPLES = [
  'How do database indexes improve retrieval performance?',
  'What is semantic search?',
  'How does hybrid retrieval combine search methods?',
];
function fmtDate(input) {if(!input) return '—';const d = new Date(input);return Number.isNaN(d.getTime())?'—':d.toLocaleDateString(undefined,{month:'short',day:'numeric',year:'numeric'});}
function fmtMs(value) {return typeof value==='number' && Number.isFinite(value) ? `${value.toFixed(2)} ms`:'Not measured';}
function IconBubble({icon:Icon, variant='mint'}) {return <span className={`icon-bubble ${variant}`}><Icon size={19}/></span>;}
function EmptyState({icon:Icon=FileSearch,title,description}) {return <div className="empty-state"><Icon size={31}/><strong>{title}</strong><p>{description}</p></div>;}

function Sidebar({page,setPage,mobileOpen,setMobileOpen}){
  return <>
    {mobileOpen && <button className="overlay" onClick={()=>setMobileOpen(false)} aria-label="Close menu"/>}
    <aside className={`sidebar ${mobileOpen?'sidebar-open':''}`}>
      <div className="brand"><div className="brand-icon"><Layers size={24}/></div><div><strong>DataSage</strong><small>RESEARCH WORKSPACE</small></div><button className="mobile-close" onClick={()=>setMobileOpen(false)} aria-label="Close navigation"><X size={18}/></button></div>
      <div className="sidebar-group-label">WORKSPACE</div>
      <nav className="nav-links" aria-label="Main navigation">
        {NAV.map(item=><button key={item.id} className={`nav-link ${page===item.id?'active':''}`} onClick={()=>{setPage(item.id);setMobileOpen(false)}}><item.icon size={19}/><span>{item.label}</span>{page===item.id&&<span className="nav-indicator"/>}</button>)}
      </nav>
      <div className="sidebar-stretch"/>
      <div className="sidebar-bottom"><span className="avatar">DS</span><div><strong>DataSage</strong></div></div>
    </aside>
  </>;
}
function Header({page,onOpenMenu}) {
  const active = NAV.find(n=>n.id===page);
  return <header className="topbar"><div className="topbar-left"><button className="hamburger" onClick={onOpenMenu} aria-label="Open menu"><Menu size={22}/></button><span className="breadcrumbs">Workspace</span><ChevronRight size={15} className="muted"/><strong>{active?.label}</strong></div><div className="topbar-right"><span className={`status-chip ${DATA_MODE==='demo'?'status-demo':'status-live'}`}><span className="status-dot"/>{DATA_MODE==='demo'?'Demo mode':'Live API'}</span><div className="top-avatar">DS</div></div></header>;
}
function ModePicker({strategy,setStrategy}) {
  return <div className="mode-picker">{MODE_OPTIONS.map(m=><button key={m.id} className={`mode-option ${strategy===m.id?'selected':''}`} onClick={()=>setStrategy(m.id)} aria-pressed={strategy===m.id}><span className="mode-option-top"><span className="mode-radio">{strategy===m.id&&<span/>}</span><strong>{m.label}</strong></span><small>{m.short}</small></button>)}</div>;
}
function EvidenceCard({hit,index}) {
  return <div className="evidence-card"><span className="evidence-count">{index+1}</span><div className="evidence-main"><div className="evidence-head"><strong>{hit.document_title || 'Untitled document'}</strong><span className="evidence-rank">Rank #{hit.rank || index+1}</span></div><p>{hit.content || 'No passage content provided.'}</p><div className="evidence-footer"><span><FileText size={13}/> Page {hit.page_start || '—'}</span><span><Zap size={13}/> Score {typeof hit.score==='number'?hit.score.toFixed(3):'—'}</span></div></div></div>;
}
function ResearchPage({collections,loading,error,searchResult,searchBusy,onSearch,initialQuestion=''}) {
  const [question,setQuestion] = useState(initialQuestion);
  const [collection,setCollection] = useState('1');
  const [strategy,setStrategy] = useState('hybrid');
  const [topK,setTopK] = useState('3');
  const [formError,setFormError] = useState('');
  useEffect(()=>{if(collections.length && !collections.some(c=>String(c.collection_id)===collection))setCollection(String(collections[0].collection_id));},[collections,collection]);
  async function submit(event){event?.preventDefault();if(!question.trim()){setFormError('Enter a question to continue.');return;}setFormError('');await onSearch({question:question.trim(),collection_id:Number(collection),strategy,top_k:Number(topK)});}
  const selectedMode=MODE_OPTIONS.find(m=>m.id===strategy);
  return <div className="page-content">
    <section className="research-hero"><div className="hero-glow one"/><div className="hero-glow two"/><div className="hero-text"><div className="eyebrow"><Sparkles size={14}/> YOUR RESEARCH COMPANION</div><h1>Find the answer.<br/><em>Know the source.</em></h1><p>Search your document collection using keyword, semantic, or hybrid retrieval and explore evidence behind every answer.</p></div><div className="hero-illustration" aria-hidden="true"><div className="illustration-document doc-back"><span/><span/><span/></div><div className="illustration-document doc-front"><span/><span/><span/><span/></div><div className="illustration-search"><Search size={25}/></div><div className="illustration-spark">✦</div></div></section>
    <div className="research-grid"><div className="primary-column">
      <section className="panel search-panel"><div className="panel-title-row"><div><h2>Ask your documents</h2><p>Start with a question. We'll find the most relevant passages.</p></div><span className="pill subtle"><Settings2 size={13}/> Research</span></div>
        <form onSubmit={submit}>
          <label className="field-label" htmlFor="research-question">Your question</label>
          <textarea id="research-question" placeholder="e.g. How does database indexing improve performance?" value={question} onChange={e=>setQuestion(e.target.value)} rows="3" maxLength={1500} />
          {formError&&<p className="inline-error">{formError}</p>}
          <div className="field-helper">Try an example question</div>
          <div className="suggestions">{EXAMPLES.map((ex,i)=><button type="button" key={i} onClick={()=>setQuestion(ex)}>{ex}<ArrowRight size={13}/></button>)}</div>
          <div className="divider-line"/>
          <div className="field-label">Choose retrieval method <span className="hint-text">How passages are ranked</span></div><ModePicker strategy={strategy} setStrategy={setStrategy}/>
          <div className="form-bottom"><label className="control-block">Collection <select value={collection} disabled={!collections.length} onChange={e=>setCollection(e.target.value)}>{collections.map(c=><option value={c.collection_id} key={c.collection_id}>{c.name}</option>)}</select></label><label className="control-block top-k">Top results <select value={topK} onChange={e=>setTopK(e.target.value)}><option value="1">1 passage</option><option value="3">3 passages</option><option value="5">5 passages</option></select></label><button type="submit" className="primary-button" disabled={searchBusy||loading||!!error}>{searchBusy?'Searching…':<> <Search size={17}/> Search documents </>}</button></div>
        </form>
      </section>
      {searchResult&&<section className="panel results-panel"><div className="panel-title-row"><div><div className="results-kicker"><span className="result-check"><Check size={13}/></span> Search complete</div><h2>Results</h2><p className="results-question">“{searchResult.question}”</p></div><span className="pill teal">{(searchResult.strategy||strategy).toUpperCase()}</span></div>
        {searchResult.note&&<div className="notice compact"><FlaskConical size={17}/><span>{searchResult.note}</span></div>}
        {searchResult.answer?.text ? <div className="answer-box"><div className="answer-label"><Sparkles size={16}/>{(DATA_MODE==='demo'||searchResult.answer?.generated===false)?'Passage preview (not AI-generated)':'Generated answer'}</div><p>{searchResult.answer.text}</p></div> : <EmptyState title="No matching passages" description="Try another question or collection. The demo only contains three short example documents."/>}
        {!!searchResult.hits?.length&&<><div className="section-separator"><h3>Supporting passages <span>{searchResult.hits.length}</span></h3><span className="caption">{fmtMs(searchResult.latency_ms)} · {searchResult.index_mode || '—'}</span></div><div className="evidence-list">{searchResult.hits.map((hit,i)=><EvidenceCard key={`${hit.chunk_id}-${i}`} hit={hit} index={i}/>)}</div></>}
      </section>}
    </div>
      <aside className="secondary-column"><section className="panel info-panel"><div className="small-feature-icon"><Microscope size={21}/></div><h3>How DataSage works</h3><p>Every answer should be traceable to a specific passage in your collection.</p><div className="steps"><div><span>01</span><div><strong>Understand the question</strong><small>Choose a collection and retrieval strategy</small></div></div><div><span>02</span><div><strong>Retrieve evidence</strong><small>Match relevant document chunks</small></div></div><div><span>03</span><div><strong>Inspect sources</strong><small>Review citations and supporting passages</small></div></div></div></section>
        <section className="panel guide-panel"><h3>Retrieval methods</h3><div className="method-detail"><div className="guide-icon guide-green"><Search size={17}/></div><div><strong>Keyword</strong><p>Lexical matching through PostgreSQL full-text search.</p></div></div><div className="method-detail"><div className="guide-icon guide-purple"><Sparkles size={17}/></div><div><strong>Vector</strong><p>Embedding similarity powered by pgvector.</p></div></div><div className="method-detail"><div className="guide-icon guide-orange"><Layers size={17}/></div><div><strong>Hybrid</strong><p>Combines lexical and semantic rankings.</p></div></div></section>
        <div className="method-tip"><ShieldCheck size={18}/><p><strong>{selectedMode.label} mode:</strong> {selectedMode.desc}. Real SQL retrieval requires the FastAPI service.</p></div>
      </aside>
    </div>
  </div>;
}
function UploadDocumentModal({collections,documents,onUpload,onClose}) {
  const [collectionId,setCollectionId]=useState(String(collections[0]?.collection_id ?? ''));
  const [mode,setMode]=useState('new');
  const [documentId,setDocumentId]=useState('');
  const [file,setFile]=useState(null);
  const [title,setTitle]=useState('');
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const existingDocuments=documents.filter(d=>String(d.collection_id)===collectionId);
  async function submit(event) {
    event.preventDefault();
    setError('');
    if (!file) {setError('Choose a PDF, TXT, or MD file.');return;}
    if (!/\.(pdf|txt|md)$/i.test(file.name)) {setError('Only PDF, TXT and MD files are supported.');return;}
    if (file.size===0) {setError('The selected file is empty.');return;}
    if (file.size>25*1024*1024) {setError('The maximum file size is 25 MB.');return;}
    if (!collectionId) {setError('Select a collection.');return;}
    if (mode==='version'&&!documentId) {setError('Choose the document to update.');return;}
    setBusy(true);
    try {
      await onUpload({
        file,
        collectionId:Number(collectionId),
        title:mode==='new' ? title.trim() : undefined,
        documentId:mode==='version' ? Number(documentId) : undefined,
      });
    } catch (exc) {
      setError(exc.message || 'The upload failed.');
    } finally {
      setBusy(false);
    }
  }
  return <div className="modal-layer" onMouseDown={()=>{if(!busy)onClose();}}>
    <section role="dialog" aria-modal="true" aria-labelledby="upload-heading" className="document-modal upload-modal" onMouseDown={event=>event.stopPropagation()}>
      <div className="modal-header"><span className="file-swatch"><Upload size={20}/></span><button type="button" className="icon-button" disabled={busy} onClick={onClose} aria-label="Close upload dialog"><X size={19}/></button></div>
      <h2 id="upload-heading">Upload document</h2>
      <p className="upload-help">Add a PDF, TXT, or Markdown file. DataSage will extract text, create searchable passages and generate embeddings.</p>
      <form className="upload-form" onSubmit={submit}>
        <label className="upload-field">File (PDF, TXT or MD; maximum 25 MB)
          <input required type="file" accept=".pdf,.txt,.md,application/pdf,text/plain,text/markdown" onChange={event=>setFile(event.target.files?.[0]||null)} disabled={busy}/>
        </label>
        <label className="upload-field">Collection
          <select value={collectionId} required disabled={busy} onChange={event=>{setCollectionId(event.target.value);setDocumentId('');}}>
            {collections.map(c=><option key={c.collection_id} value={c.collection_id}>{c.name}</option>)}
          </select>
        </label>
        <label className="upload-field">Upload as
          <select value={mode} disabled={busy} onChange={event=>{setMode(event.target.value);setDocumentId('');}}>
            <option value="new">New document</option>
            <option value="version">New version of an existing document</option>
          </select>
        </label>
        {mode==='new'?
          <label className="upload-field">Document title <span className="upload-optional">(optional)</span>
            <input type="text" maxLength={300} placeholder="Defaults to the uploaded filename" value={title} onChange={event=>setTitle(event.target.value)} disabled={busy}/>
          </label>:
          <label className="upload-field">Existing document
            <select required value={documentId} disabled={busy} onChange={event=>setDocumentId(event.target.value)}>
              <option value="">Choose a document</option>
              {existingDocuments.map(d=><option key={d.document_id} value={d.document_id}>{d.title} (v{d.version_no??1})</option>)}
            </select>
            {!existingDocuments.length&&<span className="upload-help">There are no documents in this collection yet.</span>}
          </label>}
        {error&&<p className="upload-error" role="alert">{error}</p>}
        <div className="upload-actions"><button className="secondary-button" type="button" disabled={busy} onClick={onClose}>Cancel</button><button className="primary-button" type="submit" disabled={busy||!collections.length}><Upload size={16}/>{busy?'Uploading and processing…':'Upload document'}</button></div>
      </form>
    </section>
  </div>;
}
function LibraryPage({collections,documents,loading,error,onUpload}) {
 const [filter,setFilter]=useState('all');const [term,setTerm]=useState('');const [selected,setSelected]=useState(null);
 const [uploadOpen,setUploadOpen]=useState(false);const [uploadMessage,setUploadMessage]=useState('');const [uploadWarning,setUploadWarning]=useState(false);
 const visible=useMemo(()=>documents.filter(d=>(filter==='all'||String(d.collection_id)===filter)&&d.title.toLowerCase().includes(term.toLowerCase())),[documents,filter,term]);
 async function submitUpload(payload) {
   const result=await onUpload(payload);
   setUploadOpen(false);
   setUploadWarning(result.parse_status==='failed'&&!result.duplicate);
   if (result.duplicate) {
     setUploadMessage(`No changes saved: ${result.title} already has an identical latest version.`);
   } else if (result.parse_status==='failed') {
     setUploadMessage(`File saved, but text could not be extracted: ${result.error||'This file may need OCR.'}`);
   } else {
     setUploadMessage(`Uploaded ${result.title} (version ${result.version_no}) with ${result.chunks} searchable passages.`);
   }
 }
 return <div className="page-content"><div className="section-header"><div><div className="eyebrow dark">YOUR KNOWLEDGE BASE</div><h1>Document library</h1><p>Browse documents, versions, and the passages available for retrieval.</p></div><button type="button" className="primary-button" onClick={()=>{setUploadMessage('');setUploadWarning(false);setUploadOpen(true);}} disabled={DATA_MODE!=='live'||loading||!!error||!collections.length} title={DATA_MODE!=='live'?'Switch VITE_DATA_MODE to live to upload documents':'Upload a PDF, TXT or MD file'}><Upload size={16}/> Upload document</button></div>
  {uploadMessage&&<div role="status" className={`upload-notice ${uploadWarning?'upload-notice-warning':''}`}>{uploadWarning?<FlaskConical size={18}/>:<Check size={18}/> }<span>{uploadMessage}</span><button type="button" onClick={()=>setUploadMessage('')} aria-label="Dismiss upload message"><X size={16}/></button></div>}
  <div className="stats-grid library-stats"><div className="stat-card"><IconBubble icon={FileText}/><div><span>Documents</span><strong>{documents.length}</strong></div></div><div className="stat-card"><IconBubble icon={Layers} variant="violet"/><div><span>Text chunks</span><strong>{documents.reduce((n,d)=>n+(d.chunk_count??d.chunks?.length??0),0)}</strong></div></div><div className="stat-card"><IconBubble icon={Folder} variant="orange"/><div><span>Collections</span><strong>{collections.length}</strong></div></div></div>
  <div className="panel"><div className="library-toolbar"><div className="input-search"><Search size={18}/><input value={term} onChange={e=>setTerm(e.target.value)} placeholder="Find a document…" aria-label="Find documents"/></div><select value={filter} onChange={e=>setFilter(e.target.value)} aria-label="Filter by collection"><option value="all">All collections</option>{collections.map(c=><option key={c.collection_id} value={c.collection_id}>{c.name}</option>)}</select></div>
   {loading?<div className="table-loading">Loading documents…</div>:error?<EmptyState title="Documents unavailable" description={error}/>:visible.length? <div className="library-table-wrap"><table className="data-table"><thead><tr><th>DOCUMENT</th><th>COLLECTION</th><th>VERSION</th><th>CHUNKS</th><th>STATUS</th><th></th></tr></thead><tbody>{visible.map(d=><tr key={d.document_id}><td><button className="table-doc-name" onClick={()=>setSelected(d)}><span className="file-swatch"><FileText size={17}/></span><span><strong>{d.title}</strong><small>Document #{d.document_id}</small></span></button></td><td>{collections.find(c=>c.collection_id===d.collection_id)?.name||'Unknown'}</td><td>v{d.version_no??1}</td><td>{d.chunk_count??d.chunks?.length??'—'}</td><td><span className="success-badge"><span/> {d.parse_status||'Unknown'}</span></td><td><button className="icon-button" onClick={()=>setSelected(d)} aria-label={`View ${d.title}`}><ChevronRight size={17}/></button></td></tr>)}</tbody></table></div> : <EmptyState icon={Folder} title="No documents found" description="Try another title or collection."/>}</div>
   <div className="notice"><FlaskConical size={18}/><div><strong>{DATA_MODE==='demo'?'Offline fixtures':'Live database mode'}</strong><p>{DATA_MODE==='demo'?'Sample data is shown in demo mode. To upload documents, set VITE_DATA_MODE=live in the frontend .env and restart Vite.':'Document data comes from FastAPI. Upload PDF, TXT or MD files above; processing and embeddings happen on the backend.'}</p></div></div>
  {uploadOpen&&<UploadDocumentModal collections={collections} documents={documents} onUpload={submitUpload} onClose={()=>setUploadOpen(false)}/>}
  {selected&&<div className="modal-layer" onMouseDown={()=>setSelected(null)}><section role="dialog" aria-modal="true" aria-label="Document details" className="document-modal" onMouseDown={e=>e.stopPropagation()}><div className="modal-header"><span className="file-swatch"><FileText size={20}/></span><button className="icon-button" onClick={()=>setSelected(null)} aria-label="Close"><X size={19}/></button></div><h2>{selected.title}</h2><div className="modal-meta"><span>Document #{selected.document_id}</span><span>Version {selected.version_no??1}</span><span>{selected.chunk_count??selected.chunks?.length??0} chunks</span></div><h3>Stored passage preview</h3>{selected.chunks?.length?selected.chunks.map(ch=><div className="chunk-preview" key={ch.chunk_id}><div><strong>Chunk {ch.chunk_index??0}</strong><span>Page {ch.page_start||'—'}</span></div><p>{ch.content}</p></div>):<p className="muted">Chunk previews were not returned by the API.</p>}<button className="secondary-button" onClick={()=>setSelected(null)}>Close details</button></section></div>}
 </div>;
}
function HistoryPage({history,loading,error,onRevisit}) {
 const [filter,setFilter]=useState('all');
 const rows=history.flatMap(q=>q.runs?.length?q.runs.map(r=>({...r,query_id:q.query_id,question:q.question,requested_at:q.requested_at,local_only:q.local_only})): [{query_id:q.query_id,question:q.question,requested_at:q.requested_at,strategy:null,latency_ms:null,local_only:q.local_only}]);
 const shown=filter==='all'?rows:rows.filter(r=>r.strategy===filter);
 return <div className="page-content"><div className="section-header"><div><div className="eyebrow dark">QUERY ACTIVITY</div><h1>Search history</h1><p>Explore saved questions and the retrieval methods used to answer them.</p></div><span className="pill">{history.length} questions</span></div><div className="panel"><div className="panel-title-row history-heading"><div><h2>Recent activity</h2><p>{DATA_MODE==='demo'?'Seeded examples and current-session previews':'Search history from your database API'}</p></div><select value={filter} onChange={e=>setFilter(e.target.value)} aria-label="Filter search method"><option value="all">All methods</option><option value="keyword">Keyword</option><option value="vector">Vector</option><option value="hybrid">Hybrid</option></select></div>{loading?<div className="table-loading">Loading history…</div>:error?<EmptyState title="History unavailable" description={error}/>:shown.length?<div className="history-table-wrap"><table className="data-table"><thead><tr><th>QUESTION</th><th>METHOD</th><th>LATENCY</th><th>DATE</th><th></th></tr></thead><tbody>{shown.map((r,i)=><tr key={`${r.query_id}-${r.run_id??i}`}><td className="question-cell"><strong>{r.question}</strong>{r.local_only&&<small>Current session · not saved to database</small>}</td><td>{r.strategy?<span className={`method-badge ${r.strategy}`}>{r.strategy}</span>:<span className="muted">Not run</span>}</td><td>{fmtMs(r.latency_ms)}</td><td>{fmtDate(r.requested_at)}</td><td><button className="table-open" onClick={()=>onRevisit(r.question)} title="Open Research Assistant"><ArrowRight size={17}/></button></td></tr>)}</tbody></table></div>:<EmptyState title="No matching searches" description="Try a different method filter."/>}</div><div className="notice"><FileClock size={19}/><div><strong>Provenance-aware history</strong><p>Once your API is connected, this page maps to search_query and retrieval_run. Demo questions aren't persisted to PostgreSQL.</p></div></div></div>;
}
function Bar({value,max}){return <div className="bar-track"><div className="bar-fill" style={{width:`${Math.max(4,(value/(max||1))*100)}%`}}/></div>}
function AnalyticsPage({analytics,loading,error}) {
 if(loading)return <div className="page-content"><div className="table-loading">Loading analytics…</div></div>;
 if(error)return <div className="page-content"><EmptyState title="Analytics unavailable" description={error}/></div>;
 const summary=analytics?.summary || {};
 const latencies=analytics?.latencies || [];
 const max=Math.max(1,...latencies.map(l=>Number(l.latency_ms)||0));
 return <div className="page-content"><div className="section-header"><div><div className="eyebrow dark">DBMS EXPERIMENTS</div><h1>Retrieval analytics</h1><p>Track search methods, indexing choices, and query performance.</p></div><span className="pill subtle"><Activity size={14}/> Evaluation workspace</span></div><div className="notice warning"><FlaskConical size={19}/><div><strong>{DATA_MODE==='demo'?'Sample data — not benchmark results':'Verify measurement provenance'}</strong><p>{analytics?.note || (DATA_MODE==='demo'?'Sample latencies are placeholders from the seed SQL, not real measurements.':'Only display real measured values from your backend.')}</p></div></div>
 <div className="stats-grid"><div className="stat-card"><IconBubble icon={FileText}/><div><span>Documents</span><strong>{summary.documents??'—'}</strong></div></div><div className="stat-card"><IconBubble icon={Layers} variant="violet"/><div><span>Document chunks</span><strong>{summary.chunks??'—'}</strong></div></div><div className="stat-card"><IconBubble icon={Search} variant="orange"/><div><span>Questions</span><strong>{summary.questions??'—'}</strong></div></div><div className="stat-card"><IconBubble icon={Activity} variant="blue"/><div><span>Retrieval runs</span><strong>{summary.runs??'—'}</strong></div></div></div>
 <div className="analytics-grid"><section className="panel"><div className="panel-title-row"><div><h2>Retrieval latency</h2><p>Example run times by retrieval method</p></div><IconBubble icon={TrendingUp} variant="blue"/></div><div className="bar-list">{latencies.length?latencies.map((r,i)=><div className="bar-row" key={`${r.strategy}-${i}`}><div className="bar-title"><span className={`method-badge ${r.strategy}`}>{r.strategy}</span><strong>{fmtMs(r.latency_ms)}</strong></div><Bar value={r.latency_ms} max={max}/><small>Index: {r.index_mode}</small></div>):<EmptyState title="No latency data yet" description="Perform searches and store measured times in retrieval_run."/>}</div></section><section className="panel"><div className="panel-title-row"><div><h2>What we'll evaluate</h2><p>Experimental design for the final report</p></div><IconBubble icon={Microscope} variant="violet"/></div><div className="experiment-list"><div><span className="experiment-number">01</span><div><strong>Retrieval relevance</strong><p>Compare Recall@5 for keyword, vector, and hybrid methods using labeled passages.</p></div></div><div><span className="experiment-number">02</span><div><strong>Index performance</strong><p>Use EXPLAIN ANALYZE to compare query plans with and without GIN indexing.</p></div></div><div><span className="experiment-number">03</span><div><strong>Corpus scalability</strong><p>Measure retrieval latency at increasing document and chunk counts.</p></div></div></div></section></div>
 <section className="panel eval-panel"><div className="panel-title-row"><div><h2>Reference evaluation cases</h2><p>Seeded question-to-chunk relevance labels</p></div><span className="pill">{analytics?.evaluation?.length??0} cases</span></div>{analytics?.evaluation?.length ? <div className="history-table-wrap"><table className="data-table"><thead><tr><th>QUESTION</th><th>CATEGORY</th><th>RELEVANT CHUNK</th><th>GRADE</th></tr></thead><tbody>{analytics.evaluation.map(c=><tr key={c.case_id}><td className="question-cell">{c.question}</td><td>{c.category}</td><td>#{c.chunk_id}</td><td><span className="grade-pill">{c.relevance_grade}/3</span></td></tr>)}</tbody></table></div>:<EmptyState title="No evaluation labels" description="Label relevant chunks in PostgreSQL before computing Recall@5."/>}</section></div>;
}
export default function App(){
  const [page,setPage]=useState('research');
  const [mobileOpen,setMobileOpen]=useState(false);
  const [collections,setCollections]=useState([]);
  const [documents,setDocuments]=useState([]);
  const [history,setHistory]=useState([]);
  const [analytics,setAnalytics]=useState(null);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState('');
  const [searchResult,setSearchResult]=useState(null);
  const [searchBusy,setSearchBusy]=useState(false);
  const [searchError,setSearchError]=useState('');
  const [revisitQuestion,setRevisitQuestion]=useState('');
  useEffect(()=>{
    let active=true;
    (async()=>{try{const [cs,ds,hs,an]=await Promise.all([dataService.collections(),dataService.documents(),dataService.history(),dataService.analytics()]);if(!active)return;setCollections(cs);setDocuments(ds);setHistory(hs);setAnalytics(an);}catch(e){if(active)setError(e.message);}finally{if(active)setLoading(false);}})();
    return()=>{active=false;};
  },[]);
  async function handleSearch(payload){setSearchBusy(true);setSearchResult(null);setSearchError('');try{const result=await dataService.search(payload);setSearchResult({...result,question:payload.question});if(DATA_MODE==='demo'){setHistory(prev=>[{query_id:`local-${Date.now()}`,question:payload.question,requested_at:new Date().toISOString(),local_only:true,runs:[{run_id:`local-${Date.now()}`,strategy:payload.strategy,latency_ms:null,index_mode:result.index_mode}]},...prev]);}else{dataService.history().then(setHistory).catch(()=>{});}}catch(e){setSearchError(e.message);}finally{setSearchBusy(false);}}
  async function handleUpload(payload) {
    const result=await dataService.uploadDocument(payload);
    // The upload has succeeded even if a subsequent refresh fails.
    try {setDocuments(await dataService.documents());}
    catch (refreshError) {console.error('Could not refresh document list after upload:',refreshError);}
    dataService.analytics().then(setAnalytics).catch(()=>{});
    return result;
  }
  function revisit(question){setSearchResult(null);setRevisitQuestion(question);setPage('research');}
  return <div className="app-shell"><Sidebar page={page} setPage={setPage} mobileOpen={mobileOpen} setMobileOpen={setMobileOpen}/><div className="main-area"><Header page={page} onOpenMenu={()=>setMobileOpen(true)}/>{error&&<div className="global-error"><ShieldCheck size={18}/><span>Connection error: {error}. Check your API mode or restart the server.</span></div>}{searchError&&<div className="global-error"><span>Search failed: {searchError}</span><button onClick={()=>setSearchError('')} aria-label="Dismiss error"><X size={15}/></button></div>}
    {page==='research'&&<ResearchPage key={revisitQuestion||'initial'} collections={collections} loading={loading} error={error} searchResult={searchResult} searchBusy={searchBusy} onSearch={handleSearch} initialQuestion={revisitQuestion}/>}
    {page==='library'&&<LibraryPage collections={collections} documents={documents} loading={loading} error={error} onUpload={handleUpload}/>}
    {page==='history'&&<HistoryPage history={history} loading={loading} error={error} onRevisit={revisit}/>}
    {page==='analytics'&&<AnalyticsPage analytics={analytics} loading={loading} error={error}/>}
    </div></div>;
}
