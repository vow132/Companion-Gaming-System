/** Ledger-derived amount; an absent historical amount remains unknown. */
export function publisherPaidAmount(order) {
  if (order?.publisher_paid_amount == null) return null
  const amount = Number(order.publisher_paid_amount)
  return Number.isFinite(amount) ? amount : null
}
