export const rupees = (value) => `₹${value.toLocaleString('en-IN')}`
export const time = (at) => new Date(at).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' })
export const day = (at) => {
  const date = new Date(at)
  const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(at).setHours(0, 0, 0, 0)) / 86400000)
  if (days === 0) return `Today, ${time(at)}`
  if (days === 1) return `Yesterday, ${time(at)}`
  return `${date.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })}, ${time(at)}`
}
export const FINISHED = ['DELIVERED', 'CANCELLED']
export const STEPS = {
  PLACED: 'Order placed',
  ACCEPTED: 'Restaurant accepted',
  PREPARING: 'Being prepared',
  OUT_FOR_DELIVERY: 'On the way',
  DELIVERED: 'Delivered',
  CANCELLED: 'Cancelled',
}
