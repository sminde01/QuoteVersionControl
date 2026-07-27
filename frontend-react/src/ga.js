const GA_ID = "G-M59HEQJCB3";

function isLocal() {
  const host = window.location.hostname;
  return host === "localhost" || host === "127.0.0.1" || host === "0.0.0.0";
}

function getClientId() {
  try {
    let id = localStorage.getItem("custom_ga_user_id");
    if (!id) {
      id = "user_" + Math.random().toString(36).slice(2) + "_" + Date.now();
      localStorage.setItem("custom_ga_user_id", id);
    }
    return id;
  } catch {
    return "user_" + Math.random().toString(36).slice(2);
  }
}

export function loadGA(appName) {
  try {
    if (isLocal() || window.__ga_initialized__) return;
    window.__ga_initialized__ = true;

    const existing = document.querySelector(
      `script[src*="googletagmanager.com/gtag/js?id=${GA_ID}"]`
    );
    if (!existing) {
      const s = document.createElement("script");
      s.async = true;
      s.src = `https://www.googletagmanager.com/gtag/js?id=${GA_ID}`;
      document.head.appendChild(s);
    }

    window.dataLayer = window.dataLayer || [];
    function gtag() {
      window.dataLayer.push(arguments);
    }
    window.gtag = window.gtag || gtag;

    window.gtag("js", new Date());
    window.gtag("config", GA_ID, {
      user_id: getClientId(),
      app_name: appName,
      page_title: appName,
      // SPA route changes are tracked manually via trackEvent("page_view", ...)
      send_page_view: false,
    });

    const loadKey = `ga_loaded_${appName}`;
    if (!sessionStorage.getItem(loadKey)) {
      window.gtag("event", "app_loaded", { app_name: appName, user_id: getClientId() });
      sessionStorage.setItem(loadKey, "true");
    }
  } catch (e) {
    console.warn("GA load failed:", e);
  }
}

export function trackEvent(eventName, params = {}) {
  try {
    if (isLocal() || !window.gtag) return;
    window.gtag("event", eventName, {
      ...params,
      user_id: getClientId(),
      page_path: window.location.pathname,
    });
  } catch (e) {
    console.warn("GA track_event failed:", e);
  }
}
