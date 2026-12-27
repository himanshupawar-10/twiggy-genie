import { useEffect, useState, type FormEvent } from 'react'
import AddressForm, { type AddressInput } from './AddressForm'
import { api, type Cart, type Options } from './api'
import FoodForm, { type Food } from './FoodForm'
import Ticket from './Ticket'

const EXAMPLE: Cart = {
  restaurant_name: 'Tadka Cafe 73',
  items: [{ dish_id: 'D1815', name: 'Kadai Paneer (Regular)', veg_type: 'veg', quantity: 1, price: 272, line_total: 272 }],
  total: 272,
  eta_minutes: 23,
  safety_checks: ['Every dish is marked vegetarian', 'No peanut listed in any dish', '₹272 is within your ₹300 limit'],
  warnings: [],
}

export default function Welcome({ onSignedIn, connecting }: { onSignedIn: () => Promise<void>; connecting: boolean }) {
  const [mode, setMode] = useState<'signup' | 'login'>(connecting ? 'login' : 'signup')
  const [options, setOptions] = useState<Options>()
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [food, setFood] = useState<Food>({ diet: 'nonveg', allergens: [], budget: null })
  const [address, setAddress] = useState<AddressInput>({ city: 'Bengaluru', line: '' })
  const [problem, setProblem] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api<Options>('GET', '/options').then(setOptions, (error: Error) => setProblem(error.message))
  }, [])

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setProblem('')
    try {
      if (mode === 'login') await api('POST', '/login', { email, password })
      else await api('POST', '/signup', { name, email, password, ...food, address })
      await onSignedIn()
    } catch (error) {
      setProblem((error as Error).message)
      setBusy(false)
    }
  }

  return (
    <div className="welcome">
      <section className="pitch">
        <strong className="wordmark">Twiggy Genie</strong>
        <h1>Say what you feel like eating.</h1>
        <p className="said">“Something spicy, veg, under ₹300, in 30 minutes. No peanuts.”</p>
        <Ticket cart={EXAMPLE} />
        <p className="after">Genie finds it, checks it against your allergies, and waits for your yes.</p>
      </section>
      <form className="card" onSubmit={submit}>
        <h2>{mode === 'signup' ? 'Create your account' : 'Log in'}</h2>
        {connecting && <p>Then you can choose whether to connect your AI app.</p>}
        {mode === 'signup' && (
          <label className="field">Name
            <input required value={name} autoComplete="given-name" onChange={(e) => setName(e.target.value)} />
          </label>
        )}
        <label className="field">Email
          <input required type="email" value={email} autoComplete="email" onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label className="field">{mode === 'signup' ? 'Password, at least 8 characters' : 'Password'}
          <input required type="password" minLength={mode === 'signup' ? 8 : undefined} value={password}
            autoComplete={mode === 'signup' ? 'new-password' : 'current-password'}
            onChange={(e) => setPassword(e.target.value)} />
        </label>
        {mode === 'signup' && options && (
          <>
            <FoodForm options={options} food={food} onChange={setFood} />
            <AddressForm options={options} address={address} onChange={setAddress} />
          </>
        )}
        {problem && <p className="problem" role="alert">{problem}</p>}
        <button className="primary" disabled={busy} aria-busy={busy}>{mode === 'signup' ? 'Create account' : 'Log in'}</button>
        <button type="button" className="link" onClick={() => setMode(mode === 'signup' ? 'login' : 'signup')}>
          {mode === 'signup' ? 'I already have an account' : 'Create a new account'}
        </button>
      </form>
    </div>
  )
}
