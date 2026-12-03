// Small wrapper around fetch for the FastAPI backend.
// - Sends the session cookie automatically (same origin).
// - Adds the CSRF token header to every change request.
// - Turns error responses into ApiError with a readable message.

const API_BASE = '/api'
const CSRF_COOKIE = 'rag_csrf'
const CSRF_HEADER = 'X-CSRF-Token'

export class ApiError extends Error {
  constructor(message, status, data) {
    super(message)
    this.status = status
    this.data = data
  }
}

let unauthorizedHandler = null

// Called when the session has ended (HTTP 401), e.g. to show the login page.
export function onUnauthorized(handler) {
  unauthorizedHandler = handler
}

function readCookie(name) {
  const match = document.cookie
    .split('; ')
    .find((part) => part.startsWith(`${name}=`))
  return match ? decodeURIComponent(match.split('=')[1]) : ''
}

function errorMessage(data, status) {
  if (data?.errors?.length) {
    return data.errors.map((e) => (e.field ? `${e.field}: ${e.message}` : e.message)).join(' ')
  }
  if (typeof data?.detail === 'string') return data.detail
  if (status === 413) return 'The upload is too large.'
  if (status >= 500) return 'The server could not complete the request. Please try again.'
  return 'Request failed.'
}

function handleError(status, data) {
  if (status === 401 && unauthorizedHandler) unauthorizedHandler()
  return new ApiError(errorMessage(data, status), status, data)
}

async function request(method, path, json) {
  const headers = {}
  if (method !== 'GET') headers[CSRF_HEADER] = readCookie(CSRF_COOKIE)
  if (json !== undefined) headers['Content-Type'] = 'application/json'

  let response
  try {
    response = await fetch(API_BASE + path, {
      method,
      headers,
      credentials: 'same-origin',
      body: json !== undefined ? JSON.stringify(json) : undefined
    })
  } catch {
    throw new ApiError('Cannot reach the server. Check your connection.', 0, null)
  }

  if (response.status === 204) return null

  const data = await response.json().catch(() => null)
  if (!response.ok) throw handleError(response.status, data)
  return data
}

// Upload with progress reporting (fetch cannot report upload progress).
function upload(method, path, formData, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open(method, API_BASE + path)
    xhr.setRequestHeader(CSRF_HEADER, readCookie(CSRF_COOKIE))

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) {
        onProgress(Math.round((event.loaded / event.total) * 100))
      }
    }

    xhr.onload = () => {
      let data = null
      try {
        data = xhr.responseText ? JSON.parse(xhr.responseText) : null
      } catch {
        data = null
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data)
      else reject(handleError(xhr.status, data))
    }

    xhr.onerror = () => reject(new ApiError('Upload failed. Check your connection.', 0, null))
    xhr.send(formData)
  })
}

export const api = {
  get: (path) => request('GET', path),
  post: (path, json) => request('POST', path, json),
  patch: (path, json) => request('PATCH', path, json),
  delete: (path) => request('DELETE', path),
  upload: (path, formData, onProgress) => upload('POST', path, formData, onProgress),
  replace: (path, formData, onProgress) => upload('PUT', path, formData, onProgress),
  downloadUrl: (documentId) => `${API_BASE}/documents/${documentId}/download`
}
