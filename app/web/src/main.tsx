import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";
import App from "./App";
import { isNativeCapacitor } from "./offlineStore";

if ("serviceWorker" in navigator && !isNativeCapacitor()) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {
      // Service worker requires HTTPS or localhost; silently skip on plain LAN HTTP
    });
  });
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>
);
