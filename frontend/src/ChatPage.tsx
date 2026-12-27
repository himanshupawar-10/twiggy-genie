import { useCallback, useEffect, useEffectEvent, useRef, useState, type FormEvent } from 'react'
import { api, sendMessage, type Cart, type Chat, type Entry, type GenieEvent, type Me, type Order, type Preview, type Spoken, type Status } from './api'
import { Button, CopyButton } from './Button'
import Conversation, { ORDER_AGAIN } from './Conversation'
import type { Group } from './GroupPage'
import { NEWS } from './orderNews'
import Ticket from './Ticket'
import { withWanted } from './ticketLines'
import { useQuantities } from './useQuantities'
import { useVoice, type Language } from './useVoice'

const TIME_TO_FIX = 2_500 // after speaking, before the words are sent

const LOOK_AGAIN = 2_000 // while Genie is answering somewhere this page cannot hear it

const EMPTY: Cart = { restaurant_name: null, items: [], total: 0, eta_minutes: null, safety_checks: [], warnings: [] }

/** `opening` is a message to send as soon as the chat is ready, when another page led here. */
export default function ChatPage({ me, opening, onOpened }: { me: Me; opening?: string; onOpened: () => void }) {
  const [chat, setChat] = useState<Chat>()
  const [entries, setEntries] = useState<Entry[]>([])
  const [saved, setCart] = useState<Cart>(EMPTY)
  const quantities = useQuantities<Cart>((line, quantity) => {
    const [dishId, friend] = line.split('/')
    return api('PUT', `/cart/items/${dishId}`, { quantity, for_person: friend || null })
  }, setCart, (error) => setProblem(error.message))
  const cart = withWanted(saved, quantities.wanted)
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
  const known = useRef<Record<string, Status>>({}) // the last status this page saw of each order
  const sent = useRef(0) // messages sent from this page
  const saving = useRef(0) // of those, the ones the server may not have yet
  const streaming = useRef(0) // of those, the ones whose answer is still coming in
  const reading = useRef(new AbortController()) // the answers being streamed to this page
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

  /** Show the chat as the server has it. Answers still being streamed here are already part of it. */
  const open = useCallback((loaded: Chat) => {
    reading.current.abort()
    reading.current = new AbortController()
    answer.current = ''
    setChat(loaded)
    setEntries(loaded.entries)
    setWorking(loaded.working)
    setProblem('')
  }, [])

  const showLatest = useEffectEvent((loaded: Chat) => {
    const here = entries.filter((e) => e.kind !== 'notice')
    const same = loaded.chat_id === chat?.chat_id && loaded.entries.length === here.length
      && !working && !loaded.working && !here.some((e) => e.kind === 'genie' && e.streaming)
    if (!same) open(loaded)
  })

  useEffect(() => {
    api<string[]>('GET', '/genie/ideas').then(setIdeas, () => setIdeas([]))
  }, [])

  const onLive = useEffectEvent(({ data }: MessageEvent<string>) => {
    const event = JSON.parse(data)
    if (event.type === 'cart') setCart(event.cart)
    if (event.type === 'order') {
      const order: Order = event.order
      const before = known.current[order.order_id]
      if (!before) setInvite(undefined) // a new order ends the link for friends
      known.current[order.order_id] = order.status
      setOrders((all) => ({ ...all, [order.order_id]: order }))
      const news = NEWS[order.status]
      // The first update of an order after opening the page is where it stands, not news.
      if (news && before && before !== order.status) {
        setEntries((all) => [...all, { id: localId(), kind: 'notice', text: `${order.restaurant_name} ${news}` }])
      }
    }
  })

  // A phone cuts a page off while it is in the background, often without telling it. So each time the page comes back,
  // connect again and ask the server for the chat, which may also have moved on from another device.
  useEffect(() => {
    let live: EventSource | undefined
    let again: ReturnType<typeof setTimeout>
    let round = 0

    async function catchUp(first = false) {
      clearTimeout(again)
      const mine = ++round
      const before = sent.current
      try {
        const loaded = await api<Chat>('GET', '/genie/chat')
        if (mine !== round) return
        // What was loaded may miss a message sent in the meantime, so it must not replace what is on the page.
        const outdated = before !== sent.current || saving.current > 0
        // While an answer is streaming in here, the page is ahead of the server's copy.
        if (!outdated && !(loaded.working && streaming.current)) showLatest(loaded)
        if (outdated || loaded.working) again = setTimeout(catchUp, LOOK_AGAIN)
      } catch (error) {
        if (first && mine === round) setProblem((error as Error).message)
      }
    }
    function connect() {
      live?.close()
      live = new EventSource('/api/events')
      live.onmessage = onLive
    }
    function onReturn() {
      if (document.visibilityState !== 'visible') return
      connect()
      void catchUp()
    }

    connect()
    void catchUp(true)
    document.addEventListener('visibilitychange', onReturn)
    return () => {
      round = -1
      clearTimeout(again)
      live?.close()
      document.removeEventListener('visibilitychange', onReturn)
    }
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
    if (!known.current[order.order_id]) setInvite(undefined)
    known.current[order.order_id] = order.status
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
    if (text === ORDER_AGAIN) setInvite(undefined) // the old order replaced the ticket friends were adding to
    setEntries((all) => [...all, { id: localId(), kind: 'user', text: text.trim() }])
    const first = !working
    if (first) setWorking(true)
    const stop = reading.current.signal
    let received = false
    const onSaved = () => {
      if (!received) saving.current--
      received = true
    }
    sent.current++
    saving.current++
    streaming.current++
    try {
      await quantities.settled() // Genie must see the ticket as it is on the page
      await sendMessage(chat.chat_id, text.trim(), how, onSaved, onEvent, stop)
    } catch (error) {
      if (!stop.aborted) setProblem((error as Error).message)
    }
    onSaved()
    streaming.current--
    if (first && !stop.aborted) setWorking(false)
  }

  async function startNew() {
    try {
      open(await api<Chat>('POST', '/genie/chat'))
    } catch (error) {
      setProblem((error as Error).message)
    }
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
      await quantities.settled()
      setCart(await api<Cart>('DELETE', '/cart'))
      setInvite(undefined)
    } catch (error) {
      setProblem((error as Error).message)
    }
  }

  // Moving to another restaurant ends the link.
  const invited = invite?.restaurant_name === cart.restaurant_name ? invite : undefined
  const count = cart.items.reduce((sum, item) => sum + item.quantity, 0)
  return (
    <main className="chat-page">
      <section className="chat" aria-label="Chat with Genie">
        {entries.length > 0 && !working && (
          <div className="chat-top"><Button className="link" onPress={startNew}>New chat</Button></div>
        )}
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
          <Ticket cart={cart} onQuantity={quantities.change} />
          {cart.items.length > 0 && <Button className="link" onPress={clearTicket}>Clear the ticket</Button>}
          <p className="deliver">Delivering to {me.address.label}: {me.address.line}, {me.address.city}</p>
          {cart.items.length > 0 && !invited && <Button className="link" onPress={inviteFriends}>Order with friends</Button>}
          {invited && cart.items.length > 0 && (
            <div className="invite">
              <p>Send this link. Friends add their own dishes to your ticket, and only you can place the order.</p>
              <code>{invited.link}</code>
              <CopyButton text={invited.link}>Copy link</CopyButton>
            </div>
          )}
        </div>
      </aside>
    </main>
  )
}
