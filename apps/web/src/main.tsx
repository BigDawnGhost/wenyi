import React from "react";
import ReactDOM from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "@wenyi/ui/app";
import { DocumentLanguage } from "@wenyi/ui/document-language";
import { configurePlatform } from "@wenyi/ui/platform";
import { initTheme } from "@wenyi/ui/theme";
import "@wenyi/ui/styles.css";
import { webPlatform } from "./platform";

configurePlatform(webPlatform);

initTheme();

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 5_000, refetchOnWindowFocus: false, retry: 1 },
  },
});

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <DocumentLanguage />
      <App />
    </QueryClientProvider>
  </React.StrictMode>,
);
