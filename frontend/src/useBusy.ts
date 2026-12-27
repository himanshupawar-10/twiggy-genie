import { useRef, useState } from 'react'

/** Runs one piece of work at a time and says whether it is still going, so a slow answer never looks like a dead button. */
export function useBusy(): [boolean, (work: () => unknown) => Promise<void>] {
  const [busy, setBusy] = useState(false)
  const running = useRef(false)
  async function run(work: () => unknown) {
    if (running.current) return
    running.current = true
    setBusy(true)
    try {
      await work()
    } finally {
      running.current = false
      setBusy(false)
    }
  }
  return [busy, run]
}
