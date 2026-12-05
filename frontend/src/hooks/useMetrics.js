import { useState, useEffect, useCallback } from 'react'
import * as metricsApi from '../api/metrics'
import { getDeadLetterJobs } from '../api/jobs'

export function useMetrics(autoRefreshMs = 0) {
  const [summary, setSummary] = useState(null)
  const [timeseries, setTimeseries] = useState([])
  const [workerHealth, setWorkerHealth] = useState(null)
  const [dlqJobs, setDlqJobs] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const fetchAll = useCallback(async () => {
    setError(null)
    try {
      const [sumRes, tsRes, whRes, dlqRes] = await Promise.all([
        metricsApi.getMetricsSummary(),
        metricsApi.getMetricsTimeseries(),
        metricsApi.getWorkerHealth(),
        getDeadLetterJobs().catch(() => ({ data: { items: [] } })),
      ])
      setSummary(sumRes.data.data)
      setTimeseries(tsRes.data.data)
      setWorkerHealth(whRes.data.data)
      setDlqJobs(dlqRes.data?.items || [])
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    fetchAll()
    if (autoRefreshMs > 0) {
      const interval = setInterval(fetchAll, autoRefreshMs)
      return () => clearInterval(interval)
    }
  }, [fetchAll, autoRefreshMs])

  return { summary, timeseries, workerHealth, dlqJobs, loading, error, refetch: fetchAll }
}
