// Only allow local routes known to the SPA, excluding authentication loops.
export function authDestination(router, path) {
  if (typeof path !== 'string' || !path.startsWith('/') || path.startsWith('//') || path.includes('\\')) return undefined
  const target = router.resolve(path)
  if (!target.matched?.length || target.meta?.guest || target.name === 'not-found') return undefined
  return target.fullPath
}
