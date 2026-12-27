import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { api, ApiError, type Options, type VegType } from './api'
import FoodForm, { type Food } from './FoodForm'
import { VegMark } from './Ticket'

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

  const failed = useCallback((error: Error) => {
    if (error instanceof ApiError && error.status === 404) setView(undefined)
    setProblem(error.message)
  }, [])

  useEffect(() => {
    api<Group>('GET', `/group/${code}`).then(setGroup, failed)
    api<Options>('GET', '/options').then(setOptions, failed)
  }, [code, failed])

  useEffect(() => {
    if (key) api<FriendView>('GET', `/group/${code}/menu`, undefined, { 'X-Friend-Key': key }).then(setView, failed)
  }, [code, key, failed])

  async function join(event: FormEvent) {
    event.preventDefault()
    setProblem('')
    try {
      const joined = await api<{ key: string }>('POST', `/group/${code}/friends`, { name, diet: food.diet, allergens: food.allergens })
      localStorage.setItem(storageKey, joined.key)
      setKey(joined.key)
    } catch (error) {
      failed(error as Error)
    }
  }

  async function choose(dishId: string, quantity: number) {
    setProblem('')
    try {
      setView(await api<FriendView>('PUT', `/group/${code}/items/${dishId}`, { quantity }, { 'X-Friend-Key': key! }))
    } catch (error) {
      failed(error as Error)
    }
  }

  if (!group || !options) return <p className="alone">{problem || 'Opening the group order'}</p>
  if (!key || !view) {
    return (
      <main className="profile">
        <h1>{group.host} is ordering from {group.restaurant_name}. Add yours.</h1>
        <form className="card" onSubmit={join}>
          <label className="field">Your first name
            <input required maxLength={15} value={name} autoComplete="given-name" onChange={(e) => setName(e.target.value)} />
          </label>
          <FoodForm options={options} food={food} onChange={setFood} withBudget={false} />
          {problem && <p className="problem" role="alert">{problem}</p>}
          <button className="primary">See the menu</button>
        </form>
      </main>
    )
  }
  const safe = view.dishes.filter((d) => !d.blocked_because.length)
  const blocked = view.dishes.filter((d) => d.blocked_because.length)
  return (
    <main className="profile group">
      <h1>{view.name}, pick your food from {group.restaurant_name}</h1>
      <p className="note" role="status">
        {view.total ? `Your share is ₹${view.total}. ${group.host} will place the order.` : `Whatever you add goes on ${group.host}’s ticket.`}
      </p>
      {view.warnings.map((warning) => <p key={warning} className="problem">{warning}</p>)}
      {problem && <p className="problem" role="alert">{problem}</p>}
      <ul className="card menu">
        {safe.map((dish) => (
          <li key={dish.dish_id}>
            <VegMark type={dish.veg_type} />
            <span><b>{dish.name}</b><br />₹{dish.price}, spice {dish.spice_level} of 5</span>
            {dish.quantity ? (
              <span className="stepper">
                <button aria-label={`One less ${dish.name}`} onClick={() => choose(dish.dish_id, dish.quantity - 1)}>−</button>
                <span>{dish.quantity}</span>
                <button aria-label={`One more ${dish.name}`} onClick={() => choose(dish.dish_id, dish.quantity + 1)}>+</button>
              </span>
            ) : <button className="secondary" aria-label={`Add ${dish.name}`} onClick={() => choose(dish.dish_id, 1)}>Add</button>}
          </li>
        ))}
      </ul>
      {blocked.length > 0 && (
        <details>
          <summary>{blocked.length} dishes left out for safety</summary>
          <ul>{blocked.map((d) => <li key={d.dish_id}>{d.name} {d.blocked_because.join(' and ')}</li>)}</ul>
          <p className="hint">This covers your food rules and {group.host}’s allergies, since food gets shared.</p>
        </details>
      )}
    </main>
  )
}
