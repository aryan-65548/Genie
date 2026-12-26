import { api, ApiError } from './api.js'

const SCRIPT = 'https://checkout.razorpay.com/v1/checkout.js'
let loading = null

function loadRazorpay() {
  if (window.Razorpay) return Promise.resolve()
  loading ??= new Promise((resolve, reject) => {
    const script = document.createElement('script')
    script.src = SCRIPT
    script.onload = resolve
    script.onerror = () => {
      loading = null
      script.remove()
      reject(new ApiError("Couldn't load Razorpay. Check your connection, or pay on delivery.", 0))
    }
    document.head.append(script)
  })
  return loading
}

/** Preview the cart, asking again above ₹2,000, and return a confirmation id. Null means the user said no. */
export async function confirmCart(askAgain) {
  let preview = await api('/api/orders/preview', 'POST', {})
  if (preview.requires_large_order_ack) {
    if (!(await askAgain(preview.total))) return null
    preview = await api('/api/orders/preview', 'POST', { large_order_ack: preview.large_order_ack })
  }
  return preview.confirmation_id
}

/** Take the payment in Razorpay's own window. Returns the order id, or null if the user closed the window. */
export async function payOnline(confirmationId) {
  await loadRazorpay()
  const started = await api('/api/payments', 'POST', { confirmation_id: confirmationId })
  if (started.order_id) return started.order_id // An earlier payment for this cart had already gone through.
  const result = await new Promise((resolve) => {
    new window.Razorpay({
      key: started.key_id,
      order_id: started.gateway_order_id,
      amount: started.amount,
      currency: started.currency,
      name: 'Twiggy Genie',
      description: 'Food order (test payment)',
      theme: { color: '#14532f' },
      handler: resolve,
      modal: { ondismiss: () => resolve(null), confirm_close: true },
    }).open()
  })
  if (!result) {
    // The window can be closed after the bank said yes, so ask the server before calling it unpaid.
    const { order_ids: placed } = await api('/api/payments/recover', 'POST')
    return placed[0] ?? null
  }
  const verified = await api(`/api/payments/${started.payment_id}/verify`, 'POST', {
    gateway_payment_id: result.razorpay_payment_id,
    signature: result.razorpay_signature,
  })
  return verified.order_id
}
