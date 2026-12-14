import { useState } from 'react'
import { post } from '../api'

// Option lists used across the form
export const TYPES = [
  'Received', 'Supplied', 'Destroyed', 'Returned to Supplier',
  'Transferred In', 'Transferred Out', 'Adjustment (+)', 'Adjustment (-)',
]
const FORMS = ['Tablet', 'Capsule', 'Oral Solution', 'Injection', 'Patch', 'Drops', 'Inhaler', 'Suppository']
const UNITS = ['tablet', 'capsule', 'ml', 'gram', 'patch', 'bottle', 'ampoule']
const SCHEDULES = ['CII', 'CIII', 'CIV', 'CV']
const METHODS = ['Incineration', 'Chemical Denaturing', 'Returned to Collector', 'Licensed Waste Partner']

// Field helpers live OUTSIDE the component so inputs are not re-mounted
// on every keystroke (which used to steal focus while typing).
const Field = ({ label, type = 'text', placeholder = '', value, onChange }) => (
  <label>
    {label}
    <input type={type} value={value} placeholder={placeholder} onChange={onChange} />
  </label>
)

const Select = ({ label, options, value, onChange }) => (
  <label>
    {label}
    <select value={value} onChange={onChange}>
      {options.map((o) => <option key={o}>{o}</option>)}
    </select>
  </label>
)

const empty = (user) => ({
  date: new Date().toISOString().slice(0, 10),
  txn_type: 'Supplied', item_name: '', strength: '', form: 'Tablet', schedule: 'CIII', ndc: '',
  qty: '', unit: 'tablet', patient: '', prescriber: '', prescriber_dea: '', rx_no: '',
  rx_date: '', days_supply: '30', supplier: '', invoice: '', batch: '', expiry: '',
  person: user, checked_by: '', method: '', witness: '', certificate: '', notes: '',
})

export default function EntryForm({ user, onSaved }) {
  const [f, setF] = useState(empty(user))
  const [msg, setMsg] = useState(null)

  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const bind = (k) => ({ value: f[k], onChange: set(k) })

  async function save() {
    try {
      await post('/entries', { ...f, qty: Number(f.qty) })
      setMsg({ ok: true, text: 'Entry saved to register — running balance updated.' })
      setF(empty(user))
      setTimeout(onSaved, 800)
    } catch (e) {
      setMsg({ ok: false, text: e.message })
    }
  }

  return (
    <section>
      <h2>New Register Entry</h2>
      {msg && <div className={'toast ' + (msg.ok ? 'ok' : 'err')}>{msg.text}</div>}

      <div className="grid">
        <fieldset>
          <legend>1. Transaction</legend>
          <Field label="Date" type="date" {...bind('date')} />
          <Select label="Transaction type" options={TYPES} {...bind('txn_type')} />
          <Field label="Quantity" type="number" {...bind('qty')} />
          <Select label="Unit" options={UNITS} {...bind('unit')} />
        </fieldset>

        <fieldset>
          <legend>2. Drug details</legend>
          <Field label="Drug name" {...bind('item_name')} />
          <Field label="Strength" placeholder="10mg" {...bind('strength')} />
          <Select label="Dosage form" options={FORMS} {...bind('form')} />
          <Select label="DEA schedule" options={SCHEDULES} {...bind('schedule')} />
          <Field label="NDC code" placeholder="00406-5121-01" {...bind('ndc')} />
          <Field label="Lot / batch no." {...bind('batch')} />
          <Field label="Expiry date" type="date" {...bind('expiry')} />
        </fieldset>

        {f.txn_type === 'Supplied' && (
          <fieldset className="rx">
            <legend>3. Prescription (compliance check)</legend>
            <Field label="Patient name" {...bind('patient')} />
            <Field label="Prescriber" {...bind('prescriber')} />
            <Field label="Prescriber DEA no." placeholder="KI2345671" {...bind('prescriber_dea')} />
            <Field label="Prescription no." {...bind('rx_no')} />
            <Field label="Prescription date" type="date" {...bind('rx_date')} />
            <Field label="Days supply" type="number" {...bind('days_supply')} />
          </fieldset>
        )}

        {['Received', 'Returned to Supplier'].includes(f.txn_type) && (
          <fieldset>
            <legend>3. Supplier</legend>
            <Field label="Supplier name" {...bind('supplier')} />
            <Field label="Invoice / delivery no." {...bind('invoice')} />
          </fieldset>
        )}

        {f.txn_type === 'Destroyed' && (
          <fieldset className="danger">
            <legend>3. Destruction details</legend>
            <Select label="Destruction method" options={METHODS} {...bind('method')} />
            <Field label="Witness name (2nd person)" {...bind('witness')} />
            <Field label="Destruction certificate no." {...bind('certificate')} />
          </fieldset>
        )}

        <fieldset>
          <legend>4. Sign-off</legend>
          <Field label="Recorded by (pharmacist)" {...bind('person')} />
          <Field label="Checked by (2nd check)" {...bind('checked_by')} />
          <label className="wide">
            Notes
            <textarea rows="3" {...bind('notes')} />
          </label>
        </fieldset>
      </div>

      <div className="actions">
        <button className="primary" onClick={save}>Save to Register</button>
      </div>
    </section>
  )
}
