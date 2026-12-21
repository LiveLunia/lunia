/**
 * Runtime mode gate separating Official Integration Mode from Dev Mock Prototype Mode.
 *
 * - Official Mode (`isOfficialMode === true`):
 *   Default for production builds (`pnpm build`) AND dev mode when `LUNIA_API_TARGET` proxies a real backend.
 *   Enforces strict feature convergence (hides Plugins, Studio, Lab, Benchmark, Injections editor,
 *   Pacing/Quotes/Forwards) and NEVER falls back to mock data when a real API fails or is unavailable.
 *
 * - Dev Mock Mode (`isMockMode === true`):
 *   Enabled only in local `pnpm dev` without `LUNIA_API_TARGET`, or explicitly via `VITE_LUNIA_MOCK_MODE=true`.
 *   Preserves all prototypes so design/engineering iteration can continue offline.
 */
const proxyActive = typeof __LUNIA_PROXY_API__ !== 'undefined' && Boolean(__LUNIA_PROXY_API__)

export const isMockMode: boolean =
  import.meta.env.VITE_LUNIA_MOCK_MODE === 'true' ||
  (Boolean(import.meta.env.DEV) && !proxyActive && import.meta.env.VITE_LUNIA_MOCK_MODE !== 'false')

export const isOfficialMode: boolean = !isMockMode

/** Backward-compatible alias used by debug helpers. */
export const isMockDebugEnabled: boolean = isMockMode
