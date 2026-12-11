import { NextResponse, type NextRequest } from "next/server";

const SESSION_COOKIE = process.env.RAYHR_SESSION_COOKIE ?? "rayhr_session";

/**
 * Optimistic routing check only: send visitors without a session cookie to /login.
 * Real authentication and authorisation are enforced by the backend on every API call.
 */
export function proxy(request: NextRequest) {
  if (!request.cookies.has(SESSION_COOKIE)) {
    const url = request.nextUrl.clone();
    url.pathname = "/login";
    url.search = `?next=${encodeURIComponent(request.nextUrl.pathname + request.nextUrl.search)}`;
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/((?!api|login|set-password|_next/static|_next/image|favicon.ico).*)"],
};
