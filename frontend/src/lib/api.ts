import axios from 'axios'

export const api = axios.create({ baseURL: import.meta.env.VITE_API_URL ?? 'http://localhost:8000/api/v1' })
api.interceptors.request.use((config) => {
  const token = sessionStorage.getItem('careos_access_token')
  const organizationId = sessionStorage.getItem('careos_organization_id')
  if (token) config.headers.Authorization = `Bearer ${token}`
  if (organizationId) config.headers['X-Organization-ID'] = organizationId
  return config
})
