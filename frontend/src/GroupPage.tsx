import { useCallback, useEffect, useEffectEvent, useState, type FormEvent } from 'react'
import { api, ApiError, type Options, type VegType } from './api'
import FoodForm, { type Food } from './FoodForm'
import { VegMark } from './Ticket'
import { useBusy } from './useBusy'
import { useQuantities } from './useQuantities'

const LOOK_AGAIN = 5_000 // the host can end the order, or change a dish, at any time

export interface Group {
  code: string
  link: string
  host: string
  restaurant_name: string
  friends: string[]
}

interface FriendView {
  group: Group
  name: string
  total: number
  warnings: string[]
  dishes: {
    dish_id: string
    name: string
    price: number
    veg_type: VegType
    spice_level: number
    rating: number
    prep_minutes: number
    blocked_because: string[]
    quantity: number
  }[]
}

/** What a friend sees after opening a group order link. No account needed. */
export default function GroupPage({ code }: { code: string }) {
  const storageKey = `twiggy-group-${code}`
  const [key, setKey] = useState(() => localStorage.getItem(storageKey))
  const [group, setGroup] = useState<Group>()
  const [view, setView] = useState<FriendView>()
  const [options, setOptions] = useState<Options>()
  const [name, setName] = useState('')
  const [food, setFood] = useState<Food>({ diet: 'nonveg', allergens: [], budget: null })
  const [problem, setProblem] = useState('')
  const [ended, setEnded] = useState('')
  const [busy, run] = useBusy()

  const failed = useCallback((error: Error) => {
    if (error instanceof ApiError && error.code === 'GROUP_CLOSED') setEnded(error.message)
    if (error instanceof ApiError && error.status === 404) setView(undefined)
    setProblem(error.message)
  }, [])

  useEffect(() => {
    api<Group>('GET', `/group/${code}`).then(setGroup, failed)
    api<Options>('GET', '/options').then(setOptions, failed)
  }, [code, failed])

  const quantities = useQuantities<FriendView>((dishId, quantity) => {
    setProblem('')
    return api('PUT', `/group/${code}/items/${dishId}`, { quantity }, { 'X-Friend-Key': key! })
  }, setView, failed)

  const loadMenu = useEffectEvent(async () => {
    if (document.visibilityState !== 'visible') return
    const before = quantities.current()
    try {
      const found = await api<FriendView>('GET', `/group/${code}/menu`, undefined, { 'X-Friend-Key': key! })
      if (before === quantities.current()) setView(found)
    } catch (error) {
      failed(error as Error)
    }
  })
  useEffect(() => {
    if (!key || ended) return
    const load = () => void loadMenu()
    load()
    const timer = setInterval(load, LOOK_AGAIN)
    document.addEventListener('visibilitychange', load)
    return () => {
      clearInterval(timer)
      document.removeEventListener('visibilitychange', load)
    }
  }, [key, ended])

  async function join() {
    setProblem('')
    try {
      const joined = await api<{ key: string }>('POST', `/group/${code}/friends`, { name, diet: food.diet, allergens: food.allergens })
      localStorage.setItem(storageKey, joined.key)
      setKey(joined.key)
    } catch (error) {
      failed(error as Error)
    }
  }

  if (ended) return <p className="alone">{ended}</p>
  if (!group || !options) return <p className="alone">{problem || 'Opening the group order'}</p>
  if (!key || !view) {
    return (
      <main className="profile">
        <h1>{group.host} is ordering from {group.restaurant_name}. Add yours.</h1>
        <form className="card" onSubmit={(event: FormEvent) => { event.preventDefault(); void run(join) }}>
          <label className="field">Your first name
            <input required maxLength={15} value={name} autoComplete="given-name" onChange={(e) => setName(e.target.value)} />
          </label>
          <FoodForm options={options} food={food} onChange={setFood} withBudget={false} />
          {problem && <p className="problem" role="alert">{problem}</p>}
          <button className="primary" aria-busy={busy}>See the menu</button>
        </form>
      </main>
    )
  }
  const dishes = view.dishes.map((d) => ({ ...d, quantity: quantities.wanted[d.dish_id] ?? d.quantity }))
  const share = dishes.reduce((sum, d) => sum + d.price * d.quantity, 0)
  const safe = dishes.filter((d) => !d.blocked_because.length)
  const blocked = view.dishes.filter((d) => d.blocked_because.length)
  return (
    <main className="profile group">
      <h1>{view.name}, pick your food from {group.restaurant_name}</h1>
      <p className="note" role="status">
        {share ? `Your share is ₹${share}. ${group.host} will place the order.` : `Whatever you add goes on ${group.host}’s ticket.`}
      </p>
      {view.warnings.map((warning) => <p key={warning} className="problem">{warning}</p>)}
      {problem && <p className="problem" role="alert">{problem}</p>}
      <ul className="card menu">
        {safe.map((dish) => (
          <li key={dish.dish_id}>
            <VegMark type={dish.veg_type} />
            <span><b>{dish.name}</b><br />₹{dish.price}, spice {dish.spice_level} of 5
              <small>Rated {dish.rating}, cooks in {dish.prep_minutes} min</small></span>
            {dish.quantity ? (
              <span className="stepper">
                <button aria-label={`One less ${dish.name}`} onClick={() => quantities.change(dish.dish_id, dish.quantity - 1)}>−</button>
                <span>{dish.quantity}</span>
                <button aria-label={`One more ${dish.name}`} onClick={() => quantities.change(dish.dish_id, dish.quantity + 1)}>+</button>
              </span>
            ) : <button className="secondary" aria-label={`Add ${dish.name}`} onClick={() => quantities.change(dish.dish_id, 1)}>Add</button>}
          </li>
        ))}
      </ul>
      {blocked.length > 0 && (
        <details>
          <summary>{blocked.length} dishes left out for safety</summary>
          <ul>{[...new Set(blocked.map((d) => `${d.name} ${d.blocked_because.join(' and ')}`))].map((why) => <li key={why}>{why}</li>)}</ul>
          <p className="hint">This covers your food rules and {group.host}’s allergies, since food gets shared.</p>
        </details>
      )}
    </main>
  )
}
