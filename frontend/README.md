# Frontend — Code Repository Q&A Assistant

Simple React + Vite interface using plain CSS and the native `fetch` API. No Redux, no UI component libraries.

## Local Setup

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. By default the app calls `http://localhost:8000`. Override via environment variable:

```bash
VITE_API_URL=http://localhost:8000 npm run dev
```

## Build for Production

```bash
npm run build
npm run preview
```

## Components

- `src/api/client.js` — every REST call to the backend (`fetch`)
- `src/components/RepoForm.jsx` — submit GitHub URLs, poll `GET /jobs/{id}`, list repos
- `src/components/Chat.jsx` — ask questions, display answers, clickable citation chips, unverified warnings, thumbs up/down feedback
- `src/components/CodeViewer.jsx` — fetches cited file and highlights/scrolls to cited lines
- `src/components/StatusBadge.jsx` — colored pill for `queued`, `running`, `done`, `failed`
