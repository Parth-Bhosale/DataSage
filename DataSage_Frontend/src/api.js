import { demoCollections, demoDocuments, demoHistory, demoAnalytics, searchDemo } from './demoData';

export const DATA_MODE = (import.meta.env.VITE_DATA_MODE || 'demo').toLowerCase();
const API_BASE = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/, '');

async function request(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    headers:{'Content-Type':'application/json', ...(options.headers || {})},
    ...options,
  });
  if (!response.ok) {
    const body = await response.text().catch(()=> '');
    throw new Error(`API ${response.status}: ${body.slice(0,180) || response.statusText}`);
  }
  return response.json();
}

export const dataService = {
  async collections() {
    if(DATA_MODE==='demo') return demoCollections;
    const response = await request('/api/collections');
    return response.collections || response;
  },
  async documents() {
    if(DATA_MODE==='demo') return demoDocuments;
    const response = await request('/api/documents');
    return response.documents || response;
  },
  async history() {
    if(DATA_MODE==='demo') return demoHistory;
    const response = await request('/api/history');
    return response.history || response;
  },
  async analytics() {
    if(DATA_MODE==='demo') return demoAnalytics;
    return request('/api/analytics');
  },
  async search(payload) {
    if(DATA_MODE==='demo') return searchDemo(payload);
    return request('/api/search', {method:'POST', body:JSON.stringify(payload)});
  },
  async uploadDocument({ file, collectionId, title, documentId }) {
    if (DATA_MODE !== 'live') {
      throw new Error('Switch VITE_DATA_MODE to live to upload documents.');
    }
    const form = new FormData();
    form.append('file', file);
    form.append('collection_id', String(collectionId));
    if (title) form.append('title', title);
    if (documentId) form.append('document_id', String(documentId));

    // Deliberately do not send Content-Type; fetch adds the multipart boundary.
    const response = await fetch(`${API_BASE}/api/documents/upload`, {
      method: 'POST',
      body: form,
    });
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      const detail = body?.detail;
      const message = typeof detail === 'string'
        ? detail
        : (Array.isArray(detail) ? detail.map(item => item.msg).join('; ') : response.statusText);
      throw new Error(`Upload failed (${response.status}): ${message}`);
    }
    return response.json();
  }
};
