# Frontend — Crypto Trader Web

Next.js (App Router, TypeScript strict, Tailwind CSS) frontend for the AI
Algorithmic Crypto Trading Platform. See the repository root docs
(`../CLAUDE.md`, `../ARCHITECTURE.md`) for full context — this file only
covers running the frontend locally.

No pages/features are implemented yet — this is Phase 1 infrastructure only.

## Structure

```
src/
├── app/          # Next.js App Router routes
├── components/   # Shared UI components
├── config/       # Typed environment/config access
├── hooks/        # Shared React hooks
├── lib/          # Framework-agnostic utilities
└── types/        # Shared TypeScript types
```

Absolute imports use the `@/*` alias (e.g. `@/lib/cn`).

## Setup

```bash
cd frontend
npm install
cp .env.example .env.local
```

## Running

```bash
npm run dev       # http://localhost:3000
```

## Testing

```bash
npm test              # run once
npm run test:watch    # watch mode
npm run test:coverage # with coverage report
```

## Linting & Formatting

```bash
npm run lint
npm run type-check
npm run format:check
```

## Build

```bash
npm run build
npm start
```
