import { useState } from 'react'
import { Link } from 'react-router-dom'

const samples = [
  { name: 'Summarize a support ticket', priority: 3 },
  { name: 'Review a release candidate', priority: 8 },
  { name: 'Extract invoice fields', priority: 3 },
]

export default function QueueDemo() {
  const [queue, setQueue] = useState(samples)
  const [history, setHistory] = useState([])
  const ordered = [...queue].sort((a, b) => b.priority - a.priority)

  function dispatch() {
    const next = ordered[0]
    setHistory([...history, next])
    setQueue(queue.filter(job => job !== next))
  }

  return (
    <main className="max-w-2xl mx-auto px-6 py-12 text-gray-100">
      <Link className="text-brand-300 underline" to="/login">Back to sign in</Link>
      <h1 className="text-3xl font-bold mt-8">Priority queue simulator</h1>
      <p className="my-4 text-gray-300">Change a priority and dispatch one job. Higher numbers run first. Ties follow arrival order. This browser simulation uses sample workloads and makes no model calls.</p>
      <h2 className="text-xl font-semibold mt-8">Waiting in arrival order</h2>
      {queue.map(job => (
        <label key={job.name} className="flex items-center justify-between gap-4 border-b border-gray-700 py-3">
          {job.name}
          <select className="bg-gray-800 rounded p-2" aria-label={'Priority for ' + job.name} value={job.priority}
            onChange={event => setQueue(queue.map(item => item === job ? { ...item, priority: Number(event.target.value) } : item))}>
            {Array.from({ length: 10 }, (_, i) => <option key={i} value={i + 1}>{i + 1}</option>)}
          </select>
        </label>
      ))}
      {!queue.length && <p className="mt-3">Queue empty.</p>}
      <div className="flex gap-4 my-6">
        <button className="btn-primary" disabled={!queue.length} onClick={dispatch}>Dispatch next</button>
        <button className="underline" onClick={() => { setQueue(samples); setHistory([]) }}>Reset</button>
      </div>
      <h2 className="text-xl font-semibold">Dispatch history</h2>
      <ol aria-live="polite" className="list-decimal pl-6 mt-3">
        {history.map(job => <li key={job.name}>{job.name} · Priority {job.priority}</li>)}
      </ol>
    </main>
  )
}
