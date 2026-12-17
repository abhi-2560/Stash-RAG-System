/** Changes one value in the address without adding a history entry. Next.js picks this up, so
 * useSearchParams() re-renders. null removes it. */
export function setSearchParam(name: string, value: string | null) {
  const params = new URLSearchParams(window.location.search);
  if (value === null) params.delete(name);
  else params.set(name, value);
  const query = params.toString();
  window.history.replaceState(null, "", query ? `?${query}` : window.location.pathname);
}
