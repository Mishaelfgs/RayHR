import { QueryCache, QueryClient } from "@tanstack/react-query";

import { ApiError } from "@/lib/api";

export function makeQueryClient() {
  return new QueryClient({
    queryCache: new QueryCache({
      onError: (error) => {
        if (error instanceof ApiError && error.status === 401 && typeof window !== "undefined") {
          const next = encodeURIComponent(window.location.pathname + window.location.search);
          // Full page load on purpose: discards every cached query from the old session.
          // eslint-disable-next-line @next/next/no-location-assign-relative-destination
          if (!window.location.pathname.startsWith("/login")) window.location.assign(`/login?next=${next}`);
        }
      },
    }),
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        refetchOnWindowFocus: false,
        retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 2,
      },
    },
  });
}
