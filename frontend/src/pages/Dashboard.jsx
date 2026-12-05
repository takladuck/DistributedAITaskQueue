import { useState, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import MetricsCard from '../components/MetricsCard'
import JobsChart from '../components/JobsChart'
import StatusPieChart from '../components/StatusPieChart'
import QueueDepthGauge from '../components/QueueDepthGauge'
import LiveJobFeed from '../components/LiveJobFeed'
import { useMetrics } from '../hooks/useMetrics'
import { useDashboardWebSocket } from '../hooks/useWebSocket'
import { retryJob } from '../api/jobs'
import { formatDuration, truncateId } from '../utils/formatters'

export default function Dashboard() {
  const navigate = useNavigate()
  const { summary, timeseries, workerHealth, dlqJobs, loading, error, refetch } = useMetrics(30000)
  const [liveEvents, setLiveEvents] = useState([])
  const [wsStats, setWsStats] = useState(null)
  const [retryingId, setRetryingId] = useState(null)

  const handleWsMessage = useCallback((data) => {
    if (data.event === 'dashboard_update') {
      setWsStats(data)
    } else if (data.event === 'status_update') {
      setLiveEvents((prev) => [data, ...prev].slice(0, 10))
    }
  }, [])

  const { connected } = useDashboardWebSocket(handleWsMessage)

  const handleRetryDlq = async (jobId) => {
    setRetryingId(jobId)
    try {
      await retryJob(jobId)
      await refetch()
    } catch {
      // ignore
    } finally {
      setRetryingId(null)
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center h-screen">
        <div className="spinner w-10 h-10" />
      </div>
    )
  }

  const queueDepth = wsStats?.queue_stats?.pending ?? summary?.queue_depth ?? 0
  const activeWorkers = wsStats?.active_workers ?? workerHealth?.active_workers ?? summary?.active_workers ?? 0
  const workerIds = wsStats?.worker_ids ?? workerHealth?.worker_ids ?? []
  const dlqCount = wsStats?.queue_stats?.dead ?? summary?.dead_letter_count ?? dlqJobs.length

  return (
    <div className="p-6 space-y-6 animate-fade-in">
      {/* Header */}
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Dashboard</h1>
          <p className="text-sm text-gray-500 dark:text-gray-400 mt-0.5">Real-time overview of your distributed AI task queue</p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <span
            title={workerIds.length > 0 ? `Workers: ${workerIds.join(', ')}` : 'No worker heartbeat detected'}
            className={`flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-full ${
              activeWorkers > 0
                ? 'bg-brand-100 text-brand-700 dark:bg-brand-900/30 dark:text-brand-300'
                : 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400'
            }`}
          >
            <span>⚙️</span>
            {activeWorkers} {activeWorkers === 1 ? 'Worker' : 'Workers'} Active
          </span>
          <span className={`flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-full ${connected ? 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400' : 'bg-gray-100 text-gray-500 dark:bg-gray-800'}`}>
            <span className={`w-1.5 h-1.5 rounded-full ${connected ? 'bg-green-500 animate-pulse' : 'bg-gray-400'}`} />
            {connected ? 'Live' : 'Reconnecting...'}
          </span>
          <button onClick={refetch} className="btn-secondary text-sm">Refresh</button>
        </div>
      </div>

      {error && (
        <div className="p-4 rounded-xl bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-red-600 dark:text-red-400 text-sm">
          {error}
        </div>
      )}

      {/* Metric cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
        <MetricsCard
          icon="🔢"
          title="Total Jobs"
          value={summary?.total_jobs ?? 0}
          subtitle="All time"
        />
        <MetricsCard
          icon="📅"
          title="Jobs Today"
          value={summary?.jobs_last_24h ?? 0}
          subtitle={`${summary?.jobs_last_hour ?? 0} in last hour`}
        />
        <MetricsCard
          icon="✅"
          title="Success Rate"
          value={`${summary?.success_rate ?? 0}%`}
          subtitle="Completed vs failed"
        />
        <MetricsCard
          icon="⚡"
          title="Avg Execution"
          value={formatDuration(summary?.avg_execution_time_ms)}
          subtitle="Per completed job"
        />
        <MetricsCard
          icon="🤖"
          title="LLM Tokens"
          value={(summary?.total_tokens ?? 0).toLocaleString()}
          subtitle={`DLQ: ${dlqCount} failed`}
        />
      </div>

      {/* Charts row */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2">
          <JobsChart data={timeseries} />
        </div>
        <StatusPieChart byStatus={summary?.by_status ?? {}} />
      </div>

      {/* Bottom row */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <QueueDepthGauge depth={queueDepth} />
        <div className="lg:col-span-2">
          <LiveJobFeed events={liveEvents} />
        </div>
      </div>

      {/* Dead Letter Queue Inspector (visible when failed jobs are in DLQ) */}
      {dlqJobs.length > 0 && (
        <div className="card p-6 border border-red-200 dark:border-red-900/50">
          <div className="flex items-center justify-between mb-3">
            <div>
              <h3 className="text-sm font-semibold text-red-700 dark:text-red-400">
                Dead Letter Queue ({dlqJobs.length})
              </h3>
              <p className="text-xs text-gray-500 dark:text-gray-400">
                Jobs that exhausted max retries — inspect error or replay into Redis queue
              </p>
            </div>
          </div>
          <div className="space-y-2">
            {dlqJobs.slice(0, 5).map((job) => (
              <div
                key={job.id}
                className="flex items-center justify-between gap-3 p-3 rounded-xl bg-red-50/60 dark:bg-red-900/10"
              >
                <div
                  className="min-w-0 cursor-pointer flex-1"
                  onClick={() => navigate(`/jobs/${job.id}`)}
                >
                  <p className="text-xs font-semibold text-gray-800 dark:text-gray-200 truncate">
                    {job.task_name || truncateId(job.id)} <span className="font-mono text-gray-400">({job.task_type})</span>
                  </p>
                  <p className="text-xs text-red-600 dark:text-red-400 truncate font-mono mt-0.5">
                    {job.error_message || 'Max retries exceeded'}
                  </p>
                </div>
                <button
                  onClick={() => handleRetryDlq(job.id)}
                  disabled={retryingId === job.id}
                  className="btn-primary text-xs shrink-0 py-1.5 px-3"
                >
                  {retryingId === job.id ? 'Retrying...' : '↻ Replay'}
                </button>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
