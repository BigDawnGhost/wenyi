/** Dev-only component playground served at /sandbox.html. `vite dev` serves
 * extra root HTML pages automatically while production builds only include
 * `index.html`, so this entry never ships. */

import React from "react";
import ReactDOM from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "@wenyi/ui/app";
import { DocumentLanguage } from "@wenyi/ui/document-language";
import { initTheme } from "@wenyi/ui/theme";
import "@wenyi/ui/styles.css";
import { installMockPlatform, listScenarios, setScenario } from "../../../packages/ui/sandbox/mock-platform";
import { scenarioFromSearch } from "../../../packages/ui/sandbox/scenarios";

const params = new URLSearchParams(location.search);
const scenario = scenarioFromSearch(location.search);
// `?route=export` opens a view directly; the app itself routes by hash.
const initialRoute = params.get("route");
if (initialRoute && !location.hash) location.hash = `#/${initialRoute.replace(/^[#/]+/, "")}`;

installMockPlatform({ scenario: scenario.id });
initTheme();

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 5_000, refetchOnWindowFocus: false, retry: 1 },
  },
});

function ScenarioSwitcher({ active, onSelect }: { active: string; onSelect: (id: string) => void }) {
  return (
    <nav aria-label="Sandbox scenarios" className="sandbox-switcher card">
      <p className="text-caption text-muted">Mock scenarios</p>
      {listScenarios().map((entry) => (
        <button
          key={entry.id}
          type="button"
          aria-pressed={entry.id === active}
          title={entry.description}
          onClick={() => onSelect(entry.id)}
          className={entry.id === active ? "button button--primary button--sm bevel" : "button button--ghost button--sm"}
        >
          {entry.label}
        </button>
      ))}
    </nav>
  );
}

function SandboxRoot() {
  const [active, setActive] = React.useState(scenario.id);
  const select = (id: string) => {
    setScenario(id);
    setActive(id);
    const url = new URL(location.href);
    url.searchParams.set("scenario", id);
    history.replaceState(null, "", url);
    void queryClient.invalidateQueries();
  };
  return (
    <>
      <DocumentLanguage />
      <App />
      <ScenarioSwitcher active={active} onSelect={select} />
    </>
  );
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <SandboxRoot />
    </QueryClientProvider>
  </React.StrictMode>,
);
