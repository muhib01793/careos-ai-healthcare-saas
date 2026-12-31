import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { api } from '../../lib/api'

const schema = z.object({ email: z.string().email('Enter a valid email address'), password: z.string().min(12, 'Use at least 12 characters').max(128) })
type FormValues = z.infer<typeof schema>

export function AuthPage({ onAuthenticated }: { onAuthenticated: () => void }) {
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [message, setMessage] = useState('')
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm<FormValues>({ resolver: zodResolver(schema) })

  async function submit(values: FormValues) {
    setMessage('')
    try {
      if (mode === 'register') await api.post('/auth/register', values)
      const { data } = await api.post('/auth/login', values)
      sessionStorage.setItem('careos_access_token', data.access_token)
      onAuthenticated()
    } catch (error: any) {
      const detail = error?.response?.data?.detail
      setMessage(typeof detail === 'string' ? detail : 'Could not connect to CareOS API. Confirm the backend is running.')
    }
  }

  return <main className="auth-shell">
    <section className="brand-panel">
      <div className="brand"><span className="brand-mark">c</span><span>CareOS <em>AI</em></span></div>
      <div className="brand-copy"><div className="eyebrow">CARE OPERATIONS PLATFORM</div><h1>Clarity for every step of care.</h1><p>A secure foundation for coordinated healthcare operations.</p></div>
      <div className="brand-foot"><span className="status-dot" /> Phase 1 development environment</div>
    </section>
    <section className="form-panel"><div className="form-wrap">
      <div className="eyebrow">WELCOME TO CAREOS</div><h2>{mode === 'login' ? 'Sign in to your workspace' : 'Create your account'}</h2><p className="subtle">Use a development account. Do not enter patient information.</p>
      <form onSubmit={handleSubmit(submit)} noValidate>
        <label htmlFor="email">Work email</label><input id="email" type="email" autoComplete="email" placeholder="you@organization.com" {...register('email')} />{errors.email && <small className="error">{errors.email.message}</small>}
        <label htmlFor="password">Password</label><input id="password" type="password" autoComplete={mode === 'login' ? 'current-password' : 'new-password'} placeholder="At least 12 characters" {...register('password')} />{errors.password && <small className="error">{errors.password.message}</small>}
        {message && <div className="notice" role="alert">{message}</div>}
        <button disabled={isSubmitting} type="submit">{isSubmitting ? 'Please wait…' : mode === 'login' ? 'Sign in' : 'Create account'} <span aria-hidden="true">→</span></button>
      </form>
      <p className="switch">{mode === 'login' ? 'New to CareOS?' : 'Already registered?'} <button className="text-button" onClick={() => { setMode(mode === 'login' ? 'register' : 'login'); setMessage('') }}>{mode === 'login' ? 'Create an account' : 'Sign in'}</button></p>
      <div className="privacy-note"><span>◇</span><p><strong>Development environment</strong><br />Account data is stored locally in your configured database.</p></div>
    </div><footer>CareOS AI · Phase 1 foundation</footer></section>
  </main>
}
