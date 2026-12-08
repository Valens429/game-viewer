import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./serverMsgs";
import App from "./App";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
