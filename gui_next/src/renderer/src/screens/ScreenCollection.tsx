import React, { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useVirtualizer } from '@tanstack/react-virtual'
import { Icon } from '../components/Icon'
import { Button, Chip, IconButton, Input, Pill, Toast } from '../components'
import { TableShell, TH, TR, TD, GroupRow } from '../components'
import { useSpectrogramStore } from '../lib/spectrogramStore'
import { useFolderQueueStore } from '../lib/folderQueueStore'
import { lbDetailUrl } from '../lib/lbUrl'
import { parseLbList } from '../lib/lbList'
import { copyText } from '../lib/clipboard'
import { qbtAddSummary } from '../lib/qbtBulk'
import { RecordingDetailPanel } from '../components/library/DetailPanel'
import { ForumEditModal } from '../components/ForumEditModal'
import type { DetailRow, PanelTab } from '../components/library/DetailPanel'
import { buildRecordingActions } from '../components/library/actions'
import { useLibraryActions } from '../lib/useLibraryActions'
import { useLibraryHistoryMap, useAttachCountMap } from '../lib/libraryPanelData'
import { useLibraryRows } from '../lib/libraryRows'
import { useResizableWidth } from '../lib/useResizableColumns'
import { BASE, getJson } from '../lib/api'

// ── Types ─────────────────────────────────────────────────────────────────────

type CollectionStatus = 'Public' | 'Private' | 'New' | 'Missing'
type FilterKey = 'all' | 'public' | 'private' | 'missing' | 'wishlist' | 'duplicates' | 'forum' | 'torrent' | 'unconfirmed' | 'misrouted' | 'forum_global' | 'torrent_global'
// Route drift vs. the configured mount/year routing (TODO-166). 'wrong_mount'
// and 'no_mount' are genuine drift; the rest just mean "can't evaluate".
type RouteStatus = 'ok' | 'wrong_mount' | 'no_mount' | 'no_route' | 'no_date'
type ColKey = 'status' | 'type' | 'date' | 'location' | 'folder' | 'diskPath' | 'notes' | 'confirmed'

const ALL_COLS: ColKey[] = ['status', 'type', 'date', 'location', 'folder', 'diskPath', 'notes', 'confirmed']
const COL_LABELS: Record<ColKey, string> = {
  status: 'Status', type: 'Type', date: 'Date', location: 'Location',
  folder: 'Folder', diskPath: 'Disk Path', notes: 'Notes', confirmed: 'Confirmed',
}
const DEFAULT_COL_WIDTHS: Record<ColKey, number> = {
  status: 90, type: 100, date: 80, location: 220, folder: 180, diskPath: 160, notes: 120, confirmed: 60,
}
const LS_COLS_KEY = 'lbb_collection_cols'

function loadColsFromLS(): Set<ColKey> {
  try {
    const raw = localStorage.getItem(LS_COLS_KEY)
    if (raw) {
      const arr = JSON.parse(raw) as ColKey[]
      if (Array.isArray(arr) && arr.length > 0) return new Set(arr)
    }
  } catch {}
  return new Set(ALL_COLS)
}

// ── Export HTML column picker (TODO-083) ─────────────────────────────────────
// Base columns always ship in the export; extras are opt-in via ?cols= on
// /api/collection/export/html (see backend/app.py _EXPORT_COLUMN_DEFS).
type ExportExtraCol = 'disk_path' | 'confirmed_at' | 'source_type' | 'lb_category' | 'rating'
const EXPORT_BASE_COLS = ['lb', 'status', 'date', 'location', 'folder', 'notes']
const EXPORT_EXTRA_COLS: { key: ExportExtraCol; label: string }[] = [
  { key: 'disk_path',    label: 'Disk Path' },
  { key: 'confirmed_at', label: 'Added' },
  { key: 'source_type',  label: 'Source' },
  { key: 'lb_category',  label: 'Category' },
  { key: 'rating',       label: 'Rating' },
]

interface MissingLbRow {
  lb_number: number
  date_str: string
  location: string
  rating: string
  description: string
  lb_status: string
}
type HistoryTab = 'torrents' | 'forum'
type ToastTone = 'ok' | 'bad' | 'info'

interface HistoryItem {
  date: string
  filename: string
  kind: 'In qBt' | 'Local'
}

interface TorrentRecord {
  id: number
  date: string
  filename: string
  source_folder: string
  torrent_path: string
  source_folder_exists: boolean
  torrent_file_exists: boolean
  added_to_qbt: boolean
}

interface GlobalForumPost {
  id: number
  lb_number: number
  lbStr: string
  subject: string
  topic_url: string
  posted_at: string
  date_str: string
  location: string
}

interface GlobalTorrentRecord {
  id: number
  lb_number: number
  lbStr: string
  filename: string
  source_folder: string
  torrent_path: string
  created_at: string
  added_to_qbt: boolean
  source_folder_exists: boolean
  torrent_file_exists: boolean
  date_str: string
  location: string
}

interface DetailForumRecord {
  id: number
  subject: string
  topic_url: string
  posted_at: string
  source?: string
}

interface CollectionRow {
  lbNumber: string
  lbNumberInt: number
  status: CollectionStatus
  date: string
  location: string
  folder: string
  diskPath: string
  notes: string
  confirmed: string
  title: string
  discs: number
  size: string
  rating: string
  wishlist: boolean
  wishlistPriority: number | null
  wishlistNotes: string
  wishlistAddedAt: string
  isDuplicate: boolean
  // Copy-level (FABLE_XREF_INCORPORATION.md D3/D4): my_collection.xref for this
  // copy — the fileset id it matches, 0 = canonical. Drives the row-level pill.
  xref: number
  // Entry-level: this LB entry has alternate filesets documented at all
  // (xref_lb_numbers) — a property of the catalog entry, not this copy.
  hasAltFilesets: boolean
  linkedLbs: number[]
  historyTorrents: HistoryItem[]
  historyForum: HistoryItem[]
  category: string | null
  // Mount/year routing check (TODO-166): whether this folder's disk_path sits
  // under the mount its show-year is configured to route to.
  routeStatus: RouteStatus
  routeActualMount: string | null
  routeExpectedMount: string | null
}

interface DuplicateGroup {
  date_str: string
  location: string
  owned: { lb_number: number; rating: string; description: string }[]
  unowned: { lb_number: number; rating: string; description: string }[]
}

// ── Route-drift helpers (TODO-166) ────────────────────────────────────────────
// A folder is "misrouted" when its disk_path sits under a different mount than
// its show-year is configured to route to, or under no configured mount at all.
function isMisrouted(r: CollectionRow): boolean {
  return r.routeStatus === 'wrong_mount' || r.routeStatus === 'no_mount'
}

function misroutedReason(r: CollectionRow): string {
  if (r.routeStatus === 'wrong_mount') {
    return `Filed under "${r.routeActualMount}" but belongs in "${r.routeExpectedMount}"`
  }
  if (r.routeStatus === 'no_mount') {
    return `Not under any configured mount (belongs in "${r.routeExpectedMount}")`
  }
  return ''
}

// ── Sample data (fallback when backend returns nothing) ───────────────────────

const SAMPLE_DATA: CollectionRow[] = [
  {
    lbNumber: 'LB-00018', lbNumberInt: 18, status: 'Public', date: '06/29/81',
    location: "Earl's Court, London, UK",
    folder: 'LB-00018 1981-06-29 Earls Court London',
    diskPath: '/media/dylan/archive/LB-00018 1981-06-29 Earls Court London',
    notes: '', confirmed: '2024-03-15', title: "Earl's Court Night 1",
    discs: 2, size: '1.4 GB', rating: 'A', wishlist: false, wishlistPriority: null, wishlistNotes: '', wishlistAddedAt: '',
    isDuplicate: false, xref: 0, hasAltFilesets: false, linkedLbs: [],
    historyTorrents: [{ date: '2024-01-10', filename: 'LB-00018.torrent', kind: 'In qBt' }],
    historyForum: [{ date: '2024-01-12', filename: 'Post #8821', kind: 'Local' }],
    category: 'concert',
    routeStatus: 'ok', routeActualMount: 'Archive', routeExpectedMount: 'Archive',
  },
  {
    lbNumber: 'LB-00042', lbNumberInt: 42, status: 'Public', date: '05/26/66',
    location: 'Royal Albert Hall, London, UK',
    folder: 'LB-00042 1966-05-26 Royal Albert Hall London',
    diskPath: '/media/dylan/archive/LB-00042 1966-05-26 Royal Albert Hall London',
    notes: '', confirmed: '2024-02-01', title: 'Royal Albert Hall 1966',
    discs: 2, size: '890 MB', rating: 'A+', wishlist: false, wishlistPriority: null, wishlistNotes: '', wishlistAddedAt: '',
    isDuplicate: false, xref: 961, hasAltFilesets: true, linkedLbs: [],
    historyTorrents: [{ date: '2023-12-01', filename: 'LB-00042.torrent', kind: 'Local' }],
    historyForum: [], category: 'concert',
    routeStatus: 'ok', routeActualMount: 'Archive', routeExpectedMount: 'Archive',
  },
  {
    lbNumber: 'LB-01001', lbNumberInt: 1001, status: 'New', date: '08/31/70',
    location: 'Isle of Wight Festival, UK',
    folder: 'LB-01001 1970-08-31 Isle of Wight',
    diskPath: '/media/dylan/imports/LB-01001 1970-08-31 Isle of Wight',
    notes: '', confirmed: '', title: 'Isle of Wight 1970',
    discs: 1, size: '620 MB', rating: 'B+', wishlist: false, wishlistPriority: null, wishlistNotes: '', wishlistAddedAt: '',
    isDuplicate: false, xref: 0, hasAltFilesets: false, linkedLbs: [],
    historyTorrents: [], historyForum: [], category: 'concert',
    // Drifted: sits under 'Imports' but 1970 routes to 'Archive'.
    routeStatus: 'wrong_mount', routeActualMount: 'Imports', routeExpectedMount: 'Archive',
  },
  {
    lbNumber: 'LB-05421', lbNumberInt: 5421, status: 'Public', date: '01/30/74',
    location: 'Madison Square Garden, New York, NY',
    folder: 'LB-05421 1974-01-30 Madison Square Garden',
    diskPath: '/media/dylan/archive/LB-05421 1974-01-30 Madison Square Garden',
    notes: '', confirmed: '2024-01-05', title: 'Before The Flood Night 1',
    discs: 2, size: '1.8 GB', rating: 'A', wishlist: false, wishlistPriority: null, wishlistNotes: '', wishlistAddedAt: '',
    isDuplicate: true, xref: 0, hasAltFilesets: false, linkedLbs: [],
    historyTorrents: [{ date: '2024-01-05', filename: 'LB-05421.torrent', kind: 'In qBt' }],
    historyForum: [{ date: '2024-01-06', filename: 'Post #4521', kind: 'Local' }],
    category: 'concert',
    routeStatus: 'ok', routeActualMount: 'Archive', routeExpectedMount: 'Archive',
  },
  {
    lbNumber: 'LB-05422', lbNumberInt: 5422, status: 'Missing', date: '02/03/74',
    location: 'Forum, Los Angeles, CA', folder: '', diskPath: '', notes: '', confirmed: '',
    title: 'Before The Flood Night 2',
    discs: 2, size: '', rating: '', wishlist: true, wishlistPriority: 3, wishlistNotes: '', wishlistAddedAt: '2024-01-01',
    isDuplicate: false, xref: 0, hasAltFilesets: false, linkedLbs: [],
    historyTorrents: [], historyForum: [], category: null,
    routeStatus: 'no_date', routeActualMount: null, routeExpectedMount: null,
  },
]

// ── Helpers ───────────────────────────────────────────────────────────────────

function edgeFor(status: CollectionStatus): 'ok' | 'info' | 'warn' | 'mute' {
  if (status === 'Public')  return 'ok'
  if (status === 'New')     return 'info'
  if (status === 'Missing') return 'warn'
  return 'mute'
}

function extractYear(dateStr: string): number | null {
  const parts = dateStr.split('/')
  if (parts.length < 3) return null
  const y = parseInt(parts[parts.length - 1].trim(), 10)
  if (isNaN(y)) return null
  return y < 100 ? (y >= 49 ? 1900 + y : 2000 + y) : y
}

function blobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = filename; a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// ── ConfirmDialog ─────────────────────────────────────────────────────────────

function ConfirmDialog({ title, body, onConfirm, onCancel }: {
  title: string; body: string; onConfirm: () => void; onCancel: () => void
}) {
  const { t } = useTranslation()
  return (
    <div style={{
      position: 'fixed', inset: 0, zIndex: 1000,
      background: 'rgba(0,0,0,0.4)', display: 'flex', alignItems: 'center', justifyContent: 'center',
    }}>
      <div style={{
        background: 'var(--lbb-surface)', border: '1px solid var(--lbb-border)',
        borderRadius: 10, padding: 24, maxWidth: 440, width: '90%',
        boxShadow: '0 8px 32px rgba(0,0,0,0.25)',
      }}>
        <div style={{ fontSize: 'var(--lbb-fs-14)', fontWeight: 700, color: 'var(--lbb-fg)', marginBottom: 8 }}>{title}</div>
        <div style={{ fontSize: 'var(--lbb-fs-12-5)', color: 'var(--lbb-fg2)', marginBottom: 20, lineHeight: 1.5 }}>{body}</div>
        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
          <Button variant="ghost" size="sm" onClick={onCancel}>{t('common.cancel')}</Button>
          <Button variant="danger" size="sm" onClick={onConfirm}>{t('common.confirm')}</Button>
        </div>
      </div>
    </div>
  )
}

// ── ContextMenu ───────────────────────────────────────────────────────────────

interface CtxMenuState {
  x: number
  y: number
  row: CollectionRow
}

interface CtxMenuItem {
  label: string
  disabled?: boolean
  danger?: boolean
  action?: () => void
  children?: CtxMenuItem[]
}

function ContextMenu({ state, onClose, items }: {
  state: CtxMenuState
  onClose: () => void
  items: (CtxMenuItem | 'sep')[]
}) {
  const ref = useRef<HTMLDivElement>(null)
  const [activeSubmenu, setActiveSubmenu] = useState<string | null>(null)

  useEffect(() => {
    const down = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose()
    }
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('mousedown', down)
    document.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('mousedown', down)
      document.removeEventListener('keydown', key)
    }
  }, [onClose])

  const menuW = 216
  const left = Math.min(state.x, window.innerWidth  - menuW - 8)
  const top  = Math.min(state.y, window.innerHeight - 320  - 8)
  const submenuOnLeft = left + menuW + menuW + 8 > window.innerWidth

  return (
    <div ref={ref} style={{
      position: 'fixed', left, top, zIndex: 2000,
      background: 'var(--lbb-surface)',
      border: '1px solid var(--lbb-border)',
      borderRadius: 8, padding: '4px 0',
      minWidth: menuW,
      boxShadow: '0 8px 24px rgba(0,0,0,0.22)',
      fontSize: 'var(--lbb-fs-13)',
    }}>
      {items.map((item, i) => {
        if (item === 'sep') {
          return <div key={`sep-${i}`} style={{ height: 1, background: 'var(--lbb-border)', margin: '3px 0' }} />
        }
        const hasSubmenu = !!(item.children?.length)
        const submenuOpen = activeSubmenu === item.label
        return (
          <div key={item.label} style={{ position: 'relative' }}
            onMouseEnter={() => setActiveSubmenu(hasSubmenu ? item.label : null)}
            onMouseLeave={() => { if (!hasSubmenu) setActiveSubmenu(null) }}
          >
            <button
              disabled={item.disabled}
              onClick={() => { if (!item.disabled && item.action) { item.action(); onClose() } }}
              style={{
                display: 'flex', width: '100%', textAlign: 'left', alignItems: 'center',
                padding: '6px 14px', fontSize: 'var(--lbb-fs-13)', border: 'none',
                cursor: item.disabled ? 'default' : 'pointer',
                background: submenuOpen ? 'var(--lbb-accent-bg)' : 'transparent',
                color: item.disabled
                  ? 'var(--lbb-fg3)'
                  : item.danger ? 'var(--lbb-bad-fg)' : 'var(--lbb-fg)',
              }}
              onMouseEnter={e => {
                if (!item.disabled) (e.currentTarget as HTMLElement).style.background = 'var(--lbb-accent-bg)'
              }}
              onMouseLeave={e => {
                if (!submenuOpen) (e.currentTarget as HTMLElement).style.background = 'transparent'
              }}
            >
              <span style={{ flex: 1 }}>{item.label}</span>
              {hasSubmenu && <span style={{ fontSize: 10, opacity: 0.6, marginLeft: 6 }}>›</span>}
            </button>
            {hasSubmenu && submenuOpen && (
              <div style={{
                position: 'absolute',
                top: -4,
                [submenuOnLeft ? 'right' : 'left']: menuW - 2,
                background: 'var(--lbb-surface)',
                border: '1px solid var(--lbb-border)',
                borderRadius: 8, padding: '4px 0',
                minWidth: 160,
                boxShadow: '0 8px 24px rgba(0,0,0,0.22)',
                zIndex: 2001,
              }}>
                {item.children!.map(child => (
                  <button
                    key={child.label}
                    disabled={child.disabled}
                    onClick={() => { if (!child.disabled && child.action) { child.action(); onClose() } }}
                    style={{
                      display: 'block', width: '100%', textAlign: 'left',
                      padding: '6px 14px', fontSize: 'var(--lbb-fs-13)', border: 'none',
                      cursor: child.disabled ? 'default' : 'pointer',
                      background: 'transparent',
                      color: child.disabled ? 'var(--lbb-fg3)' : 'var(--lbb-fg)',
                    }}
                    onMouseEnter={e => {
                      if (!child.disabled) (e.currentTarget as HTMLElement).style.background = 'var(--lbb-accent-bg)'
                    }}
                    onMouseLeave={e => {
                      (e.currentTarget as HTMLElement).style.background = 'transparent'
                    }}
                  >{child.label}</button>
                ))}
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}

// ── PersonalInfoModal ─────────────────────────────────────────────────────────

function PersonalInfoModal({ lb, lbNumber, onClose, onSaved }: {
  lb: string
  lbNumber: number
  onClose: () => void
  onSaved: (msg: string) => void
}) {
  const { t } = useTranslation()
  const [rating, setRating] = useState<number | null>(null)
  const [tags,   setTags]   = useState('')
  const [busy,   setBusy]   = useState(false)
  const [loaded, setLoaded] = useState(false)

  useEffect(() => {
    getJson(`/api/collection/${lbNumber}/meta`)
      .then(d => {
        setRating(d.personal_rating ?? null)
        setTags(d.tags ?? '')
        setLoaded(true)
      })
      .catch(() => setLoaded(true))
  }, [lbNumber])

  const handleSave = async () => {
    setBusy(true)
    try {
      await fetch(`${BASE}/api/collection/${lbNumber}/meta`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ personal_rating: rating, tags: tags.trim() || null }),
      })
      onSaved(t('collection.toast.savedPersonalInfo', { lb }))
      onClose()
    } catch {
      setBusy(false)
    }
  }

  return (
    <div style={{
      position: 'fixed', inset: 0, zIndex: 1000,
      background: 'rgba(0,0,0,0.4)', display: 'flex', alignItems: 'center', justifyContent: 'center',
    }}>
      <div style={{
        background: 'var(--lbb-surface)', border: '1px solid var(--lbb-border)',
        borderRadius: 10, padding: 24, minWidth: 340, maxWidth: 420,
        boxShadow: '0 8px 32px rgba(0,0,0,0.25)',
      }}>
        <div style={{ fontSize: 'var(--lbb-fs-14)', fontWeight: 700, color: 'var(--lbb-fg)', marginBottom: 16 }}>
          {t('collection.personalInfo.title', { lb })}
        </div>

        {!loaded ? (
          <div style={{ fontSize: 'var(--lbb-fs-12-5)', color: 'var(--lbb-fg3)', padding: '12px 0' }}>Loading…</div>
        ) : (
          <>
            <div style={{ marginBottom: 14 }}>
              <div style={{ fontSize: 'var(--lbb-fs-11-5)', fontWeight: 600, color: 'var(--lbb-fg2)', marginBottom: 6 }}>
                {t('collection.personalInfo.rating')}
              </div>
              <div style={{ display: 'flex', gap: 6 }}>
                {[1, 2, 3, 4, 5].map(n => (
                  <button
                    key={n}
                    onClick={() => setRating(rating === n ? null : n)}
                    style={{
                      width: 32, height: 32, borderRadius: 6, border: '1px solid var(--lbb-border)',
                      background: rating === n ? 'var(--lbb-accent-mid)' : 'var(--lbb-surface2)',
                      color: rating === n ? '#fff' : 'var(--lbb-fg)',
                      cursor: 'pointer', fontSize: 'var(--lbb-fs-13)', fontWeight: 600,
                    }}
                  >{n}</button>
                ))}
                {rating !== null && (
                  <button
                    onClick={() => setRating(null)}
                    style={{
                      padding: '0 8px', height: 32, borderRadius: 6,
                      border: '1px solid var(--lbb-border)',
                      background: 'var(--lbb-surface2)',
                      color: 'var(--lbb-fg3)', cursor: 'pointer', fontSize: 'var(--lbb-fs-11-5)',
                    }}
                  >Clear</button>
                )}
              </div>
            </div>

            <div style={{ marginBottom: 20 }}>
              <div style={{ fontSize: 'var(--lbb-fs-11-5)', fontWeight: 600, color: 'var(--lbb-fg2)', marginBottom: 6 }}>
                {t('collection.personalInfo.tags')}
              </div>
              <input
                type="text"
                value={tags}
                onChange={e => setTags(e.target.value)}
                placeholder={t('collection.personalInfo.tagsPlaceholder')}
                style={{
                  width: '100%', boxSizing: 'border-box',
                  padding: '7px 10px', fontSize: 'var(--lbb-fs-13)',
                  background: 'var(--lbb-surface2)',
                  border: '1px solid var(--lbb-border)',
                  borderRadius: 6, color: 'var(--lbb-fg)',
                  outline: 'none',
                }}
              />
            </div>
          </>
        )}

        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
          <Button variant="ghost" size="sm" onClick={onClose}>{t('common.cancel')}</Button>
          <Button variant="primary" size="sm" disabled={!loaded || busy} onClick={handleSave}>
            {busy ? t('collection.personalInfo.saving') : t('common.save')}
          </Button>
        </div>
      </div>
    </div>
  )
}

// ── FolderEditModal ─────────────────────────────────────────────────────────
// Reassign a filed folder to a different LB, or rename it on disk (TODO-259).
function FolderEditModal({ mode, row, onClose, onDone }: {
  mode: 'reassign' | 'rename'
  row: CollectionRow
  onClose: () => void
  onDone: (msg: string) => void
}) {
  const { t } = useTranslation()
  const [value, setValue] = useState(mode === 'rename' ? row.folder : '')
  const [busy,  setBusy]  = useState(false)
  const [err,   setErr]   = useState('')

  const submit = async () => {
    setErr('')
    if (mode === 'reassign') {
      const n = parseInt(value, 10)
      if (value.trim() === '' || !Number.isFinite(n) || n <= 0) {
        setErr(t('collection.folderEdit.badLb')); return
      }
      setBusy(true)
      try {
        const resp = await fetch(`${BASE}/api/collection/reassign`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ old_lb: row.lbNumberInt, new_lb: n }),
        })
        const data = await resp.json()
        if (data.ok) {
          onDone(t('collection.folderEdit.reassigned', {
            from: row.lbNumber, to: `LB-${String(n).padStart(5, '0')}`,
          }))
          onClose()
        } else { setErr(data.error || t('collection.folderEdit.failed')); setBusy(false) }
      } catch { setErr(t('collection.folderEdit.failed')); setBusy(false) }
    } else {
      const name = value.trim()
      if (!name || name === row.folder) { onClose(); return }
      setBusy(true)
      try {
        const resp = await fetch(`${BASE}/api/folder/rename`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ folder: row.diskPath, new_name: name }),
        })
        const data = await resp.json()
        if (data.ok) { onDone(t('collection.folderEdit.renamed', { name })); onClose() }
        else { setErr(data.error || t('collection.folderEdit.failed')); setBusy(false) }
      } catch { setErr(t('collection.folderEdit.failed')); setBusy(false) }
    }
  }

  return (
    <div style={{
      position: 'fixed', inset: 0, zIndex: 1000,
      background: 'rgba(0,0,0,0.4)', display: 'flex', alignItems: 'center', justifyContent: 'center',
    }}>
      <div style={{
        background: 'var(--lbb-surface)', border: '1px solid var(--lbb-border)',
        borderRadius: 10, padding: 24, minWidth: 360, maxWidth: 460,
        boxShadow: '0 8px 32px rgba(0,0,0,0.25)',
      }}>
        <div style={{ fontSize: 'var(--lbb-fs-14)', fontWeight: 700, color: 'var(--lbb-fg)', marginBottom: 6 }}>
          {mode === 'reassign'
            ? t('collection.folderEdit.reassignTitle', { lb: row.lbNumber })
            : t('collection.folderEdit.renameTitle', { lb: row.lbNumber })}
        </div>
        <div style={{ fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-fg3)', marginBottom: 16 }}>
          {mode === 'reassign'
            ? t('collection.folderEdit.reassignInfo')
            : t('collection.folderEdit.renameInfo')}
        </div>

        <div style={{ marginBottom: err ? 8 : 20 }}>
          <div style={{ fontSize: 'var(--lbb-fs-11-5)', fontWeight: 600, color: 'var(--lbb-fg2)', marginBottom: 6 }}>
            {mode === 'reassign' ? t('collection.folderEdit.newLb') : t('collection.folderEdit.newName')}
          </div>
          <input
            type={mode === 'reassign' ? 'number' : 'text'}
            value={value}
            autoFocus
            onChange={e => setValue(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter' && !busy) submit() }}
            placeholder={mode === 'reassign' ? t('collection.folderEdit.newLbPlaceholder') : row.folder}
            style={{
              width: '100%', boxSizing: 'border-box',
              padding: '7px 10px', fontSize: 'var(--lbb-fs-13)',
              background: 'var(--lbb-surface2)',
              border: '1px solid var(--lbb-border)',
              borderRadius: 6, color: 'var(--lbb-fg)', outline: 'none',
            }}
          />
        </div>

        {err && (
          <div style={{ fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-danger)', marginBottom: 16 }}>
            {err}
          </div>
        )}

        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
          <Button variant="ghost" size="sm" onClick={onClose}>{t('common.cancel')}</Button>
          <Button variant="primary" size="sm" disabled={busy} onClick={submit}>
            {busy
              ? t('collection.personalInfo.saving')
              : (mode === 'reassign' ? t('collection.folderEdit.reassignApply') : t('collection.folderEdit.renameApply'))}
          </Button>
        </div>
      </div>
    </div>
  )
}

// ── ColumnPickerModal ──────────────────────────────────────────────────────────

function ColumnPickerModal({ initial, onClose, onExport }: {
  initial: Set<ExportExtraCol>
  onClose: () => void
  onExport: (cols: ExportExtraCol[]) => void
}) {
  const { t } = useTranslation()
  const [selected, setSelected] = useState<Set<ExportExtraCol>>(new Set(initial))

  const toggle = (key: ExportExtraCol) => {
    setSelected(prev => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key); else next.add(key)
      return next
    })
  }

  return (
    <div style={{
      position: 'fixed', inset: 0, zIndex: 1000,
      background: 'rgba(0,0,0,0.4)', display: 'flex', alignItems: 'center', justifyContent: 'center',
    }}>
      <div style={{
        background: 'var(--lbb-surface)', border: '1px solid var(--lbb-border)',
        borderRadius: 10, padding: 24, minWidth: 320, maxWidth: 380,
        boxShadow: '0 8px 32px rgba(0,0,0,0.25)',
      }}>
        <div style={{ fontSize: 'var(--lbb-fs-14)', fontWeight: 700, color: 'var(--lbb-fg)', marginBottom: 4 }}>
          {t('collection.columnPicker.title')}
        </div>
        <div style={{ fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-fg3)', marginBottom: 14 }}>
          {t('collection.columnPicker.baseNote')}
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginBottom: 20 }}>
          {EXPORT_EXTRA_COLS.map(({ key, label }) => (
            <label
              key={key}
              style={{
                display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer',
                fontSize: 'var(--lbb-fs-13)', color: 'var(--lbb-fg)',
              }}
            >
              <input type="checkbox" checked={selected.has(key)} onChange={() => toggle(key)} />
              {label}
            </label>
          ))}
        </div>

        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
          <Button variant="ghost" size="sm" onClick={onClose}>{t('common.cancel')}</Button>
          <Button variant="primary" size="sm" icon="download" onClick={() => onExport([...selected])}>
            {t('collection.columnPicker.export')}
          </Button>
        </div>
      </div>
    </div>
  )
}

// ── ScanEntry type ────────────────────────────────────────────────────────────

interface ScanEntry {
  lb_number: number
  folder_name: string
  path: string
}

// ── ScanPreviewModal ──────────────────────────────────────────────────────────

type ScanRowState = 'idle' | 'adding' | 'done' | 'error'

function ScanPreviewModal({ entries, skipped, onClose, onAdded }: {
  entries: ScanEntry[]
  skipped: number
  onClose: () => void
  onAdded: () => void
}) {
  const { t } = useTranslation()
  const [ownedSet, setOwnedSet]     = useState<Set<number>>(new Set())
  const [ownedLoaded, setOwnedLoaded] = useState(false)
  const [rowState, setRowState]     = useState<Record<number, ScanRowState>>({})
  const [busy, setBusy]             = useState(false)

  useEffect(() => {
    getJson(`/api/collection/lb_numbers`)
      .then((data: number[]) => { setOwnedSet(new Set(data)); setOwnedLoaded(true) })
      .catch(() => setOwnedLoaded(true))
  }, [])

  const addEntry = async (e: ScanEntry) => {
    setRowState(prev => ({ ...prev, [e.lb_number]: 'adding' }))
    try {
      const resp = await fetch(`${BASE}/api/collection`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ lb_number: e.lb_number, folder_name: e.folder_name, disk_path: e.path }),
      })
      const data = await resp.json()
      setRowState(prev => ({ ...prev, [e.lb_number]: data.ok ? 'done' : 'error' }))
      if (data.ok) onAdded()
    } catch {
      setRowState(prev => ({ ...prev, [e.lb_number]: 'error' }))
    }
  }

  const pendingEntries = entries.filter(e =>
    !ownedSet.has(e.lb_number) && (rowState[e.lb_number] ?? 'idle') === 'idle'
  )

  const addAll = async () => {
    setBusy(true)
    for (const e of pendingEntries) await addEntry(e)
    setBusy(false)
  }

  const lbStr = (n: number) => `LB-${String(n).padStart(5, '0')}`

  return (
    <div style={{
      position: 'fixed', inset: 0, zIndex: 1000,
      background: 'rgba(0,0,0,0.5)', display: 'flex', alignItems: 'center', justifyContent: 'center',
    }}>
      <div style={{
        background: 'var(--lbb-surface)', border: '1px solid var(--lbb-border)',
        borderRadius: 10, padding: 20, width: 860, maxWidth: '96vw',
        maxHeight: '80vh', display: 'flex', flexDirection: 'column',
        boxShadow: '0 8px 32px rgba(0,0,0,0.25)',
      }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 12, flexShrink: 0 }}>
          <span style={{ fontSize: 'var(--lbb-fs-14)', fontWeight: 700, color: 'var(--lbb-fg)' }}>
            {t('collection.scanPreview.title', { count: entries.length })}
            {skipped > 0 && <span style={{ fontSize: 'var(--lbb-fs-11-5)', fontWeight: 400, color: 'var(--lbb-fg3)', marginLeft: 8 }}>{t('collection.scanPreview.skipped', { count: skipped })}</span>}
          </span>
          <IconButton icon="x" size={14} title="Close" onClick={onClose} />
        </div>

        <div style={{ flex: 1, overflow: 'auto', minHeight: 0 }}>
          <TableShell stickyHeader>
            <colgroup>
              <col style={{ width: 3 }} />
              <col style={{ width: 100 }} />
              <col style={{ width: 260 }} />
              <col />
              <col style={{ width: 110 }} />
              <col style={{ width: 80 }} />
            </colgroup>
            <thead>
              <tr>
                <TH />
                <TH>LB#</TH>
                <TH>Folder</TH>
                <TH>Path</TH>
                <TH align="center">{t('collection.scanPreview.alreadyOwned')}</TH>
                <TH />
              </tr>
            </thead>
            <tbody>
              {entries.map(e => {
                const isOwned = ownedLoaded && ownedSet.has(e.lb_number)
                const state   = rowState[e.lb_number] ?? 'idle'
                return (
                  <TR key={e.lb_number}>
                    <TD mono style={{ color: 'var(--lbb-accent-mid)', fontWeight: 600 }}>{lbStr(e.lb_number)}</TD>
                    <TD mono>{e.folder_name}</TD>
                    <TD mono dim style={{ fontSize: 'var(--lbb-fs-10)' }}>{e.path}</TD>
                    <TD align="center">
                      {!ownedLoaded
                        ? <span style={{ color: 'var(--lbb-fg3)', fontSize: 'var(--lbb-fs-11)' }}>…</span>
                        : isOwned
                          ? <Pill tone="ok" soft>Yes</Pill>
                          : <span style={{ color: 'var(--lbb-fg3)', fontSize: 'var(--lbb-fs-11-5)' }}>No</span>
                      }
                    </TD>
                    <TD>
                      <Button
                        variant={state === 'done' ? 'ghost' : 'secondary'} size="sm"
                        disabled={isOwned || state === 'done' || state === 'adding'}
                        onClick={() => addEntry(e)}
                      >
                        {state === 'done' ? '✓' : state === 'adding' ? '…' : state === 'error' ? 'Retry' : 'Add'}
                      </Button>
                    </TD>
                  </TR>
                )
              })}
            </tbody>
          </TableShell>
        </div>

        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 14, flexShrink: 0 }}>
          <Button variant="ghost" size="sm" onClick={onClose}>{t('common.close')}</Button>
          <Button
            variant="primary" size="sm"
            disabled={!ownedLoaded || busy || pendingEntries.length === 0}
            onClick={addAll}
          >
            {busy ? t('collection.scanPreview.adding') : t('collection.scanPreview.addAll', { count: pendingEntries.length })}
          </Button>
        </div>
      </div>
    </div>
  )
}

// ── AddFolderModal ─────────────────────────────────────────────────────────────

interface FolderEntry {
  path: string
  lbInput: string
  folderNameInput: string
  notesInput: string
  status: 'idle' | 'adding' | 'done' | 'error'
  errorMsg?: string
}

function AddFolderModal({ paths, onClose, onAdded }: {
  paths: string[]
  onClose: () => void
  onAdded: () => void
}) {
  const { t } = useTranslation()
  const [entries, setEntries] = useState<FolderEntry[]>(
    () => paths.map(p => ({
      path: p,
      lbInput: '',
      folderNameInput: p.replace(/\/+$/, '').split('/').pop() || p,
      notesInput: '',
      status: 'idle' as const,
    }))
  )

  const updateLb = (idx: number, val: string) =>
    setEntries(prev => prev.map((e, i) => i === idx ? { ...e, lbInput: val } : e))

  const updateFolderName = (idx: number, val: string) =>
    setEntries(prev => prev.map((e, i) => i === idx ? { ...e, folderNameInput: val } : e))

  const updateNotes = (idx: number, val: string) =>
    setEntries(prev => prev.map((e, i) => i === idx ? { ...e, notesInput: val } : e))

  const addOne = async (idx: number) => {
    // Read current lbInput/path before marking 'adding'
    const snap = entries[idx]
    const lb = parseInt(snap.lbInput, 10)
    if (isNaN(lb) || lb <= 0 || snap.status !== 'idle') return

    const folderName = snap.folderNameInput.trim() || snap.path.replace(/\/+$/, '').split('/').pop() || snap.path
    setEntries(prev => prev.map((r, i) => i === idx ? { ...r, status: 'adding' } : r))

    try {
      const resp = await fetch(`${BASE}/api/collection`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          lb_number: lb, folder_name: folderName, disk_path: snap.path,
          ...(snap.notesInput.trim() ? { notes: snap.notesInput.trim() } : {}),
        }),
      })
      const data = await resp.json()
      setEntries(prev => prev.map((r, i) =>
        i === idx ? { ...r, status: data.ok ? 'done' : 'error', errorMsg: data.error } : r
      ))
      if (data.ok) onAdded()
    } catch (err) {
      setEntries(prev => prev.map((r, i) =>
        i === idx ? { ...r, status: 'error', errorMsg: String(err) } : r
      ))
    }
  }

  const pendingCount = entries.filter(e => e.status === 'idle' && /^\d+$/.test(e.lbInput)).length

  const addAll = async () => {
    for (let i = 0; i < entries.length; i++) {
      const e = entries[i]
      if (e.status === 'idle' && /^\d+$/.test(e.lbInput)) {
        const lb = parseInt(e.lbInput, 10)
        if (lb <= 0) continue
        const folderName = e.folderNameInput.trim() || e.path.replace(/\/+$/, '').split('/').pop() || e.path
        setEntries(prev => prev.map((r, j) => j === i ? { ...r, status: 'adding' } : r))
        try {
          const resp = await fetch(`${BASE}/api/collection`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              lb_number: lb, folder_name: folderName, disk_path: e.path,
              ...(e.notesInput.trim() ? { notes: e.notesInput.trim() } : {}),
            }),
          })
          const data = await resp.json()
          setEntries(prev => prev.map((r, j) =>
            j === i ? { ...r, status: data.ok ? 'done' : 'error', errorMsg: data.error } : r
          ))
          if (data.ok) onAdded()
        } catch (err) {
          setEntries(prev => prev.map((r, j) =>
            j === i ? { ...r, status: 'error', errorMsg: String(err) } : r
          ))
        }
      }
    }
  }

  return (
    <div style={{
      position: 'fixed', inset: 0, zIndex: 1000,
      background: 'rgba(0,0,0,0.5)', display: 'flex', alignItems: 'center', justifyContent: 'center',
    }}>
      <div style={{
        background: 'var(--lbb-surface)', border: '1px solid var(--lbb-border)',
        borderRadius: 10, padding: 20, width: 700, maxWidth: '95vw',
        maxHeight: '80vh', display: 'flex', flexDirection: 'column',
        boxShadow: '0 8px 32px rgba(0,0,0,0.25)',
      }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 14 }}>
          <span style={{ fontSize: 'var(--lbb-fs-14)', fontWeight: 700, color: 'var(--lbb-fg)' }}>
            {t('collection.addFolder.title', { count: entries.length })}
          </span>
          <IconButton icon="x" size={14} title="Close" onClick={onClose} />
        </div>

        <div style={{ fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-fg3)', marginBottom: 10 }}>
          {t('collection.addFolder.instruction')}
        </div>

        <div style={{ flex: 1, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 5, paddingRight: 2 }}>
          {entries.map((e, idx) => {
            const isDone = e.status === 'done'
            const isErr  = e.status === 'error'
            const isBusy = e.status === 'adding'
            const inputStyle = {
              height: 28, padding: '0 8px',
              fontFamily: 'var(--lbb-mono)', fontSize: 'var(--lbb-fs-12)',
              background: 'var(--lbb-surface)', border: '1px solid var(--lbb-border2)',
              borderRadius: 5, color: 'var(--lbb-fg)', outline: 'none',
            }
            return (
              <div key={idx} style={{
                display: 'flex', flexDirection: 'column', gap: 5,
                padding: '8px 10px',
                background: isDone ? 'var(--lbb-ok-bg)' : isErr ? 'var(--lbb-bad-bg)' : 'var(--lbb-surface2)',
                border: `1px solid ${isDone ? 'var(--lbb-ok-bar)' : isErr ? 'var(--lbb-bad-bar)' : 'var(--lbb-border)'}`,
                borderRadius: 6,
              }}>
                {/* disk path display */}
                <div style={{
                  fontFamily: 'var(--lbb-mono)', fontSize: 'var(--lbb-fs-10)', color: 'var(--lbb-fg3)',
                  whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
                }}>
                  {e.path}
                </div>
                {/* row: folder name input | LB# | Add */}
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <input
                    placeholder={t('collection.addFolder.folderName')}
                    value={e.folderNameInput}
                    disabled={isDone || isBusy}
                    onChange={ev => updateFolderName(idx, ev.target.value)}
                    style={{ ...inputStyle, flex: 1 }}
                  />
                  <input
                    type="number"
                    placeholder={t('collection.addFolder.lbNumber')}
                    value={e.lbInput}
                    disabled={isDone || isBusy}
                    onChange={ev => updateLb(idx, ev.target.value)}
                    style={{ ...inputStyle, width: 80 }}
                  />
                  <Button
                    variant={isDone ? 'ghost' : 'secondary'} size="sm"
                    disabled={isDone || isBusy || !/^\d+$/.test(e.lbInput)}
                    onClick={() => addOne(idx)}
                  >
                    {isDone ? t('collection.addFolder.added') : isBusy ? '…' : t('common.add')}
                  </Button>
                </div>
                {/* notes input */}
                <input
                  placeholder={t('collection.addFolder.notes')}
                  value={e.notesInput}
                  disabled={isDone || isBusy}
                  onChange={ev => updateNotes(idx, ev.target.value)}
                  style={{ ...inputStyle, width: '100%' }}
                />
                {isErr && (
                  <div style={{ fontSize: 'var(--lbb-fs-10-5)', color: 'var(--lbb-bad-fg)' }}>
                    {e.errorMsg || 'Failed to add'}
                  </div>
                )}
              </div>
            )
          })}
        </div>

        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 14, flexShrink: 0 }}>
          <Button variant="ghost" size="sm" onClick={onClose}>{t('common.close')}</Button>
          <Button
            variant="primary" size="sm"
            disabled={pendingCount === 0}
            onClick={addAll}
          >
            {t('collection.addFolder.addAll', { count: pendingCount })}
          </Button>
        </div>
      </div>
    </div>
  )
}

// ── LBDIR status (forum preview) ──────────────────────────────────

interface LbdirCheck {
  status: string
  total: number
  pass: number
  missing: number
  mismatch: number
  extra: number
}

interface LbdirBucket {
  total: number
  pass: number
  missing: number
  mismatch: number
  extra: number
}

interface LbdirStatus {
  status: 'ok' | 'warn' | 'bad' | 'unknown'
  audio_status?: 'ok' | 'warn' | 'bad'
  audio_label_key?: string
  audio_label_params?: Record<string, unknown>
  text_label_key?: string
  text_label_params?: Record<string, unknown>
  label_key?: string
  label_params?: Record<string, unknown>
  split?: { audio: LbdirBucket; text: LbdirBucket }
  check?: LbdirCheck | null
  reconciled?: { renamed: string[]; copied: string[]; errors: unknown[] }
  manifest?: string | null
  cached?: boolean
}

// The audio verdict drives the colour; anything that isn't a manifest check at
// all (no folder, no manifest, request failed) falls back to these.
const LBDIR_AUDIO_KEY = {
  audio_pass:     'collection.forum.lbdir.audio.pass',
  audio_missing:  'collection.forum.lbdir.audio.missing',
  audio_fail:     'collection.forum.lbdir.audio.fail',
  audio_none:     'collection.forum.lbdir.audio.none',
  no_lbdir:       'collection.forum.lbdir.state.no_lbdir',
  no_folder:      'collection.forum.lbdir.state.no_folder',
  folder_missing: 'collection.forum.lbdir.state.folder_missing',
  error:          'collection.forum.lbdir.state.error',
} as const

const LBDIR_TEXT_KEY = {
  text_pass:     'collection.forum.lbdir.text.pass',
  text_missing:  'collection.forum.lbdir.text.missing',
  text_mismatch: 'collection.forum.lbdir.text.mismatch',
  text_none:     'collection.forum.lbdir.text.none',
} as const

const LBDIR_TONE: Record<string, { fg: string; bg: string }> = {
  ok:      { fg: 'var(--lbb-ok-fg)',   bg: 'var(--lbb-ok-bg)' },
  warn:    { fg: 'var(--lbb-warn-fg)', bg: 'var(--lbb-warn-bg)' },
  bad:     { fg: 'var(--lbb-bad-fg)',  bg: 'var(--lbb-bad-bg)' },
  unknown: { fg: 'var(--lbb-mute-fg)', bg: 'var(--lbb-mute-bg)' },
}

// ── ForumModal ─────────────────────────────────────────────────────────────────

function ForumModal({ lb, subject: initSubject, body: initBody, onClose, onPosted }: {
  lb: number
  subject: string
  body: string
  onClose: () => void
  onPosted: (topicUrl: string) => void
}) {
  const { t } = useTranslation()
  const [subject, setSubject] = useState(initSubject)
  const [body, setBody]       = useState(initBody)
  const [busy, setBusy]       = useState(false)
  const [err, setErr]         = useState<string | null>(null)
  const [skippable, setSkippable] = useState(false)
  const [skipIntegrityCheck, setSkipIntegrityCheck] = useState(false)
  const [lbdir, setLbdir] = useState<LbdirStatus | null>(null)
  const [lbdirBusy, setLbdirBusy] = useState(true)

  const loadLbdir = useCallback(async (force: boolean) => {
    setLbdirBusy(true)
    try {
      const resp = await fetch(`${BASE}/api/entry/${lb}/lbdir_status${force ? '?force=1' : ''}`)
      const data = await resp.json()
      setLbdir(data.ok ? (data as LbdirStatus) : { status: 'unknown', label_key: 'error' })
    } catch {
      setLbdir({ status: 'unknown', label_key: 'error' })
    } finally {
      setLbdirBusy(false)
    }
  }, [lb])

  useEffect(() => { void loadLbdir(false) }, [loadLbdir])

  const handlePost = async () => {
    setBusy(true); setErr(null)
    try {
      const resp = await fetch(`${BASE}/api/entry/${lb}/post_forum`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ subject, body, skip_integrity_check: skipIntegrityCheck }),
      })
      const data = await resp.json()
      if (data.ok) {
        onPosted(data.topic_url ?? '')
        onClose()
      } else {
        setErr(data.error || 'Post failed')
        setSkippable(!!data.skippable)
      }
    } catch (e) {
      setErr(String(e))
      setSkippable(false)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div style={{
      position: 'fixed', inset: 0, zIndex: 1000,
      background: 'rgba(0,0,0,0.5)', display: 'flex', alignItems: 'center', justifyContent: 'center',
    }}>
      <div style={{
        background: 'var(--lbb-surface)', border: '1px solid var(--lbb-border)',
        borderRadius: 10, padding: 20, width: 640, maxWidth: '95vw',
        maxHeight: '85vh', display: 'flex', flexDirection: 'column',
        boxShadow: '0 8px 32px rgba(0,0,0,0.25)',
      }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 14 }}>
          <span style={{ fontSize: 'var(--lbb-fs-14)', fontWeight: 700, color: 'var(--lbb-fg)' }}>{t('collection.forum.modalTitle')}</span>
          <IconButton icon="x" size={14} title="Close" onClick={onClose} />
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 10, flex: 1, minHeight: 0, overflow: 'hidden' }}>
          {(() => {
            const audioTone = lbdirBusy || !lbdir
              ? LBDIR_TONE.unknown
              : LBDIR_TONE[lbdir.audio_status ?? 'warn'] ?? LBDIR_TONE.unknown
            const audio = lbdir?.split?.audio
            const restored = (lbdir?.reconciled?.renamed.length ?? 0)
                           + (lbdir?.reconciled?.copied.length ?? 0)
            const extra = (lbdir?.split?.audio.extra ?? 0) + (lbdir?.split?.text.extra ?? 0)
            return (
              <div style={{
                display: 'flex', flexDirection: 'column', gap: 4,
                background: audioTone.bg, border: `1px solid ${audioTone.fg}`,
                borderRadius: 6, padding: '6px 10px', fontSize: 'var(--lbb-fs-11-5)',
              }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <span style={{
                    width: 8, height: 8, borderRadius: '50%', background: audioTone.fg, flexShrink: 0,
                  }} />
                  <span style={{ fontWeight: 700, color: 'var(--lbb-fg3)', letterSpacing: '0.07em', textTransform: 'uppercase', fontSize: 'var(--lbb-fs-10-5)' }}>
                    {t('collection.forum.lbdir.title')}
                  </span>
                  <span style={{ color: audioTone.fg, fontWeight: 600 }}>
                    {lbdirBusy
                      ? t('collection.forum.lbdir.checking')
                      : t(LBDIR_AUDIO_KEY[(lbdir?.audio_label_key ?? lbdir?.label_key ?? 'error') as keyof typeof LBDIR_AUDIO_KEY]
                            ?? LBDIR_AUDIO_KEY.error, lbdir?.audio_label_params ?? {})}
                  </span>
                  {!lbdirBusy && audio && audio.total > 0 && (
                    <span style={{ color: 'var(--lbb-fg3)', fontFamily: 'var(--lbb-mono)' }}>
                      {t('collection.forum.lbdir.audioCounts', {
                        pass: audio.pass, total: audio.total,
                        missing: audio.missing, mismatch: audio.mismatch,
                      })}
                    </span>
                  )}
                  {!lbdirBusy && lbdir?.cached && (
                    <span style={{ color: 'var(--lbb-fg3)' }}>{t('collection.forum.lbdir.cached')}</span>
                  )}
                  <span style={{ marginLeft: 'auto' }}>
                    <Button variant="ghost" size="sm" disabled={lbdirBusy} onClick={() => void loadLbdir(true)}>
                      {t('collection.forum.lbdir.recheck')}
                    </Button>
                  </span>
                </div>
                {!lbdirBusy && lbdir?.text_label_key && (
                  <div style={{ color: 'var(--lbb-fg3)', paddingLeft: 16 }}>
                    {t(LBDIR_TEXT_KEY[lbdir.text_label_key as keyof typeof LBDIR_TEXT_KEY]
                         ?? LBDIR_TEXT_KEY.text_none, lbdir.text_label_params ?? {})}
                    {restored > 0 && ` · ${t('collection.forum.lbdir.restored', { n: restored })}`}
                    {extra > 0 && ` · ${t('collection.forum.lbdir.unlisted', { n: extra })}`}
                  </div>
                )}
              </div>
            )
          })()}
          <div>
            <label style={{ fontSize: 'var(--lbb-fs-10-5)', fontWeight: 700, letterSpacing: '0.07em', textTransform: 'uppercase', color: 'var(--lbb-fg3)', display: 'block', marginBottom: 4 }}>
              {t('collection.forum.subject')}
            </label>
            <input
              value={subject}
              onChange={e => setSubject(e.target.value)}
              style={{
                width: '100%', boxSizing: 'border-box',
                height: 30, padding: '0 10px', fontSize: 'var(--lbb-fs-12-5)',
                background: 'var(--lbb-surface2)', border: '1px solid var(--lbb-border2)',
                borderRadius: 6, color: 'var(--lbb-fg)', outline: 'none',
              }}
            />
          </div>
          <div style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column' }}>
            <label style={{ fontSize: 'var(--lbb-fs-10-5)', fontWeight: 700, letterSpacing: '0.07em', textTransform: 'uppercase', color: 'var(--lbb-fg3)', display: 'block', marginBottom: 4 }}>
              {t('collection.forum.body')}
            </label>
            <textarea
              value={body}
              onChange={e => setBody(e.target.value)}
              style={{
                flex: 1, minHeight: 200, resize: 'vertical',
                padding: '8px 10px', fontSize: 'var(--lbb-fs-11-5)',
                fontFamily: 'var(--lbb-mono)',
                background: 'var(--lbb-surface2)', border: '1px solid var(--lbb-border2)',
                borderRadius: 6, color: 'var(--lbb-fg)', outline: 'none',
                lineHeight: 1.5,
              }}
            />
          </div>
          {err && (
            <div style={{ fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-bad-fg)', background: 'var(--lbb-bad-bg)', padding: '6px 10px', borderRadius: 5 }}>
              <div>{err}</div>
              {skippable && (
                <label style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 6, cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    checked={skipIntegrityCheck}
                    onChange={e => setSkipIntegrityCheck(e.target.checked)}
                  />
                  {t('collection.forum.skipIntegrityCheck')}
                </label>
              )}
            </div>
          )}
        </div>

        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 14, flexShrink: 0 }}>
          <Button variant="ghost" size="sm" onClick={onClose}>{t('common.cancel')}</Button>
          <Button variant="primary" size="sm" disabled={busy} onClick={handlePost}>
            {busy ? t('collection.forum.posting') : t('collection.forum.postTopic')}
          </Button>
        </div>
      </div>
    </div>
  )
}

// ── ForumListModal ──────────────────────────────────────────────────────────────

function ForumListModal({ rows, onClose, onPost }: {
  rows: CollectionRow[]
  onClose: () => void
  onPost: (targets: CollectionRow[]) => Promise<void>
}) {
  const { t } = useTranslation()
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)

  const { found, missing, ignored } = useMemo(() => {
    const { lbs, ignored } = parseLbList(text)
    const found: CollectionRow[] = []
    const missing: number[] = []
    for (const n of lbs) {
      const row = rows.find(r => r.lbNumberInt === n)
      if (row) found.push(row); else missing.push(n)
    }
    return { found, missing, ignored }
  }, [text, rows])

  const handlePost = async () => {
    if (!found.length) return
    setBusy(true)
    try {
      await onPost(found)
      onClose()
    } finally {
      setBusy(false)
    }
  }

  return (
    <div style={{
      position: 'fixed', inset: 0, zIndex: 1000,
      background: 'rgba(0,0,0,0.5)', display: 'flex', alignItems: 'center', justifyContent: 'center',
    }}>
      <div style={{
        background: 'var(--lbb-surface)', border: '1px solid var(--lbb-border)',
        borderRadius: 10, padding: 20, width: 520, maxWidth: '95vw',
        maxHeight: '85vh', display: 'flex', flexDirection: 'column',
        boxShadow: '0 8px 32px rgba(0,0,0,0.25)',
      }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 14 }}>
          <span style={{ fontSize: 'var(--lbb-fs-14)', fontWeight: 700, color: 'var(--lbb-fg)' }}>{t('collection.forumList.modalTitle')}</span>
          <IconButton icon="x" size={14} title="Close" onClick={onClose} />
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 10, flex: 1, minHeight: 0 }}>
          <label style={{ fontSize: 'var(--lbb-fs-11-5)', lineHeight: 1.45, color: 'var(--lbb-fg2)' }}>
            {t('collection.forumList.instructions')}
          </label>
          <textarea
            value={text}
            onChange={e => setText(e.target.value)}
            placeholder={t('collection.forumList.placeholder')}
            style={{
              minHeight: 140, resize: 'vertical',
              padding: '8px 10px', fontSize: 'var(--lbb-fs-11-5)',
              fontFamily: 'var(--lbb-mono)',
              background: 'var(--lbb-surface2)', border: '1px solid var(--lbb-border2)',
              borderRadius: 6, color: 'var(--lbb-fg)', outline: 'none',
              lineHeight: 1.5,
            }}
          />
          <div style={{ fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-fg3)' }}>
            {t('collection.forumList.foundCount', { count: found.length })}
          </div>
          {found.length > 0 && (
            <div style={{
              maxHeight: 190, minHeight: 48, overflowY: 'auto', padding: '6px 10px', borderRadius: 5,
              border: '1px solid var(--lbb-border)', fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-fg)',
              display: 'grid', gridTemplateColumns: 'max-content max-content 1fr',
              gap: '3px 14px', alignContent: 'start',
            }}>
              {found.map(r => (
                <Fragment key={r.lbNumberInt}>
                  <span style={{ fontFamily: 'var(--lbb-mono)' }}>{r.lbNumber}</span>
                  <span>{r.date}</span>
                  <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{r.location}</span>
                </Fragment>
              ))}
            </div>
          )}
          {missing.length > 0 && (
            <div style={{ fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-bad-fg)', background: 'var(--lbb-bad-bg)', padding: '6px 10px', borderRadius: 5 }}>
              {t('collection.forumList.missingCount', { count: missing.length, list: missing.join(', ') })}
            </div>
          )}
          {ignored.length > 0 && (
            <div style={{ fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-warn-fg)', background: 'var(--lbb-warn-bg)', padding: '6px 10px', borderRadius: 5, maxHeight: 90, overflowY: 'auto' }}>
              {t('collection.forumList.ignoredLines', { list: ignored.join(' · ') })}
            </div>
          )}
        </div>

        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 14, flexShrink: 0 }}>
          <Button variant="ghost" size="sm" onClick={onClose}>{t('common.cancel')}</Button>
          <Button variant="primary" size="sm" disabled={busy || !found.length} onClick={handlePost}>
            {busy ? t('collection.forum.posting') : t('collection.forumList.postButton', { count: found.length })}
          </Button>
        </div>
      </div>
    </div>
  )
}

// ── Detail panel ──────────────────────────────────────────────────────────────

interface PersonalMeta {
  personal_rating: number | null
  listen_count: number
  last_listened: string | null
}

interface CollectionTabProps {
  row: CollectionRow
  historyTab: HistoryTab
  onHistoryTab: (t: HistoryTab) => void
  onRegenTorrent: (lb: number, path: string) => void
  onPostForum: (lb: number) => void
  onPersonalInfo: (lb: string, lbNumber: number) => void
  personalMetaVersion: number
  onToast: (msg: string, tone: ToastTone) => void
  onRefetch: () => void
}

interface AudioInfo {
  format: string | null
  bit_depth: number | null
  sample_rate: number | null
  mixed: boolean
  files_probed: number
  offline?: boolean
}

/**
 * The "Collection" tab body mounted inside the shared RecordingDetailPanel.
 *
 * Holds only what that panel's catalog-wide zones don't cover: this copy's
 * on-disk facts, personal listening meta, and per-record torrent/forum
 * management. Identity, actions, checksums, picks, taper, assets, seed & share
 * and quality all come from the shared panel.
 */
function CollectionTab({ row, historyTab, onHistoryTab, onRegenTorrent, onPostForum, onPersonalInfo, personalMetaVersion, onToast, onRefetch }: CollectionTabProps): React.JSX.Element {
  const { t } = useTranslation()

  const [personalMeta, setPersonalMeta] = useState<PersonalMeta | null>(null)
  const [logListenBusy, setLogListenBusy] = useState(false)
  const [torrentRecords, setTorrentRecords] = useState<TorrentRecord[]>([])
  const [torrentBusy, setTorrentBusy] = useState(false)
  const [deleteConfirm, setDeleteConfirm] = useState<number | null>(null)
  const [forumRecords, setForumRecords] = useState<DetailForumRecord[]>([])
  const [forumBusy, setForumBusy] = useState(true)
  const [forumError, setForumError] = useState(false)
  const [forumDeleteConfirm, setForumDeleteConfirm] = useState<number | null>(null)
  const [forumEditUrl, setForumEditUrl] = useState<string | null>(null)
  const [audioInfo, setAudioInfo] = useState<AudioInfo | null>(null)

  const fetchTorrentRecords = useCallback(() => {
    setTorrentBusy(true)
    getJson(`/api/torrent/${row.lbNumberInt}`)
      .then((data: any) => {
        if (Array.isArray(data)) {
          const records = data.map((t: any) => ({
            id: t.id,
            date: (t.created_at ?? '').slice(0, 10),
            filename: t.torrent_path ? (t.torrent_path as string).split('/').pop() ?? '' : '',
            source_folder: t.source_folder ?? '',
            torrent_path: t.torrent_path ?? '',
            source_folder_exists: !!t.source_folder_exists,
            torrent_file_exists: !!t.torrent_file_exists,
            added_to_qbt: !!t.added_to_qbt,
          }))
          setTorrentRecords(records)
          // Silently sync DB flag for records the DB thinks are in qBittorrent
          const qbtRecords = records.filter(r => r.added_to_qbt)
          if (qbtRecords.length > 0) {
            Promise.all(
              qbtRecords.map(r =>
                fetch(`${BASE}/api/torrent/${r.id}/qbt_check`)
                  .then(res => res.json())
                  .catch(() => null)
              )
            ).then(results => {
              const syncedIds = new Set(
                qbtRecords
                  .filter((_, i) => results[i]?.synced)
                  .map(r => r.id)
              )
              if (syncedIds.size > 0) {
                setTorrentRecords(prev =>
                  prev.map(r => syncedIds.has(r.id) ? { ...r, added_to_qbt: false } : r)
                )
              }
            })
          }
        }
      })
      .catch(() => {})
      .finally(() => setTorrentBusy(false))
  }, [row.lbNumberInt])

  useEffect(() => {
    setTorrentRecords([])
    fetchTorrentRecords()
  }, [fetchTorrentRecords])

  const fetchForumRecords = useCallback(() => {
    setForumBusy(true)
    setForumError(false)
    getJson(`/api/entry/${row.lbNumberInt}/forum_posts`)
      .then((data: any) => {
        if (Array.isArray(data)) {
          setForumRecords(data.map((p: any) => ({
            id: p.id,
            subject: p.subject ?? '',
            topic_url: p.topic_url ?? '',
            posted_at: (p.posted_at ?? '').slice(0, 10),
            source: p.source ?? 'local',
          })))
        } else {
          setForumError(true)
        }
      })
      .catch(() => setForumError(true))
      .finally(() => setForumBusy(false))
  }, [row.lbNumberInt])

  useEffect(() => {
    setForumRecords([])
    fetchForumRecords()
  }, [fetchForumRecords])

  const handleTorrentAddQbt = async (rec: TorrentRecord) => {
    try {
      const resp = await fetch(`${BASE}/api/qbt/add`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ torrent_id: rec.id }),
      })
      const data = await resp.json()
      onToast(data.ok ? t('collection.toast.addedToQbt') : (data.error || t('collection.toast.qbtAddFailed')), data.ok ? 'ok' : 'bad')
      if (data.ok) { fetchTorrentRecords(); onRefetch() }
    } catch { onToast(t('collection.toast.qbtRequestFailed'), 'bad') }
  }

  const handleTorrentQbtRemove = async (rec: TorrentRecord) => {
    try {
      const resp = await fetch(`${BASE}/api/torrent/${rec.id}/qbt_remove`, { method: 'POST' })
      const data = await resp.json()
      onToast(data.ok ? t('collection.toast.removedFromQbt') : (data.error || t('collection.toast.qbtRemoveFailed')), data.ok ? 'ok' : 'bad')
      if (data.ok) { fetchTorrentRecords(); onRefetch() }
    } catch { onToast(t('collection.toast.qbtRequestFailed'), 'bad') }
  }

  const handleTorrentRegen = async (rec: TorrentRecord) => {
    if (!rec.source_folder) { onToast(t('collection.toast.noSourceFolder'), 'info'); return }
    try {
      const resp = await fetch(`${BASE}/api/torrent/create`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ lb_number: row.lbNumberInt, source_folder: rec.source_folder }),
      })
      const data = await resp.json()
      onToast(
        data.ok ? t('collection.toast.torrentRegenerated', { name: data.name ?? '' }) : (data.error || t('collection.toast.torrentFailed')),
        data.ok ? 'ok' : 'bad',
      )
      if (data.ok) { fetchTorrentRecords(); onRefetch() }
    } catch { onToast(t('collection.toast.torrentCreationFailed'), 'bad') }
  }

  const [wtrfSyncBusy, setWtrfSyncBusy] = useState(false)
  const [wtrfSyncResult, setWtrfSyncResult] = useState('')
  const handleWtrfSync = async (mode: 'archive' | 'board') => {
    setWtrfSyncBusy(true)
    setWtrfSyncResult('')
    try {
      const resp = await fetch(`${BASE}/api/wtrf/sync_posts`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode }),
      })
      const d = await resp.json()
      if (d.ok) {
        setWtrfSyncResult(t('collection.detail.wtrfSyncDone', {
          topics: d.topics ?? 0, links: d.lb_links ?? 0,
        }))
        fetchForumRecords()
      } else {
        setWtrfSyncResult(d.error || t('collection.detail.wtrfSyncFailed'))
      }
    } catch { setWtrfSyncResult(t('collection.detail.wtrfSyncFailed')) }
    setWtrfSyncBusy(false)
  }

  const handleForumOpen = (rec: DetailForumRecord) => {
    if (!rec.topic_url) { onToast(t('collection.toast.noUrlStored'), 'info'); return }
    window.open(rec.topic_url, '_blank')
  }

  const handleForumRecordDelete = async (postId: number) => {
    setForumDeleteConfirm(null)
    try {
      const resp = await fetch(`${BASE}/api/forum_post/${postId}`, { method: 'DELETE' })
      const data = await resp.json()
      onToast(data.ok ? t('collection.toast.recordRemoved') : (data.error || t('collection.toast.deleteFailed')), data.ok ? 'ok' : 'bad')
      if (data.ok) { fetchForumRecords(); onRefetch() }
    } catch { onToast(t('collection.toast.deleteFailed'), 'bad') }
  }

  const handleTorrentRelocate = async (rec: TorrentRecord) => {
    const dir = await window.api.pickDir()
    if (!dir) return
    try {
      const resp = await fetch(`${BASE}/api/torrent/${rec.id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source_folder: dir }),
      })
      const data = await resp.json()
      onToast(data.ok ? t('collection.toast.sourceFolderUpdated') : (data.error || t('collection.toast.updateFailed')), data.ok ? 'ok' : 'bad')
      if (data.ok) fetchTorrentRecords()
    } catch { onToast(t('collection.toast.updateFailed'), 'bad') }
  }

  const handleTorrentFileDelete = async (torrentId: number) => {
    setDeleteConfirm(null)
    try {
      const resp = await fetch(`${BASE}/api/torrent/${torrentId}/file`, { method: 'DELETE' })
      const data = await resp.json()
      onToast(data.ok ? t('collection.toast.torrentFileDeleted') : (data.error || t('collection.toast.deleteFailed')), data.ok ? 'ok' : 'bad')
      if (data.ok) { fetchTorrentRecords(); onRefetch() }
    } catch { onToast(t('collection.toast.deleteFailed'), 'bad') }
  }

  const [deleteRecordConfirm, setDeleteRecordConfirm] = useState<number | null>(null)

  const handleTorrentRecordDelete = async (torrentId: number) => {
    setDeleteRecordConfirm(null)
    try {
      const resp = await fetch(`${BASE}/api/torrent/${torrentId}`, { method: 'DELETE' })
      const data = await resp.json()
      onToast(data.ok ? t('collection.toast.torrentRecordDeleted') : (data.error || t('collection.toast.deleteFailed')), data.ok ? 'ok' : 'bad')
      if (data.ok) { fetchTorrentRecords(); onRefetch() }
    } catch { onToast(t('collection.toast.deleteFailed'), 'bad') }
  }

  const fetchPersonalMeta = useCallback(() => {
    getJson(`/api/collection/${row.lbNumberInt}/meta`)
      .then(d => setPersonalMeta({ personal_rating: d.personal_rating ?? null, listen_count: d.listen_count ?? 0, last_listened: d.last_listened ?? null }))
      .catch(() => {})
  }, [row.lbNumberInt])

  useEffect(() => {
    setPersonalMeta(null)
    fetchPersonalMeta()
  }, [fetchPersonalMeta, personalMetaVersion])

  useEffect(() => {
    if (!row.diskPath) return
    setAudioInfo(null)
    getJson(`/api/collection/${row.lbNumberInt}/audioinfo`)
      .then((d: AudioInfo) => setAudioInfo(d))
      .catch(() => {})
  }, [row.lbNumberInt, row.diskPath])

  const handleLogListen = async () => {
    setLogListenBusy(true)
    try {
      await fetch(`${BASE}/api/collection/${row.lbNumberInt}/listen`, { method: 'POST' })
      fetchPersonalMeta()
      onToast(t('collection.toast.listenLogged', { lb: row.lbNumber }), 'ok')
    } catch {
      onToast(t('collection.toast.failedLogListen'), 'bad')
    } finally {
      setLogListenBusy(false)
    }
  }

  const META_ROWS: [string, React.ReactNode][] = [
    [t('collection.detail.diskPath'),     <span style={{ fontFamily: 'var(--lbb-mono)', fontSize: 'var(--lbb-fs-11)', color: 'var(--lbb-fg3)' }}>{row.diskPath || '—'}</span>],
    [t('collection.detail.size'),          <span style={{ fontFamily: 'var(--lbb-mono)' }}>{row.size || '—'}</span>],
    [t('collection.detail.discs'),         <span style={{ fontFamily: 'var(--lbb-mono)' }}>{row.discs > 0 ? row.discs : '—'}</span>],
    [t('collection.detail.myRating'),     personalMeta?.personal_rating != null
      ? <span style={{ fontFamily: 'var(--lbb-mono)', color: 'var(--lbb-accent-mid)', fontWeight: 600 }}>{personalMeta.personal_rating} {t('collection.detail.perFive')}</span>
      : <span style={{ color: 'var(--lbb-fg3)' }}>—</span>],
    [t('collection.detail.listens'),       personalMeta
      ? <span style={{ fontFamily: 'var(--lbb-mono)' }}>
          {personalMeta.listen_count}
          {personalMeta.last_listened && (
            <span style={{ color: 'var(--lbb-fg3)', marginLeft: 6 }}>· {personalMeta.last_listened.slice(0, 10)}</span>
          )}
        </span>
      : <span style={{ color: 'var(--lbb-fg3)' }}>…</span>],
  ]

  return (
    <>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>

        {/* 1. Pill row — copy-level facts the shared identity block doesn't carry */}
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          {/* Copy-level (D4): this copy IS the xref-N fileset, from my_collection.xref */}
          {row.xref > 0 && (
            <Pill tone="info" soft>
              {t('collection.detail.xrefCopy', { id: String(row.xref).padStart(5, '0') })}
            </Pill>
          )}
          {row.linkedLbs.length > 0 && (
            <Pill tone="warn" soft
              title={`Linked LB${row.linkedLbs.length > 1 ? 's' : ''}: ${row.linkedLbs.map(n => `LB-${String(n).padStart(5, '0')}`).join(', ')}`}>
              ↔ {row.linkedLbs.map(n => `LB-${String(n).padStart(5, '0')}`).join(', ')}
            </Pill>
          )}
          {audioInfo && audioInfo.format && !audioInfo.offline && (
            <Pill tone={audioInfo.mixed ? 'info' : 'mute'} soft>
              {audioInfo.format}
              {audioInfo.bit_depth  != null ? ` · ${audioInfo.bit_depth}`  : ''}
              {audioInfo.sample_rate != null ? `/${audioInfo.sample_rate}` : ''}
              {audioInfo.mixed ? ' (mixed)' : ''}
            </Pill>
          )}
        </div>

        {/* Entry-level marker (D4) — a property of the catalog entry, not this
            copy: kept out of the primary pill row above so it never reads as
            "your copy is an xref fileset". */}
        {row.hasAltFilesets && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: 'var(--lbb-fs-11)', color: 'var(--lbb-fg3)' }}>
            <Icon name="info" size={11} style={{ flexShrink: 0 }} />
            {t('collection.detail.altFilesetsNote')}
          </div>
        )}

        {/* 2. Meta grid */}
        <div style={{
          background: 'var(--lbb-surface2)',
          border: '1px solid var(--lbb-border)',
          borderRadius: 6, padding: '10px 12px',
          display: 'grid',
          gridTemplateColumns: '80px 1fr',
          rowGap: 7, columnGap: 8,
          fontSize: 'var(--lbb-fs-11-5)',
        }}>
          {META_ROWS.map(([label, value]) => (
            <React.Fragment key={label}>
              <span style={{ color: 'var(--lbb-fg3)', fontWeight: 600, alignSelf: 'center' }}>
                {label}
              </span>
              <div style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', alignSelf: 'center' }}>
                {value}
              </div>
            </React.Fragment>
          ))}
        </div>

        {/* 3. Personal-meta actions */}
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          <Button variant="ghost" size="sm" disabled={logListenBusy} onClick={handleLogListen}>
            {t('collection.detail.logListen')}
          </Button>
          <Button variant="ghost" size="sm" onClick={() => onPersonalInfo(row.lbNumber, row.lbNumberInt)}>
            {t('collection.detail.editPersonalInfo')}
          </Button>
        </div>

        {/* 4. History — per-record torrent/forum management */}
        <div>
          <div style={{
            fontSize: 'var(--lbb-fs-11)', fontWeight: 700, color: 'var(--lbb-fg3)',
            letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: 8,
          }}>
            {t('collection.detail.history')}
          </div>
          <div style={{ display: 'flex', gap: 6, marginBottom: 8 }}>
            <Chip
              active={historyTab === 'torrents'} size="sm"
              onClick={() => onHistoryTab('torrents')}
              count={torrentRecords.length || row.historyTorrents.length}
            >{t('collection.detail.torrents')}</Chip>
            <Chip
              active={historyTab === 'forum'} size="sm"
              onClick={() => onHistoryTab('forum')}
              count={forumRecords.length || row.historyForum.length}
            >{t('collection.detail.forumPosts')}</Chip>
          </div>

          {/* Torrents tab — per-record management */}
          {historyTab === 'torrents' && (
            torrentBusy ? (
              <div style={{ fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-fg3)', padding: '6px 0' }}>{t('collection.detail.loadingTorrents')}</div>
            ) : torrentRecords.length === 0 ? (
              <div style={{ fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-fg3)', padding: '6px 0' }}>{t('collection.detail.noTorrents')}</div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                {torrentRecords.map(rec => (
                  <div key={rec.id} style={{
                    border: '1px solid var(--lbb-border)',
                    borderRadius: 5, padding: '6px 8px',
                    display: 'flex', flexDirection: 'column', gap: 5,
                  }}>
                    {/* info row */}
                    <div style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                      <span style={{ fontFamily: 'var(--lbb-mono)', fontSize: 'var(--lbb-fs-10)', color: 'var(--lbb-fg3)', flexShrink: 0 }}>
                        {rec.date || '—'}
                      </span>
                      <span style={{
                        fontFamily: 'var(--lbb-mono)', fontSize: 'var(--lbb-fs-10-5)', color: 'var(--lbb-fg)',
                        flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                      }}>
                        {rec.filename || '—'}
                      </span>
                      {/* source folder dot */}
                      <span
                        title={`Source folder: ${rec.source_folder_exists ? rec.source_folder || 'exists' : 'missing'}`}
                        style={{
                          width: 7, height: 7, borderRadius: '50%', flexShrink: 0,
                          background: rec.source_folder_exists ? 'var(--lbb-ok-fg)' : rec.source_folder ? 'var(--lbb-bad-fg)' : 'var(--lbb-border2)',
                        }}
                      />
                      {/* torrent file dot */}
                      <span
                        title={`Torrent file: ${rec.torrent_file_exists ? 'exists' : rec.torrent_path ? 'missing' : 'no path'}`}
                        style={{
                          width: 7, height: 7, borderRadius: '50%', flexShrink: 0,
                          background: rec.torrent_file_exists ? 'var(--lbb-ok-fg)' : rec.torrent_path ? 'var(--lbb-bad-fg)' : 'var(--lbb-border2)',
                        }}
                      />
                      <Pill tone={rec.added_to_qbt ? 'info' : 'mute'} soft>
                        {rec.added_to_qbt ? t('collection.detail.inQbt') : t('collection.detail.local')}
                      </Pill>
                    </div>
                    {/* action row */}
                    <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                      {rec.added_to_qbt ? (
                        <Button variant="ghost" size="sm" onClick={() => handleTorrentQbtRemove(rec)}>
                          {t('collection.detail.removeQbt')}
                        </Button>
                      ) : (
                        <Button variant="ghost" size="sm" onClick={() => handleTorrentAddQbt(rec)}>
                          {t('collection.detail.addQbt')}
                        </Button>
                      )}
                      <Button variant="ghost" size="sm" disabled={!rec.source_folder} onClick={() => handleTorrentRegen(rec)}>
                        {t('collection.detail.regen')}
                      </Button>
                      <Button variant="ghost" size="sm" onClick={() => handleTorrentRelocate(rec)}>
                        {t('collection.detail.relocate')}
                      </Button>
                      <Button variant="danger" size="sm" disabled={!rec.torrent_file_exists} onClick={() => setDeleteConfirm(rec.id)}>
                        {t('collection.detail.delFile')}
                      </Button>
                      <Button variant="danger" size="sm" disabled={rec.added_to_qbt} onClick={() => setDeleteRecordConfirm(rec.id)}>
                        {t('collection.detail.delRecord')}
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )
          )}

          {/* Forum tab — actionable */}
          {historyTab === 'forum' && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 5, flexWrap: 'wrap', paddingBottom: 6 }}>
              <Button variant="ghost" size="sm" disabled={wtrfSyncBusy} onClick={() => handleWtrfSync('archive')}>
                {t('collection.detail.wtrfSyncArchive')}
              </Button>
              <Button variant="ghost" size="sm" disabled={wtrfSyncBusy} onClick={() => handleWtrfSync('board')}>
                {wtrfSyncBusy ? t('collection.detail.wtrfSyncing') : t('collection.detail.wtrfSyncBoard')}
              </Button>
              {wtrfSyncResult && (
                <span style={{ fontSize: 'var(--lbb-fs-10-5)', color: 'var(--lbb-fg3)' }}>{wtrfSyncResult}</span>
              )}
            </div>
          )}
          {historyTab === 'forum' && (
            forumBusy ? (
              <div style={{ fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-fg3)', padding: '6px 0' }}>{t('collection.detail.loadingForum')}</div>
            ) : forumError ? (
              <div style={{ fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-danger)', padding: '6px 0' }}>{t('collection.detail.forumLoadError')}</div>
            ) : forumRecords.length === 0 ? (
              <div style={{ fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-fg3)', padding: '6px 0' }}>{t('collection.detail.noForumHistory')}</div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                {forumRecords.map(rec => (
                  <div key={rec.id} style={{
                    border: '1px solid var(--lbb-border)',
                    borderRadius: 5, padding: '6px 8px',
                    display: 'flex', flexDirection: 'column', gap: 5,
                  }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                      <span style={{ fontFamily: 'var(--lbb-mono)', fontSize: 'var(--lbb-fs-10)', color: 'var(--lbb-fg3)', flexShrink: 0 }}>
                        {rec.posted_at || '—'}
                      </span>
                      <span style={{
                        fontFamily: 'var(--lbb-mono)', fontSize: 'var(--lbb-fs-10-5)', color: 'var(--lbb-fg)',
                        flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                      }}>
                        {rec.subject || '—'}
                      </span>
                      <Pill tone={rec.source === 'wtrf_scrape' ? 'ok' : rec.topic_url ? 'info' : 'mute'} soft>
                        {rec.source === 'wtrf_scrape' ? t('collection.detail.foundOnWtrf') : rec.topic_url ? 'Posted' : 'Local'}
                      </Pill>
                    </div>
                    <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                      <Button
                        variant="ghost" size="sm"
                        disabled={!rec.topic_url}
                        onClick={() => handleForumOpen(rec)}
                      >
                        {t('collection.detail.openInBrowser')}
                      </Button>
                      {rec.topic_url && (
                        <Button variant="ghost" size="sm" onClick={() => setForumEditUrl(rec.topic_url)}>
                          {t('collection.forumEdit.editPost')}
                        </Button>
                      )}
                      {rec.source !== 'wtrf_scrape' && (
                        <Button variant="danger" size="sm" onClick={() => setForumDeleteConfirm(rec.id)}>
                          {t('common.remove')}
                        </Button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )
          )}

          <div style={{ display: 'flex', gap: 6, marginTop: 8 }}>
            <Button
              variant="ghost" size="sm"
              disabled={!row.diskPath}
              onClick={() => onRegenTorrent(row.lbNumberInt, row.diskPath)}
            >
              {t('collection.detail.createTorrent')}
            </Button>
            <Button
              variant="ghost" size="sm"
              onClick={() => onPostForum(row.lbNumberInt)}
            >
              {t('collection.detail.postToForum')}
            </Button>
          </div>
        </div>

      </div>

    {deleteConfirm !== null && (
      <ConfirmDialog
        title={t('collection.confirmDelete.torrentTitle')}
        body={t('collection.confirmDelete.torrentBody')}
        onConfirm={() => handleTorrentFileDelete(deleteConfirm)}
        onCancel={() => setDeleteConfirm(null)}
      />
    )}

    {deleteRecordConfirm !== null && (
      <ConfirmDialog
        title={t('collection.confirmDelete.recordTitle')}
        body={t('collection.confirmDelete.recordBody')}
        onConfirm={() => handleTorrentRecordDelete(deleteRecordConfirm)}
        onCancel={() => setDeleteRecordConfirm(null)}
      />
    )}

    {forumDeleteConfirm !== null && (
      <ConfirmDialog
        title={t('collection.confirmDelete.forumTitle')}
        body={t('collection.confirmDelete.forumBody')}
        onConfirm={() => handleForumRecordDelete(forumDeleteConfirm)}
        onCancel={() => setForumDeleteConfirm(null)}
      />
    )}

    {forumEditUrl !== null && (
      <ForumEditModal
        topicUrl={forumEditUrl}
        onClose={() => setForumEditUrl(null)}
        onSaved={() => { onToast(t('collection.forumEdit.saved'), 'ok'); fetchForumRecords(); onRefetch() }}
      />
    )}
    </>
  )
}

// ── GlobalForumPanel ─────────────────────────────────────────────────────────

function GlobalForumPanel({ posts, search, onSearch, onOpen, onDelete, onGoToLb, onEdited }: {
  posts: GlobalForumPost[]
  search: string
  onSearch: (s: string) => void
  onOpen: (url: string) => void
  onDelete: (postId: number) => void
  onGoToLb: (lb: number, lbStr: string) => void
  onEdited: () => void
}) {
  const { t } = useTranslation()
  const [deleteConfirm, setDeleteConfirm] = useState<GlobalForumPost | null>(null)
  const [editUrl, setEditUrl] = useState<string | null>(null)

  const filtered = posts.filter(p => {
    if (!search) return true
    const q = search.toLowerCase()
    return (
      p.lbStr.toLowerCase().includes(q) ||
      p.subject.toLowerCase().includes(q) ||
      p.location.toLowerCase().includes(q) ||
      p.date_str.toLowerCase().includes(q)
    )
  })

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>
      <div style={{
        display: 'flex', alignItems: 'center', gap: 8,
        padding: '8px 12px', borderBottom: '1px solid var(--lbb-border)', flexShrink: 0,
      }}>
        <span style={{ fontSize: 'var(--lbb-fs-12-5)', color: 'var(--lbb-fg2)', fontWeight: 600 }}>
          {t('collection.globalForum.postsCount', { count: filtered.length })}
        </span>
        <div style={{ flex: 1 }} />
        <Input
          icon="filter"
          placeholder={t('collection.globalForum.filter')}
          size="sm"
          value={search}
          onChange={e => onSearch(e.target.value)}
          style={{ width: 220 }}
        />
      </div>
      <div style={{ flex: 1, overflow: 'auto', minHeight: 0 }}>
        <TableShell stickyHeader>
          <colgroup>
            <col style={{ width: 3 }} />
            <col style={{ width: 100 }} />
            <col style={{ width: 110 }} />
            <col style={{ width: 220 }} />
            <col />
            <col style={{ width: 320 }} />
          </colgroup>
          <thead>
            <tr>
              <TH />
              <TH>{t('collection.globalForum.colPosted')}</TH>
              <TH>LB#</TH>
              <TH>{t('collection.globalForum.colShowDate')}</TH>
              <TH>Subject</TH>
              <TH>Actions</TH>
            </tr>
          </thead>
          <tbody>
            {filtered.map(p => (
              <TR key={p.id}>
                <TD mono dim>{p.posted_at || '—'}</TD>
                <TD mono style={{ color: 'var(--lbb-accent-mid)', fontWeight: 600 }}>{p.lbStr}</TD>
                <TD dim>{[p.date_str, p.location].filter(Boolean).join(' · ') || '—'}</TD>
                <TD>{p.subject || '—'}</TD>
                <TD>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                    <Button
                      variant="ghost" size="sm"
                      disabled={!p.topic_url}
                      onClick={() => onOpen(p.topic_url)}
                    >
                      {t('collection.globalForum.openInBrowser')}
                    </Button>
                    <Button
                      variant="ghost" size="sm"
                      disabled={!p.topic_url}
                      onClick={() => setEditUrl(p.topic_url)}
                    >
                      {t('collection.forumEdit.editPost')}
                    </Button>
                    <Button variant="danger" size="sm" onClick={() => setDeleteConfirm(p)}>
                      {t('common.remove')}
                    </Button>
                    <Button variant="ghost" size="sm" onClick={() => onGoToLb(p.lb_number, p.lbStr)}>
                      {t('collection.globalForum.goToLb')}
                    </Button>
                  </div>
                </TD>
              </TR>
            ))}
          </tbody>
        </TableShell>
        {filtered.length === 0 && (
          <div style={{
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            height: '60%', fontSize: 'var(--lbb-fs-13)', color: 'var(--lbb-fg3)',
          }}>
            {posts.length === 0 ? t('collection.globalForum.noPostsRecorded') : t('collection.globalForum.noResultsMatch')}
          </div>
        )}
      </div>
      {deleteConfirm && (
        <ConfirmDialog
          title={t('collection.confirmDelete.forumTitle')}
          body={t('collection.confirmDelete.forumBody')}
          onConfirm={() => { onDelete(deleteConfirm.id); setDeleteConfirm(null) }}
          onCancel={() => setDeleteConfirm(null)}
        />
      )}
      {editUrl !== null && (
        <ForumEditModal topicUrl={editUrl} onClose={() => setEditUrl(null)} onSaved={onEdited} />
      )}
    </div>
  )
}

// ── GlobalTorrentPanel ────────────────────────────────────────────────────────

function GlobalTorrentPanel({ records, search, onSearch, onGoToLb, onToast, onRefetch }: {
  records: GlobalTorrentRecord[]
  search: string
  onSearch: (s: string) => void
  onGoToLb: (lb: number, lbStr: string) => void
  onToast: (msg: string, tone: ToastTone) => void
  onRefetch: () => void
}) {
  const { t } = useTranslation()
  const filtered = records.filter(r => {
    if (!search) return true
    const q = search.toLowerCase()
    return (
      r.lbStr.toLowerCase().includes(q) ||
      r.filename.toLowerCase().includes(q) ||
      r.location.toLowerCase().includes(q) ||
      r.date_str.toLowerCase().includes(q)
    )
  })

  const [deleteRecordConfirm, setDeleteRecordConfirm] = useState<GlobalTorrentRecord | null>(null)

  const handleAddQbt = async (rec: GlobalTorrentRecord) => {
    try {
      const resp = await fetch(`${BASE}/api/qbt/add`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ torrent_id: rec.id }),
      })
      const data = await resp.json()
      onToast(data.ok ? t('collection.toast.addedToQbt') : (data.error || t('collection.toast.qbtAddFailed')), data.ok ? 'ok' : 'bad')
      if (data.ok) onRefetch()
    } catch { onToast(t('collection.toast.qbtRequestFailed'), 'bad') }
  }

  const handleDeleteRecord = async (rec: GlobalTorrentRecord) => {
    setDeleteRecordConfirm(null)
    try {
      const resp = await fetch(`${BASE}/api/torrent/${rec.id}`, { method: 'DELETE' })
      const data = await resp.json()
      onToast(data.ok ? t('collection.toast.torrentRecordDeleted') : (data.error || t('collection.toast.deleteFailed')), data.ok ? 'ok' : 'bad')
      if (data.ok) onRefetch()
    } catch { onToast(t('collection.toast.deleteFailed'), 'bad') }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>
      <div style={{
        display: 'flex', alignItems: 'center', gap: 8,
        padding: '8px 12px', borderBottom: '1px solid var(--lbb-border)', flexShrink: 0,
      }}>
        <span style={{ fontSize: 'var(--lbb-fs-12-5)', color: 'var(--lbb-fg2)', fontWeight: 600 }}>
          {t('collection.globalTorrent.count', { count: filtered.length })}
        </span>
        <div style={{ flex: 1 }} />
        <Input
          icon="filter"
          placeholder={t('collection.globalTorrent.filter')}
          size="sm"
          value={search}
          onChange={e => onSearch(e.target.value)}
          style={{ width: 220 }}
        />
      </div>
      <div style={{ flex: 1, overflow: 'auto', minHeight: 0 }}>
        <TableShell stickyHeader>
          <colgroup>
            <col style={{ width: 3 }} />
            <col style={{ width: 100 }} />
            <col style={{ width: 110 }} />
            <col style={{ width: 220 }} />
            <col />
            <col style={{ width: 110 }} />
            <col style={{ width: 160 }} />
          </colgroup>
          <thead>
            <tr>
              <TH />
              <TH>{t('collection.globalTorrent.colCreated')}</TH>
              <TH>LB#</TH>
              <TH>{t('collection.globalForum.colShowDate')}</TH>
              <TH>Filename</TH>
              <TH align="center">{t('collection.globalTorrent.colStatus')}</TH>
              <TH>Actions</TH>
            </tr>
          </thead>
          <tbody>
            {filtered.map(r => (
              <TR key={r.id}>
                <TD mono dim>{r.created_at || '—'}</TD>
                <TD mono style={{ color: 'var(--lbb-accent-mid)', fontWeight: 600 }}>{r.lbStr}</TD>
                <TD dim>{[r.date_str, r.location].filter(Boolean).join(' · ') || '—'}</TD>
                <TD mono>{r.filename || '—'}</TD>
                <TD align="center">
                  <div style={{ display: 'flex', alignItems: 'center', gap: 4, justifyContent: 'center' }}>
                    <span
                      title={`Source folder: ${r.source_folder_exists ? 'exists' : r.source_folder ? 'missing' : 'none'}`}
                      style={{
                        width: 7, height: 7, borderRadius: '50%', flexShrink: 0,
                        background: r.source_folder_exists ? 'var(--lbb-ok-fg)' : r.source_folder ? 'var(--lbb-bad-fg)' : 'var(--lbb-border2)',
                      }}
                    />
                    <span
                      title={`Torrent file: ${r.torrent_file_exists ? 'exists' : r.torrent_path ? 'missing' : 'none'}`}
                      style={{
                        width: 7, height: 7, borderRadius: '50%', flexShrink: 0,
                        background: r.torrent_file_exists ? 'var(--lbb-ok-fg)' : r.torrent_path ? 'var(--lbb-bad-fg)' : 'var(--lbb-border2)',
                      }}
                    />
                    <Pill tone={r.added_to_qbt ? 'info' : 'mute'} soft>
                      {r.added_to_qbt ? t('collection.detail.inQbt') : t('collection.detail.local')}
                    </Pill>
                  </div>
                </TD>
                <TD>
                  <div style={{ display: 'flex', gap: 4 }}>
                    {!r.added_to_qbt && (
                      <Button variant="ghost" size="sm" onClick={() => handleAddQbt(r)}>
                        {t('collection.globalTorrent.addQbt')}
                      </Button>
                    )}
                    <Button variant="ghost" size="sm" onClick={() => onGoToLb(r.lb_number, r.lbStr)}>
                      {t('collection.globalTorrent.goToLb')}
                    </Button>
                    <Button variant="danger" size="sm" disabled={r.added_to_qbt} onClick={() => setDeleteRecordConfirm(r)}>
                      {t('collection.detail.delRecord')}
                    </Button>
                  </div>
                </TD>
              </TR>
            ))}
          </tbody>
        </TableShell>
        {filtered.length === 0 && (
          <div style={{
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            height: '60%', fontSize: 'var(--lbb-fs-13)', color: 'var(--lbb-fg3)',
          }}>
            {records.length === 0 ? t('collection.detail.noTorrents') : t('collection.globalForum.noResultsMatch')}
          </div>
        )}
      </div>
      {deleteRecordConfirm && (
        <ConfirmDialog
          title={t('collection.confirmDelete.recordTitle')}
          body={t('collection.confirmDelete.recordBody')}
          onConfirm={() => handleDeleteRecord(deleteRecordConfirm)}
          onCancel={() => setDeleteRecordConfirm(null)}
        />
      )}
    </div>
  )
}

// ── Main screen ───────────────────────────────────────────────────────────────

export function ScreenCollection(): React.JSX.Element {
  const { t } = useTranslation()
  const [rows, setRows]               = useState<CollectionRow[]>([])
  const [filter, setFilter]           = useState<FilterKey>('all')
  const [notOwned, setNotOwned]       = useState(false)
  const [categoryFilter, setCategoryFilter] = useState<Set<string>>(new Set())
  const [search, setSearch]           = useState('')
  const [selectedId, setSelectedId]   = useState<string | null>(null)
  const [checkedIds, setCheckedIds]   = useState<Set<string>>(new Set())
  const [historyTab, setHistoryTab]   = useState<HistoryTab>('torrents')
  const [years, setYears]             = useState<number[]>([])
  const [yearFilter, setYearFilter]   = useState<string | null>(null)
  const [yearsOpen, setYearsOpen]     = useState(false)
  // A14: two independent filters — copy-level (my_collection.xref > 0) and
  // entry-level (this LB has alternate filesets documented at all). Never
  // conflated — see docs/XREF_SEMANTICS.md.
  const [xrefCopiesOnly, setXrefCopiesOnly]     = useState(false)
  const [altFilesetsOnly, setAltFilesetsOnly]   = useState(false)
  const [toast, setToast]             = useState<{ msg: string; tone: ToastTone; detail?: string } | null>(null)
  const [confirm, setConfirm]         = useState<{ title: string; body: string; onConfirm: () => void } | null>(null)
  const [addModal, setAddModal]       = useState<{ paths: string[] } | null>(null)
  const [forumModal, setForumModal]   = useState<{ lb: number; subject: string; body: string } | null>(null)
  const [forumListModalOpen, setForumListModalOpen] = useState(false)
  const [removeProgress, setRemoveProgress]   = useState<{ done: number; total: number } | null>(null)
  const [torrentProgress, setTorrentProgress] = useState<{ done: number; total: number; label: string } | null>(null)
  const [ctxMenu, setCtxMenu]               = useState<CtxMenuState | null>(null)
  const [personalModal, setPersonalModal]   = useState<{ lb: string; lbNumber: number } | null>(null)
  const [folderEdit, setFolderEdit]         = useState<{ mode: 'reassign' | 'rename'; row: CollectionRow } | null>(null)
  const [columnPickerOpen, setColumnPickerOpen] = useState(false)
  const [exportExtraCols, setExportExtraCols] = useState<Set<ExportExtraCol>>(new Set())
  const [personalSaveVer, setPersonalSaveVer] = useState(0)
  const [scanPreviewModal, setScanPreviewModal] = useState<{ entries: ScanEntry[]; skipped: number } | null>(null)
  const [missingLbRows, setMissingLbRows]   = useState<MissingLbRow[]>([])
  const [missingSelectedId, setMissingSelectedId] = useState<number | null>(null)
  const [rawForumPosts,   setRawForumPosts]   = useState<GlobalForumPost[]>([])
  const [rawTorrentRecs,  setRawTorrentRecs]  = useState<GlobalTorrentRecord[]>([])
  const [duplicateGroups,  setDuplicateGroups]  = useState<DuplicateGroup[]>([])
  const [dupExpanded,      setDupExpanded]      = useState<Set<string>>(new Set())
  const [wishEditId,       setWishEditId]       = useState<string | null>(null)
  const [wishEditPriority, setWishEditPriority] = useState<number>(3)
  const [wishEditNotes,    setWishEditNotes]    = useState<string>('')
  const [globalForumSearch,   setGlobalForumSearch]   = useState('')
  const [globalTorrentSearch, setGlobalTorrentSearch] = useState('')
  const [sortCol, setSortCol]   = useState<string | null>(null)
  const [sortDir, setSortDir]   = useState<'asc' | 'desc'>('asc')

  const [colWidths,   setColWidths]   = useState<Record<ColKey, number>>(DEFAULT_COL_WIDTHS)
  const [lbColWidth,  setLbColWidth]  = useState(100)
  const [visibleCols, setVisibleCols] = useState<Set<ColKey>>(loadColsFromLS)
  const [colsOpen,    setColsOpen]    = useState(false)

  const tableParentRef = useRef<HTMLDivElement>(null)
  const yearsDropRef   = useRef<HTMLDivElement>(null)
  const colsDropRef    = useRef<HTMLDivElement>(null)

  const navigate                    = useNavigate()
  const addPendingSpectro            = useSpectrogramStore(s => s.addPending)
  const addToFolderQueue             = useFolderQueueStore(s => s.addFolders)
  const queryClient = useQueryClient()
  const refetch    = useCallback(
    () => queryClient.invalidateQueries({ queryKey: ['collection-prefetch'] }),
    [queryClient]
  )
  const showToast  = useCallback(
    (msg: string, tone: ToastTone, detail?: string) => setToast({ msg, tone, detail }), [])

  // ── Data loading ───────────────────────────────────────────────────────────

  const { data: prefetch } = useQuery({
    queryKey: ['collection-prefetch'],
    queryFn: () => getJson(`/api/collection/prefetch`),
    staleTime: Infinity,
  })

  // The prefetch omits `description` (it would repeat ~26 MB of the catalog);
  // join it from the same catalog query the Library screen uses.
  const { data: catalog } = useQuery({
    queryKey: ['library-catalog'],
    queryFn: () => getJson(`/api/search`),
    staleTime: Infinity,
  })
  const descByLb = useMemo(() => {
    const m = new Map<number, string>()
    if (Array.isArray(catalog)) {
      for (const e of catalog as any[]) m.set(e.lb_number, e.description ?? '')
    }
    return m
  }, [catalog])

  useEffect(() => {
    if (!prefetch) return

    const STATUS_MAP: Record<string, CollectionStatus> = {
      public: 'Public', private: 'Private', missing: 'Missing',
    }

    if (Array.isArray(prefetch.years)) {
      setYears((prefetch.years as number[]).sort((a, b) => b - a))
    }

    const xrefSetLocal = new Set<number>(
      Array.isArray(prefetch.xref_lb_numbers) ? (prefetch.xref_lb_numbers as number[]) : []
    )

    if (!Array.isArray(prefetch.collection)) {
      setRows(SAMPLE_DATA)
      return
    }

    const wishlistMap = new Map<number, { priority: number | null; notes: string; added_at: string }>(
      Array.isArray(prefetch.wishlist)
        ? prefetch.wishlist.map((w: any) => [
            w.lb_number as number,
            { priority: w.priority ?? null, notes: w.notes ?? '', added_at: (w.added_at ?? '').slice(0, 10) },
          ])
        : []
    )
    const wishlistSet = new Set<number>(wishlistMap.keys())

    const dupSet = new Set<number>()
    if (Array.isArray(prefetch.duplicates)) {
      for (const group of prefetch.duplicates) {
        if (Array.isArray(group.owned) && group.owned.length > 1) {
          for (const o of group.owned) dupSet.add(o.lb_number as number)
        }
      }
    }

    const forumByLb: Record<number, any[]> = {}
    if (Array.isArray(prefetch.forum_posts)) {
      for (const p of prefetch.forum_posts) {
        ;(forumByLb[p.lb_number] ??= []).push(p)
      }
    }

    const torrentByLb: Record<number, any[]> = {}
    if (Array.isArray(prefetch.torrents)) {
      for (const t of prefetch.torrents) {
        ;(torrentByLb[t.lb_number] ??= []).push(t)
      }
      setRawTorrentRecs((prefetch.torrents as any[]).map((t: any) => ({
        id: t.id,
        lb_number: t.lb_number,
        lbStr: `LB-${String(t.lb_number).padStart(5, '0')}`,
        filename: t.torrent_path ? (t.torrent_path as string).split('/').pop() ?? '' : '',
        source_folder: t.source_folder ?? '',
        torrent_path: t.torrent_path ?? '',
        created_at: (t.created_at ?? '').slice(0, 10),
        added_to_qbt: !!t.added_to_qbt,
        source_folder_exists: !!t.source_folder_exists,
        torrent_file_exists: !!t.torrent_file_exists,
        date_str: t.date_str ?? '',
        location: t.location ?? '',
      })))
    }

    if (Array.isArray(prefetch.forum_posts)) {
      setRawForumPosts((prefetch.forum_posts as any[]).map((p: any) => ({
        id: p.id,
        lb_number: p.lb_number,
        lbStr: `LB-${String(p.lb_number).padStart(5, '0')}`,
        subject: p.subject ?? '',
        topic_url: p.topic_url ?? '',
        posted_at: (p.posted_at ?? '').slice(0, 10),
        date_str: p.date_str ?? '',
        location: p.location ?? '',
      })))
    }

    const merged: CollectionRow[] = (prefetch.collection as any[]).map((c: any) => {
      const lb: number = c.lb_number
      return {
        lbNumber:    `LB-${String(lb).padStart(5, '0')}`,
        lbNumberInt: lb,
        // An LB without a web page is "missing" on the site; a copy filed with the
        // private recordings is one of them.
        status:      c.lb_status === 'missing' && c.in_private_folder
          ? 'Private' : STATUS_MAP[c.lb_status] ?? 'New',
        date:        c.date_str ?? '',
        location:    c.location ?? '',
        folder:      c.folder_name ?? '',
        diskPath:    c.disk_path ?? '',
        notes:       c.notes ?? '',
        confirmed:   c.confirmed_at ?? '',
        title:       descByLb.get(lb) ?? '',
        discs:       parseInt(c.cdr ?? '0') || 0,
        size:        '',
        rating:           c.rating ?? '',
        wishlist:         wishlistSet.has(lb),
        wishlistPriority: wishlistMap.get(lb)?.priority ?? null,
        wishlistNotes:    wishlistMap.get(lb)?.notes ?? '',
        wishlistAddedAt:  wishlistMap.get(lb)?.added_at ?? '',
        isDuplicate: dupSet.has(lb),
        xref:            typeof c.xref === 'number' ? c.xref : 0,
        hasAltFilesets:  xrefSetLocal.has(lb),
        linkedLbs:   Array.isArray(c.linked_lbs) ? (c.linked_lbs as number[]) : [],
        category:    (c.lb_category as string | null) ?? null,
        routeStatus:        (c.route_status as RouteStatus) ?? 'no_route',
        routeActualMount:   (c.route_actual_mount as string | null) ?? null,
        routeExpectedMount: (c.route_expected_mount as string | null) ?? null,
        historyTorrents: (torrentByLb[lb] ?? []).map((t: any) => ({
          date:     (t.created_at ?? '').slice(0, 10),
          filename: t.torrent_path ? (t.torrent_path as string).split('/').pop() ?? '' : '',
          kind:     t.added_to_qbt ? 'In qBt' : 'Local',
        })),
        historyForum: (forumByLb[lb] ?? []).map((p: any) => ({
          date:     (p.posted_at ?? '').slice(0, 10),
          filename: p.subject ?? '',
          kind:     'Local',
        })),
      }
    })

    setRows(merged)
    setMissingLbRows(Array.isArray(prefetch.missing) ? prefetch.missing : [])
    const withDesc = (o: any) => ({ ...o, description: descByLb.get(o.lb_number) ?? '' })
    setDuplicateGroups(Array.isArray(prefetch.duplicates)
      ? (prefetch.duplicates as DuplicateGroup[]).map(g => ({
          ...g, owned: g.owned.map(withDesc), unowned: g.unowned.map(withDesc),
        }))
      : [])
  }, [prefetch, descByLb])

  // ── Close year dropdown on outside click ───────────────────────────────────

  useEffect(() => {
    if (!yearsOpen) return
    const handler = (e: MouseEvent) => {
      if (yearsDropRef.current && !yearsDropRef.current.contains(e.target as Node)) {
        setYearsOpen(false)
      }
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [yearsOpen])

  useEffect(() => {
    if (!colsOpen) return
    const h = (e: MouseEvent) => { if (!colsDropRef.current?.contains(e.target as Node)) setColsOpen(false) }
    document.addEventListener('mousedown', h)
    return () => document.removeEventListener('mousedown', h)
  }, [colsOpen])

  useEffect(() => {
    try { localStorage.setItem(LS_COLS_KEY, JSON.stringify([...visibleCols])) } catch {}
  }, [visibleCols])

  // ── Derived state ──────────────────────────────────────────────────────────

  const categoryCounts = React.useMemo(() => {
    const c: Record<string, number> = {}
    for (const r of rows) {
      const cat = r.category && r.category !== 'unknown' ? r.category : null
      if (cat) c[cat] = (c[cat] ?? 0) + 1
    }
    return c
  }, [rows])

  const filteredMissingRows = React.useMemo(() => {
    if (filter === 'public')  return missingLbRows.filter(r => r.lb_status === 'public')
    if (filter === 'private') return missingLbRows.filter(r => r.lb_status === 'private')
    return missingLbRows
  }, [missingLbRows, filter])

  const counts = {
    all:         rows.length,
    public:      rows.filter(r => r.status === 'Public').length,
    private:     rows.filter(r => r.status === 'Private').length,
    missing:     rows.filter(r => r.status === 'Missing').length,
    wishlist:    rows.filter(r => r.wishlist).length,
    duplicates:  rows.filter(r => r.isDuplicate).length,
    forum:       rows.filter(r => r.historyForum.length > 0).length,
    torrent:     rows.filter(r => r.historyTorrents.length > 0).length,
    unconfirmed: rows.filter(r => !r.confirmed).length,
    misrouted:   rows.filter(isMisrouted).length,
    not_owned:      filteredMissingRows.length,
    forum_global:   rawForumPosts.length,
    torrent_global: rawTorrentRecs.length,
  }

  const confirmedCount     = rows.filter(r => r.confirmed).length

  const filteredRows = rows.filter(r => {
    switch (filter) {
      case 'public':      if (r.status !== 'Public')  return false; break
      case 'private':     if (r.status !== 'Private') return false; break
      case 'missing':     if (r.status !== 'Missing') return false; break
      case 'wishlist':    if (!r.wishlist) return false; break
      case 'duplicates':  if (!r.isDuplicate) return false; break
      case 'forum':       if (r.historyForum.length === 0) return false; break
      case 'torrent':     if (r.historyTorrents.length === 0) return false; break
      case 'unconfirmed': if (r.confirmed) return false; break
      case 'misrouted':   if (!isMisrouted(r)) return false; break
    }
    if (yearFilter !== null) {
      const y = extractYear(r.date)
      if (y === null || String(y) !== yearFilter) return false
    }
    if (xrefCopiesOnly  && !(r.xref > 0)) return false
    if (altFilesetsOnly && !r.hasAltFilesets) return false
    if (categoryFilter.size > 0 && !categoryFilter.has(r.category ?? '')) return false
    if (search) {
      const q = search.toLowerCase()
      if (
        !r.lbNumber.toLowerCase().includes(q) &&
        !r.location.toLowerCase().includes(q) &&
        !r.folder.toLowerCase().includes(q) &&
        !r.date.includes(q) &&
        !r.diskPath.toLowerCase().includes(q)
      ) return false
    }
    return true
  })

  const selectedRow = selectedId ? (filteredRows.find(r => r.lbNumber === selectedId) ?? null) : null

  // ── Shared detail panel ─────────────────────────────────────────────────────
  // Same RecordingDetailPanel the Library screen mounts, fed by the same shared
  // action bag and side-data maps. The catalog row is preferred (it carries
  // source/description/picks/taper badges the collection payload lacks); the
  // collection row is the fallback so a copy missing from the catalog still
  // renders. Collection-only management rides an extra tab.
  const libraryRows = useLibraryRows()
  const libRowByLb = useMemo(() => {
    const m = new Map<number, DetailRow>()
    for (const r of libraryRows) m.set(r.lbNumber, r)
    return m
  }, [libraryRows])
  const libActions = useLibraryActions()
  const panelHistory = useLibraryHistoryMap()
  const panelAttachCounts = useAttachCountMap()
  const { width: detailWidth, startResize: startDetailResize } = useResizableWidth('lbb_collection_detail_width', 380)

  const detailRow = useMemo<DetailRow | null>(() => {
    if (!selectedRow) return null
    return libRowByLb.get(selectedRow.lbNumberInt) ?? {
      lbNumber: selectedRow.lbNumberInt,
      lb: selectedRow.lbNumber,
      owned: true,
      wish: selectedRow.wishlist,
      path: selectedRow.diskPath,
      date: selectedRow.date,
      loc: selectedRow.location,
      desc: selectedRow.notes || selectedRow.title,
      rating: selectedRow.rating,
      src: null,
      status: selectedRow.status,
      folder: selectedRow.folder,
      conf: selectedRow.confirmed,
      dup: selectedRow.isDuplicate,
      xref: selectedRow.hasAltFilesets,
    }
  }, [selectedRow, libRowByLb])

  // Not-in-collection rows feed the same panel. The catalog row is preferred;
  // the missing-LB payload is the fallback so an LB absent from the catalog
  // still opens. `owned: false` is what makes the action set collapse to the
  // acquire actions (open / copy LB# / wishlist).
  const missingDetailRow = useMemo<DetailRow | null>(() => {
    if (missingSelectedId == null) return null
    // Scoped to the visible rows so a public/private flip drops a selection
    // that scrolled out of the list.
    const r = filteredMissingRows.find(m => m.lb_number === missingSelectedId)
    if (!r) return null
    const cat = libRowByLb.get(missingSelectedId)
    if (cat) return cat
    return {
      lbNumber: r.lb_number,
      lb: `LB-${String(r.lb_number).padStart(5, '0')}`,
      owned: false,
      wish: false,
      path: '',
      date: r.date_str,
      loc: r.location,
      desc: r.description,
      rating: r.rating,
      src: null,
      status: r.lb_status,
      folder: '',
      conf: '',
      dup: false,
      xref: false,
    }
  }, [missingSelectedId, libRowByLb, filteredMissingRows])

  const extraTabs = useMemo<PanelTab[]>(() => [{ id: 'collection', label: t('collection.detail.tabCollection') }], [t])

  const handleSort = useCallback((col: string) => {
    setSortCol(prev => {
      if (prev === col) { setSortDir(d => d === 'asc' ? 'desc' : 'asc'); return col }
      setSortDir('asc')
      return col
    })
  }, [])

  const startColResize = useCallback((key: ColKey | 'lb', startX: number, startWidth: number) => {
    const onMove = (e: MouseEvent) => {
      const newW = Math.max(40, startWidth + e.clientX - startX)
      if (key === 'lb') setLbColWidth(newW)
      else setColWidths(ws => ({ ...ws, [key]: newW }))
    }
    const onUp = () => {
      document.removeEventListener('mousemove', onMove)
      document.removeEventListener('mouseup', onUp)
    }
    document.addEventListener('mousemove', onMove)
    document.addEventListener('mouseup', onUp)
  }, [])

  const toggleCol = useCallback((col: ColKey) =>
    setVisibleCols(prev => { const n = new Set(prev); n.has(col) ? n.delete(col) : n.add(col); return n }), [])

  const sortedFilteredRows = React.useMemo(() => {
    if (!sortCol) return filteredRows
    return [...filteredRows].sort((a, b) => {
      let va: string | number = ''
      let vb: string | number = ''
      if (sortCol === 'lb')        { va = a.lbNumberInt;  vb = b.lbNumberInt }
      else if (sortCol === 'status')    { va = a.status;       vb = b.status }
      else if (sortCol === 'date')      { va = a.date;         vb = b.date }
      else if (sortCol === 'location')  { va = a.location;     vb = b.location }
      else if (sortCol === 'folder')    { va = a.folder;       vb = b.folder }
      else if (sortCol === 'diskPath')  { va = a.diskPath;     vb = b.diskPath }
      else if (sortCol === 'confirmed') { va = a.confirmed;    vb = b.confirmed }
      const cmp = typeof va === 'number'
        ? va - (vb as number)
        : String(va).localeCompare(String(vb))
      return sortDir === 'asc' ? cmp : -cmp
    })
  }, [filteredRows, sortCol, sortDir])

  const virtualizer = useVirtualizer({
    count: sortedFilteredRows.length,
    getScrollElement: () => tableParentRef.current,
    estimateSize: () => 36,
    overscan: 12,
  })

  // ── Checkbox helpers ───────────────────────────────────────────────────────

  const toggleCheck = (id: string, checked: boolean) => {
    setCheckedIds(prev => {
      const next = new Set(prev)
      if (checked) next.add(id)
      else next.delete(id)
      return next
    })
  }

  const allChecked = filteredRows.length > 0 && filteredRows.every(r => checkedIds.has(r.lbNumber))
  const toggleAll = () => {
    if (allChecked) {
      setCheckedIds(prev => {
        const next = new Set(prev)
        filteredRows.forEach(r => next.delete(r.lbNumber))
        return next
      })
    } else {
      setCheckedIds(prev => {
        const next = new Set(prev)
        filteredRows.forEach(r => next.add(r.lbNumber))
        return next
      })
    }
  }

  // ── Action helpers ─────────────────────────────────────────────────────────

  // Rows targeted by bulk actions: checked rows first, fall back to selected row
  const getTargetRows = useCallback((): CollectionRow[] => {
    if (checkedIds.size > 0) return rows.filter(r => checkedIds.has(r.lbNumber))
    const sel = rows.find(r => r.lbNumber === selectedId)
    return sel ? [sel] : []
  }, [rows, checkedIds, selectedId])

  // ── Handlers ───────────────────────────────────────────────────────────────

  const handleExportHtml = async (extraCols: ExportExtraCol[] = []) => {
    try {
      const cols = [...EXPORT_BASE_COLS, ...extraCols].join(',')
      const lbParam = filteredRows.length < rows.length
        ? `&lb_numbers=${filteredRows.map(r => r.lbNumberInt).join(',')}`
        : ''
      const resp = await fetch(`${BASE}/api/collection/export/html?cols=${cols}${lbParam}`)
      const blob = await resp.blob()
      blobDownload(blob, 'collection.html')
    } catch { showToast('HTML export failed', 'bad') }
  }

  const handleExportM3u = async () => {
    try {
      const resp = await fetch(`${BASE}/api/collection/export/m3u`)
      const blob = await resp.blob()
      blobDownload(blob, 'collection.m3u')
    } catch { showToast('M3U export failed', 'bad') }
  }

  const handleBatchCreateTorrent = async () => {
    const targets = getTargetRows().filter(r => r.diskPath)
    if (!targets.length) { showToast('Select rows with a disk path first', 'info'); return }
    let ok = 0; let fail = 0
    setTorrentProgress({ done: 0, total: targets.length, label: 'Creating torrents' })
    for (let i = 0; i < targets.length; i++) {
      const r = targets[i]
      try {
        const resp = await fetch(`${BASE}/api/torrent/create`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lb_number: r.lbNumberInt, source_folder: r.diskPath }),
        })
        const data = await resp.json()
        if (data.ok) ok++; else fail++
      } catch { fail++ }
      setTorrentProgress({ done: i + 1, total: targets.length, label: 'Creating torrents' })
    }
    setTorrentProgress(null)
    showToast(
      `${ok} torrent${ok !== 1 ? 's' : ''} created${fail > 0 ? `, ${fail} failed` : ''}`,
      ok > 0 ? 'ok' : 'bad'
    )
    refetch()
  }

  const handleBatchAddToQbt = async () => {
    const lbs = getTargetRows().map(r => r.lbNumberInt)
    if (!lbs.length) { showToast('Select rows first', 'info'); return }
    setTorrentProgress({ done: 0, total: lbs.length, label: 'Sending to qBittorrent' })
    try {
      const resp = await fetch(`${BASE}/api/qbt/add`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ lb_numbers: lbs }),
      })
      const data = await resp.json()
      setTorrentProgress({ done: lbs.length, total: lbs.length, label: 'Sending to qBittorrent' })
      const s = qbtAddSummary(data, lbs.length, t)
      showToast(s.msg, s.tone)
    } catch {
      showToast('qBittorrent request failed', 'bad')
    } finally {
      setTorrentProgress(null)
    }
  }

  const handleRemoveChecked = () => {
    const targets = getTargetRows()
    if (!targets.length) { showToast('Select rows first', 'info'); return }
    setConfirm({
      title: 'Remove from collection',
      body: `Remove ${targets.length} item${targets.length !== 1 ? 's' : ''} from your collection? Files on disk will not be deleted.`,
      onConfirm: async () => {
        setConfirm(null)
        setRemoveProgress({ done: 0, total: targets.length })
        let ok = 0; let fail = 0
        for (let i = 0; i < targets.length; i++) {
          try {
            await fetch(`${BASE}/api/collection/${targets[i].lbNumberInt}`, { method: 'DELETE' })
            ok++
          } catch { fail++ }
          setRemoveProgress({ done: i + 1, total: targets.length })
        }
        setRemoveProgress(null)
        showToast(
          `Removed ${ok}${fail > 0 ? `, ${fail} failed` : ''}`,
          ok > 0 ? 'ok' : 'bad'
        )
        setCheckedIds(new Set())
        setSelectedId(null)
        refetch()
      },
    })
  }

  const handleAddSingleFolder = async () => {
    const paths = await window.api.pickFolders()
    if (!paths.length) return
    setAddModal({ paths })
  }

  const _runScanLb = async (recursive: boolean) => {
    const dir = await window.api.pickDir()
    if (!dir) return
    try {
      const resp = await fetch(`${BASE}/api/pipeline/scan-dir`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ root: dir, recursive }),
      })
      const data = await resp.json() as { entries?: ScanEntry[]; skipped?: number; error?: string }
      if (data.entries?.length) {
        setScanPreviewModal({ entries: data.entries, skipped: data.skipped ?? 0 })
      } else {
        const skippedMsg = (data.skipped ?? 0) > 0 ? ` (${data.skipped} folders skipped — no LB#)` : ''
        showToast(`No LB-numbered folders found${skippedMsg}`, 'info')
      }
    } catch { showToast('Scan failed', 'bad') }
  }

  const handleScanDir  = () => _runScanLb(false)
  const handleScanTree = () => _runScanLb(true)

  const handleUpdateLocation = async () => {
    const targets = getTargetRows()
    if (!targets.length) { showToast('Select rows first', 'info'); return }

    if (targets.length === 1) {
      // Single-row: pick the exact folder, validate name
      const target = targets[0]
      const dir = await window.api.pickDir()
      if (!dir) return
      const folderName = dir.replace(/\/+$/, '').split('/').pop() || dir
      // Cross-check folder name against standard
      try {
        const stdResp = await fetch(`${BASE}/api/folder_naming/standard/${target.lbNumberInt}`)
        if (stdResp.ok) {
          const stdData = await stdResp.json()
          const stdName: string = stdData.standard_name ?? ''
          if (stdName && folderName !== stdName) {
            showToast(`Name mismatch — expected: ${stdName}`, 'info')
          }
        }
      } catch { /* non-blocking */ }
      try {
        await fetch(`${BASE}/api/collection/${target.lbNumberInt}`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ disk_path: dir, folder_name: folderName }),
        })
        showToast(`Updated location for ${target.lbNumber}`, 'ok')
        refetch()
      } catch { showToast('Update failed', 'bad') }
    } else {
      // Multi-row: pick a parent dir and scan for LB-XXXXX subfolders
      const parentDir = await window.api.pickDir()
      if (!parentDir) return
      let ok = 0; let skip = 0
      setTorrentProgress({ done: 0, total: targets.length, label: 'Updating locations' })
      for (let i = 0; i < targets.length; i++) {
        const t = targets[i]
        // Ask backend to find matching subfolder
        try {
          const scanResp = await fetch(`${BASE}/api/pipeline/scan-dir`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ root: parentDir, recursive: false }),
          })
          const scanData = await scanResp.json()
          const entries: { lb_number: number; folder: string; path: string }[] = scanData.entries ?? []
          const match = entries.find(e => e.lb_number === t.lbNumberInt)
          if (match) {
            // Validate folder name
            try {
              const stdResp = await fetch(`${BASE}/api/folder_naming/standard/${t.lbNumberInt}`)
              if (stdResp.ok) {
                const stdData = await stdResp.json()
                const stdName: string = stdData.standard_name ?? ''
                const actualName = match.folder
                if (stdName && actualName !== stdName) {
                  showToast(`${t.lbNumber}: name mismatch — expected ${stdName}`, 'info')
                }
              }
            } catch { /* non-blocking */ }
            await fetch(`${BASE}/api/collection/${t.lbNumberInt}`, {
              method: 'PATCH',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ disk_path: match.path, folder_name: match.folder }),
            })
            ok++
          } else {
            skip++
          }
        } catch { skip++ }
        setTorrentProgress({ done: i + 1, total: targets.length, label: 'Updating locations' })
      }
      setTorrentProgress(null)
      showToast(
        `Updated ${ok}${skip > 0 ? `, ${skip} not found` : ''}`,
        ok > 0 ? 'ok' : 'info'
      )
      if (ok > 0) refetch()
    }
  }

  const handleRegenTorrent = useCallback(async (lb: number, diskPath: string) => {
    if (!diskPath) { showToast('No disk path for this entry', 'info'); return }
    try {
      const resp = await fetch(`${BASE}/api/torrent/create`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ lb_number: lb, source_folder: diskPath }),
      })
      const data = await resp.json()
      showToast(
        data.ok ? `Torrent regenerated: ${data.name ?? ''}` : (data.error || 'Torrent failed'),
        data.ok ? 'ok' : 'bad'
      )
      if (data.ok) refetch()
    } catch { showToast('Torrent creation failed', 'bad') }
  }, [showToast, refetch])

  const handlePostForum = useCallback(async (lb: number) => {
    try {
      const resp = await fetch(`${BASE}/api/entry/${lb}/preview_forum`)
      const data = await resp.json()
      setForumModal({ lb, subject: data.subject ?? '', body: data.body ?? '' })
    } catch { showToast(t('collection.toast.couldNotLoadForumPreview'), 'bad') }
  }, [showToast])

  // The topic URL is copied AND parked in a sticky toast (`detail`): the copy can
  // lose a race with a focus change, and a link that vanishes after 3.5s is a link
  // the curator has to go hunt for on the board again.
  const handleForumPosted = useCallback((topicUrl: string) => {
    if (!topicUrl) {
      showToast(t('collection.toast.postedToForum'), 'ok')
    } else {
      void copyText(topicUrl).then(copied => {
        showToast(copied ? t('collection.toast.postedCopied') : t('collection.toast.postedNotCopied'),
                  'ok', topicUrl)
      })
    }
    refetch()
  }, [showToast, refetch, t])

  const handleWishlistUpdate = useCallback(async (lb: number, priority: number, notes: string) => {
    try {
      await fetch(`${BASE}/api/wishlist/${lb}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ priority, notes }),
      })
      refetch()
      setWishEditId(null)
    } catch { showToast('Wishlist update failed', 'bad') }
  }, [refetch, showToast])

  // ── Context menu handlers ──────────────────────────────────────────────────

  const handleCtxOpenFolder = useCallback(async (row: CollectionRow) => {
    if (!row.diskPath) return
    await window.api.openPath(row.diskPath)
  }, [])

  const handleCtxViewLookup = useCallback((row: CollectionRow) => {
    window.open(lbDetailUrl(row.lbNumberInt), '_blank')
  }, [])

  const handleCtxScrape = useCallback(async (row: CollectionRow) => {
    try {
      const resp = await fetch(`${BASE}/api/entry/${row.lbNumberInt}/scrape`, { method: 'POST' })
      const data = await resp.json()
      showToast(
        data.ok !== false ? t('collection.toast.queuedScrape', { lb: row.lbNumber }) : (data.error || t('collection.toast.scrapeFailed')),
        data.ok !== false ? 'ok' : 'bad',
      )
    } catch { showToast(t('collection.toast.scrapeRequestFailed'), 'bad') }
  }, [showToast])

  const handleCtxVlc = useCallback(async (row: CollectionRow) => {
    if (!row.diskPath) return
    try {
      const resp = await fetch(`${BASE}/api/open/vlc`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paths: [row.diskPath] }),
      })
      const data = await resp.json()
      if (!data.ok) showToast(data.error || t('collection.toast.vlcNotFound'), 'bad')
    } catch { showToast(t('collection.toast.vlcRequestFailed'), 'bad') }
  }, [showToast])

  const handleCtxSpectrograms = useCallback(async (row: CollectionRow) => {
    if (!row.diskPath) return
    try {
      const resp = await fetch(`${BASE}/api/spectrogram/generate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ folders: [row.diskPath] }),
      })
      const data = await resp.json()
      if (data.ok) {
        addPendingSpectro([row.diskPath])
        navigate('/spectrograms')
      } else {
        showToast(data.error || t('collection.toast.spectrogramFailed'), 'bad')
      }
    } catch { showToast(t('collection.toast.spectrogramRequestFailed'), 'bad') }
  }, [showToast, addPendingSpectro, navigate])

  // Returns rows to act on from a right-click: all checked rows if the clicked row is checked, else just that row.
  const getCtxRows = useCallback((row: CollectionRow): CollectionRow[] => {
    if (checkedIds.size > 0 && checkedIds.has(row.lbNumber)) {
      return rows.filter(r => checkedIds.has(r.lbNumber))
    }
    return [row]
  }, [checkedIds, rows])

  const handleCtxSendTo = useCallback((row: CollectionRow, route: string) => {
    const targets = getCtxRows(row).filter(r => r.diskPath)
    if (targets.length === 0) return
    addToFolderQueue(targets.map(r => r.diskPath))
    navigate(route)
  }, [getCtxRows, addToFolderQueue, navigate])

  const handleCtxCreateTorrent = useCallback(async (row: CollectionRow) => {
    const targets = getCtxRows(row).filter(r => r.diskPath)
    if (!targets.length) { showToast('No disk path for this entry', 'info'); return }
    let ok = 0; let fail = 0
    setTorrentProgress({ done: 0, total: targets.length, label: 'Creating torrents' })
    for (let i = 0; i < targets.length; i++) {
      const r = targets[i]
      try {
        const resp = await fetch(`${BASE}/api/torrent/create`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lb_number: r.lbNumberInt, source_folder: r.diskPath }),
        })
        const data = await resp.json()
        if (data.ok) ok++; else fail++
      } catch { fail++ }
      setTorrentProgress({ done: i + 1, total: targets.length, label: 'Creating torrents' })
    }
    setTorrentProgress(null)
    showToast(
      `${ok} torrent${ok !== 1 ? 's' : ''} created${fail > 0 ? `, ${fail} failed` : ''}`,
      ok > 0 ? 'ok' : 'bad'
    )
    refetch()
  }, [getCtxRows, showToast, refetch])

  const handleCtxAddToQbt = useCallback(async (row: CollectionRow) => {
    const lbs = getCtxRows(row).map(r => r.lbNumberInt)
    if (!lbs.length) return
    try {
      const resp = await fetch(`${BASE}/api/qbt/add`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ lb_numbers: lbs }),
      })
      const data = await resp.json()
      const s = qbtAddSummary(data, lbs.length, t)
      showToast(s.msg, s.tone)
    } catch { showToast('qBittorrent request failed', 'bad') }
  }, [getCtxRows, showToast, t])

  const runForumBatch = useCallback(async (targets: CollectionRow[]) => {
    let ok = 0; let fail = 0
    const urls: string[] = []
    for (const r of targets) {
      try {
        const previewResp = await fetch(`${BASE}/api/entry/${r.lbNumberInt}/preview_forum`)
        const previewData = await previewResp.json()
        const postResp = await fetch(`${BASE}/api/entry/${r.lbNumberInt}/post_forum`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ subject: previewData.subject ?? '', body: previewData.body ?? '' }),
        })
        const postData = await postResp.json()
        if (postData.ok) { ok++; if (postData.topic_url) urls.push(postData.topic_url) } else fail++
      } catch { fail++ }
    }
    const copied = urls.length > 0 && await copyText(urls.join('\n'))
    const base = `${ok} post${ok !== 1 ? 's' : ''} created${fail > 0 ? `, ${fail} failed` : ''}`
    showToast(
      urls.length === 0 ? base
        : `${base} — ${urls.length} link${urls.length !== 1 ? 's' : ''}${copied ? ' copied to clipboard' : ' (copy failed)'}`,
      ok > 0 ? 'ok' : 'bad',
      urls.length > 0 ? urls.join('\n') : undefined,
    )
    refetch()
  }, [showToast, refetch])

  const handleCtxPostForum = useCallback(async (row: CollectionRow) => {
    const targets = getCtxRows(row)
    if (targets.length === 1) {
      await handlePostForum(targets[0].lbNumberInt)
      return
    }
    setConfirm({
      title: 'Post to forum',
      body: `Post ${targets.length} entries to the forum? Each will be posted using its auto-generated subject and body.`,
      onConfirm: async () => {
        setConfirm(null)
        await runForumBatch(targets)
      },
    })
  }, [getCtxRows, handlePostForum, runForumBatch])

  const handleBatchPostForum = useCallback(async () => {
    const targets = getTargetRows()
    if (!targets.length) { showToast('Select rows first', 'info'); return }
    if (targets.length === 1) {
      await handlePostForum(targets[0].lbNumberInt)
      return
    }
    setConfirm({
      title: 'Post to forum',
      body: `Post ${targets.length} entries to the forum? Each will be posted using its auto-generated subject and body.`,
      onConfirm: async () => {
        setConfirm(null)
        await runForumBatch(targets)
      },
    })
  }, [getTargetRows, handlePostForum, showToast, runForumBatch])


  // ── Missing LB (not-owned) handlers ───────────────────────────────────────

  const handleMissingExportCsv = useCallback(() => {
    const headers = ['LB#', 'LB Status', 'Date', 'Location', 'Rating', 'Description']
    const escape  = (v: string) => `"${String(v ?? '').replace(/"/g, '""')}"`
    const lines   = [
      headers.join(','),
      ...filteredMissingRows.map(r => [
        `LB-${String(r.lb_number).padStart(5, '0')}`,
        r.lb_status ?? '',
        r.date_str   ?? '',
        r.location   ?? '',
        r.rating     ?? '',
        r.description ?? '',
      ].map(escape).join(',')),
    ]
    const blob = new Blob([lines.join('\n')], { type: 'text/csv' })
    const url  = URL.createObjectURL(blob)
    const a    = document.createElement('a')
    a.href     = url
    a.download = 'missing_lbs.csv'
    a.click()
    URL.revokeObjectURL(url)
  }, [filteredMissingRows])

  const handleMissingExportHtml = useCallback(async () => {
    try {
      const lbParam = filteredMissingRows.length < missingLbRows.length
        ? `?lb_numbers=${filteredMissingRows.map(r => r.lb_number).join(',')}`
        : ''
      const resp = await fetch(`${BASE}/api/collection/export/html/missing${lbParam}`)
      const blob = await resp.blob()
      blobDownload(blob, 'missing_lbs.html')
    } catch { showToast('HTML export failed', 'bad') }
  }, [filteredMissingRows, missingLbRows])

  // Right-click on a not-in-collection row gets the shared Library action menu.
  // The row is unowned by definition, so buildRecordingActions yields the
  // acquire set (open on LB / copy LB# / wishlist toggle).
  const openMissingCtxMenu = useCallback((e: React.MouseEvent, row: MissingLbRow) => {
    const lb = `LB-${String(row.lb_number).padStart(5, '0')}`
    const cat = libRowByLb.get(row.lb_number)
    const action = {
      lbNumber: row.lb_number,
      lb,
      owned: false,
      wish: cat?.wish ?? false,
      path: '',
    }
    libActions.openCtxMenu(e, lb, buildRecordingActions(action, [], libActions.actionHandlers, t))
  }, [libRowByLb, libActions, t])

  const handleMissingRowDblClick = useCallback((row: MissingLbRow) => {
    const lb = `LB-${String(row.lb_number).padStart(5, '0')}`
    navigate('/quicklookup', { state: { seed: lb } })
  }, [navigate])

  // ── Render ─────────────────────────────────────────────────────────────────

  const sep = (
    <span style={{ width: 1, height: 16, background: 'var(--lbb-border)', margin: '0 4px', flexShrink: 0 }} />
  )

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>

      {/* ── Heading row ───────────────────────────────────────────────────────── */}
      <div style={{
        display: 'flex', alignItems: 'center', gap: 10,
        padding: '12px 20px', borderBottom: '1px solid var(--lbb-border)', flexShrink: 0,
      }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          <h1 style={{ margin: 0, fontSize: 'var(--lbb-fs-20)', fontWeight: 700, color: 'var(--lbb-fg)', lineHeight: 1.2 }}>
            My Collection
          </h1>
          <span style={{ fontSize: 'var(--lbb-fs-13)', color: 'var(--lbb-fg3)' }}>
            {rows.length.toLocaleString()} items
          </span>
        </div>
        <div style={{ flex: 1 }} />
        {notOwned ? (
          <>
            <Button variant="ghost" size="sm" icon="download" onClick={handleMissingExportHtml}>Export HTML</Button>
            <Button variant="ghost" size="sm" icon="download" onClick={handleMissingExportCsv}>Export CSV</Button>
          </>
        ) : (
          <>
            <Button variant="ghost"     size="sm" icon="download" onClick={() => handleExportHtml([...exportExtraCols])}>Export HTML</Button>
            <Button variant="ghost"     size="sm" onClick={() => setColumnPickerOpen(true)}>{t('collection.columnPicker.button')}</Button>
            <Button variant="ghost"     size="sm" icon="download" onClick={handleExportM3u}>Export M3U</Button>
            <Button variant="secondary" size="sm" onClick={handleBatchPostForum}>Post to forum</Button>
            <Button variant="ghost"     size="sm" onClick={() => setForumListModalOpen(true)}>{t('collection.forumList.button')}</Button>
            <Button variant="secondary" size="sm" onClick={handleBatchCreateTorrent}>Create torrent</Button>
            <Button variant="primary"   size="sm" icon="plus" onClick={handleBatchAddToQbt}>Add to qBittorrent</Button>
          </>
        )}
      </div>

      {/* ── Filter chips row ──────────────────────────────────────────────────── */}
      <div style={{
        display: 'flex', alignItems: 'center', gap: 6,
        padding: '8px 16px', borderBottom: '1px solid var(--lbb-border)',
        flexWrap: 'wrap', flexShrink: 0,
      }}>
        <Chip active={filter === 'all'}        onClick={() => setFilter('all')}        count={counts.all}>All</Chip>
        <Chip active={filter === 'public'}     onClick={() => setFilter('public')}     count={counts.public}>Public</Chip>
        <Chip active={filter === 'private'}    onClick={() => setFilter('private')}    count={counts.private}>Private</Chip>
        <Chip active={filter === 'missing'}    onClick={() => setFilter('missing')}    count={counts.missing}>Missing</Chip>
        <Chip active={filter === 'wishlist'}   onClick={() => setFilter('wishlist')}   count={counts.wishlist}>Wishlist</Chip>
        <Chip active={filter === 'duplicates'} onClick={() => setFilter('duplicates')} count={counts.duplicates}>Duplicates</Chip>
        {counts.misrouted > 0 && (
          <Chip active={filter === 'misrouted'} onClick={() => setFilter('misrouted')} count={counts.misrouted}>Misrouted</Chip>
        )}
        {sep}
        <Chip active={filter === 'forum'}      onClick={() => setFilter('forum')}      count={counts.forum}>Forum history</Chip>
        <Chip active={filter === 'torrent'}    onClick={() => setFilter('torrent')}    count={counts.torrent}>Torrent history</Chip>
        <Chip active={filter === 'forum_global'}   onClick={() => setFilter('forum_global')}   count={counts.forum_global}>All forum posts</Chip>
        <Chip active={filter === 'torrent_global'} onClick={() => setFilter('torrent_global')} count={counts.torrent_global}>All torrents</Chip>
        {sep}
        <Chip active={notOwned} onClick={() => setNotOwned(v => !v)} count={counts.not_owned}>Not in collection</Chip>
        {sep}
        {Object.entries(categoryCounts).sort((a, b) => b[1] - a[1]).map(([cat, count]) => (
          <Chip key={cat} active={categoryFilter.has(cat)}
            onClick={() => setCategoryFilter(prev => {
              const next = new Set(prev)
              next.has(cat) ? next.delete(cat) : next.add(cat)
              return next
            })}
            count={count}
          >
            {cat.charAt(0).toUpperCase() + cat.slice(1)}
          </Chip>
        ))}
        <div style={{ flex: 1 }} />
        <Input
          icon="filter"
          placeholder="Filter collection…"
          size="sm"
          value={search}
          onChange={e => setSearch(e.target.value)}
          style={{ width: 240 }}
        />

        {/* Year dropdown */}
        <div ref={yearsDropRef} style={{ position: 'relative' }}>
          <Button
            variant="ghost" size="sm" iconRight="chevDown"
            onClick={() => setYearsOpen(v => !v)}
          >
            {yearFilter ?? 'All years'}
          </Button>
          {yearsOpen && (
            <div style={{
              position: 'absolute', top: 'calc(100% + 4px)', right: 0, zIndex: 100,
              background: 'var(--lbb-surface)', border: '1px solid var(--lbb-border)',
              borderRadius: 8, padding: 4,
              minWidth: 110, maxHeight: 280, overflowY: 'auto',
              boxShadow: '0 4px 16px rgba(0,0,0,0.15)',
            }}>
              {[null, ...years].map(y => (
                <button
                  key={y ?? 'all'}
                  onClick={() => { setYearFilter(y !== null ? String(y) : null); setYearsOpen(false) }}
                  style={{
                    display: 'block', width: '100%', textAlign: 'left',
                    padding: '5px 10px', fontSize: 'var(--lbb-fs-12)', cursor: 'pointer', border: 'none',
                    background: (y !== null ? String(y) : null) === yearFilter
                      ? 'var(--lbb-accent-bg)' : 'transparent',
                    color: 'var(--lbb-fg)', borderRadius: 5,
                  }}
                >
                  {y ?? 'All years'}
                </button>
              ))}
            </div>
          )}
        </div>

        <label style={{
          fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-fg2)',
          display: 'inline-flex', alignItems: 'center', gap: 4, cursor: 'pointer',
        }}>
          <input
            type="checkbox"
            style={{ margin: 0 }}
            checked={xrefCopiesOnly}
            onChange={e => setXrefCopiesOnly(e.target.checked)}
          />
          {t('collection.filters.xrefCopies')}
        </label>

        <label style={{
          fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-fg2)',
          display: 'inline-flex', alignItems: 'center', gap: 4, cursor: 'pointer',
        }}>
          <input
            type="checkbox"
            style={{ margin: 0 }}
            checked={altFilesetsOnly}
            onChange={e => setAltFilesetsOnly(e.target.checked)}
          />
          {t('collection.filters.altFilesets')}
        </label>

        {/* Columns picker */}
        <div ref={colsDropRef} style={{ position: 'relative' }}>
          <Button variant="ghost" size="sm" iconRight="chevDown" onClick={() => setColsOpen(o => !o)}>
            Columns
          </Button>
          {colsOpen && (
            <div style={{
              position: 'absolute', top: 'calc(100% + 4px)', right: 0, zIndex: 200,
              background: 'var(--lbb-surface)', border: '1px solid var(--lbb-border)',
              borderRadius: 8, padding: '8px 0', minWidth: 160,
              boxShadow: '0 4px 16px rgba(0,0,0,0.12)',
            }}>
              {ALL_COLS.map(col => (
                <label key={col} style={{
                  display: 'flex', alignItems: 'center', gap: 8,
                  padding: '5px 14px', cursor: 'pointer', fontSize: 'var(--lbb-fs-12)', color: 'var(--lbb-fg2)',
                }}>
                  <input
                    type="checkbox"
                    checked={visibleCols.has(col)}
                    onChange={() => toggleCol(col)}
                    style={{ accentColor: 'var(--lbb-accent-mid)' }}
                  />
                  {COL_LABELS[col]}
                </label>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* ── Inline action toolbar ─────────────────────────────────────────────── */}
      <div style={{
        display: 'flex', alignItems: 'center', gap: 6,
        padding: '6px 16px', borderBottom: '1px solid var(--lbb-border)', flexShrink: 0,
      }}>
        <Button variant="secondary" size="sm" icon="folderPlus" onClick={handleAddSingleFolder}>
          Add single folder
        </Button>
        <Button variant="secondary" size="sm" icon="search" onClick={handleScanDir}>
          Scan directory
        </Button>
        <Button variant="secondary" size="sm" icon="folder" onClick={handleScanTree}>
          Scan tree…
        </Button>
        {sep}
        <Button variant="ghost"  size="sm" onClick={handleUpdateLocation}>Update location</Button>
        <Button variant="danger" size="sm" icon="trash" onClick={handleRemoveChecked}>Remove</Button>
        <div style={{ flex: 1 }} />
        <span style={{
          fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-fg3)',
          fontFamily: 'var(--lbb-mono)',
        }}>
          {confirmedCount.toLocaleString()} confirmed
        </span>
      </div>

      {/* ── Batch-remove progress bar ─────────────────────────────────────────── */}
      {removeProgress && (
        <div style={{ padding: '6px 16px', borderBottom: '1px solid var(--lbb-border)', background: 'var(--lbb-surface2)' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-fg2)' }}>
            <span>Removing {removeProgress.done} / {removeProgress.total}…</span>
            <div style={{ flex: 1, height: 4, borderRadius: 2, background: 'var(--lbb-border)', overflow: 'hidden' }}>
              <div style={{
                height: '100%', borderRadius: 2,
                background: 'var(--lbb-accent-mid)',
                width: `${Math.round((removeProgress.done / removeProgress.total) * 100)}%`,
                transition: 'width 0.15s',
              }} />
            </div>
          </div>
        </div>
      )}

      {/* ── Batch-torrent progress bar ────────────────────────────────────────── */}
      {torrentProgress && (
        <div style={{ padding: '6px 16px', borderBottom: '1px solid var(--lbb-border)', background: 'var(--lbb-surface2)' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 'var(--lbb-fs-11-5)', color: 'var(--lbb-fg2)' }}>
            <span>{torrentProgress.label}: {torrentProgress.done} / {torrentProgress.total}…</span>
            <div style={{ flex: 1, height: 4, borderRadius: 2, background: 'var(--lbb-border)', overflow: 'hidden' }}>
              <div style={{
                height: '100%', borderRadius: 2,
                background: 'var(--lbb-ok-bar)',
                width: `${Math.round((torrentProgress.done / torrentProgress.total) * 100)}%`,
                transition: 'width 0.15s',
              }} />
            </div>
          </div>
        </div>
      )}

      {/* ── Main content: table + detail panel ───────────────────────────────── */}
      <div style={{
        flex: 1, minHeight: 0,
        display: 'grid',
        // `auto` (not a fixed track): the shared panel carries its own width and
        // drag-to-resize handle, so the grid must follow it rather than pin it.
        gridTemplateColumns: notOwned
          ? (missingDetailRow ? '1fr auto' : '1fr')
          : (filter === 'forum_global' || filter === 'torrent_global') ? '1fr'
          : (selectedRow ? '1fr auto' : '1fr'),
      }}>

        {/* Not-in-collection table */}
        {notOwned && (
          <div style={{ overflow: 'auto', minHeight: 0 }}>
            <TableShell stickyHeader>
              <colgroup>
                <col style={{ width: 3 }} />
                <col style={{ width: 110 }} />
                <col style={{ width: 110 }} />
                <col style={{ width: 100 }} />
                <col />
                <col style={{ width: 60 }} />
                <col style={{ width: 300 }} />
              </colgroup>
              <thead>
                <tr>
                  <TH />
                  <TH>LB#</TH>
                  <TH>LB Status</TH>
                  <TH>Date</TH>
                  <TH>Location</TH>
                  <TH>Rating</TH>
                  <TH>Description</TH>
                </tr>
              </thead>
              <tbody>
                {filteredMissingRows.map(r => {
                  const lb = `LB-${String(r.lb_number).padStart(5, '0')}`
                  return (
                    <TR
                      key={r.lb_number}
                      selected={missingSelectedId === r.lb_number}
                      onClick={() => setMissingSelectedId(
                        id => id === r.lb_number ? null : r.lb_number)}
                      onDoubleClick={() => handleMissingRowDblClick(r)}
                      onContextMenu={e => {
                        setMissingSelectedId(r.lb_number)
                        openMissingCtxMenu(e, r)
                      }}
                      style={{ cursor: 'pointer' }}
                    >
                      <TD mono style={{ color: 'var(--lbb-accent-mid)', fontWeight: 600 }}>{lb}</TD>
                      <TD><Pill tone="mute" soft dot>{r.lb_status || '—'}</Pill></TD>
                      <TD mono>{r.date_str || '—'}</TD>
                      <TD>{r.location || '—'}</TD>
                      <TD mono>{r.rating || '—'}</TD>
                      <TD dim>{r.description || '—'}</TD>
                    </TR>
                  )
                })}
              </tbody>
            </TableShell>
            {filteredMissingRows.length === 0 && (
              <div style={{
                display: 'flex', flexDirection: 'column',
                alignItems: 'center', justifyContent: 'center',
                height: '60%', gap: 12,
                color: 'var(--lbb-fg3)', fontFamily: 'var(--lbb-mono)',
              }}>
                <Icon name="check" size={40} style={{ opacity: 0.2 }} />
                <div style={{ fontSize: 'var(--lbb-fs-15)', fontWeight: 600, color: 'var(--lbb-fg2)' }}>
                  You own everything in the archive
                </div>
              </div>
            )}
          </div>
        )}

        {/* Global Forum History */}
        {filter === 'forum_global' && (
          <GlobalForumPanel
            posts={rawForumPosts}
            search={globalForumSearch}
            onSearch={setGlobalForumSearch}
            onOpen={url => window.open(url, '_blank')}
            onDelete={async postId => {
              try {
                const resp = await fetch(`${BASE}/api/forum_post/${postId}`, { method: 'DELETE' })
                const data = await resp.json()
                showToast(data.ok ? t('collection.toast.recordRemoved') : (data.error || t('collection.toast.deleteFailed')), data.ok ? 'ok' : 'bad')
                if (data.ok) refetch()
              } catch { showToast(t('collection.toast.deleteFailed'), 'bad') }
            }}
            onEdited={() => { showToast(t('collection.forumEdit.saved'), 'ok'); refetch() }}
            onGoToLb={(lb, lbStr) => {
              setFilter('all')
              setSearch(lbStr)
              setSelectedId(lbStr)
            }}
          />
        )}

        {/* Global Torrent History */}
        {filter === 'torrent_global' && (
          <GlobalTorrentPanel
            records={rawTorrentRecs}
            search={globalTorrentSearch}
            onSearch={setGlobalTorrentSearch}
            onGoToLb={(lb, lbStr) => {
              setFilter('all')
              setSearch(lbStr)
              setSelectedId(lbStr)
            }}
            onToast={showToast}
            onRefetch={refetch}
          />
        )}

        {/* Wishlist table — extra columns + inline edit */}
        {filter === 'wishlist' && (
        <div style={{ overflow: 'auto', minHeight: 0 }}>
          <TableShell stickyHeader>
            <colgroup>
              <col style={{ width: 3 }} />
              <col style={{ width: 100 }} />
              <col style={{ width: 80 }} />
              <col style={{ width: 100 }} />
              <col />
              <col style={{ width: 60 }} />
              <col style={{ width: 90 }} />
              <col style={{ width: 200 }} />
              <col style={{ width: 80 }} />
            </colgroup>
            <thead>
              <tr>
                <TH />
                <TH onClick={() => handleSort('lb')}       sorted={sortCol === 'lb'       ? sortDir : null}>LB#</TH>
                <TH onClick={() => handleSort('date')}     sorted={sortCol === 'date'     ? sortDir : null}>Date</TH>
                <TH onClick={() => handleSort('location')} sorted={sortCol === 'location' ? sortDir : null}>Location</TH>
                <TH>Description</TH>
                <TH align="center">Rating</TH>
                <TH>Added</TH>
                <TH>Notes</TH>
                <TH align="center">Priority</TH>
              </tr>
            </thead>
            <tbody>
              {sortedFilteredRows.map(r => {
                const isEditing = wishEditId === r.lbNumber
                return (
                  <TR
                    key={r.lbNumber}
                    selected={selectedId === r.lbNumber}
                    onClick={() => setSelectedId(selectedId === r.lbNumber ? null : r.lbNumber)}
                    onContextMenu={e => { e.preventDefault(); setCtxMenu({ x: e.clientX, y: e.clientY, row: r }) }}
                  >
                    <TD mono style={{ color: 'var(--lbb-accent-mid)', fontWeight: 600 }}>{r.lbNumber}</TD>
                    <TD mono>{r.date || '—'}</TD>
                    <TD>{r.location || '—'}</TD>
                    <TD dim>{r.title || '—'}</TD>
                    <TD align="center" mono>{r.rating || '—'}</TD>
                    <TD mono dim>{r.wishlistAddedAt || '—'}</TD>
                    <TD>
                      {isEditing ? (
                        <input
                          autoFocus
                          value={wishEditNotes}
                          onChange={e => setWishEditNotes(e.target.value)}
                          onBlur={() => handleWishlistUpdate(r.lbNumberInt, wishEditPriority, wishEditNotes)}
                          onKeyDown={e => {
                            if (e.key === 'Enter') handleWishlistUpdate(r.lbNumberInt, wishEditPriority, wishEditNotes)
                            if (e.key === 'Escape') setWishEditId(null)
                          }}
                          style={{
                            width: '100%', background: 'var(--lbb-input-bg)', color: 'var(--lbb-fg)',
                            border: '1px solid var(--lbb-accent-mid)', borderRadius: 3, fontSize: 'var(--lbb-fs-12)',
                            padding: '2px 6px', fontFamily: 'inherit',
                          }}
                        />
                      ) : (
                        <span
                          title="Click to edit"
                          style={{ cursor: 'text', color: r.wishlistNotes ? 'var(--lbb-fg2)' : 'var(--lbb-fg3)' }}
                          onClick={e => {
                            e.stopPropagation()
                            setWishEditId(r.lbNumber)
                            setWishEditPriority(r.wishlistPriority ?? 3)
                            setWishEditNotes(r.wishlistNotes)
                          }}
                        >
                          {r.wishlistNotes || '—'}
                        </span>
                      )}
                    </TD>
                    <TD align="center">
                      {isEditing ? (
                        <select
                          value={wishEditPriority}
                          onChange={e => setWishEditPriority(Number(e.target.value))}
                          style={{
                            background: 'var(--lbb-input-bg)', color: 'var(--lbb-fg)',
                            border: '1px solid var(--lbb-border)', borderRadius: 3, fontSize: 'var(--lbb-fs-12)',
                          }}
                        >
                          {[1,2,3,4,5].map(p => <option key={p} value={p}>{p}</option>)}
                        </select>
                      ) : (
                        <span
                          style={{ cursor: 'pointer' }}
                          onClick={e => {
                            e.stopPropagation()
                            setWishEditId(r.lbNumber)
                            setWishEditPriority(r.wishlistPriority ?? 3)
                            setWishEditNotes(r.wishlistNotes)
                          }}
                        >
                          <Pill
                            tone={r.wishlistPriority != null && r.wishlistPriority >= 4 ? 'ok' : r.wishlistPriority === 1 ? 'mute' : 'info'}
                            soft
                          >
                            {r.wishlistPriority ?? 3}
                          </Pill>
                        </span>
                      )}
                    </TD>
                  </TR>
                )
              })}
            </tbody>
          </TableShell>
          {sortedFilteredRows.length === 0 && (
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', height: '60%', fontSize: 'var(--lbb-fs-13)', color: 'var(--lbb-fg3)' }}>
              No wishlist entries.
            </div>
          )}
        </div>
        )}

        {/* Duplicates grouped tree */}
        {filter === 'duplicates' && (
        <div style={{ overflow: 'auto', minHeight: 0 }}>
          {duplicateGroups.length === 0 ? (
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', height: '60%', fontSize: 'var(--lbb-fs-13)', color: 'var(--lbb-fg3)' }}>
              No duplicate entries.
            </div>
          ) : (
            <TableShell stickyHeader>
              <colgroup>
                <col style={{ width: 3 }} />
                <col style={{ width: 100 }} />
                <col style={{ width: 70 }} />
                <col style={{ width: 50 }} />
                <col />
                <col style={{ width: 160 }} />
              </colgroup>
              <thead>
                <tr>
                  <TH />
                  <TH>LB#</TH>
                  <TH>Owned</TH>
                  <TH align="center">Rating</TH>
                  <TH>Description</TH>
                  <TH>Actions</TH>
                </tr>
              </thead>
              <tbody>
                {duplicateGroups.map(g => {
                  const key = `${g.date_str}::${g.location}`
                  const isOpen = !dupExpanded.has(key)
                  return (
                    <React.Fragment key={key}>
                      <GroupRow
                        label={`${g.date_str} · ${g.location}`}
                        count={g.owned.length}
                        expanded={isOpen}
                        onToggle={() => setDupExpanded(prev => {
                          const next = new Set(prev)
                          if (next.has(key)) next.delete(key); else next.add(key)
                          return next
                        })}
                        colSpan={5}
                      />
                      {isOpen && g.owned.map(o => {
                        const lbStr = `LB-${String(o.lb_number).padStart(5, '0')}`
                        const collRow = rows.find(r => r.lbNumberInt === o.lb_number)
                        return (
                          <TR
                            key={o.lb_number}
                            selected={selectedId === lbStr}
                            onClick={() => setSelectedId(selectedId === lbStr ? null : lbStr)}
                          >
                            <TD mono style={{ color: 'var(--lbb-accent-mid)', fontWeight: 600 }}>{lbStr}</TD>
                            <TD>
                              <Pill tone="ok" soft dot>Owned</Pill>
                            </TD>
                            <TD align="center" mono>{o.rating || '—'}</TD>
                            <TD dim>{o.description || '—'}</TD>
                            <TD>
                              <div style={{ display: 'flex', gap: 4 }}>
                                <Button variant="ghost" size="sm" onClick={() => {
                                  navigate('/quicklookup', { state: { seed: lbStr } })
                                }}>
                                  LosslessBob
                                </Button>
                                {collRow?.diskPath && (
                                  <Button variant="ghost" size="sm" onClick={() => window.api.openPath(collRow.diskPath)}>
                                    Open
                                  </Button>
                                )}
                                <Button variant="danger" size="sm" onClick={() => {
                                  setConfirm({
                                    title: `Remove ${lbStr}?`,
                                    body: 'Remove from your collection? Files on disk will not be deleted.',
                                    onConfirm: async () => {
                                      setConfirm(null)
                                      await fetch(`${BASE}/api/collection/${o.lb_number}`, { method: 'DELETE' })
                                      showToast(`Removed ${lbStr}`, 'ok')
                                      refetch()
                                    },
                                  })
                                }}>
                                  Remove
                                </Button>
                              </div>
                            </TD>
                          </TR>
                        )
                      })}
                    </React.Fragment>
                  )
                })}
              </tbody>
            </TableShell>
          )}
        </div>
        )}

        {/* Owned-collection Table */}
        {!notOwned && filter !== 'forum_global' && filter !== 'torrent_global' && filter !== 'wishlist' && filter !== 'duplicates' && (
        <div ref={tableParentRef} style={{ overflow: 'auto', minHeight: 0, position: 'relative' }}>
          <TableShell stickyHeader>
            <colgroup>
              <col style={{ width: 3 }} />
              <col style={{ width: 36 }} />
              <col style={{ width: lbColWidth }} />
              {ALL_COLS.filter(c => visibleCols.has(c)).map(c => (
                <col key={c} style={{ width: colWidths[c] }} />
              ))}
            </colgroup>
            <thead>
              <tr>
                <TH />
                <TH>
                  <input
                    type="checkbox"
                    checked={allChecked}
                    onChange={toggleAll}
                  />
                </TH>
                <TH onClick={() => handleSort('lb')} sorted={sortCol === 'lb' ? sortDir : null} onResizeStart={e => startColResize('lb', e.clientX, lbColWidth)}>{t('collection.table.lb')}</TH>
                {visibleCols.has('status')   && <TH onClick={() => handleSort('status')}   sorted={sortCol === 'status'   ? sortDir : null} onResizeStart={e => startColResize('status',   e.clientX, colWidths.status)}>{t('collection.table.status')}</TH>}
                {visibleCols.has('type')     && <TH onResizeStart={e => startColResize('type', e.clientX, colWidths.type)}>{t('collection.table.type')}</TH>}
                {visibleCols.has('date')     && <TH onClick={() => handleSort('date')}     sorted={sortCol === 'date'     ? sortDir : null} onResizeStart={e => startColResize('date',     e.clientX, colWidths.date)}>{t('collection.table.date')}</TH>}
                {visibleCols.has('location') && <TH onClick={() => handleSort('location')} sorted={sortCol === 'location' ? sortDir : null} onResizeStart={e => startColResize('location', e.clientX, colWidths.location)}>{t('collection.table.location')}</TH>}
                {visibleCols.has('folder')   && <TH onClick={() => handleSort('folder')}   sorted={sortCol === 'folder'   ? sortDir : null} onResizeStart={e => startColResize('folder',   e.clientX, colWidths.folder)}>{t('collection.table.folder')}</TH>}
                {visibleCols.has('diskPath') && <TH onClick={() => handleSort('diskPath')} sorted={sortCol === 'diskPath' ? sortDir : null} onResizeStart={e => startColResize('diskPath', e.clientX, colWidths.diskPath)}>{t('collection.detail.diskPath')}</TH>}
                {visibleCols.has('notes')    && <TH onResizeStart={e => startColResize('notes', e.clientX, colWidths.notes)}>{t('collection.table.notes')}</TH>}
                {visibleCols.has('confirmed') && <TH onClick={() => handleSort('confirmed')} sorted={sortCol === 'confirmed' ? sortDir : null}>{t('collection.detail.confirmed')}</TH>}
              </tr>
            </thead>
            <tbody>
              {(() => {
                const colSpanAll = 3 + visibleCols.size
                const items = virtualizer.getVirtualItems()
                const padTop    = items.length > 0 ? items[0].start : 0
                const padBottom = items.length > 0
                  ? virtualizer.getTotalSize() - items[items.length - 1].end
                  : 0
                return (
                  <>
                    {padTop > 0 && (
                      <tr><td colSpan={colSpanAll} style={{ height: padTop, padding: 0, border: 0 }} /></tr>
                    )}
                    {items.map(vItem => {
                      const r = sortedFilteredRows[vItem.index]
                      if (!r) return null
                      const isSelected = selectedId === r.lbNumber
                      const isChecked  = checkedIds.has(r.lbNumber)
                      return (
                        <TR
                          key={r.lbNumber}
                          edge={edgeFor(r.status)}
                          selected={isSelected}
                          onClick={() => setSelectedId(isSelected ? null : r.lbNumber)}
                          onContextMenu={e => { e.preventDefault(); setCtxMenu({ x: e.clientX, y: e.clientY, row: r }) }}
                          style={{ height: vItem.size }}
                        >
                          <TD>
                            <input
                              type="checkbox"
                              checked={isChecked}
                              onClick={e => e.stopPropagation()}
                              onChange={e => toggleCheck(r.lbNumber, e.target.checked)}
                            />
                          </TD>
                          <TD mono style={{ color: 'var(--lbb-accent-mid)', fontWeight: 600 }}>
                            {r.lbNumber}
                          </TD>
                          {visibleCols.has('status') && <TD><Pill tone={edgeFor(r.status)} soft dot>{r.status}</Pill></TD>}
                          {visibleCols.has('type') && <TD>
                            {r.category && r.category !== 'unknown'
                              ? <Pill tone={r.category === 'concert' ? 'info' : r.category === 'interview' ? 'warn' : 'mute'} soft>
                                  {r.category.charAt(0).toUpperCase() + r.category.slice(1)}
                                </Pill>
                              : null}
                          </TD>}
                          {visibleCols.has('date')     && <TD mono>{r.date}</TD>}
                          {visibleCols.has('location') && <TD>{r.location}</TD>}
                          {visibleCols.has('folder')   && <TD mono>{r.folder || '—'}</TD>}
                          {visibleCols.has('diskPath') && <TD mono dim>
                            {isMisrouted(r) && (
                              <span
                                title={misroutedReason(r)}
                                style={{ color: 'var(--lbb-warn-fg)', marginRight: 4, cursor: 'help' }}
                              >⚠</span>
                            )}
                            {r.diskPath || '—'}
                          </TD>}
                          {visibleCols.has('notes')    && <TD dim>{r.notes || '—'}</TD>}
                          {visibleCols.has('confirmed') && <TD mono dim>{r.confirmed || '—'}</TD>}
                        </TR>
                      )
                    })}
                    {padBottom > 0 && (
                      <tr><td colSpan={colSpanAll} style={{ height: padBottom, padding: 0, border: 0 }} /></tr>
                    )}
                  </>
                )
              })()}
            </tbody>
          </TableShell>

          {/* Empty state */}
          {rows.length === 0 && (
            <div style={{
              display: 'flex', flexDirection: 'column',
              alignItems: 'center', justifyContent: 'center',
              height: '60%', gap: 12,
              color: 'var(--lbb-fg3)', fontFamily: 'var(--lbb-mono)',
            }}>
              <Icon name="collection" size={40} style={{ opacity: 0.2 }} />
              <div style={{ textAlign: 'center' }}>
                <div style={{ fontSize: 'var(--lbb-fs-15)', fontWeight: 600, color: 'var(--lbb-fg2)' }}>
                  No recordings in your collection
                </div>
                <div style={{ fontSize: 'var(--lbb-fs-11-5)', marginTop: 4 }}>
                  Use "Add single folder" to get started
                </div>
              </div>
            </div>
          )}
        </div>
        )}

        {/* Detail panel for the not-in-collection view — same shared panel, no
            Collection tab (there is no copy to manage). */}
        {notOwned && missingDetailRow && (
          <RecordingDetailPanel
            row={missingDetailRow}
            history={panelHistory.get(missingDetailRow.lbNumber)}
            attachCount={panelAttachCounts.get(missingDetailRow.lbNumber)}
            actionHandlers={libActions.actionHandlers}
            openMenu={libActions.openCtxMenu}
            onClose={() => setMissingSelectedId(null)}
            width={detailWidth}
            onResizeStart={e => startDetailResize(e.clientX, detailWidth)}
          />
        )}

        {/* Detail panel — the shared Library panel, plus a Collection tab */}
        {!notOwned && filter !== 'forum_global' && filter !== 'torrent_global' && selectedRow && detailRow && (
          <RecordingDetailPanel
            row={detailRow}
            history={panelHistory.get(detailRow.lbNumber)}
            attachCount={panelAttachCounts.get(detailRow.lbNumber)}
            actionHandlers={libActions.actionHandlers}
            openMenu={libActions.openCtxMenu}
            onClose={() => setSelectedId(null)}
            width={detailWidth}
            onResizeStart={e => startDetailResize(e.clientX, detailWidth)}
            extraTabs={extraTabs}
            renderExtraTab={() => (
              <CollectionTab
                row={selectedRow}
                historyTab={historyTab}
                onHistoryTab={setHistoryTab}
                onRegenTorrent={handleRegenTorrent}
                onPostForum={handlePostForum}
                onPersonalInfo={(lb, lbNumber) => setPersonalModal({ lb, lbNumber })}
                personalMetaVersion={personalSaveVer}
                onToast={showToast}
                onRefetch={refetch}
              />
            )}
          />
        )}
      </div>

      {/* ── Overlays ──────────────────────────────────────────────────────────── */}

      {/* Context menu / toast / confirm / dossier for the shared detail panel's
          own actions — separate state from this screen's overlays below. */}
      {libActions.overlays}

      {toast && (
        <Toast msg={toast.msg} tone={toast.tone} detail={toast.detail}
               onDone={() => setToast(null)} />
      )}

      {confirm && (
        <ConfirmDialog
          title={confirm.title}
          body={confirm.body}
          onConfirm={confirm.onConfirm}
          onCancel={() => setConfirm(null)}
        />
      )}

      {scanPreviewModal && (
        <ScanPreviewModal
          entries={scanPreviewModal.entries}
          skipped={scanPreviewModal.skipped}
          onClose={() => setScanPreviewModal(null)}
          onAdded={refetch}
        />
      )}

      {addModal && (
        <AddFolderModal
          paths={addModal.paths}
          onClose={() => setAddModal(null)}
          onAdded={refetch}
        />
      )}

      {forumModal && (
        <ForumModal
          lb={forumModal.lb}
          subject={forumModal.subject}
          body={forumModal.body}
          onClose={() => setForumModal(null)}
          onPosted={handleForumPosted}
        />
      )}

      {forumListModalOpen && (
        <ForumListModal
          rows={rows}
          onClose={() => setForumListModalOpen(false)}
          onPost={runForumBatch}
        />
      )}

      {ctxMenu && (
        <ContextMenu
          state={ctxMenu}
          onClose={() => setCtxMenu(null)}
          items={[
            {
              label: 'Select All Visible',
              action: () => setCheckedIds(prev => {
                const next = new Set(prev)
                sortedFilteredRows.forEach(r => next.add(r.lbNumber))
                return next
              }),
            },
            'sep',
            {
              label: 'Open Folder',
              disabled: !ctxMenu.row.diskPath,
              action: () => handleCtxOpenFolder(ctxMenu.row),
            },
            {
              label: 'View LB Entry',
              action: () => handleCtxViewLookup(ctxMenu.row),
            },
            'sep',
            {
              label: 'Post to forum',
              action: () => handleCtxPostForum(ctxMenu.row),
            },
            {
              label: 'Create torrent',
              disabled: !ctxMenu.row.diskPath,
              action: () => handleCtxCreateTorrent(ctxMenu.row),
            },
            {
              label: 'Add to qBittorrent',
              action: () => handleCtxAddToQbt(ctxMenu.row),
            },
            'sep',
            {
              label: 'Scrape Entry',
              action: () => handleCtxScrape(ctxMenu.row),
            },
            {
              label: 'Play in VLC',
              disabled: !ctxMenu.row.diskPath,
              action: () => handleCtxVlc(ctxMenu.row),
            },
            {
              label: 'Generate Spectrograms',
              disabled: !ctxMenu.row.diskPath,
              action: () => handleCtxSpectrograms(ctxMenu.row),
            },
            {
              label: 'Send to →',
              disabled: (checkedIds.size > 0 && checkedIds.has(ctxMenu.row.lbNumber))
                ? !rows.some(r => checkedIds.has(r.lbNumber) && r.diskPath)
                : !ctxMenu.row.diskPath,
              children: [
                { label: 'Pipeline', action: () => handleCtxSendTo(ctxMenu.row, '/pipeline') },
                { label: 'Spectrograms', action: () => handleCtxSendTo(ctxMenu.row, '/spectrograms') },
              ],
            },
            'sep',
            {
              label: 'Reassign LB…',
              disabled: !ctxMenu.row.diskPath,
              action: () => setFolderEdit({ mode: 'reassign', row: ctxMenu.row }),
            },
            {
              label: 'Rename Folder…',
              disabled: !ctxMenu.row.diskPath,
              action: () => setFolderEdit({ mode: 'rename', row: ctxMenu.row }),
            },
            {
              label: 'Edit Personal Info…',
              action: () => setPersonalModal({ lb: ctxMenu.row.lbNumber, lbNumber: ctxMenu.row.lbNumberInt }),
            },
          ]}
        />
      )}

      {personalModal && (
        <PersonalInfoModal
          lb={personalModal.lb}
          lbNumber={personalModal.lbNumber}
          onClose={() => setPersonalModal(null)}
          onSaved={msg => { showToast(msg, 'ok'); setPersonalSaveVer(v => v + 1) }}
        />
      )}

      {folderEdit && (
        <FolderEditModal
          mode={folderEdit.mode}
          row={folderEdit.row}
          onClose={() => setFolderEdit(null)}
          onDone={msg => { showToast(msg, 'ok'); refetch() }}
        />
      )}

      {columnPickerOpen && (
        <ColumnPickerModal
          initial={exportExtraCols}
          onClose={() => setColumnPickerOpen(false)}
          onExport={cols => {
            setExportExtraCols(new Set(cols))
            setColumnPickerOpen(false)
            handleExportHtml(cols)
          }}
        />
      )}

    </div>
  )
}
