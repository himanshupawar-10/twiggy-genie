import { useRef, useState } from 'react'

/**
 * Plus and minus buttons that answer at once. The page shows what was asked for straight away, and the changes are sent
 * one after the other, so quick presses all count and always arrive in the right order.
 */
export function useQuantities<T>(save: (line: string, quantity: number) => Promise<T>, onSaved: (latest: T) => void,
  onFailed: (error: Error) => void) {
  const [wanted, setWanted] = useState<Record<string, number>>({})
  const waiting = useRef(new Map<string, number>())
  const work = useRef<Promise<void>>(undefined)
  const round = useRef(0)

  async function send() {
    let latest: T | undefined
    try {
      while (waiting.current.size) {
        const [line, quantity] = waiting.current.entries().next().value!
        waiting.current.delete(line)
        latest = await save(line, quantity)
      }
    } catch (error) {
      waiting.current.clear()
      onFailed(error as Error)
    }
    if (latest !== undefined) onSaved(latest)
    setWanted({})
    round.current++
    work.current = undefined
  }

  function change(line: string, quantity: number) {
    round.current++
    waiting.current.set(line, quantity)
    setWanted((all) => ({ ...all, [line]: quantity }))
    work.current ??= send()
  }

  /** Resolves once everything asked for so far has reached the server. */
  const settled = async () => work.current
  /** Changes with every press and save, so an answer asked for earlier can be recognised as out of date. */
  const current = () => round.current
  return { wanted, change, settled, current }
}
