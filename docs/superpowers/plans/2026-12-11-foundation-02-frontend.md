# Foundation Plan 2 - Frontend Shell Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A responsive React app shell matching the prototype's look, with Cognito sign-in through the backend, role-based navigation, membership switching, TOTP setup, and the agency Team page.

**Architecture:** Static Vite build served from S3/CloudFront on the same origin as the API. All server state through TanStack Query and a typed `openapi-fetch` client generated from the backend's OpenAPI document. The browser never sees tokens: it holds only the HttpOnly session cookie and sends the CSRF token from `/me` on writes. The UI hides what the user cannot do; the backend still enforces everything.

**Tech Stack:** Node 20, React 18.3, TypeScript 5.6, Vite 5.4, Tailwind CSS 3.4, React Router 6.28, TanStack Query 5, openapi-fetch / openapi-typescript, qrcode.react, Vitest 2, Testing Library, MSW 2.

**Spec:** `docs/superpowers/specs/2026-12-11-foundation-design.md` (section 7), with `2026-12-11-foundation-00-overview.md` Global Constraints.

## Global Constraints

See the overview file. Frontend-specific:
- Colours from the prototype: primary `#356AE6`, primary hover `#2450C4`, primary soft `#F1F5FE`, navy `#14243A`, body text `#5B6676`, muted `#475467`, border `#D5DBE5`, surface `#EEF1F5`, success `#14683F`, warning `#8A5200`. Font: Inter (self-hosted via `@fontsource/inter`).
- Mobile layout below the Tailwind `md` breakpoint (768 px): bottom tab bar. From `md` up: left sidebar.
- No `window.alert/confirm/prompt`; use in-app dialogs.
- No tokens in `localStorage`/`sessionStorage`.

## Conventions for every task

- Run commands from `frontend/` unless stated.
- Tests live next to code as `*.test.tsx`. API calls in tests are mocked with MSW handlers from `src/test/handlers.ts`.
- Commit messages use Conventional Commits and end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` when written by an agent.

## Navigation reference (from the prototype)

| Role | Mobile tabs (5) | Desktop sidebar |
|---|---|---|
| agency_admin / agency_staff | Home, Properties, Agreements, Activity, Profile | Dashboard, Properties, Agreements, Applications, Finance, Inspections, Issues and complaints, Messages, Documents, Activity, **Team** (needs `staff.view`), Profile |
| landlord | Home, Properties, Finance, Activity, Profile | Dashboard, My properties, Agreements, Finance, Inspections, Issues, Messages, Activity, Profile |
| tenant | Home, My Tenancy, Payments, Support, Profile | Home, My tenancy, Agreement, Payments, Inspections, Support, Messages, Profile |

Routes: `/home`, `/properties`, `/agreements`, `/applications`, `/finance`, `/inspections`, `/issues`, `/messages`, `/documents`, `/activity`, `/team`, `/profile`, `/tenancy`, `/payments`, `/support`, `/mfa-setup`. In the Foundation, everything except `/home`, `/team`, `/profile`, `/mfa-setup` renders the "Coming soon" page.

---

### Task F1: Frontend scaffold, Tailwind tokens, test setup

**Depends on:** nothing. **Parallel group:** wave 1.

**Files:**
- Create: `frontend/package.json`, `frontend/tsconfig.json`, `frontend/tsconfig.node.json`, `frontend/vite.config.ts`, `frontend/tailwind.config.ts`, `frontend/postcss.config.js`, `frontend/eslint.config.js`, `frontend/index.html`, `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/src/index.css`, `frontend/src/vite-env.d.ts`, `frontend/src/test/setup.ts`, `frontend/src/App.test.tsx`

**Interfaces:**
- Produces: npm scripts `dev`, `build`, `preview`, `test`, `lint`, `typecheck`, `gen:api`; Tailwind colour tokens `primary`, `primary-dark`, `primary-soft`, `navy`, `body`, `muted`, `line`, `surface`, `success`, `warning`; Vite dev proxy `/api -> http://localhost:8000`.

- [ ] **Step 1: Create the project files**

`frontend/package.json`:
```json
{
  "name": "property-platform-frontend",
  "private": true,
  "version": "0.1.0",
  "type": "module",
  "engines": { "node": ">=20 <21" },
  "scripts": {
    "dev": "vite",
    "build": "tsc -b && vite build",
    "preview": "vite preview",
    "test": "vitest run",
    "test:watch": "vitest",
    "lint": "eslint .",
    "typecheck": "tsc -b --noEmit",
    "gen:api": "openapi-typescript ./openapi.json -o ./src/api/schema.d.ts"
  },
  "dependencies": {
    "@fontsource/inter": "5.1.0",
    "@tanstack/react-query": "5.62.7",
    "openapi-fetch": "0.13.3",
    "qrcode.react": "4.1.0",
    "react": "18.3.1",
    "react-dom": "18.3.1",
    "react-router-dom": "6.28.0"
  },
  "devDependencies": {
    "@eslint/js": "9.16.0",
    "@testing-library/jest-dom": "6.6.3",
    "@testing-library/react": "16.1.0",
    "@testing-library/user-event": "14.5.2",
    "@types/react": "18.3.12",
    "@types/react-dom": "18.3.1",
    "@vitejs/plugin-react": "4.3.4",
    "autoprefixer": "10.4.20",
    "eslint": "9.16.0",
    "eslint-plugin-react-hooks": "5.1.0",
    "globals": "15.13.0",
    "jsdom": "25.0.1",
    "msw": "2.6.8",
    "openapi-typescript": "7.4.4",
    "postcss": "8.4.49",
    "tailwindcss": "3.4.16",
    "typescript": "5.6.3",
    "typescript-eslint": "8.18.0",
    "vite": "5.4.11",
    "vitest": "2.1.8"
  }
}
```
Run: `npm install` (creates `package-lock.json`; commit it).

`frontend/tsconfig.json`:
```json
{
  "compilerOptions": {
    "target": "ES2022",
    "lib": ["ES2022", "DOM", "DOM.Iterable"],
    "module": "ESNext",
    "moduleResolution": "Bundler",
    "jsx": "react-jsx",
    "strict": true,
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "noFallthroughCasesInSwitch": true,
    "skipLibCheck": true,
    "isolatedModules": true,
    "resolveJsonModule": true,
    "types": ["vitest/globals", "@testing-library/jest-dom"],
    "baseUrl": ".",
    "paths": { "@/*": ["src/*"] },
    "noEmit": true
  },
  "include": ["src"],
  "references": [{ "path": "./tsconfig.node.json" }]
}
```

`frontend/tsconfig.node.json`:
```json
{
  "compilerOptions": {
    "composite": true,
    "module": "ESNext",
    "moduleResolution": "Bundler",
    "skipLibCheck": true,
    "strict": true,
    "noEmit": false,
    "emitDeclarationOnly": true,
    "outDir": "node_modules/.tmp"
  },
  "include": ["vite.config.ts", "tailwind.config.ts"]
}
```

`frontend/vite.config.ts`:
```ts
/// <reference types="vitest" />
import react from "@vitejs/plugin-react";
import { fileURLToPath, URL } from "node:url";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://localhost:8000", changeOrigin: false } },
  },
  build: { sourcemap: true },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: false,
  },
});
```

`frontend/tailwind.config.ts`:
```ts
import type { Config } from "tailwindcss";

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        primary: "#356AE6",
        "primary-dark": "#2450C4",
        "primary-soft": "#F1F5FE",
        navy: "#14243A",
        body: "#5B6676",
        muted: "#475467",
        line: "#D5DBE5",
        surface: "#EEF1F5",
        success: "#14683F",
        warning: "#8A5200",
      },
      fontFamily: { sans: ["Inter", "system-ui", "sans-serif"] },
      borderRadius: { card: "14px" },
    },
  },
  plugins: [],
} satisfies Config;
```

`frontend/postcss.config.js`:
```js
export default { plugins: { tailwindcss: {}, autoprefixer: {} } };
```

`frontend/eslint.config.js`:
```js
import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import tseslint from "typescript-eslint";

export default tseslint.config(
  { ignores: ["dist", "src/api/schema.d.ts"] },
  {
    extends: [js.configs.recommended, ...tseslint.configs.recommended],
    files: ["**/*.{ts,tsx}"],
    languageOptions: { globals: globals.browser },
    plugins: { "react-hooks": reactHooks },
    rules: {
      ...reactHooks.configs.recommended.rules,
      "no-restricted-globals": ["error", "alert", "confirm", "prompt"],
      "no-restricted-properties": [
        "error",
        { object: "localStorage", message: "Do not store auth data in localStorage." },
        { object: "sessionStorage", message: "Do not store auth data in sessionStorage." },
      ],
    },
  },
);
```

`frontend/index.html`:
```html
<!doctype html>
<html lang="en-GB">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
    <meta name="theme-color" content="#14243A" />
    <title>Property Platform</title>
  </head>
  <body class="bg-surface font-sans text-navy antialiased">
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
```

`frontend/src/index.css`:
```css
@tailwind base;
@tailwind components;
@tailwind utilities;

:root { color-scheme: light; }
```

`frontend/src/vite-env.d.ts`:
```ts
/// <reference types="vite/client" />
```

`frontend/src/test/setup.ts`:
```ts
import "@testing-library/jest-dom/vitest";
```

- [ ] **Step 2: Write the failing test**

`frontend/src/App.test.tsx`:
```tsx
import { render, screen } from "@testing-library/react";
import App from "./App";

test("renders the product name", () => {
  render(<App />);
  expect(screen.getByText("Property Platform")).toBeInTheDocument();
});
```

- [ ] **Step 3: Run test to verify it fails**

Run: `npm test`
Expected: FAIL - `Failed to resolve import "./App"`.

- [ ] **Step 4: Implement**

`frontend/src/App.tsx`:
```tsx
export default function App() {
  return <h1 className="p-6 text-2xl font-bold">Property Platform</h1>;
}
```

`frontend/src/main.tsx`:
```tsx
import "@fontsource/inter/400.css";
import "@fontsource/inter/500.css";
import "@fontsource/inter/600.css";
import "@fontsource/inter/700.css";
import "./index.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
```

- [ ] **Step 5: Run tests, lint, typecheck, build**

Run: `npm test && npm run lint && npm run typecheck && npm run build`
Expected: 1 test passes; no lint or type errors; `dist/` produced.

- [ ] **Step 6: Commit**

```bash
git add frontend
git commit -m "feat(frontend): Vite React scaffold with Tailwind tokens and Vitest"
```

---

### Task F2: Design system components

**Depends on:** F1. **Parallel group:** wave 2.

**Files:**
- Create: `frontend/src/ui/Button.tsx`, `frontend/src/ui/Card.tsx`, `frontend/src/ui/Badge.tsx`, `frontend/src/ui/Hero.tsx`, `frontend/src/ui/ListRow.tsx`, `frontend/src/ui/KeyValue.tsx`, `frontend/src/ui/EmptyState.tsx`, `frontend/src/ui/Spinner.tsx`, `frontend/src/ui/Dialog.tsx`, `frontend/src/ui/Toast.tsx`, `frontend/src/ui/index.ts`, `frontend/src/ui/ui.test.tsx`

**Interfaces:**
- Produces (all exported from `@/ui`):
  - `Button({ variant?: "primary" | "secondary" | "destructive" | "ghost", loading?: boolean, ...buttonProps })`
  - `Card({ title?: string, children, className? })`
  - `Badge({ tone: "gray" | "purple" | "amber" | "blue" | "red" | "green", children })`
  - `Hero({ title: string, subtitle?: string, items?: { label: string; value: string }[] })` - navy summary card
  - `ListRow({ title: string, subtitle?: string, right?: ReactNode, onClick?: () => void })`
  - `KeyValue({ rows: { label: string; value: ReactNode }[] })`
  - `EmptyState({ title: string, text?: string, action?: ReactNode })`
  - `Spinner({ label?: string })`
  - `Dialog({ open: boolean, title: string, children, onClose: () => void, actions?: ReactNode })` - in-app modal with `role="dialog"`, Escape closes
  - `ToastProvider`, `useToast(): { show(message: string, tone?: "info" | "error"): void }`

- [ ] **Step 1: Write the failing tests**

`frontend/src/ui/ui.test.tsx`:
```tsx
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Badge, Button, Dialog, KeyValue, ToastProvider, useToast } from "@/ui";

test("button variants and loading state", () => {
  render(<><Button>Save</Button><Button variant="destructive" loading>Remove</Button></>);
  expect(screen.getByRole("button", { name: "Save" })).toHaveClass("bg-primary");
  const remove = screen.getByRole("button", { name: /Remove/ });
  expect(remove).toBeDisabled();
  expect(remove).toHaveAttribute("aria-busy", "true");
});

test("badge tone classes", () => {
  render(<Badge tone="amber">Awaiting</Badge>);
  expect(screen.getByText("Awaiting")).toHaveClass("bg-amber-50");
});

test("key value rows", () => {
  render(<KeyValue rows={[{ label: "Email", value: "a@b.test" }]} />);
  expect(screen.getByText("Email")).toBeInTheDocument();
  expect(screen.getByText("a@b.test")).toBeInTheDocument();
});

test("dialog closes on Escape", async () => {
  const onClose = vi.fn();
  render(<Dialog open title="Remove member" onClose={onClose}>Sure?</Dialog>);
  expect(screen.getByRole("dialog", { name: "Remove member" })).toBeInTheDocument();
  await userEvent.keyboard("{Escape}");
  expect(onClose).toHaveBeenCalled();
});

function ToastButton() {
  const toast = useToast();
  return <button onClick={() => toast.show("Invitation sent")}>go</button>;
}

test("toast shows a message", async () => {
  render(<ToastProvider><ToastButton /></ToastProvider>);
  await userEvent.click(screen.getByText("go"));
  expect(screen.getByRole("status")).toHaveTextContent("Invitation sent");
});
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `npm test -- src/ui`
Expected: FAIL - `Failed to resolve import "@/ui"`.

- [ ] **Step 3: Implement**

`frontend/src/ui/Button.tsx`:
```tsx
import type { ButtonHTMLAttributes } from "react";

const VARIANTS = {
  primary: "bg-primary text-white hover:bg-primary-dark",
  secondary: "bg-white text-navy border border-line hover:bg-surface",
  destructive: "bg-white text-red-700 border border-red-200 hover:bg-red-50",
  ghost: "bg-transparent text-primary hover:bg-primary-soft",
} as const;

type Props = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: keyof typeof VARIANTS;
  loading?: boolean;
};

export function Button({ variant = "primary", loading = false, className = "", disabled, children, ...rest }: Props) {
  return (
    <button
      {...rest}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={`inline-flex h-11 items-center justify-center gap-2 rounded-xl px-4 text-sm font-semibold transition disabled:opacity-60 ${VARIANTS[variant]} ${className}`}
    >
      {loading && <span className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent" />}
      {children}
    </button>
  );
}
```

`frontend/src/ui/Card.tsx`:
```tsx
import type { ReactNode } from "react";

export function Card({ title, children, className = "" }: { title?: string; children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-card border border-line bg-white p-4 ${className}`}>
      {title && <h2 className="mb-3 text-base font-semibold text-navy">{title}</h2>}
      {children}
    </section>
  );
}
```

`frontend/src/ui/Badge.tsx`:
```tsx
import type { ReactNode } from "react";

const TONES = {
  gray: "bg-gray-100 text-gray-700",
  purple: "bg-purple-50 text-purple-700",
  amber: "bg-amber-50 text-warning",
  blue: "bg-primary-soft text-primary-dark",
  red: "bg-red-50 text-red-700",
  green: "bg-green-50 text-success",
} as const;

export type BadgeTone = keyof typeof TONES;

export function Badge({ tone, children }: { tone: BadgeTone; children: ReactNode }) {
  return <span className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ${TONES[tone]}`}>{children}</span>;
}
```

`frontend/src/ui/Hero.tsx`:
```tsx
export function Hero({ title, subtitle, items = [] }: { title: string; subtitle?: string; items?: { label: string; value: string }[] }) {
  return (
    <section className="rounded-card bg-navy p-5 text-white">
      <h2 className="text-lg font-bold">{title}</h2>
      {subtitle && <p className="mt-1 text-sm text-white/70">{subtitle}</p>}
      {items.length > 0 && (
        <dl className="mt-4 grid grid-cols-2 gap-3">
          {items.map((i) => (
            <div key={i.label}>
              <dt className="text-xs text-white/60">{i.label}</dt>
              <dd className="text-base font-semibold">{i.value}</dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}
```

`frontend/src/ui/ListRow.tsx`:
```tsx
import type { ReactNode } from "react";

export function ListRow({ title, subtitle, right, onClick }: { title: string; subtitle?: string; right?: ReactNode; onClick?: () => void }) {
  const body = (
    <>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-semibold text-navy">{title}</span>
        {subtitle && <span className="block truncate text-xs text-body">{subtitle}</span>}
      </span>
      {right}
    </>
  );
  const cls = "flex w-full items-center gap-3 border-b border-surface px-1 py-3 text-left last:border-0";
  return onClick ? <button type="button" className={`${cls} hover:bg-surface`} onClick={onClick}>{body}</button> : <div className={cls}>{body}</div>;
}
```

`frontend/src/ui/KeyValue.tsx`:
```tsx
import type { ReactNode } from "react";

export function KeyValue({ rows }: { rows: { label: string; value: ReactNode }[] }) {
  return (
    <dl className="divide-y divide-surface">
      {rows.map((r) => (
        <div key={r.label} className="flex items-center justify-between gap-4 py-2.5 text-sm">
          <dt className="text-body">{r.label}</dt>
          <dd className="text-right font-semibold text-navy">{r.value}</dd>
        </div>
      ))}
    </dl>
  );
}
```

`frontend/src/ui/EmptyState.tsx`:
```tsx
import type { ReactNode } from "react";

export function EmptyState({ title, text, action }: { title: string; text?: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 rounded-card border border-dashed border-line bg-white p-8 text-center">
      <p className="font-semibold text-navy">{title}</p>
      {text && <p className="max-w-sm text-sm text-body">{text}</p>}
      {action}
    </div>
  );
}
```

`frontend/src/ui/Spinner.tsx`:
```tsx
export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div role="status" className="flex items-center justify-center gap-2 p-6 text-sm text-body">
      <span className="h-5 w-5 animate-spin rounded-full border-2 border-primary border-t-transparent" />
      {label}
    </div>
  );
}
```

`frontend/src/ui/Dialog.tsx`:
```tsx
import { useEffect, useId, type ReactNode } from "react";

export function Dialog({ open, title, children, onClose, actions }: { open: boolean; title: string; children: ReactNode; onClose: () => void; actions?: ReactNode }) {
  const titleId = useId();
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-navy/40 p-4 md:items-center" onClick={onClose}>
      <div role="dialog" aria-modal="true" aria-labelledby={titleId} className="w-full max-w-md rounded-card bg-white p-5" onClick={(e) => e.stopPropagation()}>
        <h2 id={titleId} className="text-lg font-bold text-navy">{title}</h2>
        <div className="mt-2 text-sm text-body">{children}</div>
        {actions && <div className="mt-5 flex justify-end gap-2">{actions}</div>}
      </div>
    </div>
  );
}
```

`frontend/src/ui/Toast.tsx`:
```tsx
import { createContext, useCallback, useContext, useState, type ReactNode } from "react";

type Tone = "info" | "error";
type ToastApi = { show: (message: string, tone?: Tone) => void };
const ToastContext = createContext<ToastApi | null>(null);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<{ message: string; tone: Tone } | null>(null);
  const show = useCallback((message: string, tone: Tone = "info") => {
    setToast({ message, tone });
    window.setTimeout(() => setToast(null), 3500);
  }, []);
  return (
    <ToastContext.Provider value={{ show }}>
      {children}
      {toast && (
        <div role="status" className={`fixed left-1/2 top-4 z-50 -translate-x-1/2 rounded-xl px-4 py-3 text-sm font-semibold text-white shadow-lg ${toast.tone === "error" ? "bg-red-700" : "bg-navy"}`}>
          {toast.message}
        </div>
      )}
    </ToastContext.Provider>
  );
}

export function useToast(): ToastApi {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error("useToast must be used inside ToastProvider");
  return ctx;
}
```

`frontend/src/ui/index.ts`:
```ts
export { Badge, type BadgeTone } from "./Badge";
export { Button } from "./Button";
export { Card } from "./Card";
export { Dialog } from "./Dialog";
export { EmptyState } from "./EmptyState";
export { Hero } from "./Hero";
export { KeyValue } from "./KeyValue";
export { ListRow } from "./ListRow";
export { Spinner } from "./Spinner";
export { ToastProvider, useToast } from "./Toast";
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `npm test -- src/ui && npm run lint && npm run typecheck`
Expected: 5 tests pass; no lint or type errors.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/ui
git commit -m "feat(frontend): design system components from the prototype"
```

---

### Task F3: Typed API client, CSRF and session-expiry handling, MSW test server

**Depends on:** F2, B15 (needs the backend's OpenAPI export). **Parallel group:** wave 11.

**Files:**
- Create: `frontend/openapi.json` (generated), `frontend/src/api/schema.d.ts` (generated), `frontend/src/api/client.ts`, `frontend/src/api/errors.ts`, `frontend/src/api/client.test.ts`, `frontend/src/test/fixtures.ts`, `frontend/src/test/handlers.ts`, `frontend/src/test/server.ts`
- Modify: `frontend/src/test/setup.ts`

**Interfaces:**
- Consumes: `python -m app.cli export-openapi` (B15).
- Produces:
  - `api` (openapi-fetch client typed by `paths`), `setCsrfToken(token: string | null): void`, `SESSION_EXPIRED_EVENT = "pp:session-expired"`. Unsafe methods carry `X-CSRF-Token`; any 401 except from `/api/v1/auth/me` dispatches `SESSION_EXPIRED_EVENT` on `window`.
  - `Problem` type, `ApiError` (`.problem: Problem`), `unwrap<T>(result) -> T` (throws `ApiError` for non-2xx).
  - Type aliases in `@/api/client`: `Me = components["schemas"]["MeOut"]`, `Membership = components["schemas"]["MembershipOut"]`, `Member = components["schemas"]["MemberOut"]`.
  - Test kit: `meFixture(role: "agency_admin" | "agency_staff" | "landlord" | "tenant", overrides?: Partial<Me>) -> Me`; MSW `server` with default handlers (`GET /api/v1/auth/me` -> 401). Tests override with `server.use(...)`.
  - Regeneration command (repo root): `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api)`.

- [ ] **Step 1: Generate the schema**

Run (repo root): `(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api)`
Expected: `frontend/openapi.json` and `frontend/src/api/schema.d.ts` exist; `schema.d.ts` contains `"/api/v1/auth/me"`.

- [ ] **Step 2: Test infrastructure**

`frontend/src/test/fixtures.ts`:
```ts
import type { Me } from "@/api/client";

type Role = "agency_admin" | "agency_staff" | "landlord" | "tenant";

const PERMS: Record<Role, string[]> = {
  agency_admin: ["audit.view", "profile.view", "staff.invite", "staff.remove", "staff.view"],
  agency_staff: ["profile.view", "staff.view"],
  landlord: ["profile.view"],
  tenant: ["profile.view"],
};

export function meFixture(role: Role, overrides: Partial<Me> = {}): Me {
  const membership = {
    id: "00000000-0000-0000-0000-0000000000a1",
    agency_id: "00000000-0000-0000-0000-00000000aa01",
    agency_name: "Prime Property Management",
    role,
  };
  return {
    user: { id: "00000000-0000-0000-0000-0000000000u1", email: "emma.carter@example.test", full_name: "Emma Carter" },
    memberships: [membership],
    active_membership_id: membership.id,
    permissions: PERMS[role],
    csrf_token: "csrf-test",
    mfa_setup_required: false,
    ...overrides,
  };
}
```

`frontend/src/test/handlers.ts`:
```ts
import { http, HttpResponse } from "msw";

export const handlers = [
  http.get("*/api/v1/auth/me", () =>
    HttpResponse.json({ type: "session-expired", title: "Your session has expired", status: 401 }, { status: 401 }),
  ),
];
```

`frontend/src/test/server.ts`:
```ts
import { setupServer } from "msw/node";
import { handlers } from "./handlers";

export const server = setupServer(...handlers);
```

`frontend/src/test/setup.ts` (full replacement):
```ts
import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { server } from "./server";

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => {
  server.resetHandlers();
  cleanup();
});
afterAll(() => server.close());
```

- [ ] **Step 3: Write the failing tests**

`frontend/src/api/client.test.ts`:
```ts
import { http, HttpResponse } from "msw";
import { server } from "@/test/server";
import { api, SESSION_EXPIRED_EVENT, setCsrfToken } from "./client";
import { ApiError, unwrap } from "./errors";

test("sends the CSRF token on unsafe requests only", async () => {
  const seen: Record<string, string | null> = {};
  server.use(
    http.get("*/api/v1/members", ({ request }) => {
      seen.get = request.headers.get("x-csrf-token");
      return HttpResponse.json({ items: [], next_cursor: null });
    }),
    http.post("*/api/v1/members/invite", ({ request }) => {
      seen.post = request.headers.get("x-csrf-token");
      return HttpResponse.json({}, { status: 201 });
    }),
  );
  setCsrfToken("tok-1");
  await api.GET("/api/v1/members");
  await api.POST("/api/v1/members/invite", { body: { email: "a@b.test", full_name: "A", role: "tenant" } });
  expect(seen).toEqual({ get: null, post: "tok-1" });
});

test("401 outside /me dispatches the session-expired event", async () => {
  server.use(http.get("*/api/v1/members", () => HttpResponse.json({ type: "session-expired" }, { status: 401 })));
  const listener = vi.fn();
  window.addEventListener(SESSION_EXPIRED_EVENT, listener);
  await api.GET("/api/v1/members");
  await api.GET("/api/v1/auth/me"); // default handler: 401, must NOT fire
  window.removeEventListener(SESSION_EXPIRED_EVENT, listener);
  expect(listener).toHaveBeenCalledTimes(1);
});

test("unwrap throws ApiError with the problem body", async () => {
  server.use(
    http.delete("*/api/v1/members/:id", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "last admin" }, { status: 409 }),
    ),
  );
  const result = await api.DELETE("/api/v1/members/{membership_id}", { params: { path: { membership_id: "x" } } });
  expect(() => unwrap(result)).toThrow(ApiError);
  try {
    unwrap(result);
  } catch (e) {
    expect((e as ApiError).problem.type).toBe("conflict");
    expect((e as ApiError).message).toBe("last admin");
  }
});
```

- [ ] **Step 4: Run tests to verify they fail**

Run: `npm test -- src/api`
Expected: FAIL - `Failed to resolve import "./client"`.

- [ ] **Step 5: Implement**

`frontend/src/api/errors.ts`:
```ts
export type Problem = {
  type: string;
  title: string;
  status: number;
  detail?: string | null;
  request_id?: string | null;
};

export class ApiError extends Error {
  constructor(public readonly problem: Problem) {
    super(problem.detail || problem.title);
    this.name = "ApiError";
  }
}

function toProblem(error: unknown, response: Response): Problem {
  if (error && typeof error === "object" && "type" in error) {
    const p = error as Partial<Problem>;
    return { type: String(p.type), title: p.title ?? "Request failed", status: p.status ?? response.status, detail: p.detail, request_id: p.request_id };
  }
  return { type: "http-error", title: "Request failed", status: response.status };
}

export function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (result.error !== undefined || !result.response.ok) {
    throw new ApiError(toProblem(result.error, result.response));
  }
  return result.data as T;
}
```

`frontend/src/api/client.ts`:
```ts
import createClient, { type Middleware } from "openapi-fetch";
import type { components, paths } from "./schema";

export type Me = components["schemas"]["MeOut"];
export type Membership = components["schemas"]["MembershipOut"];
export type Member = components["schemas"]["MemberOut"];

export const SESSION_EXPIRED_EVENT = "pp:session-expired";
const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);
let csrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

const authMiddleware: Middleware = {
  onRequest({ request }) {
    if (UNSAFE.has(request.method) && csrfToken) request.headers.set("X-CSRF-Token", csrfToken);
    return request;
  },
  onResponse({ request, response }) {
    if (response.status === 401 && !new URL(request.url).pathname.endsWith("/api/v1/auth/me")) {
      window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
    }
    return response;
  },
};

export const api = createClient<paths>({ baseUrl: window.location.origin, credentials: "same-origin" });
api.use(authMiddleware);
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `npm test && npm run lint && npm run typecheck`
Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add frontend
git commit -m "feat(frontend): typed API client with CSRF header and session-expiry event"
```

---

### Task F4: Auth provider, welcome screen, login errors, session-expired notice

**Depends on:** F3. **Parallel group:** wave 12.

**Files:**
- Create: `frontend/src/auth/AuthProvider.tsx`, `frontend/src/auth/loginRedirect.ts`, `frontend/src/auth/SessionExpiredNotice.tsx`, `frontend/src/pages/Welcome.tsx`, `frontend/src/pages/Home.tsx`, `frontend/src/routes.tsx`, `frontend/src/auth/auth.test.tsx`, `frontend/src/test/render.tsx`
- Modify: `frontend/src/App.tsx` (full replacement), `frontend/src/App.test.tsx` (full replacement)

**Interfaces:**
- Consumes: `api`, `unwrap`, `setCsrfToken`, `SESSION_EXPIRED_EVENT`, `Me` (F3); `@/ui` (F2).
- Produces:
  - `AuthProvider`, `useAuth(): { me: Me | null; loading: boolean; refresh(): Promise<void>; activeMembership: Membership | null; role: string | null; can(permission: string): boolean }`.
  - `loginRedirect.go(): void` (navigates to `/api/v1/auth/login`; an object so tests can spy on it).
  - `AppRoutes` in `src/routes.tsx` - unauthenticated: everything renders `Welcome`; authenticated: `/home` -> `Home`, `/` redirects to `/home`. (F5 wraps these in the layout; F6 adds MFA/profile routes.)
  - `renderWithProviders(ui, { route?: string })` test helper (QueryClient with retries off, ToastProvider, AuthProvider, MemoryRouter).
  - Login error copy keyed by `login_error`: `cancelled`, `expired`, `failed`, `no_access`.

- [ ] **Step 1: Write the test helper and failing tests**

`frontend/src/test/render.tsx`:
```tsx
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { AuthProvider } from "@/auth/AuthProvider";
import { ToastProvider } from "@/ui";

export function renderWithProviders(ui: ReactElement, { route = "/" }: { route?: string } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <AuthProvider>
          <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>,
  );
}
```

`frontend/src/auth/auth.test.tsx`:
```tsx
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { SESSION_EXPIRED_EVENT } from "@/api/client";
import { AppRoutes } from "@/routes";
import { meFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { SessionExpiredNotice } from "./SessionExpiredNotice";
import { loginRedirect } from "./loginRedirect";

test("signed-out users see the welcome screen and can log in", async () => {
  const go = vi.spyOn(loginRedirect, "go").mockImplementation(() => {});
  renderWithProviders(<AppRoutes />);
  expect(await screen.findByText(/One Property\./)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Log in" }));
  expect(go).toHaveBeenCalled();
});

test.each([
  ["no_access", "Your account doesn't have access yet. Ask your agency to invite you."],
  ["expired", "Your sign-in link expired. Please try again."],
])("shows the %s login error", async (code, text) => {
  renderWithProviders(<AppRoutes />, { route: `/?login_error=${code}` });
  expect(await screen.findByText(text)).toBeInTheDocument();
});

test("signed-in users land on home with a greeting", async () => {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_admin"))));
  renderWithProviders(<AppRoutes />, { route: "/" });
  expect(await screen.findByRole("heading", { name: /Emma/ })).toBeInTheDocument();
  expect(screen.getByText("Prime Property Management")).toBeInTheDocument();
});

test("session-expired event shows the notice", async () => {
  const go = vi.spyOn(loginRedirect, "go").mockImplementation(() => {});
  renderWithProviders(<SessionExpiredNotice />);
  window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
  expect(await screen.findByRole("dialog", { name: "Your session has expired" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Log in again" }));
  expect(go).toHaveBeenCalled();
});
```

`frontend/src/App.test.tsx` (full replacement):
```tsx
import { render, screen } from "@testing-library/react";
import App from "./App";

test("app boots to the welcome screen when signed out", async () => {
  render(<App />);
  expect(await screen.findByRole("button", { name: "Log in" })).toBeInTheDocument();
});
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `npm test`
Expected: FAIL - `Failed to resolve import "@/routes"`.

- [ ] **Step 3: Implement**

`frontend/src/auth/loginRedirect.ts`:
```ts
export const LOGIN_URL = "/api/v1/auth/login";

export const loginRedirect = {
  go(): void {
    window.location.assign(LOGIN_URL);
  },
};
```

`frontend/src/auth/AuthProvider.tsx`:
```tsx
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useMemo, type ReactNode } from "react";
import { api, setCsrfToken, type Me, type Membership } from "@/api/client";
import { unwrap } from "@/api/errors";

type AuthApi = {
  me: Me | null;
  loading: boolean;
  refresh: () => Promise<void>;
  activeMembership: Membership | null;
  role: string | null;
  can: (permission: string) => boolean;
};

const AuthContext = createContext<AuthApi | null>(null);
export const ME_KEY = ["me"] as const;

async function fetchMe(): Promise<Me | null> {
  const result = await api.GET("/api/v1/auth/me");
  if (result.response.status === 401) return null;
  return unwrap(result);
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const query = useQuery({ queryKey: ME_KEY, queryFn: fetchMe, staleTime: 60_000, retry: false });
  const me = query.data ?? null;

  useEffect(() => setCsrfToken(me?.csrf_token ?? null), [me?.csrf_token]);

  const value = useMemo<AuthApi>(() => {
    const activeMembership = me?.memberships.find((m) => m.id === me.active_membership_id) ?? null;
    return {
      me,
      loading: query.isPending,
      refresh: () => queryClient.invalidateQueries({ queryKey: ME_KEY }),
      activeMembership,
      role: activeMembership?.role ?? null,
      can: (permission) => me?.permissions.includes(permission) ?? false,
    };
  }, [me, query.isPending, queryClient]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthApi {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
```

`frontend/src/auth/SessionExpiredNotice.tsx`:
```tsx
import { useEffect, useState } from "react";
import { SESSION_EXPIRED_EVENT } from "@/api/client";
import { Button, Dialog } from "@/ui";
import { loginRedirect } from "./loginRedirect";

export function SessionExpiredNotice() {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const onExpired = () => setOpen(true);
    window.addEventListener(SESSION_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, onExpired);
  }, []);
  return (
    <Dialog
      open={open}
      title="Your session has expired"
      onClose={() => setOpen(false)}
      actions={<Button onClick={() => loginRedirect.go()}>Log in again</Button>}
    >
      For your security you were signed out after a period of inactivity.
    </Dialog>
  );
}
```

`frontend/src/pages/Welcome.tsx`:
```tsx
import { useSearchParams } from "react-router-dom";
import { loginRedirect } from "@/auth/loginRedirect";
import { Button } from "@/ui";

const LOGIN_ERRORS: Record<string, string> = {
  cancelled: "Sign-in was cancelled.",
  expired: "Your sign-in link expired. Please try again.",
  failed: "We couldn't sign you in. Please try again.",
  no_access: "Your account doesn't have access yet. Ask your agency to invite you.",
};

export function Welcome() {
  const [params] = useSearchParams();
  const error = LOGIN_ERRORS[params.get("login_error") ?? ""];
  return (
    <main className="flex min-h-screen items-stretch justify-center bg-navy text-white">
      <div className="flex w-full max-w-md flex-col justify-between px-7 py-16">
        <div>
          <div className="mb-14 flex h-14 w-14 items-center justify-center rounded-2xl bg-primary" aria-hidden>
            <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z" /></svg>
          </div>
          <h1 className="text-4xl font-extrabold leading-tight tracking-tight">
            One Property.<br />One Platform.<br />Complete Control.
          </h1>
          <p className="mt-5 text-base text-white/75">
            Properties, agreements, rent, inspections and issues in one place for agencies, landlords and tenants.
          </p>
          {error && <p role="alert" className="mt-6 rounded-xl bg-red-500/15 px-4 py-3 text-sm text-red-100">{error}</p>}
        </div>
        <Button className="mt-12 w-full" onClick={() => loginRedirect.go()}>Log in</Button>
      </div>
    </main>
  );
}
```

`frontend/src/pages/Home.tsx`:
```tsx
import { useAuth } from "@/auth/AuthProvider";
import { Card, Hero } from "@/ui";

function greeting(date = new Date()): string {
  const h = date.getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

export function Home() {
  const { me, activeMembership } = useAuth();
  const firstName = me?.user.full_name.split(" ")[0] || "there";
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold text-navy">{greeting()}, {firstName}</h1>
        <p className="text-sm text-body">{activeMembership?.agency_name}</p>
      </div>
      <Hero title="Your dashboard is on its way" subtitle="Properties, agreements, rent and issues arrive in the next releases." />
      <Card title="What you can do now">
        <p className="text-sm text-body">Manage your profile and sign-in security. Agency admins can invite their team, landlords and tenants.</p>
      </Card>
    </div>
  );
}
```

`frontend/src/routes.tsx`:
```tsx
import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { Home } from "@/pages/Home";
import { Welcome } from "@/pages/Welcome";
import { Spinner } from "@/ui";

export function AppRoutes() {
  const { me, loading } = useAuth();
  if (loading) return <Spinner />;
  if (!me) {
    return (
      <Routes>
        <Route path="*" element={<Welcome />} />
      </Routes>
    );
  }
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/home" replace />} />
      <Route path="/home" element={<Home />} />
      <Route path="*" element={<Navigate to="/home" replace />} />
    </Routes>
  );
}
```

`frontend/src/App.tsx` (full replacement):
```tsx
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter } from "react-router-dom";
import { AuthProvider } from "@/auth/AuthProvider";
import { SessionExpiredNotice } from "@/auth/SessionExpiredNotice";
import { AppRoutes } from "@/routes";
import { ToastProvider } from "@/ui";

const queryClient = new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } } });

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <AuthProvider>
          <BrowserRouter>
            <SessionExpiredNotice />
            <AppRoutes />
          </BrowserRouter>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
  );
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `npm test && npm run lint && npm run typecheck`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add frontend
git commit -m "feat(frontend): auth provider, welcome screen and session-expiry notice"
```

---

### Task F5: App layout, role navigation, Coming soon and Not found pages

**Depends on:** F4. **Parallel group:** wave 13.

**Files:**
- Create: `frontend/src/layout/nav.ts`, `frontend/src/layout/Icon.tsx`, `frontend/src/layout/AppLayout.tsx`, `frontend/src/pages/ComingSoon.tsx`, `frontend/src/pages/NotFound.tsx`, `frontend/src/layout/layout.test.tsx`
- Modify: `frontend/src/routes.tsx` (full replacement)

**Interfaces:**
- Consumes: `useAuth` (F4), `@/ui` (F2).
- Produces:
  - `nav.ts`: `type RoleGroup = "agency" | "landlord" | "tenant"`, `roleGroup(role: string | null): RoleGroup`, `ROLE_LABELS: Record<string, string>`, `type NavItem = { label: string; to: string; icon: IconName; permission?: string }`, `MOBILE_TABS: Record<RoleGroup, NavItem[]>`, `SIDEBAR: Record<RoleGroup, NavItem[]>`, `COMING_SOON_ROUTES: { path: string; title: string }[]`, `initials(fullName: string): string`.
  - `Icon({ name: IconName, className? })` with names `home building file users wallet clip alert msg receipt activity user team`.
  - `AppLayout` - sidebar `<nav aria-label="Main">` (hidden below `md`), bottom tabs `<nav aria-label="Tabs">` (hidden from `md`), header with agency name and initials avatar, `<Outlet />`.
  - `ComingSoon({ title })`, `NotFound()`.

- [ ] **Step 1: Write the failing tests**

`frontend/src/layout/layout.test.tsx`:
```tsx
import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";
import { initials, roleGroup } from "./nav";

function signIn(role: Parameters<typeof meFixture>[0]) {
  server.use(http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))));
}

test("agency admin sees the full agency sidebar including Team", async () => {
  signIn("agency_admin");
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const main = await screen.findByRole("navigation", { name: "Main" });
  for (const label of ["Dashboard", "Properties", "Agreements", "Applications", "Issues and complaints", "Team", "Profile"]) {
    expect(within(main).getByRole("link", { name: label })).toBeInTheDocument();
  }
  const tabs = screen.getByRole("navigation", { name: "Tabs" });
  expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Home", "Properties", "Agreements", "Activity", "Profile"]);
});

test("tenant navigation has tenancy items and no Team", async () => {
  signIn("tenant");
  renderWithProviders(<AppRoutes />, { route: "/home" });
  const main = await screen.findByRole("navigation", { name: "Main" });
  expect(within(main).getByRole("link", { name: "My tenancy" })).toBeInTheDocument();
  expect(within(main).queryByRole("link", { name: "Team" })).toBeNull();
  const tabs = screen.getByRole("navigation", { name: "Tabs" });
  expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Home", "My Tenancy", "Payments", "Support", "Profile"]);
});

test("unbuilt sections show Coming soon", async () => {
  signIn("landlord");
  renderWithProviders(<AppRoutes />, { route: "/finance" });
  expect(await screen.findByRole("heading", { name: "Finance" })).toBeInTheDocument();
  expect(screen.getByText("Coming soon")).toBeInTheDocument();
});

test("unknown routes show Not found", async () => {
  signIn("landlord");
  renderWithProviders(<AppRoutes />, { route: "/nope" });
  expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
});

test("helpers", () => {
  expect(initials("Emma Carter")).toBe("EC");
  expect(initials("Cher")).toBe("C");
  expect(roleGroup("agency_staff")).toBe("agency");
  expect(roleGroup("tenant")).toBe("tenant");
});
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `npm test -- src/layout`
Expected: FAIL - `Failed to resolve import "./nav"`.

- [ ] **Step 3: Implement navigation config and icons**

`frontend/src/layout/Icon.tsx`:
```tsx
const PATHS = {
  home: "M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z",
  building: "M4 21V5a1 1 0 0 1 1-1h9a1 1 0 0 1 1 1v16M15 9h4a1 1 0 0 1 1 1v11M8 8h3M8 12h3M8 16h3M3 21h18",
  file: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5M9 13h6M9 17h6",
  users: "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8M22 21v-2a4 4 0 0 0-3-3.9M16 3.1a4 4 0 0 1 0 7.8",
  wallet: "M3 7a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM3 10h18",
  clip: "M9 4h6a1 1 0 0 1 1 1v1H8V5a1 1 0 0 1 1-1M8 6H6a1 1 0 0 0-1 1v13a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V7a1 1 0 0 0-1-1h-2M9 14l2 2 4-4",
  alert: "M12 3l9 16H3zM12 10v4M12 17h.01",
  msg: "M21 12a8 8 0 0 1-11.6 7.1L3 21l1.9-6.4A8 8 0 1 1 21 12",
  receipt: "M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6",
  activity: "M3 12h4l3-8 4 16 3-8h4",
  user: "M20 21a8 8 0 0 0-16 0M12 13a5 5 0 1 0 0-10 5 5 0 0 0 0 10",
  team: "M17 20v-1a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v1M10 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8M21 20v-1a3 3 0 0 0-2-2.8M17 4a3 3 0 0 1 0 6",
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({ name, className = "h-5 w-5" }: { name: IconName; className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d={PATHS[name]} />
    </svg>
  );
}
```

`frontend/src/layout/nav.ts`:
```ts
import type { IconName } from "./Icon";

export type RoleGroup = "agency" | "landlord" | "tenant";
export type NavItem = { label: string; to: string; icon: IconName; permission?: string };

export const ROLE_LABELS: Record<string, string> = {
  agency_admin: "Agency admin",
  agency_staff: "Agency staff",
  landlord: "Landlord",
  tenant: "Tenant",
};

export function roleGroup(role: string | null): RoleGroup {
  if (role === "landlord") return "landlord";
  if (role === "tenant") return "tenant";
  return "agency";
}

export function initials(fullName: string): string {
  const parts = fullName.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

export const MOBILE_TABS: Record<RoleGroup, NavItem[]> = {
  agency: [
    { label: "Home", to: "/home", icon: "home" },
    { label: "Properties", to: "/properties", icon: "building" },
    { label: "Agreements", to: "/agreements", icon: "file" },
    { label: "Activity", to: "/activity", icon: "activity" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
  landlord: [
    { label: "Home", to: "/home", icon: "home" },
    { label: "Properties", to: "/properties", icon: "building" },
    { label: "Finance", to: "/finance", icon: "wallet" },
    { label: "Activity", to: "/activity", icon: "activity" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
  tenant: [
    { label: "Home", to: "/home", icon: "home" },
    { label: "My Tenancy", to: "/tenancy", icon: "file" },
    { label: "Payments", to: "/payments", icon: "wallet" },
    { label: "Support", to: "/support", icon: "msg" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
};

export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
  agency: [
    { label: "Dashboard", to: "/home", icon: "home" },
    { label: "Properties", to: "/properties", icon: "building" },
    { label: "Agreements", to: "/agreements", icon: "file" },
    { label: "Applications", to: "/applications", icon: "users" },
    { label: "Finance", to: "/finance", icon: "wallet" },
    { label: "Inspections", to: "/inspections", icon: "clip" },
    { label: "Issues and complaints", to: "/issues", icon: "alert" },
    { label: "Messages", to: "/messages", icon: "msg" },
    { label: "Documents", to: "/documents", icon: "receipt" },
    { label: "Activity", to: "/activity", icon: "activity" },
    { label: "Team", to: "/team", icon: "team", permission: "staff.view" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
  landlord: [
    { label: "Dashboard", to: "/home", icon: "home" },
    { label: "My properties", to: "/properties", icon: "building" },
    { label: "Agreements", to: "/agreements", icon: "file" },
    { label: "Finance", to: "/finance", icon: "wallet" },
    { label: "Inspections", to: "/inspections", icon: "clip" },
    { label: "Issues", to: "/issues", icon: "alert" },
    { label: "Messages", to: "/messages", icon: "msg" },
    { label: "Activity", to: "/activity", icon: "activity" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
  tenant: [
    { label: "Home", to: "/home", icon: "home" },
    { label: "My tenancy", to: "/tenancy", icon: "building" },
    { label: "Agreement", to: "/agreements", icon: "file" },
    { label: "Payments", to: "/payments", icon: "wallet" },
    { label: "Inspections", to: "/inspections", icon: "clip" },
    { label: "Support", to: "/support", icon: "alert" },
    { label: "Messages", to: "/messages", icon: "msg" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
};

export const COMING_SOON_ROUTES = [
  { path: "/properties", title: "Properties" },
  { path: "/agreements", title: "Agreements" },
  { path: "/applications", title: "Applications" },
  { path: "/finance", title: "Finance" },
  { path: "/inspections", title: "Inspections" },
  { path: "/issues", title: "Issues and complaints" },
  { path: "/messages", title: "Messages" },
  { path: "/documents", title: "Documents" },
  { path: "/activity", title: "Activity" },
  { path: "/tenancy", title: "My tenancy" },
  { path: "/payments", title: "Payments" },
  { path: "/support", title: "Support" },
];
```

- [ ] **Step 4: Implement layout and pages**

`frontend/src/layout/AppLayout.tsx`:
```tsx
import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { Icon } from "./Icon";
import { MOBILE_TABS, ROLE_LABELS, SIDEBAR, initials, roleGroup } from "./nav";

export function AppLayout() {
  const { me, role, activeMembership, can } = useAuth();
  const group = roleGroup(role);
  const sidebar = SIDEBAR[group].filter((i) => !i.permission || can(i.permission));
  const tabs = MOBILE_TABS[group];
  return (
    <div className="min-h-screen md:flex">
      <aside className="hidden w-64 shrink-0 flex-col bg-navy p-4 text-white md:flex">
        <div className="mb-6 flex items-center gap-3 px-2">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary"><Icon name="home" /></div>
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold">{activeMembership?.agency_name}</p>
            <p className="text-xs text-white/60">{ROLE_LABELS[role ?? ""] ?? ""}</p>
          </div>
        </div>
        <nav aria-label="Main" className="flex flex-col gap-1">
          {sidebar.map((item) => (
            <NavLink
              key={item.to + item.label}
              to={item.to}
              className={({ isActive }) => `flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium ${isActive ? "bg-white/10 text-white" : "text-white/70 hover:bg-white/5"}`}
            >
              <Icon name={item.icon} />
              {item.label}
            </NavLink>
          ))}
        </nav>
      </aside>

      <div className="flex min-h-screen flex-1 flex-col">
        <header className="flex items-center justify-between px-5 pb-2 pt-6 md:px-8">
          <p className="truncate text-sm font-semibold text-body">{activeMembership?.agency_name}</p>
          <NavLink to="/profile" aria-label="Profile" className="flex h-10 w-10 items-center justify-center rounded-full bg-primary text-sm font-bold text-white">
            {initials(me?.user.full_name ?? "")}
          </NavLink>
        </header>
        <main className="mx-auto w-full max-w-5xl flex-1 px-5 pb-28 md:px-8 md:pb-10">
          <Outlet />
        </main>
      </div>

      <nav aria-label="Tabs" className="fixed inset-x-0 bottom-0 z-40 flex border-t border-line bg-white pb-[env(safe-area-inset-bottom)] md:hidden">
        {tabs.map((item) => (
          <NavLink
            key={item.to + item.label}
            to={item.to}
            className={({ isActive }) => `flex flex-1 flex-col items-center gap-1 py-2 text-[11px] font-semibold ${isActive ? "text-primary" : "text-body"}`}
          >
            <Icon name={item.icon} />
            {item.label}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
```
Note: the tab label text is the link's accessible name, so the icon is `aria-hidden` (set in `Icon`).

`frontend/src/pages/ComingSoon.tsx`:
```tsx
import { EmptyState } from "@/ui";

export function ComingSoon({ title }: { title: string }) {
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold text-navy">{title}</h1>
      <EmptyState title="Coming soon" text="This part of the platform is being built and will appear here in a future release." />
    </div>
  );
}
```

`frontend/src/pages/NotFound.tsx`:
```tsx
import { Link } from "react-router-dom";

export function NotFound() {
  return (
    <div className="space-y-3 py-10 text-center">
      <h1 className="text-2xl font-bold text-navy">Page not found</h1>
      <p className="text-sm text-body">The page you were looking for doesn't exist.</p>
      <Link className="text-sm font-semibold text-primary" to="/home">Go to home</Link>
    </div>
  );
}
```

`frontend/src/routes.tsx` (full replacement):
```tsx
import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { AppLayout } from "@/layout/AppLayout";
import { COMING_SOON_ROUTES } from "@/layout/nav";
import { ComingSoon } from "@/pages/ComingSoon";
import { Home } from "@/pages/Home";
import { NotFound } from "@/pages/NotFound";
import { Welcome } from "@/pages/Welcome";
import { Spinner } from "@/ui";

export function AppRoutes() {
  const { me, loading } = useAuth();
  if (loading) return <Spinner />;
  if (!me) {
    return (
      <Routes>
        <Route path="*" element={<Welcome />} />
      </Routes>
    );
  }
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/home" replace />} />
      <Route element={<AppLayout />}>
        <Route path="/home" element={<Home />} />
        {COMING_SOON_ROUTES.map((r) => (
          <Route key={r.path} path={r.path} element={<ComingSoon title={r.title} />} />
        ))}
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `npm test && npm run lint && npm run typecheck`
Expected: all pass. (The F4 test "signed-in users land on home" still passes: `/` redirects to `/home` inside the layout.)

- [ ] **Step 6: Commit**

```bash
git add frontend
git commit -m "feat(frontend): responsive layout with role-based sidebar and bottom tabs"
```

---

### Task F6: Profile, membership switcher, logout, MFA setup

**Depends on:** F5. **Parallel group:** wave 14.

**Files:**
- Create: `frontend/src/pages/Profile.tsx`, `frontend/src/pages/MfaSetup.tsx`, `frontend/src/auth/externalRedirect.ts`, `frontend/src/pages/profile.test.tsx`
- Modify: `frontend/src/routes.tsx` (add `/profile`, `/mfa-setup`, and the MFA-only branch)

**Interfaces:**
- Consumes: `api`, `unwrap`, `ApiError` (F3); `useAuth`, `loginRedirect` (F4); `ROLE_LABELS` (F5); `@/ui`.
- Produces:
  - `/profile`: name, email, current role and agency; "Switch role" list when the user has more than one membership (POST `/api/v1/auth/switch-membership`, then refresh `/me`, toast "Now viewing as <Role>", go to `/home`); "Team" row for users with `staff.view` (mobile access to Team); "Two-factor sign-in" row linking to `/mfa-setup`; "Log out" (POST `/api/v1/auth/logout`, then `externalRedirect.go(logout_url)`).
  - `/mfa-setup`: calls POST `/api/v1/auth/mfa/setup` once, shows a QR code (`QRCodeSVG` of `otpauth_uri`) and the secret, accepts a 6-digit code (POST `/api/v1/auth/mfa/verify`). `relogin_required` -> message plus "Log in again" (`loginRedirect.go()`); otherwise toast "Two-factor sign-in is on" and go to `/profile`.
  - When `me.mfa_setup_required` is true, every route renders `MfaSetup` without the app layout.
  - `externalRedirect.go(url: string): void`.

- [ ] **Step 1: Write the failing tests**

`frontend/src/pages/profile.test.tsx`:
```tsx
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { externalRedirect } from "@/auth/externalRedirect";
import { loginRedirect } from "@/auth/loginRedirect";
import { AppRoutes } from "@/routes";
import { meFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const TWO = meFixture("landlord", {
  memberships: [
    { id: "m-landlord", agency_id: "a1", agency_name: "Prime Property Management", role: "landlord" },
    { id: "m-tenant", agency_id: "a2", agency_name: "Riverside Lettings", role: "tenant" },
  ],
  active_membership_id: "m-landlord",
});

test("profile shows details and switches membership", async () => {
  let switched: unknown = null;
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(TWO)),
    http.post("*/api/v1/auth/switch-membership", async ({ request }) => {
      switched = await request.json();
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  expect(await screen.findByText("emma.carter@example.test")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /Tenant.*Riverside Lettings/ }));
  expect(switched).toEqual({ membership_id: "m-tenant" });
  expect(await screen.findByRole("status")).toHaveTextContent("Now viewing as Tenant");
});

test("logout redirects to the Cognito logout url", async () => {
  const go = vi.spyOn(externalRedirect, "go").mockImplementation(() => {});
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("tenant"))),
    http.post("*/api/v1/auth/logout", () => HttpResponse.json({ logout_url: "https://auth.test/logout?x=1" })),
  );
  renderWithProviders(<AppRoutes />, { route: "/profile" });
  await userEvent.click(await screen.findByRole("button", { name: "Log out" }));
  await vi.waitFor(() => expect(go).toHaveBeenCalledWith("https://auth.test/logout?x=1"));
});

test("MFA-required session only shows setup and asks to log in again after verifying", async () => {
  const go = vi.spyOn(loginRedirect, "go").mockImplementation(() => {});
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_staff", { mfa_setup_required: true, permissions: [] }))),
    http.post("*/api/v1/auth/mfa/setup", () =>
      HttpResponse.json({ secret: "JBSWY3DPEHPK3PXP", otpauth_uri: "otpauth://totp/Property%20Platform:e@x.test?secret=JBSWY3DPEHPK3PXP" }),
    ),
    http.post("*/api/v1/auth/mfa/verify", () => HttpResponse.json({ relogin_required: true })),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  expect(await screen.findByRole("heading", { name: "Set up two-factor sign-in" })).toBeInTheDocument();
  expect(screen.queryByRole("navigation", { name: "Tabs" })).toBeNull();
  expect(await screen.findByText("JBSWY3DPEHPK3PXP")).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("6-digit code"), "123456");
  await userEvent.click(screen.getByRole("button", { name: "Turn on" }));
  await userEvent.click(await screen.findByRole("button", { name: "Log in again" }));
  expect(go).toHaveBeenCalled();
});

test("wrong MFA code shows the error", async () => {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture("agency_staff", { mfa_setup_required: true, permissions: [] }))),
    http.post("*/api/v1/auth/mfa/setup", () => HttpResponse.json({ secret: "S", otpauth_uri: "otpauth://totp/x?secret=S" })),
    http.post("*/api/v1/auth/mfa/verify", () =>
      HttpResponse.json({ type: "bad-request", title: "Bad request", status: 400, detail: "that code did not match; try the next one" }, { status: 400 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/home" });
  await userEvent.type(await screen.findByLabelText("6-digit code"), "000000");
  await userEvent.click(screen.getByRole("button", { name: "Turn on" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("that code did not match");
});
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `npm test -- src/pages/profile.test.tsx`
Expected: FAIL - `Failed to resolve import "@/auth/externalRedirect"`.

- [ ] **Step 3: Implement**

`frontend/src/auth/externalRedirect.ts`:
```ts
export const externalRedirect = {
  go(url: string): void {
    window.location.assign(url);
  },
};
```

`frontend/src/pages/Profile.tsx`:
```tsx
import { useMutation } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "@/api/client";
import { ApiError, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { externalRedirect } from "@/auth/externalRedirect";
import { ROLE_LABELS } from "@/layout/nav";
import { Button, Card, KeyValue, ListRow, useToast } from "@/ui";

export function Profile() {
  const { me, activeMembership, refresh, can } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();

  const switchTo = useMutation({
    mutationFn: async (membershipId: string) =>
      unwrap(await api.POST("/api/v1/auth/switch-membership", { body: { membership_id: membershipId } })),
    onSuccess: async (_d, membershipId) => {
      const role = me?.memberships.find((m) => m.id === membershipId)?.role ?? "";
      await refresh();
      toast.show(`Now viewing as ${ROLE_LABELS[role] ?? role}`);
      navigate("/home");
    },
    onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not switch role", "error"),
  });

  const logout = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/auth/logout")),
    onSuccess: (data) => externalRedirect.go(data.logout_url),
    onError: () => toast.show("Could not log out, please try again", "error"),
  });

  if (!me) return null;
  const others = me.memberships.filter((m) => m.id !== me.active_membership_id);

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold text-navy">Profile</h1>
      <Card>
        <KeyValue
          rows={[
            { label: "Name", value: me.user.full_name || "-" },
            { label: "Email", value: me.user.email },
            { label: "Role", value: ROLE_LABELS[activeMembership?.role ?? ""] ?? "-" },
            { label: "Organisation", value: activeMembership?.agency_name ?? "-" },
          ]}
        />
      </Card>
      {others.length > 0 && (
        <Card title="Switch role">
          {others.map((m) => (
            <ListRow
              key={m.id}
              title={`${ROLE_LABELS[m.role] ?? m.role} · ${m.agency_name}`}
              onClick={() => switchTo.mutate(m.id)}
            />
          ))}
        </Card>
      )}
      <Card title="Settings">
        {can("staff.view") && <ListRow title="Team" subtitle="Invite and manage people" onClick={() => navigate("/team")} />}
        <ListRow title="Two-factor sign-in" subtitle="Use an authenticator app when you sign in" onClick={() => navigate("/mfa-setup")} />
      </Card>
      <Button variant="secondary" className="w-full" loading={logout.isPending} onClick={() => logout.mutate()}>
        Log out
      </Button>
    </div>
  );
}
```

`frontend/src/pages/MfaSetup.tsx`:
```tsx
import { useMutation } from "@tanstack/react-query";
import { QRCodeSVG } from "qrcode.react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@/api/client";
import { ApiError, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { loginRedirect } from "@/auth/loginRedirect";
import { Button, Card, Spinner, useToast } from "@/ui";

export function MfaSetup() {
  const { refresh } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const [code, setCode] = useState("");
  const [done, setDone] = useState(false);

  const setup = useMutation({ mutationFn: async () => unwrap(await api.POST("/api/v1/auth/mfa/setup")) });
  const verify = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/auth/mfa/verify", { body: { code } })),
    onSuccess: async (data) => {
      if (data.relogin_required) {
        setDone(true);
        return;
      }
      await refresh();
      toast.show("Two-factor sign-in is on");
      navigate("/profile");
    },
  });

  // Start once: each call creates a new secret in Cognito, and StrictMode runs effects twice in development.
  const started = useRef(false);
  const { mutate: start } = setup;
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    start();
  }, [start]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    verify.mutate();
  };

  return (
    <div className="mx-auto max-w-md space-y-4 p-5">
      <h1 className="text-2xl font-bold text-navy">Set up two-factor sign-in</h1>
      {done ? (
        <Card>
          <p className="text-sm text-body">Two-factor sign-in is on. Please log in again to continue.</p>
          <Button className="mt-4 w-full" onClick={() => loginRedirect.go()}>Log in again</Button>
        </Card>
      ) : (
        <Card>
          <p className="text-sm text-body">Scan this code with an authenticator app (such as Google Authenticator or 1Password), then enter the 6-digit code it shows.</p>
          {setup.data ? (
            <div className="my-4 flex flex-col items-center gap-3">
              <QRCodeSVG value={setup.data.otpauth_uri} size={176} />
              <code className="break-all rounded-lg bg-surface px-3 py-2 text-xs">{setup.data.secret}</code>
            </div>
          ) : (
            <Spinner label="Preparing" />
          )}
          <form onSubmit={submit} className="space-y-3">
            <label className="block text-sm font-semibold text-navy" htmlFor="mfa-code">6-digit code</label>
            <input
              id="mfa-code"
              inputMode="numeric"
              autoComplete="one-time-code"
              pattern="\d{6}"
              maxLength={6}
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
              className="h-11 w-full rounded-xl border border-line px-3 text-lg tracking-widest"
            />
            {verify.error && (
              <p role="alert" className="text-sm text-red-700">
                {verify.error instanceof ApiError ? verify.error.message : "Something went wrong"}
              </p>
            )}
            <Button type="submit" className="w-full" disabled={code.length !== 6} loading={verify.isPending}>Turn on</Button>
          </form>
        </Card>
      )}
    </div>
  );
}
```

`frontend/src/routes.tsx` (full replacement):
```tsx
import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { AppLayout } from "@/layout/AppLayout";
import { COMING_SOON_ROUTES } from "@/layout/nav";
import { ComingSoon } from "@/pages/ComingSoon";
import { Home } from "@/pages/Home";
import { MfaSetup } from "@/pages/MfaSetup";
import { NotFound } from "@/pages/NotFound";
import { Profile } from "@/pages/Profile";
import { Welcome } from "@/pages/Welcome";
import { Spinner } from "@/ui";

export function AppRoutes() {
  const { me, loading } = useAuth();
  if (loading) return <Spinner />;
  if (!me) {
    return (
      <Routes>
        <Route path="*" element={<Welcome />} />
      </Routes>
    );
  }
  if (me.mfa_setup_required) {
    return (
      <Routes>
        <Route path="*" element={<MfaSetup />} />
      </Routes>
    );
  }
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/home" replace />} />
      <Route element={<AppLayout />}>
        <Route path="/home" element={<Home />} />
        <Route path="/profile" element={<Profile />} />
        <Route path="/mfa-setup" element={<MfaSetup />} />
        {COMING_SOON_ROUTES.map((r) => (
          <Route key={r.path} path={r.path} element={<ComingSoon title={r.title} />} />
        ))}
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `npm test && npm run lint && npm run typecheck`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add frontend
git commit -m "feat(frontend): profile with role switching, logout and TOTP setup"
```

---

### Task F7: Team page (list, invite, resend, remove) and Forbidden page

**Depends on:** F6. **Parallel group:** wave 15.

**Files:**
- Create: `frontend/src/pages/Team.tsx`, `frontend/src/pages/InviteDialog.tsx`, `frontend/src/pages/Forbidden.tsx`, `frontend/src/pages/team.test.tsx`
- Modify: `frontend/src/routes.tsx` (add `/team`)

**Interfaces:**
- Consumes: `api`, `unwrap`, `ApiError`, `Member` (F3); `useAuth` (F4); `ROLE_LABELS` (F5); `@/ui`. Backend: `GET /api/v1/members` -> `{ items: MemberOut[], next_cursor }`, `POST /api/v1/members/invite` (`InviteIn`: `email`, `full_name`, `role`), `POST /api/v1/members/{membership_id}/resend-invite`, `DELETE /api/v1/members/{membership_id}`. `MemberOut` fields: `membership_id`, `user_id`, `email`, `full_name`, `role`, `status`, `created_at`.
- Produces:
  - `/team`: without `staff.view` renders `Forbidden`. With it: list of members (name, email, role label, status badge: active=green, pending=amber "Invited", removed are not shown), "Load more" when `next_cursor` is set. With `staff.invite`: "Invite" button opening `InviteDialog` and "Resend invite" on pending rows. With `staff.remove`: "Remove" on rows other than the current user, with a confirm `Dialog`. Server errors (e.g. 409 last admin) shown as an error toast with the problem `detail`.
  - Query key `["members"]`; mutations invalidate it.
  - `Forbidden()` - heading "You don't have access to this page".

- [ ] **Step 1: Write the failing tests**

`frontend/src/pages/team.test.tsx`:
```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { AppRoutes } from "@/routes";
import { meFixture } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";
import { server } from "@/test/server";

const EMMA = {
  membership_id: "00000000-0000-0000-0000-0000000000a1",
  user_id: "00000000-0000-0000-0000-0000000000u1",
  email: "emma.carter@example.test",
  full_name: "Emma Carter",
  role: "agency_admin",
  status: "active",
  created_at: "2026-12-01T09:00:00Z",
};
const SAM = {
  membership_id: "00000000-0000-0000-0000-0000000000b2",
  user_id: "00000000-0000-0000-0000-0000000000u2",
  email: "sam@example.test",
  full_name: "Sam Patel",
  role: "tenant",
  status: "pending",
  created_at: "2026-12-02T09:00:00Z",
};

function asRole(role: Parameters<typeof meFixture>[0]) {
  server.use(
    http.get("*/api/v1/auth/me", () => HttpResponse.json(meFixture(role))),
    http.get("*/api/v1/members", () => HttpResponse.json({ items: [EMMA, SAM], next_cursor: null })),
  );
}

test("tenant gets the forbidden page", async () => {
  asRole("tenant");
  renderWithProviders(<AppRoutes />, { route: "/team" });
  expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
});

test("staff can view but not invite or remove", async () => {
  asRole("agency_staff");
  renderWithProviders(<AppRoutes />, { route: "/team" });
  expect(await screen.findByText("Sam Patel")).toBeInTheDocument();
  expect(screen.getByText("Invited")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Invite" })).toBeNull();
  expect(screen.queryByRole("button", { name: /Remove/ })).toBeNull();
});

test("admin invites a tenant", async () => {
  asRole("agency_admin");
  let body: unknown = null;
  server.use(
    http.post("*/api/v1/members/invite", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json({ ...SAM, membership_id: "new", email: "new@example.test", full_name: "New Person" }, { status: 201 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/team" });
  await userEvent.click(await screen.findByRole("button", { name: "Invite" }));
  const dialog = screen.getByRole("dialog", { name: "Invite someone" });
  await userEvent.type(within(dialog).getByLabelText("Full name"), "New Person");
  await userEvent.type(within(dialog).getByLabelText("Email"), "new@example.test");
  await userEvent.selectOptions(within(dialog).getByLabelText("Role"), "tenant");
  await userEvent.click(within(dialog).getByRole("button", { name: "Send invitation" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Invitation sent to new@example.test");
  expect(body).toEqual({ full_name: "New Person", email: "new@example.test", role: "tenant" });
});

test("admin resends a pending invite", async () => {
  asRole("agency_admin");
  let resent = "";
  server.use(
    http.post("*/api/v1/members/:id/resend-invite", ({ params }) => {
      resent = String(params.id);
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderWithProviders(<AppRoutes />, { route: "/team" });
  await userEvent.click(await screen.findByRole("button", { name: "Resend invite to Sam Patel" }));
  expect(resent).toBe(SAM.membership_id);
  expect(await screen.findByRole("status")).toHaveTextContent("Invitation resent");
});

test("admin cannot remove themselves and sees server errors on remove", async () => {
  asRole("agency_admin");
  server.use(
    http.delete("*/api/v1/members/:id", () =>
      HttpResponse.json({ type: "conflict", title: "Conflict", status: 409, detail: "an agency needs at least one admin" }, { status: 409 }),
    ),
  );
  renderWithProviders(<AppRoutes />, { route: "/team" });
  await screen.findByText("Sam Patel");
  expect(screen.queryByRole("button", { name: "Remove Emma Carter" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Remove Sam Patel" }));
  const dialog = screen.getByRole("dialog", { name: "Remove Sam Patel?" });
  await userEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
  expect(await screen.findByRole("status")).toHaveTextContent("an agency needs at least one admin");
});
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `npm test -- src/pages/team.test.tsx`
Expected: FAIL - the tenant test finds "Page not found" instead of the forbidden heading.

- [ ] **Step 3: Implement**

`frontend/src/pages/Forbidden.tsx`:
```tsx
import { Link } from "react-router-dom";

export function Forbidden() {
  return (
    <div className="space-y-3 py-10 text-center">
      <h1 className="text-2xl font-bold text-navy">You don't have access to this page</h1>
      <p className="text-sm text-body">If you think you should, ask your agency admin.</p>
      <Link className="text-sm font-semibold text-primary" to="/home">Go to home</Link>
    </div>
  );
}
```

`frontend/src/pages/InviteDialog.tsx`:
```tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "@/api/client";
import { ApiError, unwrap } from "@/api/errors";
import { ROLE_LABELS } from "@/layout/nav";
import { Button, Dialog, useToast } from "@/ui";

const ROLES = ["agency_staff", "agency_admin", "landlord", "tenant"] as const;
type Role = (typeof ROLES)[number];
const field = "h-11 w-full rounded-xl border border-line px-3 text-sm";

export function InviteDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("tenant");

  const invite = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST("/api/v1/members/invite", { body: { full_name: fullName.trim(), email: email.trim(), role } })),
    onSuccess: async (member) => {
      await queryClient.invalidateQueries({ queryKey: ["members"] });
      toast.show(`Invitation sent to ${member.email}`);
      setFullName("");
      setEmail("");
      onClose();
    },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    invite.mutate();
  };

  return (
    <Dialog open={open} title="Invite someone" onClose={onClose}>
      <form onSubmit={submit} className="space-y-3">
        <label className="block text-sm font-semibold text-navy">
          Full name
          <input className={`${field} mt-1`} value={fullName} onChange={(e) => setFullName(e.target.value)} required maxLength={200} />
        </label>
        <label className="block text-sm font-semibold text-navy">
          Email
          <input className={`${field} mt-1`} type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </label>
        <label className="block text-sm font-semibold text-navy">
          Role
          <select className={`${field} mt-1 bg-white`} value={role} onChange={(e) => setRole(e.target.value as Role)}>
            {ROLES.map((r) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}
          </select>
        </label>
        {invite.error && (
          <p role="alert" className="text-sm text-red-700">
            {invite.error instanceof ApiError ? invite.error.message : "Could not send the invitation"}
          </p>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" loading={invite.isPending}>Send invitation</Button>
        </div>
      </form>
    </Dialog>
  );
}
```

`frontend/src/pages/Team.tsx`:
```tsx
import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Member } from "@/api/client";
import { ApiError, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { ROLE_LABELS } from "@/layout/nav";
import { Badge, Button, Card, Dialog, EmptyState, Spinner, useToast } from "@/ui";
import { Forbidden } from "./Forbidden";
import { InviteDialog } from "./InviteDialog";

const errorText = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

export function Team() {
  const { can, me } = useAuth();
  if (!can("staff.view")) return <Forbidden />;
  return <TeamList canInvite={can("staff.invite")} canRemove={can("staff.remove")} myUserId={me?.user.id ?? ""} />;
}

function TeamList({ canInvite, canRemove, myUserId }: { canInvite: boolean; canRemove: boolean; myUserId: string }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [inviteOpen, setInviteOpen] = useState(false);
  const [toRemove, setToRemove] = useState<Member | null>(null);

  const members = useInfiniteQuery({
    queryKey: ["members"],
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam }) =>
      unwrap(await api.GET("/api/v1/members", { params: { query: { limit: 25, cursor: pageParam } } })),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });

  const resend = useMutation({
    mutationFn: async (id: string) =>
      unwrap(await api.POST("/api/v1/members/{membership_id}/resend-invite", { params: { path: { membership_id: id } } })),
    onSuccess: () => toast.show("Invitation resent"),
    onError: (e) => toast.show(errorText(e, "Could not resend the invitation"), "error"),
  });

  const remove = useMutation({
    mutationFn: async (id: string) =>
      unwrap(await api.DELETE("/api/v1/members/{membership_id}", { params: { path: { membership_id: id } } })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["members"] });
      toast.show("Removed");
    },
    onError: (e) => toast.show(errorText(e, "Could not remove this person"), "error"),
    onSettled: () => setToRemove(null),
  });

  const rows = (members.data?.pages ?? []).flatMap((p) => p.items).filter((m) => m.status !== "removed");

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold text-navy">Team</h1>
        {canInvite && <Button onClick={() => setInviteOpen(true)}>Invite</Button>}
      </div>
      {members.isPending ? (
        <Spinner />
      ) : members.isError ? (
        <EmptyState title="Couldn't load the team" text={errorText(members.error, "Please try again.")} />
      ) : rows.length === 0 ? (
        <EmptyState title="No one here yet" text="Invite your colleagues, landlords and tenants." />
      ) : (
        <Card>
          <ul className="divide-y divide-surface">
            {rows.map((m) => (
              <li key={m.membership_id} className="flex flex-wrap items-center gap-3 py-3">
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-semibold text-navy">{m.full_name || m.email}</p>
                  <p className="truncate text-xs text-body">{m.email} · {ROLE_LABELS[m.role] ?? m.role}</p>
                </div>
                <Badge tone={m.status === "active" ? "green" : "amber"}>{m.status === "active" ? "Active" : "Invited"}</Badge>
                {canInvite && m.status === "pending" && (
                  <Button variant="ghost" aria-label={`Resend invite to ${m.full_name}`} loading={resend.isPending && resend.variables === m.membership_id} onClick={() => resend.mutate(m.membership_id)}>
                    Resend
                  </Button>
                )}
                {canRemove && m.user_id !== myUserId && (
                  <Button variant="destructive" aria-label={`Remove ${m.full_name}`} onClick={() => setToRemove(m)}>
                    Remove
                  </Button>
                )}
              </li>
            ))}
          </ul>
          {members.hasNextPage && (
            <Button variant="secondary" className="mt-3 w-full" loading={members.isFetchingNextPage} onClick={() => members.fetchNextPage()}>
              Load more
            </Button>
          )}
        </Card>
      )}
      <InviteDialog open={inviteOpen} onClose={() => setInviteOpen(false)} />
      <Dialog
        open={toRemove !== null}
        title={`Remove ${toRemove?.full_name ?? ""}?`}
        onClose={() => setToRemove(null)}
        actions={
          <>
            <Button variant="secondary" onClick={() => setToRemove(null)}>Cancel</Button>
            <Button variant="destructive" loading={remove.isPending} onClick={() => toRemove && remove.mutate(toRemove.membership_id)}>Remove</Button>
          </>
        }
      >
        They will lose access to this agency straight away. Their history is kept.
      </Dialog>
    </div>
  );
}
```

In `frontend/src/routes.tsx` add `import { Team } from "@/pages/Team";` and, inside the `<Route element={<AppLayout />}>` block after the `/profile` route:
```tsx
        <Route path="/team" element={<Team />} />
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `npm test && npm run lint && npm run typecheck && npm run build`
Expected: all pass; build succeeds.

- [ ] **Step 5: Check the layouts by eye**

Run the backend (`docker compose up`) and `npm run dev`, log in as the seeded admin, and check `/home`, `/team`, `/profile` at 390x844 and 1280x900 against the prototype screenshots in `/Users/satishvanga/Desktop/Dev/screenshots/` (`mobile-agency-*`, `web-agency-*`). Fix spacing or colour differences in the components (not with one-off page styles).

- [ ] **Step 6: Commit**

```bash
git add frontend
git commit -m "feat(frontend): team page with invite, resend and remove"
```
