import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { api, sendMessage, type Cart, type Chat, type Entry, type GenieEvent, type Me, type Order, type Preview } from './api'
import Conversation from './Conversation'
import { NEWS } from './orderNews'
import Ticket from './Ticket'

const EMPTY: Cart = { restaurant_name: null, items: [], total: 0, eta_minutes: null, safety_checks: [], warnings: [] }

export default function ChatPage({ me }: { me: Me }) {
  const [chat, setChat] = useState<Chat>()
  const [entries, setEntries] = useState<Entry[]>([])
  const [cart, setCart] = useState<Cart>(EMPTY)
  const [orders, setOrders] = useState<Record<string, Order>>({})
  const [working, setWorking] = useState(false)
  const [ideas, setIdeas] = useState<string[]>([])
  const [draft, setDraft] = useState('')
  const [problem, setProblem] = useState('')
  const [ticketOpen, setTicketOpen] = useState(false)
  const nextId = useRef(0)
  const lastStatus = useRef<string>(undefined)
  const localId = () => `local-${nextId.current++}`

  const open = useCallback((loaded: Chat) => {
    setChat(loaded)
    setEntries(loaded.entries)
  }, [])

  useEffect(() => {
    api<Chat>('GET', '/genie/chat').then(open, (error: Error) => setProblem(error.message))
    api<string[]>('GET', '/genie/ideas').then(setIdeas, () => setIdeas([]))
  }, [open])

  useEffect(() => {
    const live = new EventSource('/api/events')
    live.onmessage = ({ data }) => {
      const event = JSON.parse(data)
      if (event.type === 'cart') setCart(event.cart)
      if (event.type === 'order') {
        const order: Order = event.order
        setOrders((all) => ({ ...all, [order.order_id]: order }))
        const news = NEWS[order.status]
        const status = `${order.order_id} ${order.status}`
        // The first update after opening the page is where things stand, not news.
        if (news && lastStatus.current && lastStatus.current !== status) {
          setEntries((all) => [...all, { id: localId(), kind: 'notice', text: `${order.restaurant_name} ${news}` }])
        }
        lastStatus.current = status
      }
    }
    return () => live.close()
  }, [])

  function onEvent(event: GenieEvent) {
    setEntries((all) => {
      switch (event.type) {
        case 'text': {
          const at = all.findLastIndex((e) => e.kind === 'genie' && e.streaming)
          if (at < 0) return [...all, { id: localId(), kind: 'genie', text: event.text, streaming: true }]
          const entry = all[at] as Extract<Entry, { kind: 'user' | 'genie' }>
          return all.with(at, { ...entry, text: entry.text + event.text })
        }
        case 'text_end':
          return all.map((e) => (e.kind === 'genie' && e.streaming ? { ...e, streaming: false } : e))
        case 'tool_start':
          return [...all, { id: event.id, kind: 'call', name: event.name, label: event.label, arguments: event.arguments }]
        case 'tool_end':
          return [...all, { id: event.id, kind: 'result', name: event.name, ok: event.ok, text: event.text, card: event.card }]
        case 'error':
          return [...all, { id: localId(), kind: 'notice', text: event.text }]
        case 'done':
          return all
      }
    })
    if (event.type === 'tool_end' && event.card) {
      if ('status' in event.card) changeOrder(event.card as Order)
      else setCart((event.card as Preview).cart)
    }
  }

  function changeOrder(order: Order) {
    lastStatus.current ??= `${order.order_id} ${order.status}`
    setOrders((all) => ({ ...all, [order.order_id]: order }))
  }

  async function say(text: string) {
    if (!chat || !text.trim()) return
    setDraft('')
    setProblem('')
    setEntries((all) => [...all, { id: localId(), kind: 'user', text: text.trim() }])
    const first = !working
    if (first) setWorking(true)
    try {
      await sendMessage(chat.chat_id, text.trim(), onEvent)
    } catch (error) {
      setProblem((error as Error).message)
    }
    if (first) setWorking(false)
  }

  async function changeQuantity(dishId: string, quantity: number) {
    try {
      setCart(await api<Cart>('PUT', `/cart/items/${dishId}`, { quantity }))
    } catch (error) {
      setProblem((error as Error).message)
    }
  }

  const count = cart.items.reduce((sum, item) => sum + item.quantity, 0)
  return (
    <main className="chat-page">
      <section className="chat" aria-label="Chat with Genie">
        <Conversation entries={entries} orders={orders} cart={cart} working={working} onSay={say} onOrderChange={changeOrder}
          empty={
            <div className="start">
              <h1>What are you hungry for, {me.name}?</h1>
              <div className="starters">
                {ideas.map((text) => <button key={text} onClick={() => say(text)}>{text}</button>)}
              </div>
            </div>
          } />
        {chat && !chat.ready && <p className="problem">Genie has no AI model connected yet, so it cannot answer.</p>}
        {problem && <p className="problem" role="alert">{problem}</p>}
        <form className="composer" onSubmit={(event: FormEvent) => { event.preventDefault(); void say(draft) }}>
          <input aria-label="Message Genie" value={draft} maxLength={1000} onChange={(e) => setDraft(e.target.value)}
            placeholder={working ? 'Add something while Genie works' : 'Tell Genie what you want'} />
          <button className="primary" disabled={!draft.trim()}>Send</button>
        </form>
      </section>
      <aside className={ticketOpen ? 'cart open' : 'cart'} aria-label="Your cart">
        <button className="cart-toggle" aria-expanded={ticketOpen} onClick={() => setTicketOpen(!ticketOpen)}>
          {count ? `Your ticket: ${count} ${count === 1 ? 'item' : 'items'}, ₹${cart.total}` : 'Your ticket is empty'}
        </button>
        <div className="cart-body">
          <Ticket cart={cart} onQuantity={changeQuantity} />
          <p className="deliver">Delivering to {me.address.label}: {me.address.line}, {me.address.city}</p>
          {entries.length > 0 && !working && (
            <button className="link" onClick={() => api<Chat>('POST', '/genie/chat').then(open)}>Start a new chat</button>
          )}
        </div>
      </aside>
    </main>
  )
}
