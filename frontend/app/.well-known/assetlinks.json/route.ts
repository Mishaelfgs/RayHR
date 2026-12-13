import { connection } from "next/server";

/**
 * Digital Asset Links: tells Android that an app signed with the organisation's own key
 * may open this site full-screen, without a browser address bar (docs/deployment.md ›
 * Phone app). Set RAYHR_ANDROID_PACKAGE and RAYHR_ANDROID_CERT_FINGERPRINTS on the
 * frontend; without them there's no app to vouch for, so this answers 404.
 */
const PACKAGE = /^[a-zA-Z][a-zA-Z0-9_]*(\.[a-zA-Z][a-zA-Z0-9_]*)+$/;
const FINGERPRINT = /^([0-9A-F]{2}:){31}[0-9A-F]{2}$/;

export async function GET() {
  await connection(); // read the settings when asked, not when the image is built
  const pkg = process.env.RAYHR_ANDROID_PACKAGE?.trim() ?? "";
  const prints = (process.env.RAYHR_ANDROID_CERT_FINGERPRINTS ?? "")
    .split(",").map((p) => p.trim().toUpperCase()).filter(Boolean);
  if (!pkg && !prints.length) return new Response("Not found", { status: 404 });
  if (!PACKAGE.test(pkg) || !prints.length || !prints.every((p) => FINGERPRINT.test(p))) {
    console.error(
      "assetlinks.json: RAYHR_ANDROID_PACKAGE must be a package name such as com.example.rayhr, and "
      + "RAYHR_ANDROID_CERT_FINGERPRINTS one or more SHA-256 fingerprints (AB:CD:…), separated by commas.",
    );
    return new Response("Not found", { status: 404 });
  }
  return Response.json(
    [{
      relation: ["delegate_permission/common.handle_all_urls"],
      target: { namespace: "android_app", package_name: pkg, sha256_cert_fingerprints: prints },
    }],
    { headers: { "Cache-Control": "public, max-age=3600" } },
  );
}
