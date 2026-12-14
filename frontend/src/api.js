// Tiny API helper
// Production mein VITE_API_URL (backend ka address), local mein same-origin proxy
const BASE = import.meta.env.VITE_API_URL || ''

const json = (r) => {
  if (!r.ok) throw new Error('Request failed')
  return r.json()
}

export const get = (path) => fetch(BASE + '/api' + path).then(json)

export const post = (path, body) =>
  fetch(BASE + '/api' + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }).then(async (r) => {
    const data = await r.json()
    if (!r.ok) throw new Error(data.detail || 'Request failed')
    return data
  })

// Download a CSV file from the backend
export const download = (path, name) =>
  fetch(BASE + '/api' + path)
    .then((r) => r.blob())
    .then((blob) => {
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = name
      a.click()
      URL.revokeObjectURL(url)
    })
