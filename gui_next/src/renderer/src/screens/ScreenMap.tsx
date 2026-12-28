import React, { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { Icon } from '../components/Icon'
import { Button, Chip, Input, Pill } from '../components'
import { copyText } from '../lib/clipboard'
import { BASE, getJson } from '../lib/api'
import { lbLabel } from '../lib/lbUrl'

interface MapMarker {
  lb_number: number
  date_str: string | null
  location: string | null
  lb_status: string | null
  owned: boolean
}
interface MapCounts { plotted: number; unplotted: number; by_status: Record<string, number> }

const DECADE_CHIPS: Array<[string, number, number]> = [
  ['60s', 1960, 1969], ['70s', 1970, 1979], ['80s', 1980, 1989],
  ['90s', 1990, 1999], ['00s', 2000, 2009], ['10s+', 2010, 2030],
]

const STATUS_KEYS = ['all', 'public', 'private', 'missing'] as const

// Display options of the map page; `key` is the field of its 'display' message.
const DISPLAY_OPTS = [
  { key: 'cluster', label: 'map.displayOpts.clusterMarkers' },
  { key: 'decade',  label: 'map.displayOpts.colorByDecade' },
  { key: 'heatmap', label: 'map.displayOpts.heatmapOverlay' },
  { key: 'labels',  label: 'map.displayOpts.showVenueLabels' },
] as const

type Display = Record<(typeof DISPLAY_OPTS)[number]['key'], boolean>

const DEFAULT_DISPLAY: Display = { cluster: true, decade: false, heatmap: false, labels: false }

const SECTION_LABEL: React.CSSProperties = {
  fontSize: 'var(--lbb-fs-10-5)', fontWeight: 700, color: 'var(--lbb-fg3)',
  letterSpacing: 0.08, textTransform: 'uppercase',
}

const MAP_URL = `${BASE}/map`

export function ScreenMap(): React.JSX.Element {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [yearMin, setYearMin] = useState('')
  const [yearMax, setYearMax] = useState('')
  const [owned,   setOwned]   = useState('all')
  const [status,  setStatus]  = useState('all')
  const [search,  setSearch]  = useState('')
  const iframeRef = useRef<HTMLIFrameElement>(null)
  const [display, setDisplay] = useState<Display>(DEFAULT_DISPLAY)

  const [trailOn,  setTrailOn]  = useState(false)
  const [trailMin, setTrailMin] = useState('')
  const [trailMax, setTrailMax] = useState('')
  const [trailGap, setTrailGap] = useState(60)

  const { data: counts } = useQuery<MapCounts>({
    queryKey: ['map-counts'],
    queryFn: () => getJson('/api/map/counts'),
  })
  const [pin, setPin] = useState<{ lat: number; lon: number } | null>(null)
  const { data: atPin } = useQuery<{ markers: MapMarker[] }>({
    queryKey: ['map-pin', pin?.lat, pin?.lon],
    queryFn: () => getJson(`/api/map/data?lat=${pin!.lat}&lon=${pin!.lon}`),
    enabled: pin !== null,
  })
  const entries = pin ? atPin?.markers ?? [] : []

  // The map page reports only the coordinates of a clicked pin.
  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      if (e.source !== iframeRef.current?.contentWindow || e.data?.type !== 'mapSelect') return
      const { lat, lon } = e.data
      if (typeof lat === 'number' && typeof lon === 'number') setPin({ lat, lon })
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [])

  const statusCount = (k: string) => (k === 'all' ? counts?.plotted : counts && (counts.by_status[k] ?? 0))

  function postTrail(on: boolean, min: string, max: string, gap: number) {
    iframeRef.current?.contentWindow?.postMessage(
      { type: 'trail', on, yearMin: min, yearMax: max, gapDays: gap }, '*')
  }

  function postDisplay(next: Display) {
    iframeRef.current?.contentWindow?.postMessage({ type: 'display', ...next }, '*')
  }

  function handleApplyFilters() {
    const filters: Record<string, string | boolean> = {}
    if (status && status !== 'all') filters.status = status
    if (owned !== 'all')     filters.owned = owned === 'owned'
    if (/^\d{4}$/.test(yearMin)) filters.year_min = yearMin
    if (/^\d{4}$/.test(yearMax)) filters.year_max = yearMax
    if (search.trim())       filters.q = search.trim()
    iframeRef.current?.contentWindow?.postMessage({ type: 'applyFilters', filters }, '*')
  }

  function handleResetFilters() {
    setYearMin('')
    setYearMax('')
    setOwned('all')
    setStatus('all')
    setSearch('')
    iframeRef.current?.contentWindow?.postMessage({ type: 'applyFilters', filters: {} }, '*')
  }

  return (
    <div style={{ height: '100%', display: 'flex', flexDirection: 'column', minHeight: 0 }}>

      {/* Header */}
      <div style={{
        padding: '14px 24px', borderBottom: '1px solid var(--lbb-border)',
        display: 'flex', alignItems: 'center', gap: 14,
      }}>
        <div style={{
          width: 36, height: 36, borderRadius: 8,
          background: 'var(--lbb-surface2)', border: '1px solid var(--lbb-border)',
          display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
        }}>
          <Icon name="map" size={18} />
        </div>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <h1 style={{ margin: 0, fontSize: 'var(--lbb-fs-18)', fontWeight: 700, letterSpacing: -0.01 }}>{t('map.title')}</h1>
            {counts && <>
              <Pill tone="ok"   soft>{t('map.onMap', { n: counts.plotted.toLocaleString() })}</Pill>
              <Pill tone="warn" soft>{t('map.offMap', { n: counts.unplotted.toLocaleString() })}</Pill>
            </>}
          </div>
          <div style={{ fontSize: 'var(--lbb-fs-12)', color: 'var(--lbb-fg3)', marginTop: 2 }}>
            {t('map.desc')}
          </div>
        </div>
        <div style={{ flex: 1 }} />
        <Button variant="ghost"   size="sm" icon="copy"   onClick={() => { void copyText(MAP_URL) }}>{t('map.copyShareUrl')}</Button>
        <Button variant="primary" size="sm" icon="reveal" onClick={() => window.open(MAP_URL)}>{t('map.openLiveMap')}</Button>
      </div>

      <div style={{ flex: 1, display: 'grid', gridTemplateColumns: '300px 1fr 320px', minHeight: 0 }}>

        {/* Filter rail */}
        <aside style={{
          background: 'var(--lbb-surface)', borderRight: '1px solid var(--lbb-border)',
          padding: 18, display: 'flex', flexDirection: 'column', gap: 18, overflowY: 'auto',
        }}>
          {/* Year range */}
          <section>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 10 }}>
              <span style={SECTION_LABEL}>{t('map.yearRange')}</span>
              <div style={{ flex: 1 }} />
              <span style={{ fontFamily: 'var(--lbb-mono)', fontSize: 'var(--lbb-fs-11-5)', fontWeight: 600, color: 'var(--lbb-accent-mid)' }}>
                {yearMin || yearMax ? `${yearMin || '…'} – ${yearMax || '…'}` : t('map.ownerAll')}
              </span>
            </div>
            <div style={{ display: 'flex', gap: 8, marginTop: 4 }}>
              <Input size="sm" placeholder="1961" style={{ flex: 1, minWidth: 0 }} value={yearMin}
                onChange={(e: React.ChangeEvent<HTMLInputElement>) => setYearMin(e.target.value.trim())} />
              <span style={{ alignSelf: 'center', color: 'var(--lbb-fg3)' }}>–</span>
              <Input size="sm" placeholder="2030" style={{ flex: 1, minWidth: 0 }} value={yearMax}
                onChange={(e: React.ChangeEvent<HTMLInputElement>) => setYearMax(e.target.value.trim())} />
            </div>
            <div style={{ display: 'flex', gap: 4, marginTop: 6, flexWrap: 'wrap' }}>
              {DECADE_CHIPS.map(([l, a, b]) => (
                <Chip key={l} size="sm" active={yearMin === String(a) && yearMax === String(b)} onClick={() => { setYearMin(String(a)); setYearMax(String(b)) }}>
                  {l}
                </Chip>
              ))}
            </div>
          </section>

          {/* Ownership */}
          <section>
            <div style={{ ...SECTION_LABEL, marginBottom: 8 }}>{t('map.ownership')}</div>
            <div style={{ display: 'flex', padding: 2, background: 'var(--lbb-surface2)', borderRadius: 6, border: '1px solid var(--lbb-border)' }}>
              {[['all', t('map.ownerAll')], ['owned', t('map.ownerOwned')], ['unowned', t('map.ownerNotOwned')]].map(([k, l]) => (
                <button key={k} onClick={() => setOwned(k)} style={{
                  flex: 1, padding: '5px 8px', borderRadius: 4,
                  background: owned === k ? 'var(--lbb-surface)' : 'transparent',
                  color: owned === k ? 'var(--lbb-fg)' : 'var(--lbb-fg2)',
                  fontWeight: owned === k ? 600 : 500, fontSize: 'var(--lbb-fs-11-5)',
                  border: owned === k ? '1px solid var(--lbb-border2)' : '1px solid transparent',
                  cursor: 'pointer', fontFamily: 'inherit',
                }}>{l}</button>
              ))}
            </div>
          </section>

          {/* LB status */}
          <section>
            <div style={{ ...SECTION_LABEL, marginBottom: 8 }}>{t('map.lbStatus')}</div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
              {STATUS_KEYS.map(k => (
                <label key={k} style={{
                  display: 'flex', alignItems: 'center', gap: 8, padding: '5px 8px', borderRadius: 6,
                  background: status === k ? 'var(--lbb-accent-soft)' : 'transparent',
                  cursor: 'pointer', fontSize: 'var(--lbb-fs-12)',
                }}>
                  <input type="radio" name="status" checked={status === k} onChange={() => setStatus(k)} />
                  <span style={{ flex: 1, color: status === k ? 'var(--lbb-accent-mid)' : 'var(--lbb-fg2)', fontWeight: status === k ? 600 : 500 }}>
                    {t(`map.status.${k}`)}
                  </span>
                  <span style={{ fontSize: 'var(--lbb-fs-10-5)', color: 'var(--lbb-fg3)', fontFamily: 'var(--lbb-mono)' }}>
                    {statusCount(k)?.toLocaleString() ?? ''}
                  </span>
                </label>
              ))}
            </div>
          </section>

          {/* Search */}
          <section>
            <div style={{ ...SECTION_LABEL, marginBottom: 8 }}>{t('map.search')}</div>
            <Input size="sm" icon="search" placeholder={t('map.searchPlaceholder')} style={{ width: '100%' }}
              value={search} onChange={(e: React.ChangeEvent<HTMLInputElement>) => setSearch(e.target.value)} />
          </section>

          {/* Display */}
          <section>
            <div style={{ ...SECTION_LABEL, marginBottom: 8 }}>{t('map.display')}</div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              {DISPLAY_OPTS.map(opt => (
                <label key={opt.key} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 'var(--lbb-fs-12)', color: 'var(--lbb-fg2)' }}>
                  <input type="checkbox" checked={display[opt.key]} onChange={(e) => {
                    const next = { ...display, [opt.key]: e.target.checked }
                    setDisplay(next)
                    postDisplay(next)
                  }} />
                  {t(opt.label)}
                </label>
              ))}
            </div>
          </section>

          {/* Travel trail */}
          <section>
            <div style={{ ...SECTION_LABEL, marginBottom: 8 }}>{t('map.trail.title')}</div>
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 'var(--lbb-fs-12)', color: 'var(--lbb-fg2)' }}>
              <input type="checkbox" checked={trailOn} onChange={(e) => {
                setTrailOn(e.target.checked)
                postTrail(e.target.checked, trailMin, trailMax, trailGap)
              }} />
              {t('map.trail.show')}
            </label>
            {trailOn && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 8,
                fontSize: 'var(--lbb-fs-12)', color: 'var(--lbb-fg2)' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <span>{t('map.trail.years')}</span>
                  <Input size="sm" placeholder={t('map.trail.from')} value={trailMin} style={{ width: 64 }}
                    onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                      setTrailMin(e.target.value); postTrail(true, e.target.value, trailMax, trailGap)
                    }} />
                  <Input size="sm" placeholder={t('map.trail.to')} value={trailMax} style={{ width: 64 }}
                    onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                      setTrailMax(e.target.value); postTrail(true, trailMin, e.target.value, trailGap)
                    }} />
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <span>{t('map.trail.gapDays')}</span>
                  <Input size="sm" value={String(trailGap)} style={{ width: 64 }}
                    onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                      const g = Math.max(1, parseInt(e.target.value, 10) || 1)
                      setTrailGap(g); postTrail(true, trailMin, trailMax, g)
                    }} />
                </div>
                <div style={{ color: 'var(--lbb-fg3)' }}>{t('map.trail.hint')}</div>
              </div>
            )}
          </section>

          <div style={{ flex: 1 }} />

          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            <Button variant="primary" size="sm" icon="map" block onClick={handleApplyFilters}>{t('map.applyFilters')}</Button>
            <Button variant="ghost"   size="sm"            block onClick={handleResetFilters}>{t('map.resetDefaults')}</Button>
          </div>
        </aside>

        {/* Map — live Leaflet iframe */}
        <section style={{ position: 'relative', minHeight: 0, overflow: 'hidden' }}>
          <iframe
            ref={iframeRef}
            src={`${MAP_URL}?embedded=1`}
            onLoad={() => postDisplay(display)}
            style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', border: 'none', transform: 'translateZ(0)' }}
            title="Concert map"
          />
        </section>

        {/* Selected venue panel */}
        <aside style={{
          background: 'var(--lbb-surface)', borderLeft: '1px solid var(--lbb-border)',
          display: 'flex', flexDirection: 'column', minHeight: 0,
        }}>
          <div style={{ padding: '14px 16px', borderBottom: '1px solid var(--lbb-border)' }}>
            <div style={{ ...SECTION_LABEL, marginBottom: 6 }}>{t('map.selected')}</div>
            {entries.length === 0 ? (
              <div style={{ fontSize: 'var(--lbb-fs-12)', color: 'var(--lbb-fg3)' }}>{t('map.nothingSelected')}</div>
            ) : (
              <>
                <div style={{ fontSize: 'var(--lbb-fs-16)', fontWeight: 700, color: 'var(--lbb-fg)' }}>{entries[0].location}</div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 6 }}>
                  <Pill tone="info" soft>{t('map.entryCount', { n: entries.length })}</Pill>
                  <span style={{ fontSize: 'var(--lbb-fs-11)', color: 'var(--lbb-fg3)' }}>
                    {t('map.ownedCount', { n: entries.filter(e => e.owned).length })}
                  </span>
                  <div style={{ flex: 1 }} />
                  <Button size="sm" variant="ghost" icon="copy"
                    onClick={() => { void copyText(entries.map(e => lbLabel(e.lb_number)).join('\n')) }}>
                    {t('map.copyList')}
                  </Button>
                </div>
              </>
            )}
          </div>

          {entries.length > 0 && (
            <div style={{ padding: '10px 14px 4px', ...SECTION_LABEL }}>{t('map.entriesHere')}</div>
          )}
          <div style={{ flex: 1, overflowY: 'auto', padding: '0 6px 8px' }}>
            {entries.map(r => (
              <button key={r.lb_number} onClick={() => { void navigate(`/library?lb=${r.lb_number}`) }} style={{
                width: '100%', display: 'flex', alignItems: 'center', gap: 8,
                padding: '7px 10px', marginBottom: 1, borderRadius: 6,
                background: 'transparent', color: 'var(--lbb-fg2)',
                border: '1px solid transparent', textAlign: 'left',
                fontFamily: 'inherit', cursor: 'pointer',
              }}>
                <span style={{
                  width: 6, height: 6, borderRadius: '50%',
                  background: r.lb_status === 'missing' ? 'var(--lbb-bad-bar)' : 'var(--lbb-ok-bar)',
                }} />
                <span style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column' }}>
                  <span style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                    <span style={{ fontFamily: 'var(--lbb-mono)', fontWeight: 600, fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-accent-mid)' }}>{lbLabel(r.lb_number)}</span>
                    <span style={{ fontFamily: 'var(--lbb-mono)', fontSize: 'var(--lbb-fs-10-5)', color: 'var(--lbb-fg3)' }}>{r.date_str}</span>
                    {r.owned && <Icon name="check" size={10} style={{ color: 'var(--lbb-ok-bar)' }} />}
                  </span>
                  <span style={{ fontSize: 'var(--lbb-fs-10-5)', color: 'var(--lbb-fg3)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{r.location}</span>
                </span>
              </button>
            ))}
          </div>

          <div style={{ padding: 12, borderTop: '1px solid var(--lbb-border)' }}>
            <div style={{
              padding: '8px 10px', borderRadius: 6,
              background: 'var(--lbb-info-bg)', border: '1px solid var(--lbb-info-bar)',
              fontSize: 'var(--lbb-fs-11)', color: 'var(--lbb-fg2)',
              display: 'flex', alignItems: 'flex-start', gap: 8,
            }}>
              <Icon name="info" size={11} style={{ color: 'var(--lbb-info-fg)', marginTop: 2 }} />
              <span>
                {t('map.mapInfoHint')}
              </span>
            </div>
          </div>
        </aside>

      </div>
    </div>
  )
}
