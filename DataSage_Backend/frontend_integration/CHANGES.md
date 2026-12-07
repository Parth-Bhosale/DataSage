# Two small edits in your EXISTING React frontend

Do not replace your already-working frontend project.

## 1. Edit `DataSage_Frontend/.env`

```dotenv
VITE_DATA_MODE=live
VITE_API_BASE_URL=http://127.0.0.1:8000
```

Restart `npm run dev` to pick up Vite environment changes.

## 2. Optional but recommended: correct the result label

In `DataSage_Frontend/src/App.jsx`, replace:

```jsx
{DATA_MODE==='demo'?'Passage preview (not AI-generated)':'Generated answer'}
```

with:

```jsx
{(DATA_MODE==='demo' || searchResult.answer?.model_name === 'extractive-preview')
  ? 'Retrieved passage (not AI-generated)'
  : 'Generated answer'}
```

The initial backend only returns a source passage, **not** AI-generated answers.

## 3. Choose Keyword retrieval for testing

The original React page defaults to **Hybrid**. Change the selection to **Keyword** in the UI until real embeddings and hybrid ranking are implemented.

Optionally, make Keyword the default in `ResearchPage`:

```jsx
const [strategy,setStrategy] = useState('keyword');
```

## Browser smoke test

1. `http://127.0.0.1:8000/api/health` must return JSON.
2. Open `http://localhost:5173` and look for **Live API** in the header.
3. Click Document Library to see the **actual PostgreSQL** records.
4. Try a Keyword search for `database indexing`.
5. Check Search History to verify a new run was recorded.

Vector and Hybrid are deliberately not supported in this backend milestone.
