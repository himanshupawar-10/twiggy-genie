import { useState, type ButtonHTMLAttributes } from 'react'
import { useBusy } from './useBusy'

/** A button for work that takes a moment. It looks busy at once, and ignores more presses until the work is done. */
export function Button({ onPress, ...rest }: { onPress: () => unknown } & ButtonHTMLAttributes<HTMLButtonElement>) {
  const [busy, run] = useBusy()
  return <button type="button" aria-busy={busy} {...rest} onClick={() => void run(onPress)} />
}

/** Copying shows nothing by itself, so the button says that it worked. */
export function CopyButton({ text, children }: { text: string; children: string }) {
  const [said, setSaid] = useState('')
  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setSaid('Copied')
    } catch {
      setSaid('Select it and copy by hand')
    }
    setTimeout(() => setSaid(''), 2_000)
  }
  return <button type="button" className="secondary" aria-live="polite" onClick={() => void copy()}>{said || children}</button>
}
