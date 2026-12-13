"use client";

import { useEffect, useSyncExternalStore } from "react";

/** The browser's offer to install RayHR (Chrome, Edge, Samsung Internet; Safari has none). */
interface InstallPromptEvent extends Event {
  prompt: () => Promise<void>;
}

let offer: InstallPromptEvent | null = null;
const listeners = new Set<() => void>();
const changed = () => listeners.forEach((listener) => listener());

/**
 * Registers the service worker (public/sw.js), which shows an offline page and stores no
 * data, and keeps the browser's install offer for the user menu. Mounted once, in the root
 * layout, so the offer isn't missed: browsers make it once, early in the page's life.
 */
export function AppInstall() {
  useEffect(() => {
    const onOffer = (event: Event) => {
      event.preventDefault(); // offered from the user menu instead of a banner
      offer = event as InstallPromptEvent;
      changed();
    };
    const onInstalled = () => {
      offer = null;
      changed();
    };
    window.addEventListener("beforeinstallprompt", onOffer);
    window.addEventListener("appinstalled", onInstalled);
    if (process.env.NODE_ENV === "production" && "serviceWorker" in navigator) {
      // Without it RayHR still works; it just can't be installed or show its offline page.
      navigator.serviceWorker.register("/sw.js").catch(() => undefined);
    }
    return () => {
      window.removeEventListener("beforeinstallprompt", onOffer);
      window.removeEventListener("appinstalled", onInstalled);
    };
  }, []);
  return null;
}

/** Whether the browser offers to install RayHR here, and a way to accept. */
export function useInstallOffer() {
  const available = useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => offer !== null,
    () => false,
  );
  const install = async () => {
    const current = offer;
    offer = null; // an offer can be shown only once
    changed();
    await current?.prompt().catch(() => undefined);
  };
  return { available, install };
}
