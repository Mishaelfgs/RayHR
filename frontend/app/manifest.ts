import type { MetadataRoute } from "next";

/**
 * Lets people install RayHR from the browser ("Install app" or "Add to Home screen"), so
 * it opens in its own window with its own icon. An Android app built from this site
 * (docs/deployment.md › Phone app) uses the same details.
 */
export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "RayHR",
    short_name: "RayHR",
    description: "People operations: leave, attendance, recruitment, performance, learning, documents and reports.",
    start_url: "/",
    scope: "/",
    display: "standalone",
    background_color: "#f8f9fc",
    theme_color: "#f8f9fc",
    categories: ["business", "productivity"],
    icons: [
      { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
      { src: "/icons/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
