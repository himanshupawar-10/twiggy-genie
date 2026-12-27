import { useState } from 'react'
import type { Options } from './api'

export interface Food {
  diet: string
  allergens: string[]
  budget: number | null
}

const DIETS: Record<string, string> = {
  nonveg: 'Everything',
  eggetarian: 'Veg and egg',
  veg: 'Vegetarian',
  jain: 'Jain',
}

/** Diet, allergies and budget. Used when signing up and on the profile page. */
export default function FoodForm({ options, food, onChange, withBudget = true }: {
  options: Options
  food: Food
  onChange: (food: Food) => void
  withBudget?: boolean
}) {
  const known = options.allergens
  const [other, setOther] = useState(food.allergens.filter((a) => !known.includes(a)).join(', '))

  function setAllergens(ticked: string[], typed: string) {
    onChange({ ...food, allergens: [...ticked, ...typed.split(',').map((a) => a.trim()).filter(Boolean)] })
  }
  const ticked = food.allergens.filter((a) => known.includes(a))

  return (
    <>
      <fieldset>
        <legend>What do you eat?</legend>
        <div className="choices">
          {Object.entries(DIETS).map(([value, label]) => (
            <label key={value}>
              <input type="radio" name="diet" checked={food.diet === value}
                onChange={() => onChange({ ...food, diet: value })} />
              <span>{label}</span>
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend>Allergic to anything?</legend>
        <div className="choices">
          {known.map((allergen) => (
            <label key={allergen}>
              <input type="checkbox" checked={ticked.includes(allergen)} onChange={(event) =>
                setAllergens(event.target.checked ? [...ticked, allergen] : ticked.filter((a) => a !== allergen), other)} />
              <span>{allergen.replace('_', ' ')}</span>
            </label>
          ))}
        </div>
        <label className="field">
          Other allergies, separated by commas
          <input value={other} onChange={(event) => {
            setOther(event.target.value)
            setAllergens(ticked, event.target.value)
          }} />
        </label>
        <p className="hint">Twiggy blocks the seven above in every order. Restaurants do not label others, so we warn you instead.</p>
      </fieldset>
      {withBudget && <label className="field">
        Usual budget for an order, in ₹ (optional)
        <input type="number" min={1} value={food.budget ?? ''}
          onChange={(event) => onChange({ ...food, budget: event.target.value ? Number(event.target.value) : null })} />
      </label>}
    </>
  )
}
