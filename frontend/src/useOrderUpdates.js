import { useEffect } from 'react'
import { watchOrder } from './api.js'

const RECONNECT_MS = 3000

/** Call onOrder whenever the server pushes a new step of this order. Reconnects if the connection drops. */
export function useOrderUpdates(id, active, onOrder) {
  useEffect(() => {
    if (!active) return
    const stop = new AbortController()
    let timer
    const connect = () =>
      watchOrder(id, stop.signal, (order) => stop.signal.aborted || onOrder(order))
        .catch(() => {}) // Trying again is the only remedy, and the last known step stays on screen.
        .finally(() => {
          if (!stop.signal.aborted) timer = setTimeout(connect, RECONNECT_MS)
        })
    connect()
    return () => {
      stop.abort()
      clearTimeout(timer)
    }
  }, [id, active, onOrder])
}
