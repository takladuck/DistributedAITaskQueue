import client from './client'

export const listJobs = (params) => client.get('/jobs', { params })
export const getJob = (id) => client.get(`/jobs/${id}`)
export const getDeadLetterJobs = () => client.get('/jobs/dead-letter')
export const submitJob = (taskId, priority, options = {}) => {
  const { webhookUrl, idempotencyKey } = options
  const body = { task_id: taskId, priority }
  if (webhookUrl) body.webhook_url = webhookUrl
  const headers = idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : {}
  return client.post('/jobs', body, { headers })
}
export const cancelJob = (id) => client.post(`/jobs/${id}/cancel`)
export const retryJob = (id) => client.post(`/jobs/${id}/retry`)
export const deleteJob = (id) => client.delete(`/jobs/${id}`)
