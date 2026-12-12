import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "./styles/explorer.css";
import { App } from "./App";

const root = document.getElementById("root");
const queryClient = new QueryClient({ defaultOptions: {
  queries: { staleTime: 5000, refetchOnWindowFocus: false, retry: false },
} });
if (root) createRoot(root).render(<StrictMode><QueryClientProvider client={queryClient}><App /></QueryClientProvider></StrictMode>);
