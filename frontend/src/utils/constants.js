export const TASK_TYPES = [
  { value: 'INPUT_PROFILE', label: 'Prompt Input Profile', icon: '#', description: 'Measure input size and duplicate lines locally on the worker' },
  {
    value: 'TEXT_SUMMARIZE',
    label: 'Text Summarize',
    icon: '📝',
    description: 'Condense long text into concise summaries',
  },
  {
    value: 'SENTIMENT_ANALYSIS',
    label: 'Sentiment Analysis',
    icon: '💬',
    description: 'Detect positive, negative, or neutral sentiment',
  },
  {
    value: 'CODE_REVIEW',
    label: 'Code Review',
    icon: '💻',
    description: 'AI-powered code quality and security analysis',
  },
  {
    value: 'DATA_EXTRACTION',
    label: 'Data Extraction',
    icon: '🔍',
    description: 'Extract structured JSON fields from unstructured text',
  },
  {
    value: 'TASK_DECOMPOSE',
    label: 'Goal Decomposer',
    icon: '🗺️',
    description: 'Break engineering goals into milestones, estimates & risks',
  },
  {
    value: 'CUSTOM',
    label: 'Custom Prompt',
    icon: '✨',
    description: 'Send any freeform prompt to Gemini AI',
  },
]

export const TASK_SAMPLES = {
  INPUT_PROFILE: { name: 'Inspect retrieved context', payload: { text: 'Shipping takes two days.\nReturns are free.\nShipping takes two days.' } },
  TEXT_SUMMARIZE: {
    name: 'Distributed Systems Architecture Brief',
    payload: {
      text: 'Modern AI-backed web services face a fundamental latency mismatch: standard HTTP handlers must respond in under 200ms, while LLM inference routinely takes 3 to 30 seconds. By decoupling request ingestion from model execution via a Redis Sorted Set priority queue, FastAPI can acknowledge jobs immediately while horizontal worker replicas drain the backlog using atomic ZPOPMAX and distributed SETNX locks. Dead-letter queues, exponential backoff retries, and Redis Pub/Sub WebSocket fan-out ensure fault tolerance and real-time visibility even under traffic spikes.',
      max_length: 80,
    },
  },
  SENTIMENT_ANALYSIS: {
    name: 'Customer Feedback Triage',
    payload: {
      text: 'The new real-time dashboard and priority scheduling cut our batch processing latency by 60%, and support was super responsive. However, cold starts after idle periods still catch occasional users off guard.',
    },
  },
  CODE_REVIEW: {
    name: 'SQL Injection & Resource Leak Audit',
    payload: {
      language: 'Python',
      code: 'import sqlite3\n\ndef get_user(user_id):\n    db = sqlite3.connect("users.db")\n    cursor = db.cursor()\n    cursor.execute(f"SELECT * FROM users WHERE id = {user_id}")\n    return cursor.fetchall()',
    },
  },
  DATA_EXTRACTION: {
    name: 'Funding Announcement Extraction',
    payload: {
      text: 'On November 12, 2026, Bengaluru-based AI infrastructure startup OrbitData raised a $45 million Series B round led by Sequoia Capital, with participation from Accel Partners.',
      fields: ['company_name', 'funding_amount', 'round', 'lead_investor', 'date', 'location'],
    },
  },
  TASK_DECOMPOSE: {
    name: 'Launch Multi-Tenant RAG Pipeline',
    payload: {
      objective: 'Build and deploy a multi-tenant PDF Q&A service with document ingestion workers, vector search, rate limiting, and audit logging.',
      constraints: '2-week sprint, 2 backend engineers, zero-downtime deployment, strict tenant data isolation.',
    },
  },
  CUSTOM: {
    name: 'Explain Redis Sorted Set Priority Queue',
    payload: {
      prompt: 'In 4 concise bullet points, explain why (priority * 1e12) - timestamp_ms gives both priority ordering and FIFO tie-breaking in a Redis Sorted Set.',
    },
  },
}

export const JOB_STATUSES = {
  PENDING: { label: 'Pending', color: 'bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-300' },
  QUEUED: { label: 'Queued', color: 'bg-blue-100 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300' },
  RUNNING: { label: 'Running', color: 'bg-yellow-100 text-yellow-700 dark:bg-yellow-900/40 dark:text-yellow-300' },
  COMPLETED: { label: 'Completed', color: 'bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300' },
  FAILED: { label: 'Failed', color: 'bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300' },
  CANCELLED: { label: 'Cancelled', color: 'bg-gray-100 text-gray-500 dark:bg-gray-800 dark:text-gray-500' },
}

export const PRIORITY_LABELS = {
  1: 'Low', 2: 'Low', 3: 'Low',
  4: 'Medium', 5: 'Medium', 6: 'Medium',
  7: 'High', 8: 'High',
  9: 'Critical', 10: 'Critical',
}
