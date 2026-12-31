// Daily quick check of the collection (names, sizes, dates): last run and what
// is missing or changed. Backend: backend/collection_check.py.

import { useCallback, useEffect, useState } from 'react'
import { Banner, Button, Pill, SectionHead } from '.'
import { BASE } from '../lib/api'

interface CheckRun { started: string; seconds: number; status: string; files: number; new: number; moved: number }
interface CheckProblem { rel: string; kind: 'missing' | 'changed'; audio: number; detail: string; first_seen: string }

const SHOWN = 12

export function CollectionCheckCard() {
  const [run, setRun] = useState<CheckRun | null>(null)
  const [problems, setProblems] = useState<CheckProblem[]>([])
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const r = await fetch(`${BASE}/api/collection-check`)
      const d = await r.json()
      if (!r.ok) { setError(d.error ?? 'Could not load the last check'); return }
      setRun(d.run); setProblems(d.problems ?? [])
    } catch (e) { setError((e as Error).message) }
  }, [])
  useEffect(() => { load() }, [load])

  async function accept(folder: string, rels: string[]) {
    setBusy(folder); setError(null)
    try {
      const r = await fetch(`${BASE}/api/collection-check/accept`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ rels }),
      })
      if (!r.ok) setError((await r.json()).error ?? 'Accept failed')
      await load()
    } catch (e) { setError((e as Error).message) } finally { setBusy(null) }
  }

  const folders = new Map<string, CheckProblem[]>()
  for (const p of problems) {
    const dir = p.rel.slice(0, Math.max(0, p.rel.lastIndexOf('/')))
    folders.set(dir, [...(folders.get(dir) ?? []), p])
  }
  const failed = run !== null && run.status !== 'ok'

  return (
    <div style={{ marginBottom: 22 }}>
      <SectionHead title={`Daily quick check${problems.length ? ` · ${problems.length}` : ''}`}
        subtitle="Compares names, sizes and dates with the stored record. Accept takes a folder's files as they are now." />
      {error && <Banner tone="warn" style={{ marginBottom: 10 }}>{error}</Banner>}
      {failed && <Banner tone="bad" icon="alert" style={{ marginBottom: 10 }} title="The last check could not run">{run.status}</Banner>}
      <div style={{ fontSize: 'var(--lbb-fs-12)', color: 'var(--lbb-fg2)', marginBottom: 10 }}>
        {run === null ? 'Not run yet.'
          : failed ? `Tried ${run.started}.`
          : `${run.started}: ${run.files.toLocaleString()} files, ${problems.length ? `${problems.length} missing or changed` : 'nothing missing or changed'}, ${run.new} new.`}
      </div>
      {[...folders].map(([dir, rows]) => (
        <div key={dir} style={{ border: '1px solid var(--lbb-border)', borderRadius: 9, background: 'var(--lbb-surface)', padding: '10px 13px', marginBottom: 8 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <div style={{ flex: 1, minWidth: 0, fontSize: 'var(--lbb-fs-12-5)', fontWeight: 600, overflowWrap: 'anywhere' }}>{dir}</div>
            <Button variant="secondary" size="sm" disabled={busy !== null} onClick={() => accept(dir, rows.map(r => r.rel))}>
              {busy === dir ? 'Accepting…' : 'Accept'}
            </Button>
          </div>
          {rows.slice(0, SHOWN).map(p => (
            <div key={p.rel} style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 6, fontSize: 'var(--lbb-fs-12)' }}>
              <Pill tone={p.kind === 'missing' || p.audio ? 'bad' : 'warn'} soft>{p.kind}</Pill>
              <span style={{ flex: 1, minWidth: 0, overflowWrap: 'anywhere' }}>{p.rel.slice(dir.length + 1)}</span>
              <span style={{ color: 'var(--lbb-fg3)' }}>{p.detail}</span>
            </div>
          ))}
          {rows.length > SHOWN && <div style={{ marginTop: 6, fontSize: 'var(--lbb-fs-12)', color: 'var(--lbb-fg3)' }}>and {rows.length - SHOWN} more</div>}
        </div>
      ))}
    </div>
  )
}
