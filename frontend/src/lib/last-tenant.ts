const KEY = "rag-lab:last-tenant";

/** Remembers the organization used last. Only a convenience, so failures are ignored. */
export const lastTenant = {
  get(): string | null {
    try {
      return localStorage.getItem(KEY);
    } catch {
      return null;
    }
  },
  set(slug: string): void {
    try {
      localStorage.setItem(KEY, slug);
    } catch {
      // Storage can be full or blocked.
    }
  },
};
