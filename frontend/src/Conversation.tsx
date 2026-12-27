import { Fragment, useEffect, useRef, type ReactNode } from 'react'
import type { Cart, Entry, Order, Preview } from './api'
import OrderCard from './OrderCard'

/** Sent after an old order was put back on the ticket. Genie then shows the preview, and the user still has to say yes. */
export const ORDER_AGAIN = 'I put an earlier order back on my ticket. Show me the preview.'

type Call = Extract<Entry, { kind: 'call' }>
type Result = Extract<Entry, { kind: 'result' }>

/** Genie writes plain text with the odd **bold** word or list. Nothing is ever treated as HTML. */
function Text({ text }: { text: string }) {
  const bold = (line: string) =>
    line.split(/\*\*(.+?)\*\*/g).map((part, i) => (i % 2 ? <b key={i}>{part}</b> : <Fragment key={i}>{part}</Fragment>))
  return text.trim().split('\n').filter((line) => line.trim()).map((line, i) => (
    /^\s*[-•*] /.test(line)
      ? <p key={i} className="bullet">{bold(line.replace(/^\s*[-•*] /, ''))}</p>
      : <p key={i}>{bold(line)}</p>
  ))
}

/** One tool call: a plain sentence, with the exact request and answer one click away. */
function Trace({ call, result }: { call: Call; result?: Result }) {
  const state = !result ? 'running' : result.ok ? 'ok' : 'refused'
  return (
    <details className={`trace ${state}`}>
      <summary>{call.label}<span className="state">{{ running: 'working', ok: 'done', refused: 'not allowed' }[state]}</span></summary>
      <pre>{call.name} {JSON.stringify(call.arguments, null, 1)}</pre>
      {result && <pre>{result.text}</pre>}
    </details>
  )
}

export default function Conversation({ entries, orders, cart, working, onSay, onOrderChange, empty }: {
  entries: Entry[]
  orders: Record<string, Order>
  cart: Cart
  working: boolean
  onSay: (text: string) => void
  onOrderChange: (order: Order) => void
  empty: ReactNode
}) {
  const bottom = useRef<HTMLDivElement>(null)
  useEffect(() => {
    // Braces matter: newer browsers return a promise here, and React would try to call it as a clean-up.
    void bottom.current?.scrollIntoView({ block: 'end' })
  }, [entries, working])

  const results = new Map(entries.filter((e): e is Result => e.kind === 'result').map((e) => [e.id, e]))
  const lastUser = entries.findLastIndex((e) => e.kind === 'user')
  const lastPreview = entries.findLastIndex((e) => e.kind === 'result' && e.name === 'preview_order' && e.ok)
  const preview = lastPreview > lastUser ? ((entries[lastPreview] as Result).card as Preview) : null
  // If the ticket was changed after the preview, that preview can no longer be ordered.
  const same = (a: Cart, b: Cart) => String(a.items.map((i) => [i.dish_id, i.quantity])) === String(b.items.map((i) => [i.dish_id, i.quantity]))
  const shownOrders = new Set<string>()

  return (
    <div className="conversation" role="log">
      {!entries.length && empty}
      {entries.map((entry) => {
        const key = `${entry.kind}-${entry.id}`
        switch (entry.kind) {
          case 'user':
            return <div key={key} className="said-by-user">{entry.text}</div>
          case 'genie':
            return <div key={key} className="said-by-genie"><Text text={entry.text} /></div>
          case 'notice':
            return <p key={key} className="notice" role="status">{entry.text}</p>
          case 'call':
            return <Trace key={key} call={entry} result={results.get(entry.id)} />
          case 'result': {
            if (!entry.card || !('status' in entry.card) || shownOrders.has(entry.card.order_id)) return null
            shownOrders.add(entry.card.order_id)
            return <OrderCard key={key} order={orders[entry.card.order_id] ?? entry.card} onChange={onOrderChange}
              onAgain={() => onSay(ORDER_AGAIN)} />
          }
        }
      })}
      {working && <p className="thinking" role="status">Genie is working</p>}
      {!working && preview && !same(preview.cart, cart) && cart.items.length > 0 && (
        <div className="confirm">
          <button className="secondary" onClick={() => onSay('I changed the ticket. Show me the new preview.')}>Check the changed ticket</button>
        </div>
      )}
      {!working && preview && same(preview.cart, cart) && (
        <div className="confirm">
          <button className="primary" onClick={() => onSay('Yes, place the order')}>Place order, ₹{preview.cart.total}</button>
          <button className="secondary" onClick={() => onSay('No, not this')}>Not this</button>
        </div>
      )}
      <div ref={bottom} />
    </div>
  )
}
