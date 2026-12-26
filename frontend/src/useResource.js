import { useEffect, useState } from 'react'
import { api } from './api.js'

const cache = new Map()
export const clearCache = () => cache.clear()

/** Load `path`, showing the last answer at once when there is one. A new `version` never reuses older answers. */
export function useResource(path, version = '') {
  const key = `${version} ${path}`
  const [result, setResult] = useState({})
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let stale = false
    api(path).then(
      (data) => {
        cache.set(key, data)
        if (!stale) setResult({ key })
      },
      (problem) => !stale && setResult({ key, error: problem.message }),
    )
    return () => {
      stale = true
    }
  }, [path, key, attempt])
  return {
    data: cache.get(key),
    error: result.key === key ? result.error : undefined,
    retry: () => {
      setResult({})
      setAttempt((count) => count + 1)
    },
  }
}
