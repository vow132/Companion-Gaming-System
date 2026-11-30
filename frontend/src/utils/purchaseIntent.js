// Only the opaque intent identifier survives a reload. Form contents stay in memory.
const pending = new Map()
function key(buyer, kind, id) { return `checkout.intent.${buyer}.${kind}.${id}` }

export function usePurchaseIntent(buyer, kind, id, unitPrice, payable) {
  const storageKey = key(buyer, kind, id)
  let uuid = pending.get(storageKey)
  try { uuid ||= sessionStorage.getItem(storageKey) } catch { /* storage unavailable */ }
  if (!uuid) {
    const bytes = crypto.getRandomValues(new Uint8Array(16))
    bytes[6] = (bytes[6] & 15) | 64
    bytes[8] = (bytes[8] & 63) | 128
    const hex = [...bytes].map((n) => n.toString(16).padStart(2, '0')).join('')
    uuid = [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-')
    try { sessionStorage.setItem(storageKey, uuid) } catch { /* keep until navigation */ }
  }
  pending.set(storageKey, uuid)
  return { intent_id: uuid, unit_price: Number(unitPrice).toFixed(2), payable: Number(payable).toFixed(2) }
}

export function completePurchase(buyer, kind, id) {
  const storageKey = key(buyer, kind, id)
  pending.delete(storageKey)
  try { sessionStorage.removeItem(storageKey) } catch { /* storage unavailable */ }
}

// Python's Decimal.quantize uses round-half-even for a half-cent hour charge.
export function serviceAmount(unitPrice, hours, priceUnit) {
  const unitCents = Math.round(Number(unitPrice) * 100)
  if (priceUnit !== 'HOUR') return unitCents / 100
  const halfCents = unitCents * Math.round(Number(hours) * 2)
  const cents = Math.floor(halfCents / 2)
  return (cents + (halfCents % 2 && cents % 2 ? 1 : 0)) / 100
}
