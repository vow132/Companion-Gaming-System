// Isolate private Pinia state across accounts, including requests started before logout.
const privateStores = new Set([
  'orders', 'wallet', 'afterSales', 'blacklist', 'orderTemplates', 'search', 'services',
  'publishPermission', 'settings', 'adminBackup', 'adminDepositLedger', 'adminStorage',
  'adminUsers', 'withdrawalPayout',
])
const resetters = new Set()
let epoch = 0

export function privateSessionEpoch() { return epoch }

export function privateStoreIsolation({ store }) {
  if (!privateStores.has(store.$id)) return
  const initial = JSON.stringify(store.$state)
  const reset = () => {
    store.resetPrivateCaches?.()
    store.$patch((state) => Object.assign(state, JSON.parse(initial)))
  }
  resetters.add(reset)
  const dispose = store.$dispose.bind(store)
  store.$dispose = () => { resetters.delete(reset); dispose() }
}

export function clearPrivateSession() {
  epoch += 1
  for (const reset of resetters) reset()
}
