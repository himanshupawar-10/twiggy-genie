import { useState } from 'react'
import type { Options } from './api'

export interface AddressInput {
  city: string
  area?: string
  line: string
  lat?: number
  lng?: number
}

export default function AddressForm({ options, address, onChange }: {
  options: Options
  address: AddressInput
  onChange: (address: AddressInput) => void
}) {
  const [note, setNote] = useState('')

  function useMyLocation() {
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        onChange({ ...address, area: undefined, lat: coords.latitude, lng: coords.longitude })
        setNote('Using your current location.')
      },
      () => setNote('Your browser did not share a location. Pick an area instead.'),
    )
  }

  return (
    <fieldset>
      <legend>Where should food come?</legend>
      <div className="pair">
        <label className="field">
          City
          <select value={address.city} onChange={(event) => onChange({ city: event.target.value, line: address.line })}>
            {Object.keys(options.cities).map((city) => <option key={city}>{city}</option>)}
          </select>
        </label>
        <label className="field">
          Area
          <select value={address.area ?? ''} onChange={(event) =>
            onChange({ city: address.city, line: address.line, area: event.target.value || undefined })}>
            <option value="">{address.lat ? 'Pinned location' : 'City centre'}</option>
            {options.cities[address.city].map((area) => <option key={area}>{area}</option>)}
          </select>
        </label>
      </div>
      <label className="field">
        Flat, building and street
        <input value={address.line} maxLength={200} onChange={(event) => onChange({ ...address, line: event.target.value })} />
      </label>
      <button type="button" className="link" onClick={useMyLocation}>Use my current location</button>
      {note && <p className="hint" role="status">{note}</p>}
    </fieldset>
  )
}
