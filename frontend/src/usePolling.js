import { useEffect } from 'react'

/** Call `load` every few seconds, but only while the tab is visible. Coming back to the tab loads at once. */
export function usePolling(load, milliseconds, active) {
  useEffect(() => {
    if (!active) return
    const tick = () => document.hidden || load()
    const timer = setInterval(tick, milliseconds)
    document.addEventListener('visibilitychange', tick)
    return () => {
      clearInterval(timer)
      document.removeEventListener('visibilitychange', tick)
    }
  }, [load, milliseconds, active])
}
