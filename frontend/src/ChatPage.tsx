import { useCallback, useEffect, useEffectEvent, useRef, useState, type FormEvent } from 'react'
import { api, sendMessage, type Cart, type Chat, type Entry, type GenieEvent, type Me, type Order, type Preview, type Spoken } from './api'
import Conversation from './Conversation'
import type { Group } from './GroupPage'
import { NEWS } from './orderNews'
import Ticket from './Ticket'
import { useVoice, type Language } from './useVoice'

const TIME_TO_FIX = 2_500 // after speaking, before the words are sent

const EMPTY: Cart = { restaurant_name: null, items: [], total: 0, eta_minutes: null, safety_checks: [], warnings: [] }

/** `opening` is a message to send as soon as the chat is ready, when another page led here. */
export default function ChatPage({ me, opening, onOpened }: { me: Me; opening?: string; onOpened: () => void }) {
  const [chat, setChat] = useState<Chat>()
  const [entries, setEntries] = useState<Entry[]>([])
  const [cart, setCart] = useState<Cart>(EMPTY)
  const [orders, setOrders] = useState<Record<string, Order>>({})
  const [working, setWorking] = useState(false)
  const [ideas, setIdeas] = useState<string[]>([])
  const [draft, setDraft] = useState('')
  const [problem, setProblem] = useState('')
  const [ticketOpen, setTicketOpen] = useState(false)
  const [invite, setInvite] = useState<Group>()
  const [language, setLanguage] = useState<Language>('en-IN')
  const nextId = useRef(0)
  const answer = useRef('')
  const lastStatus = useRef<string>(undefined)
  const spoken = useRef(false) // the last message was spoken, so read the answer aloud
  const [heard, setHeard] = useState<{ text: string; how: Spoken }>() // about to be sent, unless the user steps in
  const voice = useVoice({
    chatId: chat?.hears ? chat.chat_id : undefined,
    onPartial: setDraft,
    onHeard: (text, maybe) => {
      setDraft(text)
      setHeard({ text, how: { spoken: true, maybe } })
    },
    onProblem: setProblem,
  })
  const sayHeard = useEffectEvent(() => heard && void say(heard.text, heard.how))
  useEffect(() => {
    if (!heard) return
    const timer = setTimeout(sayHeard, TIME_TO_FIX)
    return () => clearTimeout(timer)
  }, [heard])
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
    if (event.type === 'text') answer.current += event.text
    if (event.type === 'text_end') {
      if (spoken.current) voice.speak(answer.current)
      answer.current = ''
    }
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

  const sayOpening = useEffectEvent(() => {
    if (!opening) return
    onOpened()
    void say(opening)
  })
  useEffect(() => {
    if (chat) sayOpening()
  }, [chat])

  async function say(text: string, how?: Spoken) {
    if (!chat || !text.trim()) return
    spoken.current = !!how
    setHeard(undefined)
    setDraft('')
    setProblem('')
    setEntries((all) => [...all, { id: localId(), kind: 'user', text: text.trim() }])
    const first = !working
    if (first) setWorking(true)
    try {
      await sendMessage(chat.chat_id, text.trim(), how, onEvent)
    } catch (error) {
      setProblem((error as Error).message)
    }
    if (first) setWorking(false)
  }

  async function inviteFriends() {
    try {
      const group = await api<Group>('POST', '/group')
      setInvite({ ...group, link: `${location.origin}/group/${group.code}` })
    } catch (error) {
      setProblem((error as Error).message)
    }
  }

  async function clearTicket() {
    try {
      setCart(await api<Cart>('DELETE', '/cart'))
      setInvite(undefined)
    } catch (error) {
      setProblem((error as Error).message)
    }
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
        {heard && <p className="hint heard" role="status">Sending this in a moment. Tap the words to fix them first.</p>}
        <form className="composer" onSubmit={(event: FormEvent) => { event.preventDefault(); void say(draft, heard?.how) }}>
          <input aria-label="Message Genie" value={draft} maxLength={1000} onFocus={() => setHeard(undefined)}
            onChange={(e) => { setHeard(undefined); setDraft(e.target.value) }}
            placeholder={working ? 'Add something while Genie works' : 'Tell Genie what you want'} />
          {voice.supported && (
            <>
              <button type="button" className="secondary" aria-pressed={voice.state === 'listening'} disabled={voice.state === 'reading'}
                onClick={() => {
                  setHeard(undefined)
                  if (voice.state === 'listening') voice.stop()
                  else voice.listen(language)
                }}>
                {{ idle: 'Speak', listening: 'Listening', reading: 'One moment' }[voice.state]}
              </button>
              {voice.asksLanguage && (
                <select aria-label="Language you will speak" value={language} onChange={(e) => setLanguage(e.target.value as Language)}>
                  <option value="en-IN">English</option>
                  <option value="hi-IN">हिन्दी</option>
                </select>
              )}
            </>
          )}
          <button className="primary" disabled={!draft.trim()}>Send</button>
        </form>
      </section>
      <aside className={ticketOpen ? 'cart open' : 'cart'} aria-label="Your cart">
        <button className="cart-toggle" aria-expanded={ticketOpen} onClick={() => setTicketOpen(!ticketOpen)}>
          {count ? `Your ticket: ${count} ${count === 1 ? 'item' : 'items'}, ₹${cart.total}` : 'Your ticket is empty'}
        </button>
        <div className="cart-body">
          <Ticket cart={cart} onQuantity={changeQuantity} />
          {cart.items.length > 0 && <button className="link" onClick={clearTicket}>Clear the ticket</button>}
          <p className="deliver">Delivering to {me.address.label}: {me.address.line}, {me.address.city}</p>
          {cart.items.length > 0 && !invite && <button className="link" onClick={inviteFriends}>Order with friends</button>}
          {invite && cart.items.length > 0 && (
            <div className="invite">
              <p>Send this link. Friends add their own dishes to your ticket, and only you can place the order.</p>
              <code>{invite.link}</code>
              <button className="secondary" onClick={() => navigator.clipboard.writeText(invite.link)}>Copy link</button>
            </div>
          )}
          {entries.length > 0 && !working && (
            <button className="link" onClick={() => api<Chat>('POST', '/genie/chat').then(open)}>Start a new chat</button>
          )}
        </div>
      </aside>
    </main>
  )
}
