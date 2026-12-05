import React, { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { BASE } from '../lib/api'
import { copyText } from '../lib/clipboard'
import { fmtBytes } from '../lib/format'

// Paste LB numbers → one Proton Drive folder (via protondrive_uploader) → share link.

interface ResolvedItem {
  lb_number: number
  folder_name: string | null
  disk_path: string | null
  lb_status: string | null
  ok: boolean
  reason: string | null
  bytes: number
}

interface ResolveResult {
  items: ResolvedItem[]
  unmatched: string[]
  unmatched_count: number
  ok_count: number
  total_bytes: number
  default_name: string
}

interface Bundle {
  id: number
  name: string
  remote_path: string
  lb_count: number
  expiry: string
  status: string
  share_url: string | null
  error: string | null
  log_path: string | null
  started_at: string
}

interface UploaderStatus { available: boolean; dir: string; remote_root: string }

const RUNNING = new Set(['checking', 'uploading', 'sharing'])

const card: React.CSSProperties = {
  background: 'var(--lbb-surface)', border: '1px solid var(--lbb-border)',
  borderRadius: 10, padding: 20, display: 'flex', flexDirection: 'column', gap: 12,
}
const input: React.CSSProperties = {
  height: 32, padding: '0 10px', borderRadius: 6,
  border: '1px solid var(--lbb-border2)', background: 'var(--lbb-bg)',
  color: 'var(--lbb-fg)', fontSize: 'var(--lbb-fs-13)', fontFamily: 'inherit',
}
const label: React.CSSProperties = { fontSize: 'var(--lbb-fs-11)', color: 'var(--lbb-fg3)', fontWeight: 600 }
const btn = (primary: boolean, disabled: boolean): React.CSSProperties => ({
  height: 32, padding: '0 14px', borderRadius: 6, fontSize: 'var(--lbb-fs-13)', fontWeight: 600,
  border: primary ? 'none' : '1px solid var(--lbb-border2)',
  background: primary ? 'var(--lbb-accent-mid)' : 'var(--lbb-surface2)',
  color: primary ? '#fff' : 'var(--lbb-fg)',
  cursor: disabled ? 'default' : 'pointer', opacity: disabled ? 0.5 : 1,
})

function statusColor(s: string): string {
  if (s === 'done') return 'var(--lbb-ok-fg)'
  if (RUNNING.has(s)) return 'var(--lbb-accent-mid)'
  if (s === 'cancelled' || s === 'interrupted' || s === 'incomplete') return 'var(--lbb-warn-fg)'
  return 'var(--lbb-err-fg)'
}

export function ProtonBundleSection({ showToast }: {
  showToast: (msg: string, tone?: 'ok' | 'bad' | 'info') => void
}): React.JSX.Element {
  const { t } = useTranslation()
  const [text, setText] = useState('')
  const [includePrivate, setIncludePrivate] = useState(false)
  const [name, setName] = useState('')
  const [expiry, setExpiry] = useState('none')
  const [resolved, setResolved] = useState<ResolveResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [bundles, setBundles] = useState<Bundle[]>([])
  const [uploader, setUploader] = useState<UploaderStatus | null>(null)

  const loadBundles = useCallback(async () => {
    try {
      const r = await fetch(`${BASE}/api/proton/bundles`)
      if (r.ok) setBundles(await r.json())
    } catch { /* backend down — keep the last list */ }
  }, [])

  useEffect(() => {
    loadBundles()
    fetch(`${BASE}/api/proton/status`).then(r => r.json()).then(setUploader).catch(() => {})
  }, [loadBundles])

  // Poll while any bundle is uploading or sharing.
  const anyRunning = bundles.some(b => RUNNING.has(b.status))
  useEffect(() => {
    if (!anyRunning) return
    const id = setInterval(loadBundles, 4000)
    return () => clearInterval(id)
  }, [anyRunning, loadBundles])

  // A changed paste or privacy toggle invalidates the preview.
  useEffect(() => { setResolved(null) }, [text, includePrivate])

  const handleResolve = async (): Promise<void> => {
    setBusy(true)
    try {
      const r = await fetch(`${BASE}/api/proton/resolve`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, include_private: includePrivate }),
      })
      const data = await r.json()
      if (!r.ok) throw new Error(data.error ?? 'resolve failed')
      setResolved(data)
      if (!name.trim()) setName(data.default_name)
    } catch (e) {
      showToast(String((e as Error).message), 'bad')
    } finally {
      setBusy(false)
    }
  }

  const handleUpload = async (): Promise<void> => {
    setBusy(true)
    try {
      const r = await fetch(`${BASE}/api/proton/bundle`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, name, include_private: includePrivate, expiry, share: true }),
      })
      const data = await r.json()
      if (!r.ok) throw new Error(data.error ?? 'upload failed')
      showToast(t('sharing.proton.started', { count: data.count }), 'ok')
      setText('')
      setName('')
      setResolved(null)
      await loadBundles()
    } catch (e) {
      showToast(String((e as Error).message), 'bad')
    } finally {
      setBusy(false)
    }
  }

  const handleShare = async (id: number): Promise<void> => {
    const r = await fetch(`${BASE}/api/proton/bundle/${id}/share`, { method: 'POST' })
    const data = await r.json().catch(() => ({}))
    if (r.ok && data.ok) {
      await copyText(data.share_url)
      showToast(t('sharing.proton.linkCopied'), 'ok')
    } else {
      showToast(data.error ?? t('sharing.proton.shareFailed'), 'bad')
    }
    await loadBundles()
  }

  const skipped = resolved?.items.filter(i => !i.ok) ?? []
  const privateIncluded = resolved?.items.filter(i => i.reason === 'not_public_included').length ?? 0
  const unavailable = uploader !== null && !uploader.available

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div style={card}>
        {unavailable && (
          <div style={{ fontSize: 'var(--lbb-fs-12)', color: 'var(--lbb-err-fg)' }}>
            {t('sharing.proton.notFound', { dir: uploader?.dir })}
          </div>
        )}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <label style={label}>{t('sharing.proton.pasteLabel')}</label>
          <textarea
            value={text}
            onChange={e => setText(e.target.value)}
            placeholder={t('sharing.proton.pastePlaceholder')}
            rows={8}
            wrap="off"
            style={{ ...input, height: 'auto', padding: 10, resize: 'vertical', fontFamily: 'var(--lbb-mono)' }}
          />
        </div>

        <div style={{ display: 'flex', gap: 12, alignItems: 'flex-end', flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4, flex: '1 1 260px' }}>
            <label style={label}>{t('sharing.proton.nameLabel')}</label>
            <input style={input} value={name} onChange={e => setName(e.target.value)}
              placeholder={resolved?.default_name ?? t('sharing.proton.namePlaceholder')} />
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
            <label style={label}>{t('sharing.proton.expiryLabel')}</label>
            <select style={{ ...input, width: 130 }} value={expiry} onChange={e => setExpiry(e.target.value)}>
              {(['none', '24h', '7d', '30d'] as const).map(v => (
                <option key={v} value={v}>{t(`sharing.proton.expiry.${v}`)}</option>
              ))}
            </select>
          </div>
          <label style={{ display: 'flex', alignItems: 'center', gap: 6, paddingBottom: 7, fontSize: 'var(--lbb-fs-12-5)', color: 'var(--lbb-fg)', cursor: 'pointer' }}>
            <input type="checkbox" checked={includePrivate} onChange={e => setIncludePrivate(e.target.checked)} />
            {t('sharing.proton.includePrivate')}
          </label>
        </div>

        <div style={{ display: 'flex', gap: 10 }}>
          <button style={btn(false, busy || !text.trim())} disabled={busy || !text.trim()} onClick={handleResolve}>
            {t('sharing.proton.check')}
          </button>
          <button
            style={btn(true, busy || unavailable || !resolved || resolved.ok_count === 0)}
            disabled={busy || unavailable || !resolved || resolved.ok_count === 0}
            onClick={handleUpload}
          >
            {t('sharing.proton.upload', { count: resolved?.ok_count ?? 0 })}
          </button>
        </div>

        {resolved && (
          <div style={{ fontSize: 'var(--lbb-fs-12-5)', color: 'var(--lbb-fg2)', display: 'flex', flexDirection: 'column', gap: 6 }}>
            <div>
              {t('sharing.proton.summary', {
                ok: resolved.ok_count, total: resolved.items.length, size: fmtBytes(resolved.total_bytes),
              })}
              {uploader && <> → <code>{uploader.remote_root}/{name || resolved.default_name}</code></>}
            </div>
            {privateIncluded > 0 && (
              <div style={{ color: 'var(--lbb-warn-fg)' }}>{t('sharing.proton.privateWarning', { count: privateIncluded })}</div>
            )}
            {resolved.unmatched_count > 0 && (
              <div style={{ maxHeight: 120, overflowY: 'auto', border: '1px solid var(--lbb-border)', borderRadius: 6, padding: '6px 10px' }}>
                <div style={{ fontWeight: 600, color: 'var(--lbb-fg3)', marginBottom: 4 }}>
                  {t('sharing.proton.unmatched', { count: resolved.unmatched_count })}
                </div>
                {resolved.unmatched.map((line, i) => (
                  <div key={i} style={{ fontFamily: 'var(--lbb-mono)', fontSize: 'var(--lbb-fs-12)', color: 'var(--lbb-fg3)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    {line}
                  </div>
                ))}
              </div>
            )}
            {skipped.length > 0 && (
              <div style={{ maxHeight: 160, overflowY: 'auto', border: '1px solid var(--lbb-border)', borderRadius: 6, padding: '6px 10px' }}>
                <div style={{ fontWeight: 600, color: 'var(--lbb-warn-fg)', marginBottom: 4 }}>
                  {t('sharing.proton.skipped', { count: skipped.length })}
                </div>
                {skipped.map(i => (
                  <div key={i.lb_number} style={{ fontFamily: 'var(--lbb-mono)', fontSize: 'var(--lbb-fs-12)' }}>
                    LB-{String(i.lb_number).padStart(5, '0')} — {t(`sharing.proton.reason.${(i.reason ?? 'not_in_collection') as 'not_in_collection'}`)}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {bundles.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <div style={{ fontSize: 'var(--lbb-fs-12)', fontWeight: 700, color: 'var(--lbb-fg3)', textTransform: 'uppercase', letterSpacing: '0.08em' }}>
            {t('sharing.proton.history')}
          </div>
          {bundles.map(b => (
            <div key={b.id} style={{
              display: 'flex', alignItems: 'center', gap: 10, padding: '8px 12px',
              background: 'var(--lbb-surface)', border: '1px solid var(--lbb-border)', borderRadius: 8,
              fontSize: 'var(--lbb-fs-12-5)',
            }}>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontWeight: 600, color: 'var(--lbb-fg)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {b.name}
                </div>
                <div style={{ color: 'var(--lbb-fg3)', fontSize: 'var(--lbb-fs-12)' }}>
                  {t('sharing.proton.lbCount', { count: b.lb_count })} · {b.started_at}
                  {b.error && <span style={{ color: b.status === 'incomplete' ? 'var(--lbb-warn-fg)' : 'var(--lbb-err-fg)' }}> · {b.error}</span>}
                </div>
                {b.log_path && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 'var(--lbb-fs-12)', color: 'var(--lbb-fg3)' }}>
                    <span>{t('sharing.proton.log')}</span>
                    <code style={{ userSelect: 'text', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{b.log_path}</code>
                    <button
                      style={{ border: 'none', background: 'none', color: 'var(--lbb-accent-mid)', cursor: 'pointer', fontSize: 'var(--lbb-fs-12)', padding: 0 }}
                      onClick={async () => { await copyText(b.log_path ?? ''); showToast(t('sharing.proton.logCopied'), 'ok') }}
                    >
                      {t('sharing.proton.copy')}
                    </button>
                  </div>
                )}
              </div>
              <span style={{ color: statusColor(b.status), fontWeight: 600 }}>
                {t(`sharing.proton.status.${b.status}`, { defaultValue: b.status })}
              </span>
              {b.share_url ? (
                <button style={btn(false, false)} onClick={async () => {
                  await copyText(b.share_url ?? '')
                  showToast(t('sharing.proton.linkCopied'), 'ok')
                }}>
                  {t('sharing.proton.copyLink')}
                </button>
              ) : ['done', 'incomplete', 'share_failed', 'interrupted'].includes(b.status) ? (
                <button style={btn(false, false)} onClick={() => handleShare(b.id)}>
                  {t('sharing.proton.makeLink')}
                </button>
              ) : null}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
