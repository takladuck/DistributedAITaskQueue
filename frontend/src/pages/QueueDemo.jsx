import { useState } from 'react'
import { Link } from 'react-router-dom'
import './QueueDemo.css'

const samples = [
  { name: 'Summarize support ticket', type: 'Text summarization', priority: 3, symbol: '¶' },
  { name: 'Review release candidate', type: 'Code review', priority: 8, symbol: '{ }' },
  { name: 'Extract invoice fields', type: 'Data extraction', priority: 3, symbol: '[ ]' },
  { name: 'Profile retrieved context', type: 'Input profiling', priority: 5, symbol: '≋' },
]

export default function QueueDemo() {
  const [queue, setQueue] = useState(samples)
  const [history, setHistory] = useState([])
  const next = [...queue].sort((a, b) => b.priority - a.priority)[0]
  const tied = next && queue.some(job => job !== next && job.priority === next.priority)

  function dispatch() {
    if (!next) return
    setHistory([...history, next])
    setQueue(queue.filter(job => job !== next))
  }

  return (
    <main className="queue-lab">
      <nav><div className="lab-wrap lab-nav"><span className="lab-logo"><i aria-hidden="true">≋</i> AI Task Queue</span><Link to="/login">Sign in <span aria-hidden="true">↗</span></Link></div></nav>
      <div className="lab-wrap lab-body">
        <header className="lab-title"><h1>Queue simulator</h1><p>Set the priority. Dispatch a job. See how a worker chooses what runs next.</p></header>
        <div className="lab-grid">
          <section className="lab-card">
            <header className="lab-heading"><h2>Waiting jobs</h2><span>{queue.length} in queue</span></header>
            <div className="lab-columns"><span>Workload · arrival order</span><span>Priority</span></div>
            {queue.map(job => (
              <div className={'lab-job' + (job === next ? ' lab-next' : '')} key={job.name}>
                <span aria-hidden="true" className="lab-icon">{job.symbol}</span>
                <div><strong>{job.name}</strong><small>{job.type}</small></div>
                <select aria-label={'Priority for ' + job.name} value={job.priority}
                  onChange={event => setQueue(queue.map(item => item === job ? { ...item, priority: Number(event.target.value) } : item))}>
                  {Array.from({ length: 10 }, (_, i) => <option key={i} value={i + 1}>{i + 1}</option>)}
                </select>
              </div>
            ))}
            {!next && <p className="lab-empty">All four workloads have been dispatched.</p>}
            <footer className="lab-foot">Higher priorities run first. Equal priorities follow arrival order.</footer>
          </section>
          <section className="lab-worker">
            <div className="lab-worker-head"><h2>Worker preview</h2><span><i />{next ? 'Ready' : 'Idle'}</span></div>
            <div aria-live="polite"><p className="lab-caption">{next ? 'NEXT TO DISPATCH' : 'QUEUE DRAINED'}</p>
              <h3>{next?.name || 'All jobs dispatched'}</h3>
              <div className="lab-meter" aria-hidden="true">{Array.from({length: 10}, (_, i) => <i key={i} className={i < (next?.priority || 0) ? 'on' : ''} />)}</div>
              <p className="lab-reason">{next ? 'Priority ' + next.priority + ' of 10' + (tied ? ' · Earliest arrival breaks the tie' : ' · Highest in the queue') : 'Reset the sample to try another order.'}</p>
            </div>
            <button className="lab-dispatch" disabled={!next} onClick={dispatch}>Dispatch next job <span aria-hidden="true">→</span></button>
          </section>
        </div>
        <section className="lab-card lab-history">
          <header className="lab-heading"><h2>Dispatch history</h2><button disabled={!history.length && queue.every((job, i) => job.priority === samples[i].priority)} onClick={() => { setQueue(samples); setHistory([]) }}>Reset sample</button></header>
          <div aria-live="polite">{history.length ? <ol>{history.map((job, index) => <li key={job.name}><b>{String(index + 1).padStart(2, '0')}</b><strong>{job.name}</strong><span>P{job.priority}</span></li>)}</ol> : <p className="lab-empty">Your first dispatched job will appear here.</p>}</div>
        </section>
        <p className="lab-local">Browser simulation · Sample data · No model calls</p>
      </div>
    </main>
  )
}
