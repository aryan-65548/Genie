import { api } from './api.js'

/** Preview the cart, asking again above ₹2,000, and return a confirmation id. Null means the user said no. */
export async function confirmCart(askAgain) {
  let preview = await api('/api/orders/preview', 'POST', {})
  if (preview.requires_large_order_ack) {
    if (!(await askAgain(preview.total))) return null
    preview = await api('/api/orders/preview', 'POST', { large_order_ack: preview.large_order_ack })
  }
  return preview.confirmation_id
}
