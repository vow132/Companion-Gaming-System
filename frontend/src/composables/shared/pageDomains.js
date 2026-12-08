/**
 * Domains share a plain context: refs are deliberately not unwrapped. Mutable
 * request counters/timer handles keep their accessors when domains are composed.
 * Constructors run synchronously in setup; effects install only after every
 * domain exists, so immediate watches can safely call another domain.
 */
export function attachPageDomain(context, domain) {
  Object.defineProperties(context, Object.getOwnPropertyDescriptors(domain))
}
