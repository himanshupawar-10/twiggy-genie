import { useEffect, useState } from 'react'
import { api, type Me } from './api'

/** An AI app asks to order for this person. Only a press here, with their own login, can say yes. */
export default function ConnectPage({ me, request }: { me: Me; request: string }) {
  const [asking, setAsking] = useState<{ app: string; returns_to: string }>()
  const [answered, setAnswered] = useState(false)
  const [problem, setProblem] = useState('')

  useEffect(() => {
    api<{ app: string; returns_to: string }>('GET', `/connect/${request}`).then(setAsking, (error: Error) => setProblem(error.message))
  }, [request])

  async function answer(allow: boolean) {
    setAnswered(true)
    try {
      location.href = (await api<{ link: string }>('POST', `/connect/${request}`, { allow })).link
    } catch (error) {
      setProblem((error as Error).message)
    }
  }

  if (!asking) return <p className="alone">{problem || 'Opening the request'}</p>
  return (
    <main className="card asking">
      <h1>Let {asking.app} order food for you?</h1>
      <p>You are signed in as {me.name} ({me.email}). Your answer goes back to <b>{asking.returns_to}</b>. Only continue if you
        started this yourself.</p>
      <div>
        <h2>It can</h2>
        <ul>
          <li>See your diet, allergies, budget, address and past orders</li>
          <li>Search, fill your cart, order and cancel</li>
        </ul>
      </div>
      <div>
        <h2>It cannot</h2>
        <ul>
          <li>Order a dish that breaks your diet or allergies</li>
          <li>Change your allergies, address or password</li>
        </ul>
      </div>
      <p className="hint">You can disconnect it at any time from your profile.</p>
      {problem && <p className="problem" role="alert">{problem}</p>}
      <div className="confirm">
        <button className="primary" disabled={answered} onClick={() => answer(true)}>Allow</button>
        <button className="secondary" disabled={answered} onClick={() => answer(false)}>Do not allow</button>
      </div>
    </main>
  )
}
