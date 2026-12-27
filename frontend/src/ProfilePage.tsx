import { useCallback, useEffect, useState, type FormEvent } from 'react'
import AddressForm, { type AddressInput } from './AddressForm'
import { Button, CopyButton } from './Button'
import { api, type Me, type Options } from './api'
import FoodForm, { type Food } from './FoodForm'
import { useBusy } from './useBusy'

interface AppToken {
  id: string
  name: string
  signed_in: boolean
  expires_at: string
}

export default function ProfilePage({ me, onSaved, onLogOut }: { me: Me; onSaved: () => Promise<void>; onLogOut: () => Promise<void> }) {
  const [options, setOptions] = useState<Options>()
  const [food, setFood] = useState<Food>({ diet: me.diet, allergens: me.allergens, budget: me.budget })
  const [address, setAddress] = useState<AddressInput>(me.address)
  const [note, setNote] = useState<{ at: string; text: string }>()
  const [savingFood, saveFood] = useBusy()
  const [savingAddress, saveAddress] = useBusy()

  useEffect(() => {
    api<Options>('GET', '/options').then(setOptions, (error: Error) => setNote({ at: 'page', text: error.message }))
  }, [])

  function save(run: typeof saveFood, event: FormEvent, path: string, body: unknown, done: string) {
    event.preventDefault()
    setNote(undefined)
    void run(async () => {
      try {
        await api('PUT', path, body)
        await onSaved()
        setNote({ at: path, text: done })
      } catch (error) {
        setNote({ at: path, text: (error as Error).message })
      }
    })
  }
  // Said next to the button that was pressed, because on a phone the top of the page is out of sight.
  const noteFor = (path: string) => note?.at === path && <p className="note" role="status">{note.text}</p>

  if (!options) return <p className="alone">{note?.text ?? 'Opening your profile'}</p>
  return (
    <main className="profile">
      <div className="profile-top">
        <h1>{me.name}’s profile</h1>
        <Button className="secondary" onPress={onLogOut}>Log out</Button>
      </div>
      <form className="card" onSubmit={(e) => save(saveFood, e, '/me/profile', food, 'Food rules saved.')}>
        <h2>Food rules</h2>
        <FoodForm options={options} food={food} onChange={setFood} />
        {noteFor('/me/profile')}
        <button className="primary" aria-busy={savingFood}>Save food rules</button>
      </form>
      <form className="card" onSubmit={(e) => save(saveAddress, e, '/me/address', address, 'Address saved.')}>
        <h2>Delivery address</h2>
        <p>Now: {me.address.line}, {me.address.city}</p>
        <AddressForm options={options} address={address} onChange={setAddress} />
        {noteFor('/me/address')}
        <button className="primary" aria-busy={savingAddress}>Save address</button>
      </form>
      <Tokens />
    </main>
  )
}

function Tokens() {
  const [tokens, setTokens] = useState<AppToken[]>([])
  const [name, setName] = useState('')
  const [fresh, setFresh] = useState('')
  const [problem, setProblem] = useState('')
  const [busy, run] = useBusy()

  const load = useCallback(() => {
    api<AppToken[]>('GET', '/me/tokens').then(setTokens, (error: Error) => setProblem(error.message))
  }, [])
  useEffect(load, [load])

  async function create() {
    try {
      setFresh((await api<{ token: string }>('POST', '/me/tokens', { name })).token)
      setName('')
      load()
    } catch (error) {
      setProblem((error as Error).message)
    }
  }

  async function remove(id: string) {
    try {
      await api('DELETE', `/me/tokens/${id}`)
      load()
    } catch (error) {
      setProblem((error as Error).message)
    }
  }

  const command = `claude mcp add --transport http twiggy ${location.origin}/mcp --header "Authorization: Bearer ${fresh}"`
  return (
    <section className="card">
      <h2>Order from other AI apps</h2>
      <p>In Claude or another AI app, add this address as a connector and sign in when it asks:</p>
      <code className="address">{location.origin}/mcp</code>
      <p>If your app asks for a token instead, create one here. Either way the app can order for you, but it cannot
        change your allergies, address or password.</p>
      <form className="inline" onSubmit={(event) => { event.preventDefault(); void run(create) }}>
        <label className="field">App name
          <input required value={name} maxLength={40} placeholder="Claude on my laptop" onChange={(e) => setName(e.target.value)} />
        </label>
        <button className="primary" aria-busy={busy}>Create token</button>
      </form>
      {fresh && (
        <div className="fresh">
          <p><b>Copy this now. It is shown only once.</b></p>
          <code>{fresh}</code>
          <p>Server address: <code>{location.origin}/mcp</code></p>
          <p>For Claude Code, run:</p>
          <code>{command}</code>
          <CopyButton text={fresh}>Copy token</CopyButton>
        </div>
      )}
      {problem && <p className="problem" role="alert">{problem}</p>}
      <ul className="tokens">
        {tokens.map((token) => (
          <li key={token.id}>
            <span>{token.name}, {token.signed_in ? 'signed in,' : 'with a token,'} works until {new Date(token.expires_at).toLocaleDateString('en-IN')}</span>
            <Button className="link" onPress={() => remove(token.id)}>Remove</Button>
          </li>
        ))}
      </ul>
    </section>
  )
}
