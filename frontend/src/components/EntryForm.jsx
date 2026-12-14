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
  const Field = ({ k, label, type = 'text', placeholder = '' }) => (
    <label>
      {label}
      <input type={type} value={f[k]} placeholder={placeholder} onChange={set(k)} />
    </label>
  )
  const Select = ({ k, label, options }) => (
    <label>
      {label}
      <select value={f[k]} onChange={set(k)}>
        {options.map((o) => <option key={o}>{o}</option>)}
      </select>
    </label>
  )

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
          <Field k="date" label="Date" type="date" />
          <Select k="txn_type" label="Transaction type" options={TYPES} />
          <Field k="qty" label="Quantity" type="number" />
          <Select k="unit" label="Unit" options={UNITS} />
        </fieldset>

        <fieldset>
          <legend>2. Drug details</legend>
          <Field k="item_name" label="Drug name" />
          <Field k="strength" label="Strength" placeholder="10mg" />
          <Select k="form" label="Dosage form" options={FORMS} />
          <Select k="schedule" label="DEA schedule" options={SCHEDULES} />
          <Field k="ndc" label="NDC code" placeholder="00406-5121-01" />
          <Field k="batch" label="Lot / batch no." />
          <Field k="expiry" label="Expiry date" type="date" />
        </fieldset>

        {f.txn_type === 'Supplied' && (
          <fieldset className="rx">
            <legend>3. Prescription (compliance check)</legend>
            <Field k="patient" label="Patient name" />
            <Field k="prescriber" label="Prescriber" />
            <Field k="prescriber_dea" label="Prescriber DEA no." placeholder="KI2345671" />
            <Field k="rx_no" label="Prescription no." />
            <Field k="rx_date" label="Prescription date" type="date" />
            <Field k="days_supply" label="Days supply" type="number" />
          </fieldset>
        )}

        {['Received', 'Returned to Supplier'].includes(f.txn_type) && (
          <fieldset>
            <legend>3. Supplier</legend>
            <Field k="supplier" label="Supplier name" />
            <Field k="invoice" label="Invoice / delivery no." />
          </fieldset>
        )}

        {f.txn_type === 'Destroyed' && (
          <fieldset className="danger">
            <legend>3. Destruction details</legend>
            <Select k="method" label="Destruction method" options={METHODS} />
            <Field k="witness" label="Witness name (2nd person)" />
            <Field k="certificate" label="Destruction certificate no." />
          </fieldset>
        )}

        <fieldset>
          <legend>4. Sign-off</legend>
          <Field k="person" label="Recorded by (pharmacist)" />
          <Field k="checked_by" label="Checked by (2nd check)" />
          <label className="wide">
            Notes
            <textarea rows="3" value={f.notes} onChange={set('notes')} />
          </label>
        </fieldset>
      </div>

      <div className="actions">
        <button className="primary" onClick={save}>Save to Register</button>
      </div>
    </section>
  )
}
